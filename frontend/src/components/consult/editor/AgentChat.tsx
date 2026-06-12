"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import {
  Send,
  Loader2,
  Wrench,
  ChevronDown,
  ChevronUp,
  Check,
  X,
  FileDiff,
} from "lucide-react";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { MarkdownContent } from "@/components/chat-x/markdown-content";
import type { AgentMessage, PendingEdit } from "@/hooks/use-agent";
import { ReferenceDetailDialog } from "@/components/chat-x/reference-detail-dialog";
import type { ReferenceEntry, CitationPayload } from "@/lib/chat-reference-tags";

interface AgentChatProps {
  messages: AgentMessage[];
  pendingEdits: PendingEdit[];
  isRunning: boolean;
  onSendMessage: (content: string) => void;
  onAcceptEdit: (pendingId: string) => void;
  onRejectEdit: (pendingId: string) => void;
  onClear: () => void;
  selectionInfo?: { text: string; from: number; to: number } | null;
}

// ==================== Diff helpers ====================

interface DiffSegment {
  type: "same" | "added" | "removed";
  text: string;
}

function wordDiff(oldText: string, newText: string): DiffSegment[] {
  if (!oldText && !newText) return [];
  if (!oldText) return [{ type: "added", text: newText }];
  if (!newText) return [{ type: "removed", text: oldText }];

  // Split into characters for fine-grained diff
  const oldChars = Array.from(oldText);
  const newChars = Array.from(newText);
  const m = oldChars.length;
  const n = newChars.length;

  // LCS table
  const dp: number[][] = Array.from({ length: m + 1 }, () =>
    Array(n + 1).fill(0)
  );
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      dp[i][j] =
        oldChars[i - 1] === newChars[j - 1]
          ? dp[i - 1][j - 1] + 1
          : Math.max(dp[i - 1][j], dp[i][j - 1]);
    }
  }

  // Backtrack to build diff
  const segments: DiffSegment[] = [];
  let i = m;
  let j = n;
  let pendingAdd = "";
  let pendingRemove = "";

  const flush = () => {
    if (pendingRemove) {
      segments.push({ type: "removed", text: pendingRemove });
      pendingRemove = "";
    }
    if (pendingAdd) {
      segments.push({ type: "added", text: pendingAdd });
      pendingAdd = "";
    }
  };

  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && oldChars[i - 1] === newChars[j - 1]) {
      flush();
      segments.push({ type: "same", text: oldChars[i - 1] });
      i--;
      j--;
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      pendingAdd = newChars[j - 1] + pendingAdd;
      j--;
    } else {
      pendingRemove = oldChars[i - 1] + pendingRemove;
      i--;
    }
  }
  flush();

  // Reverse and merge consecutive same-type segments
  segments.reverse();
  const merged: DiffSegment[] = [];
  for (const seg of segments) {
    const last = merged[merged.length - 1];
    if (last && last.type === seg.type) {
      last.text += seg.text;
    } else {
      merged.push(seg);
    }
  }

  return merged;
}

/**
 * Split text into segments, isolating [KB{n}] / [WEB{n}] citation markers
 */
function splitWithCitations(
  text: string
): Array<{ type: "text" | "citation"; value: string; id?: string }> {
  const parts: Array<{
    type: "text" | "citation";
    value: string;
    id?: string;
  }> = [];
  const regex = /(\[(KB|WEB)\d+\])/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push({ type: "text", value: text.slice(lastIndex, match.index) });
    }
    parts.push({ type: "citation", value: match[1], id: match[1].slice(1, -1) });
    lastIndex = match.index + match[1].length;
  }
  if (lastIndex < text.length) {
    parts.push({ type: "text", value: text.slice(lastIndex) });
  }
  return parts;
}

// ==================== Sub-components ====================

function ToolCallBubble({
  toolName,
  content,
}: {
  toolName: string;
  content: string;
}) {
  const [expanded, setExpanded] = useState(false);

  const toolLabel: Record<string, string> = {
    getDocumentOutline: "正在查看文章大纲...",
    getSectionContent: "正在读取章节内容...",
    updateSectionContent: "正在生成修改建议...",
    searchKnowledge: "正在搜索 Dify 知识库...",
    searchLlmWiki: "正在搜索 LLM Wiki 知识库...",
  };

  let parsedContent = content;
  try {
    parsedContent = JSON.stringify(JSON.parse(content), null, 2);
  } catch {}

  return (
    <div className="rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 px-3 py-2 text-xs">
      <button
        type="button"
        className="flex items-center gap-1.5 w-full text-amber-700 dark:text-amber-400"
        onClick={() => setExpanded(!expanded)}
      >
        <Wrench className="h-3 w-3" />
        <span>{toolLabel[toolName] || `调用工具: ${toolName}`}</span>
        {expanded ? (
          <ChevronUp className="ml-auto h-3 w-3" />
        ) : (
          <ChevronDown className="ml-auto h-3 w-3" />
        )}
      </button>
      {expanded && (
        <pre className="mt-2 whitespace-pre-wrap text-muted-foreground max-h-32 overflow-auto">
          {parsedContent}
        </pre>
      )}
    </div>
  );
}

function EditSuggestionCard({
  edit,
  onAccept,
  onReject,
  onCitationClick,
}: {
  edit: PendingEdit;
  onAccept: () => void;
  onReject: () => void;
  onCitationClick?: (id: string) => void;
}) {
  const [showDiff, setShowDiff] = useState(true);
  const segments = wordDiff(edit.oldContent, edit.newContent);

  // Render diff segments with clickable citation markers
  const renderDiffText = (text: string, segType: "same" | "added" | "removed") => {
    const parts = splitWithCitations(text);
    return parts.map((part, i) => {
      if (part.type === "citation" && part.id) {
        const hasData = edit.citations?.[part.id];
        return (
          <button
            key={i}
            type="button"
            className={cn(
              "mx-0.5 inline-flex cursor-pointer items-center rounded-md border px-1.5 py-0.5 align-baseline text-xs font-medium transition-colors",
              segType === "added"
                ? "border-green-400/50 bg-green-200/80 text-green-800 dark:border-green-700 dark:bg-green-800/60 dark:text-green-200"
                : segType === "removed"
                ? "border-red-400/50 bg-red-200/80 text-red-800 dark:border-red-700 dark:bg-red-800/60 dark:text-red-200"
                : "border-primary/30 bg-primary/5 text-primary hover:bg-primary/10"
            )}
            title={hasData ? `查看引用 ${part.id}` : `引用 ${part.id}`}
            onClick={(e) => {
              e.stopPropagation();
              if (hasData) onCitationClick?.(part.id!);
            }}
          >
            [{part.id}]
          </button>
        );
      }
      return (
        <span
          key={i}
          className={
            segType === "added"
              ? "bg-green-200 dark:bg-green-900/40 text-green-900 dark:text-green-100"
              : segType === "removed"
              ? "bg-red-200 dark:bg-red-900/40 text-red-900 dark:text-red-100 line-through"
              : undefined
          }
        >
          {part.value}
        </span>
      );
    });
  };

  return (
    <div
      className={cn(
        "rounded-lg border px-3 py-2.5 text-xs",
        edit.applied
          ? "border-muted bg-muted/30 opacity-60"
          : "border-blue-200 bg-blue-50/60 dark:border-blue-800 dark:bg-blue-950/20"
      )}
    >
      {/* Header */}
      <button
        type="button"
        className="flex items-center gap-1.5 w-full text-left"
        onClick={() => setShowDiff(!showDiff)}
      >
        <FileDiff className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
        <span className="font-medium">
          {edit.sectionId
            ? `修改建议：${edit.sectionId} ${edit.sectionTitle}`
            : `${edit.sectionTitle}`}
        </span>
        {edit.applied && (
          <span className="ml-auto text-muted-foreground text-xs italic">
            已处理
          </span>
        )}
        {!edit.applied && (
          <ChevronDown
            className={cn(
              "ml-auto h-3.5 w-3.5 transition-transform",
              showDiff && "rotate-180"
            )}
          />
        )}
      </button>

      {/* Diff content with clickable citations */}
      {showDiff && (
        <>
          <div className="mt-2 rounded border bg-muted/50 p-2 leading-relaxed max-h-48 overflow-auto">
            {segments.length === 0 && (
              <span className="text-muted-foreground">内容无变化</span>
            )}
            {segments.map((seg, idx) => (
              <span key={idx}>
                {renderDiffText(seg.text, seg.type)}
              </span>
            ))}
          </div>

          {/* Accept / Reject */}
          {!edit.applied && (
            <div className="mt-2 flex gap-2">
              <Button
                size="sm"
                className="h-7 gap-1 text-xs"
                onClick={(e) => {
                  e.stopPropagation();
                  onAccept();
                }}
              >
                <Check className="h-3 w-3" />
                确认应用
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 text-xs"
                onClick={(e) => {
                  e.stopPropagation();
                  onReject();
                }}
              >
                <X className="h-3 w-3" />
                拒绝
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

// ==================== Main ====================

export default function AgentChat({
  messages,
  pendingEdits,
  isRunning,
  onSendMessage,
  onAcceptEdit,
  onRejectEdit,
  onClear,
  selectionInfo,
}: AgentChatProps) {
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  // Citation dialog state
  const [activeEntry, setActiveEntry] = useState<ReferenceEntry | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);

  const handleCitationClick = useCallback((id: string) => {
    // Find the citation data from any pending edit
    for (const edit of pendingEdits) {
      const data = edit.citations?.[id];
      if (data) {
        const entry: ReferenceEntry = {
          kind: data.kind,
          num: data.num,
          title: data.title,
          fullLine: `[${id}] ${data.title}`,
          detailMarkdown: data.bodyMarkdown,
          documentName: data.documentName,
          score: data.score,
          datasetId: data.datasetId,
          documentId: data.documentId,
        };
        setActiveEntry(entry);
        setDialogOpen(true);
        return;
      }
    }
  }, [pendingEdits]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, pendingEdits]);

  const handleSend = () => {
    if (!input.trim() || isRunning) return;
    onSendMessage(input.trim());
    setInput("");
  };

  // Group pending edits by appearance order (id-based set to avoid dupes)
  const shownEditIds = useRef(new Set<string>());
  const newEdits = pendingEdits.filter((e) => !shownEditIds.current.has(e.id));
  newEdits.forEach((e) => shownEditIds.current.add(e.id));

  return (
    <div className="flex h-full flex-col">
      {/* Messages area */}
      <div className="flex-1 overflow-auto space-y-3 pb-2">
        {messages.length === 0 && (
          <p className="py-8 text-center text-xs text-muted-foreground">
            向 AI 助手提问，我可以帮你查看大纲、阅读和修改文章内容
          </p>
        )}

        {messages.map((msg) => {
          if (msg.role === "tool") {
            // Check if this tool result is an updateSectionContent (show as edit card)
            const isUpdateEdit =
              msg.toolName === "updateSectionContent" || msg.toolName === "editSelection";
            if (isUpdateEdit) {
              // Find matching pending edit
              try {
                const parsed = JSON.parse(msg.content);
                if (parsed.pending) {
                  const edit = pendingEdits.find(
                    (e) => e.id === parsed.pendingId
                  );
                  if (edit) {
                    return (
                      <EditSuggestionCard
                        key={edit.id}
                        edit={edit}
                        onAccept={() => onAcceptEdit(edit.id)}
                        onReject={() => onRejectEdit(edit.id)}
                        onCitationClick={handleCitationClick}
                      />
                    );
                  }
                }
              } catch {}
            }
            return (
              <ToolCallBubble
                key={msg.id}
                toolName={msg.toolName || ""}
                content={msg.content}
              />
            );
          }

          if (msg.role === "user") {
            return (
              <div key={msg.id} className="flex justify-end">
                <div className="max-w-[85%] rounded-lg bg-primary px-3 py-2 text-xs text-primary-foreground">
                  {msg.content}
                </div>
              </div>
            );
          }

          return (
            <div key={msg.id}>
              {msg.toolCalls && msg.toolCalls.length > 0 && (
                <div className="mb-1 text-xs text-muted-foreground italic">
                  已执行 {msg.toolCalls.length} 个工具操作
                </div>
              )}
              {msg.content && (
                <div className="rounded-lg bg-muted px-3 py-2 text-xs leading-relaxed">
                  <MarkdownContent content={msg.content} referenceTags={false} />
                </div>
              )}
            </div>
          );
        })}

        {isRunning && (
          <div className="flex items-center gap-2 py-2 text-xs text-muted-foreground">
            <Loader2 className="h-3 w-3 animate-spin" />
            AI 正在思考...
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Selection indicator */}
      {selectionInfo && (
        <div className="flex items-center gap-1.5 px-3 py-1.5 text-xs text-muted-foreground">
          <span className="h-1.5 w-1.5 rounded-full bg-primary" />
          已选中 <span className="font-medium text-foreground">{selectionInfo.text.length}</span> 个字符
        </div>
      )}

      {/* Input area */}
      <div className="flex gap-2 border-t pt-3">
        <Textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSend();
            }
          }}
          placeholder="输入问题，如：帮我写一下第一章的内容..."
          className="min-h-[60px] flex-1 resize-none text-xs"
          disabled={isRunning}
        />
        <div className="flex flex-col gap-1">
          <Button
            size="icon"
            className="h-8 w-8 shrink-0"
            disabled={!input.trim() || isRunning}
            onClick={handleSend}
          >
            <Send className="h-3.5 w-3.5" />
          </Button>
          {messages.length > 0 && (
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8 shrink-0"
              onClick={onClear}
              disabled={isRunning}
            >
              <span className="text-xs text-muted-foreground">清空</span>
            </Button>
          )}
        </div>
      </div>

      {/* Citation detail dialog */}
      <ReferenceDetailDialog
        open={dialogOpen}
        onOpenChange={(open) => {
          setDialogOpen(open);
          if (!open) setActiveEntry(null);
        }}
        entry={activeEntry}
      />
    </div>
  );
}
