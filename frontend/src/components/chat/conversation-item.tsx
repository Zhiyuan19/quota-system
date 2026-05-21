"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { MoreHorizontal, Pencil, Trash2, Link2, MessageSquare } from "lucide-react";
import {
  useDeleteConversation,
  useUpdateConversation,
} from "@/hooks/use-conversations";
import { toast } from "sonner";
import type { Conversation } from "@/types/chat";

interface ConversationItemProps {
  conversation: Conversation;
  onDeleted?: () => void;
}

export function ConversationItem({
  conversation,
  onDeleted,
}: ConversationItemProps) {
  const pathname = usePathname();
  const isActive = pathname === `/chat/${conversation.id}`;

  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [showRenameDialog, setShowRenameDialog] = useState(false);
  const [newTitle, setNewTitle] = useState(conversation.title);

  const deleteMutation = useDeleteConversation();
  const updateMutation = useUpdateConversation();

  const handleDelete = async () => {
    try {
      await deleteMutation.mutateAsync(conversation.id);
      toast.success("已删除");
      setShowDeleteDialog(false);
      onDeleted?.();
    } catch {
      toast.error("删除失败");
    }
  };

  const handleRename = async () => {
    if (!newTitle.trim()) return;
    try {
      await updateMutation.mutateAsync({
        id: conversation.id,
        title: newTitle.trim(),
      });
      toast.success("已重命名");
      setShowRenameDialog(false);
    } catch {
      toast.error("重命名失败");
    }
  };

  const handleCopyLink = () => {
    const base = `${window.location.origin}/chat/${conversation.id}`;
    const url = conversation.modelConfigId
      ? `${base}?modelConfigId=${conversation.modelConfigId}`
      : base;
    navigator.clipboard.writeText(url);
    toast.success("链接已复制");
  };

  return (
    <>
      <div
        className={cn(
          "group relative flex items-center rounded-lg pl-3 py-2 text-sm transition-colors",
          isActive
            ? "bg-primary/10 text-foreground"
            : "text-muted-foreground hover:bg-muted hover:text-foreground"
        )}
      >
        {/* Active indicator */}
        {isActive && (
          <div className="absolute left-0 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full bg-primary" />
        )}

        <Link
          href={
            conversation.modelConfigId
              ? `/chat/${conversation.id}?modelConfigId=${conversation.modelConfigId}`
              : `/chat/${conversation.id}`
          }
          className="flex min-w-0 w-2/3 items-center gap-2 overflow-hidden"
        >
          <MessageSquare
            className={cn(
              "h-4 w-4 shrink-0 transition-colors",
              isActive ? "text-primary" : "text-muted-foreground"
            )}
          />
          <span className="truncate">{conversation.title || "新对话"}</span>
        </Link>

        <div className="shrink-0 w-6 ml-3">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className={cn(
                  "h-6 w-6 opacity-0 transition-opacity group-hover:opacity-100",
                  isActive && "opacity-100"
                )}
              >
                <MoreHorizontal className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-36">
              <DropdownMenuItem onClick={handleCopyLink}>
                <Link2 className="mr-2 h-4 w-4" />
                复制链接
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => setShowRenameDialog(true)}>
                <Pencil className="mr-2 h-4 w-4" />
                重命名
              </DropdownMenuItem>
              <DropdownMenuItem
                onClick={() => setShowDeleteDialog(true)}
                className="text-destructive focus:text-destructive"
              >
                <Trash2 className="mr-2 h-4 w-4" />
                删除
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {/* Delete Dialog */}
      <Dialog open={showDeleteDialog} onOpenChange={setShowDeleteDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认删除</DialogTitle>
            <DialogDescription>
              确定要删除 &quot;{conversation.title || "新对话"}&quot;
              吗？此操作无法撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setShowDeleteDialog(false)}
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

      {/* Rename Dialog */}
      <Dialog open={showRenameDialog} onOpenChange={setShowRenameDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>重命名对话</DialogTitle>
          </DialogHeader>
          <Input
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="输入新名称"
            onKeyDown={(e) => e.key === "Enter" && handleRename()}
          />
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setShowRenameDialog(false)}
            >
              取消
            </Button>
            <Button
              onClick={handleRename}
              disabled={!newTitle.trim() || updateMutation.isPending}
            >
              {updateMutation.isPending ? "保存中..." : "保存"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
