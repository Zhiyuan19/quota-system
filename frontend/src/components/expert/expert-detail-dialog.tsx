"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { MoreHorizontal, MessageCircle, Pencil, Trash2, ChevronDown, ChevronUp } from "lucide-react";
import { useCreateConversation } from "@/hooks/use-conversations";
import { useDeleteExpert, useIncrementExpertView } from "@/hooks/use-experts";
import { toast } from "sonner";
import type { ExpertWithCreator } from "@/types/expert";

interface ExpertDetailDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  expert: ExpertWithCreator | null;
  onEdit?: (expert: ExpertWithCreator) => void;
  canEdit?: boolean;
}

export function ExpertDetailDialog({
  open,
  onOpenChange,
  expert,
  onEdit,
  canEdit = false,
}: ExpertDetailDialogProps) {
  const router = useRouter();
  const [promptExpanded, setPromptExpanded] = useState(false);

  const createConversation = useCreateConversation();
  const deleteExpert = useDeleteExpert();
  const incrementView = useIncrementExpertView();

  const handleStartChat = async () => {
    if (!expert) return;

    try {
      const conversation = await createConversation.mutateAsync({
        expertId: expert.id,
      });
      onOpenChange(false);
      router.push(`/chat/${conversation.id}`);
    } catch {
      toast.error("创建会话失败");
    }
  };

  const handleEdit = () => {
    if (expert && onEdit) {
      onOpenChange(false);
      onEdit(expert);
    }
  };

  const handleDelete = async () => {
    if (!expert) return;

    try {
      await deleteExpert.mutateAsync(expert.id);
      toast.success("删除成功");
      onOpenChange(false);
    } catch {
      toast.error("删除失败");
    }
  };

  const handleOpenChange = (isOpen: boolean) => {
    if (isOpen && expert) {
      incrementView.mutate(expert.id);
    }
    onOpenChange(isOpen);
  };

  if (!expert) return null;

  const creatorName = expert.creator?.nickname ?? "系统";
  const systemPrompt = expert.systemPrompt ?? "";
  const systemPromptPreview = systemPrompt.slice(0, 100);
  const hasMorePrompt = systemPrompt.length > 100;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-w-md p-0">
        <DialogTitle className="sr-only">{expert.name}</DialogTitle>
        <div className="relative">
          {canEdit && (
            <div className="absolute right-12 top-3">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" className="h-8 w-8">
                    <MoreHorizontal className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={handleEdit}>
                    <Pencil className="mr-2 h-4 w-4" />
                    编辑
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onClick={handleDelete}
                    className="text-destructive focus:text-destructive"
                  >
                    <Trash2 className="mr-2 h-4 w-4" />
                    删除
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          )}

          <div className="flex flex-col items-center px-6 pb-4 pt-8">
            <Avatar className="h-16 w-16 rounded-xl">
              <AvatarImage src={expert.avatar ?? undefined} alt={expert.name} />
              <AvatarFallback className="rounded-xl bg-muted text-2xl">
                {expert.name.charAt(0)}
              </AvatarFallback>
            </Avatar>

            <h2 className="mt-4 text-lg font-semibold">{expert.name}</h2>
            <p className="text-sm text-muted-foreground">制造者 {creatorName}</p>

            <p className="mt-4 text-center text-sm leading-relaxed">
              {expert.description}
            </p>
          </div>

          <div className="border-t px-6 py-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium">项目指令</h3>
              {hasMorePrompt && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 px-2 text-xs"
                  onClick={() => setPromptExpanded(!promptExpanded)}
                >
                  {promptExpanded ? (
                    <>
                      收起 <ChevronUp className="ml-1 h-3 w-3" />
                    </>
                  ) : (
                    <>
                      展开 <ChevronDown className="ml-1 h-3 w-3" />
                    </>
                  )}
                </Button>
              )}
            </div>
            <p className="mt-2 whitespace-pre-wrap text-sm text-muted-foreground">
              {promptExpanded ? systemPrompt : systemPromptPreview}
              {!promptExpanded && hasMorePrompt && "..."}
            </p>
          </div>

          <div className="border-t px-6 py-4">
            <Button
              className="w-full"
              onClick={handleStartChat}
              disabled={createConversation.isPending}
            >
              <MessageCircle className="mr-2 h-4 w-4" />
              {createConversation.isPending ? "创建中..." : "开始聊天"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
