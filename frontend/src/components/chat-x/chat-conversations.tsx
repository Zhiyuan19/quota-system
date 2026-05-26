"use client";

import { useState, useCallback, useMemo, useEffect, useRef } from "react";
import { useRouter, useParams } from "next/navigation";
import { Conversations } from "@ant-design/x";
import type { ConversationsProps } from "@ant-design/x";
import { MessageSquare, Loader2, Link2, Pencil, Trash2 } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  useConversations,
  useUpdateConversation,
  useDeleteConversation,
} from "@/hooks/use-conversations";
import { toast } from "sonner";

const messageIcon = <MessageSquare className="h-4 w-4" />;

export function ChatConversations() {
  const router = useRouter();
  const params = useParams<{ id?: string }>();
  const activeId = params?.id;
  const bottomRef = useRef<HTMLDivElement>(null);
  const scrollAreaRef = useRef<HTMLDivElement>(null);

  const { data, isLoading, isError, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useConversations();
  const updateMutation = useUpdateConversation();
  const deleteMutation = useDeleteConversation();

  const [renameDialog, setRenameDialog] = useState<{
    open: boolean;
    id: string;
    title: string;
  }>({ open: false, id: "", title: "" });

  const [deleteDialog, setDeleteDialog] = useState<{
    open: boolean;
    id: string;
    title: string;
  }>({ open: false, id: "", title: "" });

  const conversations = useMemo(
    () => data?.pages?.flatMap((page) => page?.items ?? []).filter(Boolean) ?? [],
    [data?.pages]
  );

  const convById = useMemo(
    () => new Map(conversations.map((c) => [c.id, c])),
    [conversations]
  );

  useEffect(() => {
    if (!bottomRef.current) return;

    const viewport = scrollAreaRef.current?.querySelector(
      "[data-radix-scroll-area-viewport]"
    );

    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && hasNextPage && !isFetchingNextPage) {
          fetchNextPage();
        }
      },
      { root: viewport ?? null, rootMargin: "100px" }
    );

    io.observe(bottomRef.current);
    return () => io.disconnect();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  const handleActiveChange = useCallback(
    (key: string) => {
      const conversation = convById.get(key);
      if (conversation?.modelConfigId) {
        router.push(`/chat/${key}?modelConfigId=${conversation.modelConfigId}`);
      } else {
        router.push(`/chat/${key}`);
      }
    },
    [convById, router]
  );

  const handleCopyLink = useCallback(
    (id: string) => {
      const conv = convById.get(id);
      const base = `${window.location.origin}/chat/${id}`;
      const url = conv?.modelConfigId
        ? `${base}?modelConfigId=${conv.modelConfigId}`
        : base;

      navigator.clipboard.writeText(url).then(
        () => toast.success("链接已复制"),
        () => toast.error("复制失败")
      );
    },
    [convById]
  );

  const handleRename = async () => {
    if (!renameDialog.title.trim()) return;
    try {
      await updateMutation.mutateAsync({
        id: renameDialog.id,
        title: renameDialog.title.trim(),
      });
      toast.success("已重命名");
      setRenameDialog({ open: false, id: "", title: "" });
    } catch {
      toast.error("重命名失败");
    }
  };

  const handleDelete = async () => {
    const deletingId = deleteDialog.id;
    try {
      await deleteMutation.mutateAsync(deletingId);
      toast.success("已删除");
      setDeleteDialog({ open: false, id: "", title: "" });
      if (activeId === deletingId) {
        router.push("/");
      }
    } catch {
      toast.error("删除失败");
    }
  };

  const conversationItems: ConversationsProps["items"] = useMemo(
    () =>
      conversations.map((c) => ({
        key: c.id,
        label: c.title || "新对话",
        icon: messageIcon,
      })),
    [conversations]
  );

  const menuConfig: ConversationsProps["menu"] = (conversation) => ({
    items: [
      {
        key: "copyLink",
        label: "复制链接",
        icon: <Link2 className="h-4 w-4" />,
      },
      {
        key: "rename",
        label: "重命名",
        icon: <Pencil className="h-4 w-4" />,
      },
      { type: "divider" },
      {
        key: "delete",
        label: "删除",
        icon: <Trash2 className="h-4 w-4" />,
        danger: true,
      },
    ],
    onClick: (menuInfo) => {
      menuInfo.domEvent.stopPropagation();
      const conv = convById.get(conversation.key);
      if (menuInfo.key === "copyLink") {
        handleCopyLink(conversation.key);
      }
      if (menuInfo.key === "rename") {
        setRenameDialog({
          open: true,
          id: conversation.key,
          title: conv?.title || "新对话",
        });
      }
      if (menuInfo.key === "delete") {
        setDeleteDialog({
          open: true,
          id: conversation.key,
          title: conv?.title || "新对话",
        });
      }
    },
  });

  if (isError) {
    return (
      <div className="px-2 py-4 text-center text-xs text-destructive">
        加载失败，请刷新页面重试
      </div>
    );
  }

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
    <>
      <ScrollArea className="flex-1" ref={scrollAreaRef}>
        <Conversations
          className="chat-conversations-list"
          items={conversationItems}
          activeKey={activeId}
          onActiveChange={handleActiveChange}
          menu={menuConfig}
          style={{ background: "transparent", border: "none" }}
          styles={{
            item: {
              borderRadius: 8,
              marginBottom: 2,
            },
          }}
        />
        {isFetchingNextPage && (
          <div className="flex justify-center py-2">
            <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
          </div>
        )}
        <div ref={bottomRef} className="h-1" />
      </ScrollArea>

      {/* Rename Dialog */}
      <Dialog
        open={renameDialog.open}
        onOpenChange={(open) =>
          !open && setRenameDialog({ open: false, id: "", title: "" })
        }
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>重命名对话</DialogTitle>
          </DialogHeader>
          <Input
            value={renameDialog.title}
            onChange={(e) =>
              setRenameDialog((prev) => ({ ...prev, title: e.target.value }))
            }
            placeholder="输入新名称"
            onKeyDown={(e) => e.key === "Enter" && handleRename()}
          />
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() =>
                setRenameDialog({ open: false, id: "", title: "" })
              }
            >
              取消
            </Button>
            <Button
              onClick={handleRename}
              disabled={!renameDialog.title.trim() || updateMutation.isPending}
            >
              {updateMutation.isPending ? "保存中..." : "保存"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete Dialog */}
      <Dialog
        open={deleteDialog.open}
        onOpenChange={(open) =>
          !open && setDeleteDialog({ open: false, id: "", title: "" })
        }
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认删除</DialogTitle>
            <DialogDescription>
              确定要删除 &quot;{deleteDialog.title || "新对话"}&quot;
              吗？此操作无法撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() =>
                setDeleteDialog({ open: false, id: "", title: "" })
              }
            >
              取消
            </Button>
            <Button
              variant="destructive"
              onClick={handleDelete}
              disabled={deleteMutation.isPending}
            >
              {deleteMutation.isPending ? "删除中..." : "删除"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
