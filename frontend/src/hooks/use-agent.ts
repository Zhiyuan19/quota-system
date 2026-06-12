/**
 * useAgent — 浏览器端 Agent 编排器
 *
 * 调用本地 Qwen 模型（通过 Next.js API route 代理），使用 function calling。
 * 工具处理器直接操作 TipTap Editor 实例。
 */
"use client";

import { useState, useCallback, useRef } from "react";
import type { Editor } from "@tiptap/react";
import { search_project_knowledge, search_llm_wiki } from "@/lib/api/consult";
import type { CitationPayload } from "@/lib/chat-reference-tags";

// ==================== Types ====================

export interface AgentMessage {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  toolCalls?: ToolCallData[];
  toolName?: string;
  timestamp: Date;
}

interface ToolCallData {
  id: string;
  type: "function";
  function: {
    name: string;
    arguments: string;
  };
}

export interface PendingEdit {
  id: string;
  sectionId: string;
  sectionTitle: string;
  oldContent: string;
  newContent: string;
  applied: boolean;
  toolCallId: string;
  citations?: Record<string, CitationPayload>;
  selectionFrom?: number;
  selectionTo?: number;
}

// ==================== Skills ====================

export interface Skill {
  name: string;
  category: string;
  description: string;
  instruction: string;
}

// ==================== Tool Definitions ====================

const TOOLS = [
  {
    type: "function" as const,
    function: {
      name: "getDocumentOutline",
      description:
        "获取当前文章的章节大纲结构，包括所有章节的编号和标题。用于了解文章的整体结构。",
      parameters: {
        type: "object",
        properties: {},
      },
    },
  },
  {
    type: "function" as const,
    function: {
      name: "getSectionContent",
      description:
        "获取指定章节的当前内容。参数 sectionId 是章节编号（如 '1.'、'2.1.'）。",
      parameters: {
        type: "object",
        properties: {
          sectionId: {
            type: "string",
            description: "章节编号，如 '1.'、'2.1.'",
          },
        },
        required: ["sectionId"],
      },
    },
  },
  {
    type: "function" as const,
    function: {
      name: "updateSectionContent",
      description:
        "修改或写入指定章节的内容。修改会生成建议（diff），用户需要在页面中点击确认才会应用。可以新增、替换或删除章节正文。",
      parameters: {
        type: "object",
        properties: {
          sectionId: {
            type: "string",
            description: "章节编号，如 '1.'、'2.1.'",
          },
          content: {
            type: "string",
            description: "新的章节正文内容",
          },
        },
        required: ["sectionId", "content"],
      },
    },
  },
  {
    type: "function" as const,
    function: {
      name: "checkEditPermission",
      description:
        "检查当前用户对指定章节是否有编辑权限。执行修改前必须先调用此工具确认有权限！",
      parameters: {
        type: "object",
        properties: {
          sectionId: {
            type: "string",
            description: "章节编号，如 '1.'、'2.1.'",
          },
        },
        required: ["sectionId"],
      },
    },
  },
  {
    type: "function" as const,
    function: {
      name: "searchKnowledge",
      description: "搜索项目关联的知识库，获取相关资料和参考信息。",
      parameters: {
        type: "object",
        properties: {
          query: {
            type: "string",
            description: "搜索关键词或问题",
          },
        },
        required: ["query"],
      },
    },
  },
  {
    type: "function" as const,
    function: {
      name: "editSelection",
      description:
        "修改当前选中的文字。根据用户的意图（润色、扩写、续写、改写、翻译等任意要求）生成替换文字，然后调用此工具提交修改。修改会生成建议（diff），用户确认后才会应用到编辑器中。当前选中的文字内容会通过上下文提供给你，你只需生成新的文字即可。",
      parameters: {
        type: "object",
        properties: {
          newText: {
            type: "string",
            description: "替换后的新文字内容，根据用户的要求对选中文字进行处理后的结果",
          },
        },
        required: ["newText"],
      },
    },
  },
  {
    type: "function" as const,
    function: {
      name: "searchLlmWiki",
      description:
        "搜索项目关联的 LLM Wiki 知识库，获取相关资料和参考信息。与 searchKnowledge 类似，但搜索的是 LLM Wiki 中的知识内容。",
      parameters: {
        type: "object",
        properties: {
          query: {
            type: "string",
            description: "搜索关键词或问题",
          },
        },
        required: ["query"],
      },
    },
  },
];

const SYSTEM_PROMPT = `你是一个智能写作助手，内嵌在富文本编辑器的侧边栏中。

你的能力：
1. **回答问题**：解答用户关于文章写作的各种问题
2. **查看结构**：调用 getDocumentOutline 查看文章大纲
3. **阅读内容**：调用 getSectionContent 读取特定章节的内容
4. **修改内容**：调用 updateSectionContent 修改/新增章节正文 —— 这是你最大的优势！
5. **搜索资料**：调用 searchKnowledge 从 Dify 知识库中查找参考资料
6. **搜索 LLM Wiki**：调用 searchLlmWiki 从项目的 LLM Wiki 知识库中查找参考资料（与 searchKnowledge 类似，但内容来源不同）
7. **修改选中文字**：调用 editSelection 对当前选中的文字进行任意修改（润色、扩写、续写、改写、翻译等），根据用户的提示词自由处理，无模式限制

重要规则：
- 用户要求查看某章节时，先获取大纲确定结构，再读取具体内容
- **修改内容前必须先调用 checkEditPermission 检查是否有权限！** 无权修改时告知用户"此章节由 XXX 负责，我无权修改"
- **修改内容时绝对不要把修改后的正文写在对话里！必须调用 updateSectionContent 工具来提交修改！**
- **当用户要求修改或处理选中的文字时**，调用 editSelection 工具，不要用 updateSectionContent。当前选中的文字已在上下文的 selectedText 字段中提供，你根据用户的提示词生成替换后的新文字传入 newText 参数即可。支持润色、扩写、续写、改写、翻译等任意用户要求
- 你的对话回复里只需要简短说明修改了什么，不要在回复里重复输出完整的修改后内容
- **你不能修改由其他成员负责的章节**（checkEditPermission 会返回权限信息）
- 写正文用专业、流畅的中文，段落之间用空行分隔（\\n\\n）
- 修改内容后结果会以 diff 形式展示，用户可以点击确认或拒绝。告诉用户「已生成修改建议，请审核后点击确认」
- **引用知识库内容时**：使用 searchKnowledge（Dify）或 searchLlmWiki（LLM Wiki）搜索后，在正文中用 [KB1]、[KB2] 等标记标注引用来源，如：根据最新研究显示...[KB1]
- [KB{n}] 标记会随 updateSectionContent 一起写入编辑器，不要写在对话回复里`;

// ==================== Hook ====================

interface CatalogItem {
  id: string;
  level: string;
  title: string;
  assignee: string;
}

interface UseAgentParams {
  editor: Editor | null;
  catalog: CatalogItem[];
  outlineId: string | null;
  datasetId: string | undefined;
  llmWikiProjectId: string | undefined;
  projectId: string | null;
  docTitle: string;
  username: string;
  selectionInfo?: { text: string; from: number; to: number } | null;
}

export function useAgent(params: UseAgentParams) {
  const { editor, catalog, outlineId, datasetId, llmWikiProjectId, projectId, docTitle, username } =
    params;

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [pendingEdits, setPendingEdits] = useState<PendingEdit[]>([]);
  const [isRunning, setIsRunning] = useState(false);
  const abortControllerRef = useRef<AbortController | null>(null);

  // Refs to avoid stale closures in async functions
  const paramsRef = useRef(params);
  paramsRef.current = params;
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const isRunningRef = useRef(isRunning);
  isRunningRef.current = isRunning;

  const [citationMap, setCitationMap] = useState<Record<string, CitationPayload>>({});
  const citationMapRef = useRef(citationMap);
  citationMapRef.current = citationMap;

  const generateId = () =>
    `msg-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;

  // ==================== Tool Handlers ====================

  const executeTool = useCallback(
    async (call: {
      name: string;
      arguments: string;
    }): Promise<string> => {
      const args = JSON.parse(call.arguments);
      const currentEditor = paramsRef.current.editor;
      const currentCatalog = paramsRef.current.catalog;

      switch (call.name) {
        case "getDocumentOutline": {
          const outline = currentCatalog.map((c) => ({
            level: c.level,
            title: c.title,
          }));
          return JSON.stringify(
            { outline, totalSections: outline.length },
            null,
            2
          );
        }

        case "getSectionContent": {
          const sectionId = args.sectionId as string;
          if (!currentEditor) {
            return JSON.stringify({ error: "编辑器未初始化" });
          }

          // Find the heading node with this sectionId
          let content = "";
          currentEditor.state.doc.descendants((node, pos) => {
            if (
              node.type.name === "heading" &&
              node.attrs.levelText === sectionId
            ) {
              // Collect content from following nodes until next heading
              let currentPos = pos + node.nodeSize;
              const parts: string[] = [];
              const totalSize = currentEditor.state.doc.content.size;
              while (currentPos < totalSize) {
                const $pos = currentEditor.state.doc.resolve(currentPos);
                const nextNode = $pos.nodeAfter;
                if (!nextNode) break;
                if (nextNode.type.name === "heading") break;
                if (nextNode.textContent?.trim()) {
                  parts.push(nextNode.textContent.trim());
                }
                currentPos += nextNode.nodeSize;
              }
              content = parts.join("\n\n");
              return false; // stop traversal
            }
          });

          return JSON.stringify(
            {
              sectionId,
              content: content || "(此章节暂无内容)",
            },
            null,
            2
          );
        }

        case "updateSectionContent": {
          const sectionId = args.sectionId as string;
          const newContent = args.content as string;
          if (!currentEditor) {
            return JSON.stringify({ error: "编辑器未初始化" });
          }

          // Permission check
          const sectionInfo = paramsRef.current.catalog.find(
            (c) => c.level === sectionId
          );
          if (
            sectionInfo?.assignee &&
            sectionInfo.assignee !== paramsRef.current.username
          ) {
            return JSON.stringify({
              error: `无权修改章节 ${sectionId}：此章节由 ${sectionInfo.assignee} 负责。请告知用户你无法修改此章节。`,
            });
          }

          // Read current content
          let oldContent = "";
          currentEditor.state.doc.descendants((node, pos) => {
            if (
              node.type.name === "heading" &&
              node.attrs.levelText === sectionId
            ) {
              let currentPos = pos + node.nodeSize;
              const parts: string[] = [];
              const totalSize = currentEditor!.state.doc.content.size;
              while (currentPos < totalSize) {
                const $pos = currentEditor!.state.doc.resolve(currentPos);
                const nextNode = $pos.nodeAfter;
                if (!nextNode || nextNode.type.name === "heading") break;
                if (nextNode.textContent?.trim()) {
                  parts.push(nextNode.textContent.trim());
                }
                currentPos += nextNode.nodeSize;
              }
              oldContent = parts.join("\n\n");
              return false;
            }
          });

          // Snapshot current citation map for this edit
          const citationSnapshot = Object.keys(citationMapRef.current).length > 0
            ? { ...citationMapRef.current }
            : undefined;

          // Store as pending edit — don't apply yet
          const pendingId = `pe-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
          setPendingEdits((prev) => [
            ...prev,
            {
              id: pendingId,
              sectionId,
              sectionTitle: sectionInfo?.title || sectionId,
              oldContent,
              newContent,
              applied: false,
              toolCallId: "",
              citations: citationSnapshot,
            },
          ]);

          return JSON.stringify({
            ok: true,
            pending: true,
            pendingId,
            sectionId,
            message: `修改建议已生成，请用户在页面中确认或拒绝。告诉用户「修改建议已生成，请在聊天区域查看并点击确认/拒绝」。`,
          });
        }

        case "searchKnowledge": {
          const query = args.query as string;
          const currentProjectId = Number(paramsRef.current.projectId);
          const currentDatasetId = paramsRef.current.datasetId;

          if (!currentProjectId || !currentDatasetId) {
            return JSON.stringify({ error: "项目或知识库未配置" });
          }

          try {
            const result = await search_project_knowledge(
              currentProjectId,
              query,
              currentDatasetId
            );
            const body = result as Record<string, unknown>;

            // Try to extract records from various response formats
            let recordsArray: Array<Record<string, unknown>> = [];

            // Format 1: { results: { records: [...] } } (used by AIAssistant)
            const resultsContainer = body.results as Record<string, unknown> | undefined;
            if (resultsContainer?.records) {
              recordsArray = resultsContainer.records as Array<Record<string, unknown>>;
            }
            // Format 2: { records: [...] } (direct array)
            if (!recordsArray.length && Array.isArray(body.records)) {
              recordsArray = body.records as Array<Record<string, unknown>>;
            }
            // Format 3: { data: [...] }
            if (!recordsArray.length && Array.isArray(body.data)) {
              recordsArray = body.data as Array<Record<string, unknown>>;
            }

            if (!recordsArray.length) {
              return `知识库搜索未找到与"${query}"相关的结果`;
            }

            const lines: string[] = [`知识库搜索结果（共 ${recordsArray.length} 条）：`, ""];
            const newCitations: Record<string, CitationPayload> = {};

            recordsArray.forEach((record, i) => {
              const num = String(i + 1);
              const id = `KB${num}`;
              const segment = record.segment as Record<string, unknown> | undefined;
              const doc = segment?.document as Record<string, unknown> | undefined;
              const content = (
                (segment?.content as string)
                || (record.content as string)
                || (record.text as string)
                || ""
              );
              const score = typeof record.score === "number" ? record.score : undefined;
              const title = (
                (doc?.name as string)
                || (record.title as string)
                || (record.document_name as string)
                || `知识库记录 ${num}`
              );

              newCitations[id] = {
                kind: "kb",
                num,
                title,
                bodyMarkdown: content.slice(0, 2000),
                score,
                documentName: title,
              };

              const scoreStr = score !== undefined
                ? ` (匹配度: ${(score * 100).toFixed(1)}%)`
                : "";
              lines.push(
                `[${id}]${scoreStr}\n标题: ${title}\n内容：${content.slice(0, 300)}`
              );
            });

            // Merge into citation map for detail dialog
            const merged = { ...citationMapRef.current, ...newCitations };
            citationMapRef.current = merged;
            setCitationMap(merged);

            return lines.join("\n\n");
          } catch (error: unknown) {
            return `[知识库搜索] 搜索失败: ${(error as Error)?.message || "未知错误"}`;
          }
        }

        case "searchLlmWiki": {
          const query = args.query as string;
          const currentProjectId = Number(paramsRef.current.projectId);
          const currentLlmWikiId = paramsRef.current.llmWikiProjectId;

          if (!currentProjectId || !currentLlmWikiId) {
            return JSON.stringify({ error: "项目未关联 LLM Wiki 知识库" });
          }

          try {
            const result = await search_llm_wiki(currentProjectId, query);
            const body = result as Record<string, unknown>;

            // LLM Wiki 返回格式: { success, results: [...] }
            const resultsArray = (body.results as Array<Record<string, unknown>>) || [];

            if (!resultsArray.length) {
              return `LLM Wiki 搜索未找到与"${query}"相关的结果`;
            }

            const lines: string[] = [`LLM Wiki 搜索结果（共 ${resultsArray.length} 条）：`, ""];
            const newCitations: Record<string, CitationPayload> = {};

            resultsArray.forEach((item, i) => {
              const num = String(i + 1);
              const id = `KB${num}`;
              const title = (item.title as string) || "未命名";
              const content = (item.content as string) || (item.snippet as string) || "";
              const score = typeof item.score === "number" ? item.score : undefined;

              newCitations[id] = {
                kind: "kb",
                num,
                title,
                bodyMarkdown: content.slice(0, 2000),
                score,
                documentName: title,
                datasetId: currentLlmWikiId,
              };

              const scoreStr = score !== undefined
                ? ` (分数: ${score.toFixed(4)})`
                : "";
              lines.push(
                `[${id}]${scoreStr}\n标题: ${title}\n路径: ${item.path || "-"}\n内容：${content.slice(0, 300)}`
              );
            });

            const merged = { ...citationMapRef.current, ...newCitations };
            citationMapRef.current = merged;
            setCitationMap(merged);

            return lines.join("\n\n");
          } catch (error: unknown) {
            return `[LLM Wiki 搜索] 搜索失败: ${(error as Error)?.message || "未知错误"}`;
          }
        }

        case "checkEditPermission": {
          const sectionId = args.sectionId as string;
          const currentCatalog = paramsRef.current.catalog;
          const sectionInfo = currentCatalog.find(
            (c) => c.level === sectionId
          );
          if (!sectionInfo) {
            return JSON.stringify({
              hasPermission: false,
              message: `未找到章节 ${sectionId}`,
            });
          }
          if (
            sectionInfo.assignee &&
            sectionInfo.assignee !== paramsRef.current.username
          ) {
            return JSON.stringify({
              hasPermission: false,
              sectionId,
              assignee: sectionInfo.assignee,
              message: `此章节由 ${sectionInfo.assignee} 负责，当前用户 ${paramsRef.current.username} 无权修改`,
            });
          }
          return JSON.stringify({
            hasPermission: true,
            sectionId,
            message: "有权限修改此章节",
          });
        }

        case "editSelection": {
          const newText = args.newText as string;
          const currentEditor = paramsRef.current.editor;
          const currentSelection = paramsRef.current.selectionInfo;

          if (!currentEditor) {
            return JSON.stringify({ error: "编辑器未初始化" });
          }

          if (!currentSelection || !currentSelection.text) {
            return JSON.stringify({ error: "请先在编辑器中选择需要处理的文字" });
          }

          const { text: selectedText, from, to } = currentSelection;
          const pendingId = `pe-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;

          setPendingEdits((prev) => [
            ...prev,
            {
              id: pendingId,
              sectionId: "",
              sectionTitle: "文字修改建议",
              oldContent: selectedText,
              newContent: newText,
              applied: false,
              toolCallId: "",
              selectionFrom: from,
              selectionTo: to,
            },
          ]);

          return JSON.stringify({
            ok: true,
            pending: true,
            pendingId,
            message: "已生成修改建议，请用户确认或拒绝。",
          });
        }

        default:
          return JSON.stringify({ error: `未知工具: ${call.name}` });
      }
    },
    [] // paramsRef enables current editor/catalog access without stale closures
  );

  // ==================== Send Message ====================

  const sendMessage = useCallback(
    async (userContent: string) => {
      if (!userContent.trim() || isRunningRef.current) return;

      setIsRunning(true);

      // Add user message
      const userMsg: AgentMessage = {
        id: generateId(),
        role: "user",
        content: userContent,
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, userMsg]);

      try {
        // Build messages for LLM
        const llmMessages: Array<{
          role: string;
          content: string;
          tool_calls?: ToolCallData[];
          tool_call_id?: string;
        }> = [];

        // System prompt with context
        const contextInfo = {
          docTitle: paramsRef.current.docTitle || "未命名文档",
          totalSections: paramsRef.current.catalog.length,
          outlineId: paramsRef.current.outlineId,
          selectedText: paramsRef.current.selectionInfo?.text || null,
        };
        llmMessages.push({
          role: "system",
          content: `${SYSTEM_PROMPT}\n\n当前文档上下文：${JSON.stringify(contextInfo)}`,
        });

        // Add conversation history (last 20 messages)
        const recentMessages = [...messagesRef.current, userMsg].slice(-20);
        for (const msg of recentMessages) {
          if (msg.role === "user") {
            llmMessages.push({ role: "user", content: msg.content });
          } else if (msg.role === "assistant") {
            llmMessages.push({
              role: "assistant",
              content: msg.content || "",
              ...(msg.toolCalls ? { tool_calls: msg.toolCalls } : {}),
            });
          } else if (msg.role === "tool") {
            llmMessages.push({
              role: "tool",
              content: msg.content,
              tool_call_id: msg.id,
            });
          }
        }

        // Loop: keep calling LLM with tools until it returns a direct answer
        let round = 0;
        const maxRounds = 6;
        let finalAssistantMsg: AgentMessage | null = null;

        while (round < maxRounds) {
          round++;

          const resp = await fetch("/api/agent/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              messages: llmMessages,
              tools: TOOLS,
              tool_choice: "auto",
            }),
          });

          if (!resp.ok) {
            throw new Error(`Agent API error (round ${round}): ${resp.status}`);
          }

          const data = await resp.json();
          const choice = data.choices?.[0];
          const message = choice?.message;

          // No tool calls → final answer, exit loop
          if (!message?.tool_calls?.length) {
            finalAssistantMsg = {
              id: generateId(),
              role: "assistant",
              content: message?.content || "",
              timestamp: new Date(),
            };
            setMessages((prev) => [...prev, finalAssistantMsg!]);
            break;
          }

          // Add assistant message with tool_calls to LLM context
          llmMessages.push({
            role: "assistant",
            content: message?.content || null,
            tool_calls: message.tool_calls,
          });

          // Execute each tool call
          for (const tc of message.tool_calls as ToolCallData[]) {
            const result = await executeTool({
              name: tc.function.name,
              arguments: tc.function.arguments,
            });

            llmMessages.push({
              role: "tool",
              content: result,
              tool_call_id: tc.id,
            });

            // Show tool execution in UI
            setMessages((prev) => [
              ...prev,
              {
                id: tc.id,
                role: "tool" as const,
                content: result,
                toolName: tc.function.name,
                timestamp: new Date(),
              },
            ]);
          }
        }

        if (!finalAssistantMsg) {
          throw new Error("Agent 达到最大调用轮数，仍未返回最终回答");
        }
      } catch (error: unknown) {
        const errorMsg: AgentMessage = {
          id: generateId(),
          role: "assistant",
          content: `抱歉，Agent 处理请求时出错：${(error as Error)?.message || "未知错误"}`,
          timestamp: new Date(),
        };
        setMessages((prev) => [...prev, errorMsg]);
      } finally {
        setIsRunning(false);
      }
    },
    [executeTool]
  );

  const clearMessages = useCallback(() => {
    setMessages([]);
    setPendingEdits([]);
    setCitationMap({});
    citationMapRef.current = {};
    abortControllerRef.current?.abort();
  }, []);

  // ==================== Accept / Reject Edits ====================

  type CitationNodeAttrs = {
    id: string;
    kind?: string | null;
    title?: string | null;
    bodyMarkdown?: string | null;
    score?: number | null;
    documentName?: string | null;
    datasetId?: string | null;
    documentId?: string | null;
  };

  /**
   * Parse [KB{n}] markers in text into TipTap JSON nodes with citation marks,
   * embedding full citation payload from citationMapRef so marks are self-contained.
   */
  function textToCitationNodes(
    text: string
  ): Array<{
    type: "text";
    text: string;
    marks?: Array<{ type: "citation"; attrs: CitationNodeAttrs }>;
  }> {
    const nodes: Array<{
      type: "text";
      text: string;
      marks?: Array<{ type: "citation"; attrs: CitationNodeAttrs }>;
    }> = [];
    const regex = /\[(KB\d+)\]/g;
    let lastIndex = 0;
    let match: RegExpExecArray | null;
    while ((match = regex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        nodes.push({ type: "text", text: text.slice(lastIndex, match.index) });
      }
      const id = match[1];
      const payload = citationMapRef.current[id];
      const attrs: CitationNodeAttrs = { id };
      if (payload) {
        attrs.kind = payload.kind;
        attrs.title = payload.title;
        attrs.bodyMarkdown = payload.bodyMarkdown;
        attrs.score = payload.score ?? null;
        attrs.documentName = payload.documentName ?? null;
        attrs.datasetId = payload.datasetId ?? null;
        attrs.documentId = payload.documentId ?? null;
      }
      nodes.push({
        type: "text",
        text: match[0],
        marks: [{ type: "citation", attrs }],
      });
      lastIndex = match.index + match[0].length;
    }
    if (lastIndex < text.length) {
      nodes.push({ type: "text", text: text.slice(lastIndex) });
    }
    return nodes;
  }

  const acceptEdit = useCallback(
    (pendingId: string) => {
      const edit = pendingEdits.find((e) => e.id === pendingId);
      if (!edit || edit.applied) return;

      const currentEditor = paramsRef.current.editor;
      if (!currentEditor) return;

      // Handle text selection based edits (polish/expand/continue)
      if (edit.selectionFrom !== undefined && edit.selectionTo !== undefined) {
        currentEditor
          .chain()
          .focus()
          .deleteRange({ from: edit.selectionFrom, to: edit.selectionTo })
          .insertContentAt(edit.selectionFrom, edit.newContent)
          .run();

        setPendingEdits((prev) =>
          prev.map((e) => (e.id === pendingId ? { ...e, applied: true } : e))
        );
        return;
      }

      // Apply the edit to editor
      currentEditor.state.doc.descendants((node, pos) => {
        if (
          node.type.name === "heading" &&
          node.attrs.levelText === edit.sectionId
        ) {
          // Delete old content
          let currentPos = pos + node.nodeSize;
          const deleteRanges: Array<{ from: number; to: number }> = [];
          const totalSize = currentEditor!.state.doc.content.size;
          while (currentPos < totalSize) {
            const $pos = currentEditor!.state.doc.resolve(currentPos);
            const nextNode = $pos.nodeAfter;
            if (!nextNode || nextNode.type.name === "heading") break;
            deleteRanges.push({
              from: currentPos,
              to: currentPos + nextNode.nodeSize,
            });
            currentPos += nextNode.nodeSize;
          }

          for (let i = deleteRanges.length - 1; i >= 0; i--) {
            currentEditor!.chain().deleteRange(deleteRanges[i]).run();
          }

          // Insert new paragraphs with citation mark support
          const paragraphs = edit.newContent
            ? edit.newContent
                .split(/\n\s*\n/)
                .map((p) => p.trim())
                .filter(Boolean)
            : [];

          const paragraphNodes =
            paragraphs.length > 0
              ? paragraphs.map((text) => ({
                  type: "paragraph" as const,
                  content: textToCitationNodes(text),
                }))
              : [{ type: "paragraph" as const, content: [] }];

          currentEditor!
            .chain()
            .focus()
            .insertContentAt(pos + node.nodeSize, paragraphNodes)
            .run();

          return false;
        }
      });

      setPendingEdits((prev) =>
        prev.map((e) => (e.id === pendingId ? { ...e, applied: true } : e))
      );
    },
    [pendingEdits]
  );

  const rejectEdit = useCallback((pendingId: string) => {
    setPendingEdits((prev) =>
      prev.map((e) => (e.id === pendingId ? { ...e, applied: true } : e))
    );
  }, []);

  return {
    messages,
    pendingEdits,
    citationMap,
    isRunning,
    sendMessage,
    acceptEdit,
    rejectEdit,
    clearMessages,
  };
}
