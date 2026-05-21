"use client";

import { Bubble } from "@ant-design/x";
import type { BubbleListProps } from "@ant-design/x";
import type { Message } from "@/types/chat";
import { ThinkingChainView } from "./thinking-chain";
import { createBubbleRoleConfig } from "./shared";
import { MarkdownContent } from "./markdown-content";

interface ChatBubbleListProps {
  messages: Message[];
  streamingContent?: string;
  isStreaming?: boolean;
  isLoading?: boolean;
  expertAvatar?: string | null;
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

export function ChatBubbleList({
  messages,
  streamingContent,
  isStreaming,
  isLoading,
  expertAvatar,
}: ChatBubbleListProps) {
  const role = createBubbleRoleConfig(expertAvatar);

  const items: BubbleListProps["items"] = messages.map((m) => ({
    key: m.id,
    role: m.role as "user" | "assistant",
    content: buildMessageContent(m),
  }));

  if (isLoading) {
    items.push({
      key: "loading",
      role: "assistant",
      content: "",
      loading: true,
    });
  }

  if (isStreaming && streamingContent) {
    items.push({
      key: "streaming",
      role: "assistant",
      content: (
        <MarkdownContent content={streamingContent} referenceTags />
      ),
    });
  }

  return (
    <Bubble.List
      items={items}
      role={role}
      style={{ padding: "16px 0" }}
    />
  );
}
