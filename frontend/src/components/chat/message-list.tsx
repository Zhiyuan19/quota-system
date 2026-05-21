"use client";

import { useEffect, useRef, useCallback } from "react";
import { MessageBubble } from "./message-bubble";
import { useMessages } from "@/hooks/use-conversations";
import { useConversationStore } from "@/stores/conversation-store";
import { Loader2 } from "lucide-react";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import type { Message } from "@/types/chat";

interface ExpertInfo {
  name: string;
  avatar?: string | null;
  description: string;
}

interface MessageListProps {
  conversationId: string;
  expert?: ExpertInfo | null;
}

export function MessageList({
  conversationId,
  expert,
}: MessageListProps) {
  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useMessages(conversationId);
  const {
    streamingMessageId,
    streamingContent,
    streamingReasoningContent,
    isReasoningStreaming,
    optimisticUserMessage,
    isWaitingForReply,
  } = useConversationStore();

  const scrollContainerRef = useRef<HTMLDivElement>(null);

  const messages: Message[] =
    data?.pages
      .flatMap((page) => page.items ?? [])
      .filter(Boolean) ?? [];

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
  }, [messages.length, streamingContent, optimisticUserMessage, isWaitingForReply, scrollToBottom]);

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const target = e.target as HTMLDivElement;
    if (target.scrollTop < 100 && hasNextPage && !isFetchingNextPage) {
      fetchNextPage();
    }
  };

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div
      ref={scrollContainerRef}
      onScroll={handleScroll}
      className="h-full overflow-y-auto"
    >
      <div className="flex flex-col py-4">
        {isFetchingNextPage && (
          <div className="flex justify-center py-2">
            <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
          </div>
        )}

        {messages.length === 0 && !streamingContent && !optimisticUserMessage && (
          <div className="flex flex-col items-center justify-center py-20">
            {expert ? (
              <>
                <Avatar className="h-16 w-16 rounded-xl">
                  <AvatarImage src={expert.avatar ?? undefined} alt={expert.name} />
                  <AvatarFallback className="rounded-xl bg-muted text-2xl">
                    {expert.name.charAt(0)}
                  </AvatarFallback>
                </Avatar>
                <h2 className="mt-4 text-lg font-semibold">{expert.name}</h2>
                <p className="mt-2 max-w-md text-center text-sm text-muted-foreground">
                  {expert.description}
                </p>
              </>
            ) : (
              <p className="text-muted-foreground">开始对话吧</p>
            )}
          </div>
        )}

        {messages.map((message) => {
          const imageUrls = message.attachments
            ?.filter((a) => a.type === "image" || a.type.startsWith("image/"))
            .map((a) => a.url);
          return (
            <MessageBubble
              key={message.id}
              role={message.role}
              content={message.content}
              avatar={message.role === "assistant" ? expert?.avatar : undefined}
              name={message.role === "assistant" ? expert?.name : undefined}
              thinkingContent={message.reasoningContent}
              images={imageUrls?.length ? imageUrls : undefined}
            />
          );
        })}

        {optimisticUserMessage && (
          <MessageBubble
            key={optimisticUserMessage.id}
            role="user"
            content={optimisticUserMessage.content}
            images={optimisticUserMessage.images}
          />
        )}

        {isWaitingForReply && (
          <MessageBubble
            role="assistant"
            content=""
            isLoading
            avatar={expert?.avatar}
            name={expert?.name}
          />
        )}

        {streamingMessageId && (
          <MessageBubble
            role="assistant"
            content={streamingContent}
            isStreaming
            thinkingContent={streamingReasoningContent || undefined}
            isThinkingStreaming={isReasoningStreaming}
            avatar={expert?.avatar}
            name={expert?.name}
          />
        )}
      </div>
    </div>
  );
}
