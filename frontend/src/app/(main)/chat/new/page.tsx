"use client";

import { useEffect, useRef, useState, useCallback, useMemo } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Bubble } from "@ant-design/x";
import type { BubbleListProps } from "@ant-design/x";
import { Button } from "@/components/ui/button";
import { ChatSender } from "@/components/chat-x";
import { createBubbleRoleConfig } from "@/components/chat-x/shared";
import { useChat } from "@/hooks/use-chat";
import { useModelConfigs } from "@/hooks/use-model-configs";
import { useConversationStore } from "@/stores/conversation-store";
import { retrievePendingImages } from "@/hooks/use-image-attachments";
import { ArrowLeft } from "lucide-react";

export default function NewChatPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const prompt = searchParams.get("prompt") || "";
  const expertId = searchParams.get("expertId") ?? undefined;
  const modelConfigId = searchParams.get("modelConfigId") ?? undefined;

  const hasSentRef = useRef(false);
  const [pendingImages] = useState<string[] | null>(() =>
    retrievePendingImages()
  );

  const { data: configs } = useModelConfigs();
  const {
    streamingMessageId,
    streamingContent,
    optimisticUserMessage,
    isWaitingForReply,
  } = useConversationStore();

  const resolvedModelConfigId = useMemo(() => {
    if (modelConfigId) return modelConfigId;
    return configs?.find((c) => c.isDefault)?.id;
  }, [modelConfigId, configs]);

  const { send, stop, isStreaming } = useChat({
    expertId,
    onConversationCreated: (id) => {
      const url = resolvedModelConfigId
        ? `/chat/${id}?modelConfigId=${resolvedModelConfigId}`
        : `/chat/${id}`;
      router.replace(url);
    },
  });

  useEffect(() => {
    if ((prompt || pendingImages) && !hasSentRef.current) {
      hasSentRef.current = true;
      send(prompt, resolvedModelConfigId, pendingImages ?? undefined);
    }
  }, [prompt, resolvedModelConfigId, pendingImages, send]);

  const handleSend = useCallback(
    (content: string, images?: string[]) => {
      send(content, resolvedModelConfigId, images);
    },
    [send, resolvedModelConfigId]
  );

  const role = createBubbleRoleConfig();

  const items: BubbleListProps["items"] = [];

  if (optimisticUserMessage) {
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

  if (isWaitingForReply) {
    items.push({
      key: "waiting",
      role: "assistant",
      content: "",
      loading: true,
    });
  }

  if (streamingMessageId) {
    items.push({
      key: "streaming",
      role: "assistant",
      content: streamingContent,
      typing: { effect: "typing", step: 1, interval: 30 },
    });
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b px-4">
        <Button
          variant="ghost"
          size="icon"
          onClick={() => router.push("/")}
          className="shrink-0"
        >
          <ArrowLeft className="h-4 w-4" />
        </Button>
        <h1 className="truncate text-base font-medium">新对话</h1>
      </header>

      <div className="flex-1 overflow-y-auto">
        {items.length > 0 && (
          <Bubble.List
            items={items}
            role={role}
            style={{ padding: "16px 0" }}
            autoScroll
          />
        )}
      </div>

      <ChatSender onSend={handleSend} onStop={stop} isStreaming={isStreaming} />
    </div>
  );
}
