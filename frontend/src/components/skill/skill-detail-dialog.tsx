"use client";

import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { MoreHorizontal, Pencil, Trash2, ChevronDown, ChevronUp } from "lucide-react";
import { useDeleteSkill } from "@/hooks/use-skills";
import { toast } from "sonner";
import type { Skill } from "@/types/skill";

interface SkillDetailDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  skill: Skill | null;
  enabled: boolean;
  onToggle: (skillId: string, enabled: boolean) => void;
  onEdit?: (skill: Skill) => void;
  canEdit?: boolean;
}

const HANDLER_LABELS: Record<string, string> = {
  knowledge_search: "知识库搜索",
  web_search: "网页搜索",
  instruction_only: "仅指令（无工具调用）",
  custom_api: "自定义 API",
};

export function SkillDetailDialog({
  open,
  onOpenChange,
  skill,
  enabled,
  onToggle,
  onEdit,
  canEdit = false,
}: SkillDetailDialogProps) {
  const [expanded, setExpanded] = useState(false);
  const deleteSkill = useDeleteSkill();

  const handleEdit = () => {
    if (skill && onEdit) {
      onOpenChange(false);
      onEdit(skill);
    }
  };

  const handleDelete = async () => {
    if (!skill) return;
    try {
      await deleteSkill.mutateAsync(skill.id);
      toast.success("删除成功");
      onOpenChange(false);
    } catch {
      toast.error("删除失败");
    }
  };

  if (!skill) return null;

  const creatorName = skill.creator?.nickname ?? "系统";
  const instruction = skill.instruction ?? "";
  const instructionPreview = instruction.slice(0, 150);
  const hasMore = instruction.length > 150;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md p-0">
        <DialogTitle className="sr-only">{skill.name}</DialogTitle>
        <div className="relative">
          {canEdit && (
            <div className="absolute right-4 top-3">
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
            <div className="flex h-16 w-16 items-center justify-center rounded-xl bg-muted text-3xl">
              {skill.icon ?? "🧩"}
            </div>

            <h2 className="mt-4 text-lg font-semibold">{skill.name}</h2>
            <p className="text-sm text-muted-foreground">By {creatorName}</p>
            <span className="mt-2 rounded bg-muted px-2 py-0.5 text-xs">{skill.category}</span>
            <p className="mt-4 text-center text-sm leading-relaxed">{skill.description}</p>
          </div>

          {/* Handler type */}
          <div className="border-t px-6 py-3">
            <span className="text-xs text-muted-foreground">处理器：</span>
            <span className="text-sm">{HANDLER_LABELS[skill.handlerType] ?? skill.handlerType}</span>
          </div>

          {/* Tool Definition */}
          {skill.toolDefinition && (
            <div className="border-t px-6 py-3">
              <h3 className="text-sm font-medium">工具定义</h3>
              <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap break-all rounded bg-muted p-2 text-xs font-mono">
                {JSON.stringify(skill.toolDefinition, null, 2)}
              </pre>
            </div>
          )}

          {/* Instruction */}
          <div className="border-t px-6 py-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium">指令</h3>
              {hasMore && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 px-2 text-xs"
                  onClick={() => setExpanded(!expanded)}
                >
                  {expanded ? (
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
              {expanded ? instruction : instructionPreview}
              {!expanded && hasMore && "..."}
            </p>
          </div>

          {/* Toggle button */}
          <div className="border-t px-6 py-4">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium">
                {enabled ? "已启用" : "未启用"}
              </span>
              <Switch
                checked={enabled}
                onCheckedChange={() => onToggle(skill.id, !enabled)}
              />
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
