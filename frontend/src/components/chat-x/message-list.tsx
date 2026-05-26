"use client";

import { useEffect, useRef, useCallback, useState } from "react";
import { Bubble, Welcome } from "@ant-design/x";
import type { BubbleListProps } from "@ant-design/x";
import { Brain, ChevronRight, Loader2, Bot } from "lucide-react";
import { useMessages } from "@/hooks/use-conversations";
import { useConversationStore } from "@/stores/conversation-store";
import type { Message } from "@/types/chat";
import { ThinkingChainView } from "./thinking-chain";
import { createBubbleRoleConfig } from "./shared";
import { MarkdownContent } from "./markdown-content";

interface ExpertInfo {
  name: string;
  avatar?: string | null;
  description: string;
}

interface MessageListProps {
  conversationId: string;
  expert?: ExpertInfo | null;
}

function buildMessageContent(m: Message) {
  const imageUrls = m.attachments
    ?.filter((a) => a.type === "image" || a.type.startsWith("image/"))
    .map((a) => a.url);

  return (
    <>
      {m.role === "assistant" && m.reasoningContent && (
        <ThinkingChainView content={m.reasoningContent} />
      )}
      {imageUrls && imageUrls.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-2">
          {imageUrls.map((src, idx) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={idx}
              src={src}
              alt={`attached-${idx}`}
              className="max-h-48 max-w-full rounded-lg object-contain"
            />
          ))}
        </div>
      )}
      {m.role === "assistant" ? (
        <MarkdownContent content={m.content} referenceTags citations={m.citations} />
      ) : (
        <span className="whitespace-pre-wrap">{m.content}</span>
      )}
    </>
  );
}

export function MessageList({ conversationId, expert }: MessageListProps) {
  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useMessages(conversationId);
  const streamingContent = useConversationStore((s) => s.streamingContent);
  const streamingReasoningContent = useConversationStore(
    (s) => s.streamingReasoningContent
  );
  const streamingCitations = useConversationStore((s) => s.streamingCitations);
  const isReasoningStreaming = useConversationStore(
    (s) => s.isReasoningStreaming
  );
  const streamingMessageId = useConversationStore((s) => s.streamingMessageId);
  const streamingToolCalls = useConversationStore((s) => s.streamingToolCalls);
  const streamingToolResults = useConversationStore(
    (s) => s.streamingToolResults
  );
  const optimisticUserMessage = useConversationStore(
    (s) => s.optimisticUserMessage
  );
  const isWaitingForReply = useConversationStore((s) => s.isWaitingForReply);
  const [isReasoningExpanded, setIsReasoningExpanded] = useState(true);
  const hasAutoCollapsedRef = useRef(false);
  const lastStreamingMessageIdRef = useRef<string | null>(null);

  const scrollContainerRef = useRef<HTMLDivElement>(null);

  const messages: Message[] =
    data?.pages
      ?.flatMap((page) => page?.items ?? [])
      .filter(Boolean) ?? [];

  const lastUserMessage = messages.filter((m) => m.role === "user").at(-1);
  const shouldShowOptimistic =
    optimisticUserMessage &&
    (!lastUserMessage ||
      lastUserMessage.content !== optimisticUserMessage.content);

  const scrollToBottom = useCallback((smooth = true) => {
    const container = scrollContainerRef.current;
    if (container) {
      container.scrollTo({
        top: container.scrollHeight,
        behavior: smooth ? "smooth" : "instant",
      });
    }
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [
    messages.length,
    streamingContent,
    streamingReasoningContent,
    optimisticUserMessage,
    isWaitingForReply,
    scrollToBottom,
  ]);

  useEffect(() => {
    if (!streamingMessageId) {
      lastStreamingMessageIdRef.current = null;
      hasAutoCollapsedRef.current = false;
      setIsReasoningExpanded(true);
      return;
    }
    if (streamingMessageId !== lastStreamingMessageIdRef.current) {
      lastStreamingMessageIdRef.current = streamingMessageId;
      hasAutoCollapsedRef.current = false;
      setIsReasoningExpanded(true);
    }
  }, [streamingMessageId]);

  useEffect(() => {
    if (streamingContent && !hasAutoCollapsedRef.current) {
      setIsReasoningExpanded(false);
      hasAutoCollapsedRef.current = true;
    }
  }, [streamingContent]);

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const target = e.target as HTMLDivElement;
    if (target.scrollTop < 100 && hasNextPage && !isFetchingNextPage) {
      fetchNextPage();
    }
  };

  const role = createBubbleRoleConfig(expert?.avatar);
  const assistantRole =
    role && typeof role.assistant === "function"
      ? undefined
      : role?.assistant;
  const assistantStyles =
    assistantRole && "styles" in assistantRole ? assistantRole.styles : undefined;
  const reasoningStyles = {
    ...(assistantStyles ?? {}),
    content: {
      ...(assistantStyles?.content ?? {}),
      color: "hsl(var(--muted-foreground))",
    },
  };
  const reasoningCollapsedStyles = {
    ...reasoningStyles,
    content: {
      ...(reasoningStyles.content ?? {}),
      padding: 0,
      minHeight: 0,
      border: "none",
      background: "transparent",
      maxHeight: 0,
      overflow: "hidden",
    },
  };
  const reasoningBubbleStyles = isReasoningExpanded
    ? reasoningStyles
    : reasoningCollapsedStyles;

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const items: BubbleListProps["items"] = messages
    .filter((m) => m.id !== streamingMessageId)
    .map((m) => ({
      key: m.id,
      role: m.role as "user" | "assistant",
      content: buildMessageContent(m),
    }));

  if (shouldShowOptimistic) {
    items.push({
      key: optimisticUserMessage.id,
      role: "user",
      content: (
        <>
          {optimisticUserMessage.images &&
            optimisticUserMessage.images.length > 0 && (
              <div className="mb-2 flex flex-wrap gap-2">
                {optimisticUserMessage.images.map((src, idx) => (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    key={idx}
                    src={src}
                    alt={`attached-${idx}`}
                    className="max-h-48 max-w-full rounded-lg object-contain"
                  />
                ))}
              </div>
            )}
          <span className="whitespace-pre-wrap">
            {optimisticUserMessage.content}
          </span>
        </>
      ),
    });
  }

  const isReasoningPhase = !!streamingReasoningContent && !streamingContent;

  if (streamingReasoningContent) {
    items.push({
      key: "streaming-reasoning",
      role: "assistant",
      content: streamingReasoningContent,
      typing: { effect: "typing", step: 1, interval: 30 },
      streaming: isReasoningStreaming || isReasoningPhase,
      styles: reasoningBubbleStyles,
      header: (
        <button
          type="button"
          onClick={() => setIsReasoningExpanded((prev) => !prev)}
          className="flex items-center gap-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
        >
          <Brain className="h-3.5 w-3.5" />
          <span>思考过程</span>
          <ChevronRight
            className={`h-3.5 w-3.5 transition-transform ${
              isReasoningExpanded ? "rotate-90" : ""
            }`}
          />
        </button>
      ),
    });
  }

  // Show tool call notifications
  const hasToolCalls = streamingToolCalls.length > 0;
  const hasToolResults = streamingToolResults.length > 0;

  // Use streamingContent instead of streamingMessageId to handle late meta events
  if (streamingContent || hasToolCalls || hasToolResults) {
    items.push({
      key: "streaming",
      role: "assistant",
      content: (
        <div>
          {hasToolCalls && (
            <div className="mb-2 space-y-1">
              {streamingToolCalls.map((tc) => (
                <div
                  key={tc.id}
                  className="flex items-center gap-2 rounded-md bg-primary/5 px-3 py-1.5 text-xs text-muted-foreground"
                >
                  <Bot className="h-3.5 w-3.5 text-primary" />
                  <span>
                    调用工具：<strong>{tc.name}</strong>
                  </span>
                </div>
              ))}
            </div>
          )}
          {streamingContent && (
            <MarkdownContent
              content={streamingContent}
              referenceTags
              citations={streamingCitations}
            />
          )}
          {hasToolResults && (
            <div className="mt-2 space-y-1">
              {streamingToolResults.map((tr, idx) => (
                <div
                  key={idx}
                  className="rounded-md bg-green-50 px-3 py-1.5 text-xs text-green-700 dark:bg-green-950/30 dark:text-green-400"
                >
                  ✅ {tr.name}：{tr.content.slice(0, 80)}
                </div>
              ))}
            </div>
          )}
        </div>
      ),
    });
  } else if (isWaitingForReply) {
    items.push({
      key: "waiting",
      role: "assistant",
      content: "",
      loading: true,
    });
  }

  const showEmptyState =
    messages.length === 0 &&
    !streamingContent &&
    !streamingReasoningContent &&
    !shouldShowOptimistic &&
    !isWaitingForReply;

  return (
    <div
      ref={scrollContainerRef}
      onScroll={handleScroll}
      className="h-full overflow-y-auto"
    >
      {isFetchingNextPage && (
        <div className="flex justify-center py-2">
          <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
        </div>
      )}

      {showEmptyState ? (
        <div className="flex h-full items-center justify-center">
          <Welcome
            icon={
              expert?.avatar ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={expert.avatar}
                  alt={expert.name}
                  className="h-16 w-16 rounded-xl object-cover"
                />
              ) : undefined
            }
            title={expert?.name || "开始对话吧"}
            description={expert?.description}
            style={{
              background: "transparent",
            }}
          />
        </div>
      ) : (
        <Bubble.List
          items={items}
          role={role}
          style={{ padding: "16px 0" }}
          autoScroll
        />
      )}
    </div>
  );
}
