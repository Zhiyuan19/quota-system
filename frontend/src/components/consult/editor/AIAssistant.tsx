"use client";

import { useState, useEffect } from "react";
import type { Editor } from "@tiptap/react";
import { Sparkles, Edit3, Expand, ArrowRight, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";
import { ai_write, search_project_knowledge } from "@/lib/api/consult";
import { toast } from "sonner";

// ==================== Constants ====================

type AIMode = "润色" | "扩写" | "续写";

const AI_MODES: {
  value: AIMode;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { value: "润色", label: "AI润色", icon: Edit3 },
  { value: "扩写", label: "AI扩写", icon: Expand },
  { value: "续写", label: "AI续写", icon: ArrowRight },
];

// ==================== Component ====================

interface AIAssistantProps {
  editor: Editor;
  projectId?: string;
  datasetId?: string;
}

export default function AIAssistant({
  editor,
  projectId,
  datasetId,
}: AIAssistantProps) {
  const [open, setOpen] = useState(false);
  const [textContent, setTextContent] = useState("");
  const [hasSelection, setHasSelection] = useState(false);
  const [selectionFrom, setSelectionFrom] = useState(0);
  const [selectionTo, setSelectionTo] = useState(0);
  const [aiMode, setAiMode] = useState<AIMode>("润色");
  const [generating, setGenerating] = useState(false);

  // Knowledge base
  const showKnowledgeBase = !!(projectId && datasetId);
  const [useKnowledge, setUseKnowledge] = useState(false);
  const [kbLoading, setKbLoading] = useState(false);
  const [kbData, setKbData] = useState<
    { id: number; title: string; content: string; score: number }[]
  >([]);
  const [selectedKbIds, setSelectedKbIds] = useState<Set<number>>(new Set());

  // Auto-search knowledge base when enabled and text changes
  useEffect(() => {
    if (!useKnowledge || !showKnowledgeBase || !textContent.trim()) return;
    const timer = setTimeout(() => {
      handleSearchKnowledge(textContent.trim());
    }, 1000);
    return () => clearTimeout(timer);
  }, [useKnowledge, showKnowledgeBase, textContent]);

  const handleSearchKnowledge = async (query: string) => {
    if (!query || !projectId || !datasetId) return;
    setKbLoading(true);
    setSelectedKbIds(new Set());
    try {
      const result = await search_project_knowledge(
        projectId,
        query,
        datasetId
      );
      const body = result as Record<string, unknown>;
      const results = body?.results as Record<string, unknown> | undefined;
      const records = results?.records as Array<Record<string, unknown>> | undefined;
      if (Array.isArray(records)) {
        setKbData(
          records.map((r, i) => {
            const segment = r.segment as Record<string, unknown> | undefined;
            const doc = segment?.document as Record<string, unknown> | undefined;
            return {
              id: i,
              title: (doc?.name as string) || `文档 ${i + 1}`,
              content: (segment?.content as string) || "",
              score: (r.score as number) || 0,
            };
          })
        );
      } else {
        setKbData([]);
      }
    } catch {
      setKbData([]);
    } finally {
      setKbLoading(false);
    }
  };

  const handleClick = () => {
    const { from, to, empty } = editor.state.selection;
    if (!empty) {
      const selectedText = editor.state.doc.textBetween(from, to);
      setTextContent(selectedText);
      setHasSelection(true);
      setSelectionFrom(from);
      setSelectionTo(to);
    } else {
      setTextContent("");
      setHasSelection(false);
    }
    setAiMode("润色");
    setUseKnowledge(false);
    setKbData([]);
    setSelectedKbIds(new Set());
    setOpen(true);
  };

  const handleGenerate = async () => {
    if (!textContent.trim()) {
      toast.warning("请先输入一些内容再进行AI处理");
      return;
    }
    setGenerating(true);
    try {
      // Build knowledge reference
      let knowledgeRef = "";
      if (useKnowledge && selectedKbIds.size > 0) {
        const selectedContents = Array.from(selectedKbIds)
          .map((id) => kbData.find((item) => item.id === id)?.content)
          .filter(Boolean)
          .join("\n\n");
        if (selectedContents) {
          knowledgeRef = selectedContents;
        }
      }

      const result = await ai_write({
        text: textContent,
        mode: aiMode,
        knowledge_ref: knowledgeRef || undefined,
      });
      if (result.success && result.content) {
        setTextContent(result.content);
        toast.success("AI处理完成");
      } else {
        toast.error(result.error || "AI处理失败，请重试");
      }
    } catch {
      toast.error("AI处理失败，请重试");
    } finally {
      setGenerating(false);
    }
  };

  const handleConfirm = () => {
    editor
      .chain()
      .focus()
      .setTextSelection({ from: selectionFrom, to: selectionTo })
      .deleteSelection()
      .insertContent(textContent)
      .run();
    setOpen(false);
  };

  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        className="h-8 w-8"
        title="AI写作"
        onClick={handleClick}
      >
        <Sparkles className="h-4 w-4" />
      </Button>

      <Dialog open={open} onOpenChange={(v) => { if (!v) setOpen(false); }}>
        <DialogContent className="max-w-[85%] max-h-[90vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>AI写作</DialogTitle>
          </DialogHeader>

          <div className="flex flex-col flex-1 min-h-0 gap-4">
            {/* Controls bar */}
            <div className="flex items-center gap-3 flex-wrap">
              {/* Mode selector */}
              <div className="flex items-center rounded-md border">
                {AI_MODES.map((mode) => {
                  const Icon = mode.icon;
                  return (
                    <button
                      key={mode.value}
                      type="button"
                      className={cn(
                        "flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium transition-colors first:rounded-l-md last:rounded-r-md",
                        aiMode === mode.value
                          ? "bg-primary text-primary-foreground"
                          : "text-muted-foreground hover:bg-muted hover:text-foreground"
                      )}
                      onClick={() => setAiMode(mode.value)}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {mode.label}
                    </button>
                  );
                })}
              </div>

              {/* Knowledge base toggle */}
              {showKnowledgeBase && (
                <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer select-none">
                  <button
                    type="button"
                    role="switch"
                    aria-checked={useKnowledge}
                    className={cn(
                      "relative inline-flex h-5 w-9 shrink-0 rounded-full border-2 border-transparent transition-colors",
                      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
                      useKnowledge ? "bg-primary" : "bg-input"
                    )}
                    onClick={() => {
                      if (useKnowledge) setSelectedKbIds(new Set());
                      setUseKnowledge(!useKnowledge);
                    }}
                  >
                    <span
                      className={cn(
                        "pointer-events-none block h-4 w-4 rounded-full bg-background shadow-lg ring-0 transition-transform",
                        useKnowledge ? "translate-x-4" : "translate-x-0"
                      )}
                    />
                  </button>
                  {useKnowledge
                    ? kbLoading
                      ? "搜索中..."
                      : "自动搜索知识库"
                    : "引用知识库"}
                </label>
              )}

              {showKnowledgeBase && useKnowledge && selectedKbIds.size > 0 && (
                <span className="text-xs text-primary font-medium">
                  已选 {selectedKbIds.size} 条知识
                </span>
              )}

              <div className="flex-1" />

              <Button size="sm" onClick={handleGenerate} disabled={generating}>
                {generating && (
                  <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                )}
                {generating ? "生成中..." : "生成"}
              </Button>
            </div>

            {/* Main content */}
            <div
              className={cn(
                "flex gap-4 flex-1 min-h-0",
                !useKnowledge && "flex-col"
              )}
            >
              <Textarea
                value={textContent}
                onChange={(e) => setTextContent(e.target.value)}
                placeholder={
                  hasSelection ? "修改选中的文字内容" : "输入要插入的文字内容"
                }
                className={cn(
                  "min-h-[360px] resize-none text-sm leading-relaxed",
                  useKnowledge && showKnowledgeBase ? "flex-[0_0_calc(70%-8px)]" : "flex-1"
                )}
              />

              {useKnowledge && showKnowledgeBase && (
                <div className="flex-[0_0_calc(30%-8px)] min-w-0 rounded-lg border overflow-hidden">
                  <ScrollArea className="h-[360px]">
                    <div className="p-3 space-y-2">
                      {kbLoading ? (
                        <div className="flex items-center justify-center py-12 text-xs text-muted-foreground">
                          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                          搜索知识库中...
                        </div>
                      ) : kbData.length === 0 ? (
                        <div className="py-12 text-center text-xs text-muted-foreground">
                          暂无搜索结果
                        </div>
                      ) : (
                        kbData.map((item) => (
                          <div
                            key={item.id}
                            className="rounded-lg border bg-card p-3 space-y-1.5 overflow-hidden"
                          >
                            <label className="flex items-start gap-2 cursor-pointer">
                              <Checkbox
                                checked={selectedKbIds.has(item.id)}
                                onCheckedChange={(checked) => {
                                  setSelectedKbIds((prev) => {
                                    const next = new Set(prev);
                                    checked
                                      ? next.add(item.id)
                                      : next.delete(item.id);
                                    return next;
                                  });
                                }}
                              />
                              <div className="min-w-0 flex-1 overflow-hidden w-1/2">
                                <p
                                  className="text-xs font-medium truncate break-all"
                                  title={item.title}
                                >
                                  {item.title}
                                </p>
                                <p
                                  className="text-xs text-muted-foreground line-clamp-3 mt-0.5 break-all"
                                  title={item.content}
                                >
                                  {item.content}
                                </p>
                              </div>
                            </label>
                          </div>
                        ))
                      )}
                    </div>
                  </ScrollArea>
                </div>
              )}
            </div>
          </div>

          {/* Footer */}
          <div className="flex justify-end gap-2 pt-3 border-t">
            <Button variant="outline" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button onClick={handleConfirm}>确认</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
