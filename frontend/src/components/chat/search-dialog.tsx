"use client";

import { useEffect, useMemo } from "react";
import Link from "next/link";
import { Plus, Search, Loader2 } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { useSearchConversations, useConversations } from "@/hooks/use-conversations";
import type { Conversation } from "@/types/chat";

interface SearchDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

type GroupedConversations = {
  label: string;
  items: Conversation[];
}[];

function groupConversationsByDate(conversations: Conversation[]): GroupedConversations {
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const yesterday = new Date(today.getTime() - 24 * 60 * 60 * 1000);
  const lastWeekStart = new Date(today.getTime() - 7 * 24 * 60 * 60 * 1000);
  const lastMonthStart = new Date(today.getTime() - 30 * 24 * 60 * 60 * 1000);

  const groups: Record<string, Conversation[]> = {
    Today: [],
    Yesterday: [],
    "Last Week": [],
    "Last Month": [],
    Earlier: [],
  };

  for (const conv of conversations) {
    const date = new Date(conv.updatedAt);
    if (date >= today) {
      groups["Today"].push(conv);
    } else if (date >= yesterday) {
      groups["Yesterday"].push(conv);
    } else if (date >= lastWeekStart) {
      groups["Last Week"].push(conv);
    } else if (date >= lastMonthStart) {
      groups["Last Month"].push(conv);
    } else {
      groups["Earlier"].push(conv);
    }
  }

  return Object.entries(groups)
    .filter(([, items]) => items.length > 0)
    .map(([label, items]) => ({ label, items }));
}

function formatDate(dateStr: string): string {
  const date = new Date(dateStr);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const yesterday = new Date(today.getTime() - 24 * 60 * 60 * 1000);

  if (date >= today) {
    return "今天";
  }
  if (date >= yesterday) {
    return "昨天";
  }

  const year = date.getFullYear();
  const month = date.getMonth() + 1;
  const day = date.getDate();

  if (year === now.getFullYear()) {
    return `${month}月${day}日`;
  }
  return `${year}年${month}月${day}日`;
}

export function SearchDialog({ open, onOpenChange }: SearchDialogProps) {
  const { keyword, setKeyword, results, isLoading, reset } =
    useSearchConversations();
  const { data: conversationsData } = useConversations();

  useEffect(() => {
    if (!open) {
      reset();
    }
  }, [open, reset]);

  const allConversations = useMemo(() => {
    return conversationsData?.pages?.flatMap((p) => p?.items ?? []) ?? [];
  }, [conversationsData]);

  const displayConversations = keyword.trim() ? results : allConversations;
  const grouped = useMemo(
    () => groupConversationsByDate(displayConversations),
    [displayConversations]
  );

  const handleSelect = () => {
    onOpenChange(false);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl gap-0 p-0">
        <DialogTitle className="sr-only">搜索会话</DialogTitle>
        <div className="flex items-center gap-2 border-b px-4 py-3">
          <Search className="h-5 w-5 text-muted-foreground" />
          <Input
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜索"
            className="h-auto border-0 bg-transparent p-0 text-base shadow-none focus-visible:ring-0"
            autoFocus
          />
        </div>

        <ScrollArea className="max-h-[400px]">
          <div className="p-2">
            <Link
              href="/"
              onClick={handleSelect}
              className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors hover:bg-accent"
            >
              <Plus className="h-4 w-4" />
              <span>新建任务</span>
            </Link>

            {isLoading && (
              <div className="flex items-center justify-center py-8">
                <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
              </div>
            )}

            {!isLoading && keyword.trim() && results.length === 0 && (
              <div className="py-8 text-center text-sm text-muted-foreground">
                未找到匹配的会话
              </div>
            )}

            {!isLoading &&
              grouped.map((group) => (
                <div key={group.label} className="mt-2">
                  <p className="px-3 py-1 text-xs font-medium text-muted-foreground">
                    {group.label}
                  </p>
                  {group.items.map((conv) => (
                    <Link
                      key={conv.id}
                      href={
                        conv.modelConfigId
                          ? `/chat/${conv.id}?modelConfigId=${conv.modelConfigId}`
                          : `/chat/${conv.id}`
                      }
                      onClick={handleSelect}
                      className="flex items-center justify-between rounded-lg px-3 py-2 text-sm transition-colors hover:bg-accent"
                    >
                      <span className="truncate">{conv.title || "新对话"}</span>
                      <span className="ml-4 shrink-0 text-xs text-muted-foreground">
                        {formatDate(conv.updatedAt)}
                      </span>
                    </Link>
                  ))}
                </div>
              ))}
          </div>
        </ScrollArea>
      </DialogContent>
    </Dialog>
  );
}
