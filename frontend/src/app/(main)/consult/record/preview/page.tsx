"use client";

import { useEffect, useState, useCallback, useRef, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Copy, Sparkles, Loader2, FileText, Send } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "sonner";
import { preview_transcribed_text, generate_content, call_model } from "@/lib/api/consult";
import { sendChatMessage } from "@/lib/api/chat";
import { conversationsApi } from "@/lib/api/conversations";
import { modelConfigsApi } from "@/lib/api/model-configs";
import type { ModelConfig } from "@/types/model-config";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
} from "@/components/ui/select";
import ReactMarkdown from "react-markdown";
import { Transformer } from "markmap-lib";
import { Markmap, globalCSS } from "markmap-view";

// ==================== Markmap React Wrapper ====================

function MarkmapView({ value }: { value: string }) {
  const svgRef = useRef<SVGSVGElement>(null);
  const mmRef = useRef<Markmap | null>(null);

  useEffect(() => {
    if (!svgRef.current || !value) return;

    const transformer = new Transformer();
    const { root } = transformer.transform(value);

    if (!mmRef.current) {
      if (!document.getElementById("markmap-style")) {
        const style = document.createElement("style");
        style.id = "markmap-style";
        style.textContent = globalCSS;
        document.head.appendChild(style);
      }
      mmRef.current = Markmap.create(svgRef.current, { autoFit: true });
    }

    try {
      mmRef.current.setData(root);
      mmRef.current.fit();
    } catch {
      // 静默吃掉 d3 内部 SVG relative length 异常
    }
  }, [value]);

  return <svg ref={svgRef} className="h-full w-full" />;
}

// ==================== Inner Client Component ====================

function PreviewInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const filename = searchParams.get("file") ?? "";

  // Preview state
  const [htmlContent, setHtmlContent] = useState("");
  const [rawText, setRawText] = useState("");
  const [loading, setLoading] = useState(true);
  const [cleaning, setCleaning] = useState(false);
  const [cleanedText, setCleanedText] = useState("");
  const [showCleaned, setShowCleaned] = useState(false);

  // AI tabs state
  const [activeTab, setActiveTab] = useState("summary");
  const [summary, setSummary] = useState("");
  const [keywords, setKeywords] = useState("");
  const [qa, setQa] = useState("");
  const [mindmapMd, setMindmapMd] = useState("");
  const [tabLoading, setTabLoading] = useState<Record<string, boolean>>({});
  const loadedTabs = useRef<Set<string>>(new Set());

  // Chat tab state
  const [chatConversationId, setChatConversationId] = useState<string | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMsg[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatSending, setChatSending] = useState(false);
  const chatAbortRef = useRef<AbortController | null>(null);

  // Model config state
  const [modelConfigs, setModelConfigs] = useState<ModelConfig[]>([]);
  const [selectedModelId, setSelectedModelId] = useState<string>("");

  // Lazy init model configs when chat tab is activated
  useEffect(() => {
    if (activeTab !== "chat") return;
    (async () => {
      try {
        let configs = await modelConfigsApi.list();
        if (!Array.isArray(configs)) configs = [];

        // Auto-create default Qwen3 config if none exist
        if (configs.length === 0) {
          const llmUrl =
            process.env.NEXT_PUBLIC_LLM_URL || "http://172.16.56.85:8001";
          const created = await modelConfigsApi.create({
            name: "Qwen3-35B-A3B (默认)",
            provider: "openai",
            model: "Qwen3.6-35B-A3B",
            baseUrl: llmUrl,
            isDefault: true,
          });
          configs = [created];
        }

        setModelConfigs(configs);
        // Use the first config (or the newly created one) as default
        if (configs.length > 0 && !selectedModelId) {
          setSelectedModelId(configs[0].id);
        }
      } catch {
        // Silently fail — user can still chat if backend handles model
      }
    })();
  }, [activeTab, selectedModelId]);

  // Fetch preview content
  useEffect(() => {
    if (!filename) return;
    (async () => {
      setLoading(true);
      try {
        const res = await preview_transcribed_text(filename);
        if (res?.success && res.content) {
          setHtmlContent(res.content);
          const text = res.content
            .replace(/<[^>]*>/g, "")
            .replace(/&nbsp;/g, " ")
            .replace(/\s+/g, " ")
            .trim();
          setRawText(text);
        } else {
          toast.error("无法加载转写内容");
        }
      } catch {
        toast.error("加载失败");
      } finally {
        setLoading(false);
      }
    })();
  }, [filename]);

  // Lazy load AI tab content
  const loadAiContent = useCallback(
    async (type: string) => {
      if (!filename) return;
      if (tabLoading[type]) return;
      if (loadedTabs.current.has(type)) return;

      setTabLoading((prev) => ({ ...prev, [type]: true }));
      try {
        const res = await generate_content(
          decodeURIComponent(filename),
          type
        );
        const body = res as Record<string, unknown> | null;
        if (body?.success) {
          switch (type) {
            case "summary":
              setSummary((body.result as string) ?? "");
              break;
            case "keywords": {
              const kw = body.result;
              if (Array.isArray(kw)) {
                setKeywords(kw.filter(Boolean).join(", "));
              } else {
                setKeywords((kw as string) ?? "");
              }
              break;
            }
            case "qa": {
              const qaResult = body.result;
              if (Array.isArray(qaResult) && qaResult.length > 0) {
                setQa(JSON.stringify(qaResult));
              } else {
                setQa(typeof qaResult === "string" ? qaResult : "");
              }
              break;
            }
            case "mindmap":
              setMindmapMd(
                (body.markmap_code as string) ||
                  `# ${decodeURIComponent(filename)}\n## 请查看左侧原文`
              );
              break;
          }
          loadedTabs.current.add(type);
        } else {
          toast.error("生成失败，请重试");
        }
      } catch {
        toast.error("生成失败，请重试");
      } finally {
        setTabLoading((prev) => ({ ...prev, [type]: false }));
      }
    },
    [tabLoading, filename]
  );

  // Handle tab change
  const handleTabChange = useCallback(
    (value: string) => {
      setActiveTab(value);
      if (value !== "chat") {
        loadAiContent(value);
      }
    },
    [loadAiContent]
  );

  // Copy plain text
  const handleCopy = useCallback(() => {
    if (!rawText) return;
    navigator.clipboard.writeText(rawText).then(
      () => toast.success("已复制到剪贴板"),
      () => toast.error("复制失败")
    );
  }, [rawText]);

  // AI clean (uses call_model like van-nav)
  const handleClean = useCallback(async () => {
    // 已有缓存结果，直接切换显示
    if (cleanedText) {
      setShowCleaned(true);
      return;
    }
    if (!htmlContent) return;
    setCleaning(true);
    try {
      const container = document.createElement("div");
      container.innerHTML = htmlContent;
      const originalText = (container.textContent || "").trim();

      if (!originalText) {
        toast.warning("暂无可清洗的预览文本");
        setCleaning(false);
        return;
      }

      const cleaningPrompt = `${originalText}\n\n现在，请你对一段由语音转换而来的文字稿进行专业的"文本清洗"。该文本中包含了发言人的标识,按照以下要求处理：\n\n**处理要求：**\n\n1. **句子整合**：通过上下文逻辑，将同一个说话人被拆散的句子整合成完整的句子\n\n2. **语气词清理**：移除所有语气词和没有实际意义的词汇，例如：\n   - 语气词："呃"、"嗯"、"啊"、"那个"、"这个"、"就是"、"然后"、"所以"等\n   - 填充词："好像"、"可能"、"基本上"、"实际上"、"就是说"等\n   - 重复的词语和口头禅\n   - 无意义的感叹词\n\n3. **说话人识别**：根据说话内容和上下文逻辑，识别出哪些话属于同一个说话人\n\n4. **对话格式保持**：\n   - 保持多人对话的形式，不能整合成单段段落\n   - 使用简洁的对话格式输出，格式如下：\n     说话人1：XXX\n     说话人2：XXX\n\n5. **内容保留原则**：保留所有有实际意义的信息和关键词`;

      const res = await call_model(cleaningPrompt, 4096, 300);
      if (res?.success && res.data?.answer) {
        setCleanedText(res.data.answer);
        setShowCleaned(true);
        toast.success("AI 清洗完成");
      } else {
        toast.error("清洗失败");
      }
    } catch {
      toast.error("清洗失败");
    } finally {
      setCleaning(false);
    }
  }, [htmlContent, cleanedText]);

  // Chat send handler
  const handleChatSend = useCallback(async () => {
    const input = chatInput.trim();
    if (!input || chatSending) return;
    setChatInput("");
    setChatSending(true);

    const systemPrompt = `以下是一份转写文档的内容，请你基于此文档回答用户问题：\n\n${rawText}`;
    const fullContent = `${systemPrompt}\n\n用户问题：${input}`;

    // Add user message optimistically
    const userMsg: ChatMsg = { role: "user", content: input };
    const aiMsg: ChatMsg = { role: "assistant", content: "" };
    setChatMessages((prev) => [...prev, userMsg, aiMsg]);

    try {
      // Create conversation on first message
      let convId = chatConversationId;
      if (!convId) {
        const conv = await conversationsApi.create({
          title: `文档问答 - ${decodeURIComponent(filename)}`,
        });
        convId = conv.id;
        setChatConversationId(convId);
      }

      const controller = new AbortController();
      chatAbortRef.current = controller;

      await sendChatMessage(
        {
          conversationId: convId,
          content: fullContent,
          modelConfigId: selectedModelId || undefined,
        },
        {
          onContent: (chunk) => {
            setChatMessages((prev) => {
              const lastIdx = prev.length - 1;
              if (lastIdx < 0 || prev[lastIdx].role !== "assistant") return prev;
              return prev.map((msg, i) =>
                i === lastIdx ? { ...msg, content: msg.content + chunk } : msg
              );
            });
          },
          onMeta: () => {},
          onError: (err) => {
            toast.error(err || "发送失败");
            setChatMessages((prev) => {
              const next = [...prev];
              const last = next[next.length - 1];
              if (last && last.role === "assistant" && !last.content) {
                last.content = "（发送失败）";
              }
              return [...next];
            });
          },
          onDone: () => {},
        },
        controller.signal
      );
    } catch {
      // Aborted or network error
    } finally {
      setChatSending(false);
      chatAbortRef.current = null;
    }
  }, [chatInput, chatSending, rawText, chatConversationId, filename, selectedModelId]);

  // Cleanup chat stream on unmount
  useEffect(() => {
    return () => {
      chatAbortRef.current?.abort();
    };
  }, []);

  // ==================== Render ====================

  if (!filename) {
    return (
      <div className="flex flex-1 items-center justify-center">
        <div className="text-center">
          <FileText className="mx-auto mb-3 h-12 w-12 text-muted-foreground" />
          <p className="text-muted-foreground">缺少文件参数</p>
          <Button variant="outline" className="mt-4" onClick={() => router.back()}>
            返回
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="flex items-center gap-3 border-b px-6 py-3">
        <Button variant="ghost" size="sm" onClick={() => router.back()}>
          <ArrowLeft className="mr-1.5 h-4 w-4" />
          返回
        </Button>
        <h1 className="truncate text-sm font-medium text-muted-foreground">
          {decodeURIComponent(filename)}
        </h1>
        <div className="ml-auto flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={handleCopy}
            disabled={!rawText}
          >
            <Copy className="mr-1.5 h-3.5 w-3.5" />
            复制原文
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={handleClean}
            disabled={cleaning || !htmlContent}
          >
            <Sparkles className="mr-1.5 h-3.5 w-3.5" />
            {cleaning ? "清洗中..." : "AI清洗"}
          </Button>
        </div>
      </div>

      {/* Body: Left/Right split */}
      <div className="flex flex-1 overflow-hidden">
        {/* Left: HTML content */}
        <div className="w-[65%] overflow-auto border-r">
          {loading ? (
            <div className="flex items-center justify-center py-20">
              <Loader2 className="mr-2 h-5 w-5 animate-spin" />
              <span className="text-muted-foreground">加载中...</span>
            </div>
          ) : (
            <div
              className="prose prose-sm max-w-none p-6 dark:prose-invert"
              dangerouslySetInnerHTML={{ __html: htmlContent }}
            />
          )}
        </div>

        {/* Right: AI Tabs or Cleaned Text */}
        <div className="flex w-[35%] flex-col overflow-hidden">
          {showCleaned ? (
            <div className="flex h-full flex-col">
              <div className="flex items-center gap-2 border-b px-4 py-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowCleaned(false)}
                >
                  <ArrowLeft className="mr-1 h-3.5 w-3.5" />
                  返回
                </Button>
                <span className="text-xs text-muted-foreground">AI 清洗结果</span>
              </div>
              <div className="flex-1 overflow-auto">
                <div className="whitespace-pre-wrap p-4 text-sm leading-relaxed">
                  {cleanedText}
                </div>
              </div>
            </div>
          ) : (
            <Tabs
              value={activeTab}
              onValueChange={handleTabChange}
              className="flex h-full flex-col"
            >
              <TabsList className="mx-4 mt-4 grid grid-cols-5">
                <TabsTrigger value="summary" className="text-xs">
                  摘要
                </TabsTrigger>
                <TabsTrigger value="keywords" className="text-xs">
                  关键词
                </TabsTrigger>
                <TabsTrigger value="qa" className="text-xs">
                  问答
                </TabsTrigger>
                <TabsTrigger value="mindmap" className="text-xs">
                  导图
                </TabsTrigger>
                <TabsTrigger value="chat" className="text-xs">
                  对话
                </TabsTrigger>
              </TabsList>

              <div className="flex-1 overflow-auto p-4">
                <TabsContent value="summary" className="mt-0 h-full">
                  <SummaryPanel
                    loading={tabLoading["summary"]}
                    content={summary}
                    onLoad={() => loadAiContent("summary")}
                  />
                </TabsContent>
                <TabsContent value="keywords" className="mt-0 h-full">
                  <KeywordsPanel
                    loading={tabLoading["keywords"]}
                    content={keywords}
                    onLoad={() => loadAiContent("keywords")}
                  />
                </TabsContent>
                <TabsContent value="qa" className="mt-0 h-full">
                  <QaPanel
                    loading={tabLoading["qa"]}
                    content={qa}
                    onLoad={() => loadAiContent("qa")}
                  />
                </TabsContent>
                <TabsContent value="mindmap" className="mt-0 h-full">
                  <MindmapPanel
                    loading={tabLoading["mindmap"]}
                    markdown={mindmapMd}
                    onLoad={() => loadAiContent("mindmap")}
                  />
                </TabsContent>
                <TabsContent value="chat" className="mt-0 h-full">
                  <ChatTab
                    messages={chatMessages}
                    inputValue={chatInput}
                    onInputChange={setChatInput}
                    onSend={handleChatSend}
                    sending={chatSending}
                    modelConfigs={modelConfigs}
                    selectedModelId={selectedModelId}
                    onModelChange={setSelectedModelId}
                  />
                </TabsContent>
              </div>
            </Tabs>
          )}
        </div>
      </div>
    </div>
  );
}

// ==================== Sub-components ====================

function LoadingSpinner({ text = "AI 生成中..." }: { text?: string }) {
  return (
    <div className="flex items-center justify-center py-12">
      <Loader2 className="mr-2 h-4 w-4 animate-spin" />
      <span className="text-sm text-muted-foreground">{text}</span>
    </div>
  );
}

function EmptyPrompt({ text }: { text: string }) {
  return (
    <div className="flex items-center justify-center py-12">
      <span className="text-sm text-muted-foreground">{text}</span>
    </div>
  );
}

// ==================== Summary Panel ====================

function SummaryPanel({
  loading,
  content,
  onLoad,
}: {
  loading?: boolean;
  content: string;
  onLoad: () => void;
}) {
  useEffect(() => {
    if (!content && !loading) onLoad();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <LoadingSpinner />;
  if (!content) return <EmptyPrompt text="点击标签生成 AI 摘要" />;

  return (
    <div className="whitespace-pre-wrap text-sm leading-relaxed">{content}</div>
  );
}

// ==================== Keywords Panel ====================

function parseKeywords(input: string | string[]): string[] {
  if (Array.isArray(input)) return input.filter(Boolean);
  const raw = input.split(/[,，\n]+/).map((k) => k.trim()).filter(Boolean);
  return Array.from(new Set(raw));
}

function KeywordsPanel({
  loading,
  content,
  onLoad,
}: {
  loading?: boolean;
  content: string;
  onLoad: () => void;
}) {
  useEffect(() => {
    if (!content && !loading) onLoad();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <LoadingSpinner />;
  if (!content) return <EmptyPrompt text="点击标签生成关键词" />;

  const keywords = parseKeywords(content);

  if (keywords.length === 0) {
    return <div className="whitespace-pre-wrap text-sm leading-relaxed">{content}</div>;
  }

  return (
    <div className="flex flex-wrap gap-2">
      {keywords.map((kw, i) => (
        <span
          key={i}
          className="inline-block rounded-full bg-blue-500 px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-blue-600"
        >
          {kw}
        </span>
      ))}
    </div>
  );
}

// ==================== QA Panel ====================

interface QaItem {
  question: string;
  answer: string;
}

function parseQa(input: string): QaItem[] {
  // Try to parse as JSON array first
  try {
    const parsed = JSON.parse(input);
    if (Array.isArray(parsed)) {
      return parsed.filter(
        (item: Record<string, unknown>) =>
          typeof item.question === "string" || typeof item.answer === "string"
      );
    }
  } catch {
    // Not JSON, fall through
  }

  // Try to parse "Q: ... A: ..." plain text format
  const items: QaItem[] = [];
  const qPattern = /Q:\s*(.+?)(?:\n|$)/gi;
  const aPattern = /A:\s*(.+?)(?:\n|$)/gi;
  const lines = input.split(/\n(?=Q:)/);

  for (const block of lines) {
    qPattern.lastIndex = 0;
    aPattern.lastIndex = 0;
    const qMatch = qPattern.exec(block);
    const aMatch = aPattern.exec(block);
    if (qMatch || aMatch) {
      items.push({
        question: qMatch?.[1]?.trim() ?? "",
        answer: aMatch?.[1]?.trim() ?? "",
      });
    }
  }

  return items.length > 0 ? items : [];
}

function QaPanel({
  loading,
  content,
  onLoad,
}: {
  loading?: boolean;
  content: string;
  onLoad: () => void;
}) {
  useEffect(() => {
    if (!content && !loading) onLoad();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <LoadingSpinner />;
  if (!content) return <EmptyPrompt text="点击标签生成问答" />;

  const items = parseQa(content);

  if (items.length === 0) {
    return <div className="whitespace-pre-wrap text-sm leading-relaxed">{content}</div>;
  }

  return (
    <div className="space-y-4">
      {items.map((item, i) => (
        <div
          key={i}
          className="rounded-lg border bg-card p-4"
        >
          <div className="mb-2 flex items-center gap-2">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-blue-500 text-xs font-bold text-white">
              Q
            </span>
            <span className="text-sm font-semibold text-blue-600 dark:text-blue-400">
              问题 {i + 1}
            </span>
          </div>
          <p className="mb-3 text-sm leading-relaxed">{item.question}</p>
          <div className="mb-2 flex items-center gap-2">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-green-500 text-xs font-bold text-white">
              A
            </span>
            <span className="text-sm font-semibold text-green-600 dark:text-green-400">
              回答
            </span>
          </div>
          <p className="text-sm leading-relaxed text-muted-foreground">
            {item.answer}
          </p>
        </div>
      ))}
    </div>
  );
}

// ==================== Mindmap Panel ====================

// ==================== Mindmap Panel ====================

function MindmapPanel({
  loading,
  markdown,
  onLoad,
}: {
  loading?: boolean;
  markdown: string;
  onLoad: () => void;
}) {
  const [editValue, setEditValue] = useState(markdown);

  useEffect(() => {
    if (!markdown && !loading) onLoad();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setEditValue(markdown);
  }, [markdown]);

  if (loading) return <LoadingSpinner />;
  if (!markdown) return <EmptyPrompt text="点击标签生成思维导图" />;

  return (
    <div className="flex h-full flex-col gap-3">
      <div className="h-56 w-full shrink-0 rounded-md border bg-muted/30">
        <MarkmapView value={editValue} />
      </div>
      <div className="flex flex-1 flex-col">
        <span className="mb-1 text-xs text-muted-foreground">
          编辑 Markdown 实时更新导图
        </span>
        <Textarea
          value={editValue}
          onChange={(e) => setEditValue(e.target.value)}
          className="flex-1 min-h-[150px] resize-none font-mono text-xs"
          placeholder="输入 Markdown 内容..."
        />
      </div>
    </div>
  );
}

// ==================== Chat Tab ====================

interface ChatMsg {
  role: "user" | "assistant";
  content: string;
}

function ChatTab({
  messages,
  inputValue,
  onInputChange,
  onSend,
  sending,
  modelConfigs,
  selectedModelId,
  onModelChange,
}: {
  messages: ChatMsg[];
  inputValue: string;
  onInputChange: (v: string) => void;
  onSend: () => void;
  sending: boolean;
  modelConfigs: ModelConfig[];
  selectedModelId: string;
  onModelChange: (id: string) => void;
}) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSend();
    }
  };

  if (messages.length === 0) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex-1 overflow-auto">
          <div className="flex items-center justify-center py-16">
            <span className="text-sm text-muted-foreground">
              基于左侧文档内容向 AI 提问
            </span>
          </div>
        </div>
        <ChatInputBox
          value={inputValue}
          onChange={onInputChange}
          onSend={onSend}
          sending={sending}
          onKeyDown={handleKeyDown}
          modelConfigs={modelConfigs}
          selectedModelId={selectedModelId}
          onModelChange={onModelChange}
        />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 overflow-auto">
        <div className="space-y-3 pb-2">
          {messages.map((msg, i) => (
            <ChatBubble key={i} msg={msg} />
          ))}
          <div ref={endRef} />
        </div>
      </div>
      <ChatInputBox
        value={inputValue}
        onChange={onInputChange}
        onSend={onSend}
        sending={sending}
        onKeyDown={handleKeyDown}
        modelConfigs={modelConfigs}
        selectedModelId={selectedModelId}
        onModelChange={onModelChange}
      />
    </div>
  );
}

function ChatBubble({ msg }: { msg: ChatMsg }) {
  const isUser = msg.role === "user";

  if (!msg.content && !isUser) {
    return (
      <div className="flex justify-start">
        <div className="max-w-[85%] rounded-lg bg-muted px-3 py-2">
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Loader2 className="h-3 w-3 animate-spin" />
            AI 思考中...
          </span>
        </div>
      </div>
    );
  }

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[85%] rounded-lg px-3 py-2 ${
          isUser
            ? "bg-primary text-primary-foreground"
            : "bg-muted"
        }`}
      >
        {isUser ? (
          <p className="whitespace-pre-wrap text-sm">{msg.content}</p>
        ) : (
          <div className="prose prose-sm max-w-none dark:prose-invert text-sm [&>*:first-child]:mt-0 [&>*:last-child]:mb-0">
            <ReactMarkdown>{msg.content}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  );
}

function ChatInputBox({
  value,
  onChange,
  onSend,
  sending,
  onKeyDown,
  modelConfigs,
  selectedModelId,
  onModelChange,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  sending: boolean;
  onKeyDown: (e: React.KeyboardEvent) => void;
  modelConfigs: ModelConfig[];
  selectedModelId: string;
  onModelChange: (id: string) => void;
}) {
  return (
    <div className="flex items-end gap-2 border-t pt-3">
      <Textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder="基于文档提问..."
        rows={2}
        className="min-h-0 resize-none text-sm"
        disabled={sending}
      />
      <div className="flex shrink-0 flex-col items-center gap-1">
        {modelConfigs.length > 0 && (
          <Select value={selectedModelId} onValueChange={onModelChange}>
            <SelectTrigger className="h-7 w-7 justify-center border-none bg-transparent p-0 text-muted-foreground hover:bg-muted hover:text-foreground focus:ring-0 [&>svg:last-child]:hidden">
              <Sparkles className="h-3.5 w-3.5" />
            </SelectTrigger>
            <SelectContent>
              {modelConfigs.map((config) => (
                <SelectItem key={config.id} value={config.id}>
                  <div className="flex items-center gap-2">
                    <span>{config.model}</span>
                    <span className="text-xs text-muted-foreground">
                      {config.name}
                    </span>
                  </div>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        <Button
          size="sm"
          onClick={onSend}
          disabled={!value.trim() || sending}
          className="shrink-0"
        >
          {sending ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Send className="h-4 w-4" />
          )}
        </Button>
      </div>
    </div>
  );
}

// ==================== Page Export ====================

export default function PreviewPage() {
  return (
    <Suspense
      fallback={
        <div className="flex flex-1 items-center justify-center">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          <span className="text-muted-foreground">加载中...</span>
        </div>
      }
    >
      <PreviewInner />
    </Suspense>
  );
}
