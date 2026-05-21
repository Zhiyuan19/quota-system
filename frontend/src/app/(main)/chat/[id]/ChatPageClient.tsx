"use client";

import { useCallback, useMemo } from "react";
import { useRouter, useParams, useSearchParams } from "next/navigation";
import { Button } from "@/components/ui/button";
import { MessageList, ChatSender } from "@/components/chat-x";
import { useConversation } from "@/hooks/use-conversations";
import { useChat } from "@/hooks/use-chat";
import { useModelConfigs } from "@/hooks/use-model-configs";
import { ArrowLeft, Loader2 } from "lucide-react";

export default function ChatPageClient() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const id = params.id;
  const router = useRouter();

  const { data: conversation, isLoading } = useConversation(id);
  const { data: configs } = useModelConfigs();
  const { send, stop, isStreaming } = useChat({ conversationId: id });

  const modelConfigId = useMemo(() => {
    const fromUrl = searchParams.get("modelConfigId");
    if (fromUrl) return fromUrl;
    if (conversation?.modelConfigId) return conversation.modelConfigId;
    return configs?.find((c) => c.isDefault)?.id;
  }, [searchParams, conversation?.modelConfigId, configs]);

  const handleSend = useCallback(
    (content: string, images?: string[]) => {
      send(content, modelConfigId, images);
    },
    [send, modelConfigId]
  );

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!conversation) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4">
        <p className="text-muted-foreground">会话不存在</p>
        <Button variant="outline" onClick={() => router.push("/")}>
          返回首页
        </Button>
      </div>
    );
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
        <h1 className="truncate text-base font-medium">
          {conversation.title || "新对话"}
        </h1>
        {conversation.expert && (
          <span className="truncate text-sm text-muted-foreground">
            · {conversation.expert.name}
          </span>
        )}
      </header>

      <div className="flex-1 overflow-hidden">
        <MessageList conversationId={id} expert={conversation.expert} />
      </div>

      <ChatSender onSend={handleSend} onStop={stop} isStreaming={isStreaming} />
    </div>
  );
}
