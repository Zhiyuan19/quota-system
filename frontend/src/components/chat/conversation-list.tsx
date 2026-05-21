"use client";

import { useCallback } from "react";
import { useRouter, usePathname } from "next/navigation";
import { ScrollArea } from "@/components/ui/scroll-area";
import { ConversationItem } from "./conversation-item";
import { useConversations } from "@/hooks/use-conversations";
import { Loader2 } from "lucide-react";

export function ConversationList() {
  const router = useRouter();
  const pathname = usePathname();
  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useConversations();

  const conversations =
    data?.pages.flatMap((page) => page.items ?? []).filter(Boolean) ?? [];

  const handleScroll = useCallback(
    (e: React.UIEvent<HTMLDivElement>) => {
      const target = e.target as HTMLDivElement;
      const { scrollTop, scrollHeight, clientHeight } = target;
      if (
        scrollHeight - scrollTop - clientHeight < 100 &&
        hasNextPage &&
        !isFetchingNextPage
      ) {
        fetchNextPage();
      }
    },
    [hasNextPage, isFetchingNextPage, fetchNextPage]
  );

  const handleDeleted = useCallback(
    (deletedId: string) => {
      if (pathname === `/chat/${deletedId}`) {
        router.push("/");
      }
    },
    [pathname, router]
  );

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-4">
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (conversations.length === 0) {
    return (
      <div className="px-2 py-4 text-center text-xs text-muted-foreground">
        暂无对话记录
      </div>
    );
  }

  return (
    <ScrollArea className="flex-1">
      <div onScroll={handleScroll} className="space-y-0.5">
        {conversations.map((conversation) => (
          <ConversationItem
            key={conversation.id}
            conversation={conversation}
            onDeleted={() => handleDeleted(conversation.id)}
          />
        ))}
        {isFetchingNextPage && (
          <div className="flex justify-center py-2">
            <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
          </div>
        )}
      </div>
    </ScrollArea>
  );
}
