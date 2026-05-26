"use client";

import { useState, useEffect } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useCreateSkill, useUpdateSkill } from "@/hooks/use-skills";
import { toast } from "sonner";
import type { Skill, CreateSkillRequest, SkillHandlerType } from "@/types/skill";

interface SkillFormDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  skill?: Skill | null;
}

const defaultFormData: CreateSkillRequest = {
  name: "",
  description: "",
  category: "通用",
  instruction: "",
  handlerType: "instruction_only",
  isPublic: false,
};

const HANDLER_LABELS: Record<SkillHandlerType, string> = {
  knowledge_search: "知识库搜索",
  web_search: "网页搜索",
  instruction_only: "仅指令（无工具调用）",
  custom_api: "自定义 API",
};

export function SkillFormDialog({
  open,
  onOpenChange,
  skill,
}: SkillFormDialogProps) {
  const [formData, setFormData] = useState<CreateSkillRequest>(defaultFormData);
  const [toolDefJson, setToolDefJson] = useState("");

  const createMutation = useCreateSkill();
  const updateMutation = useUpdateSkill();

  const isEditing = !!skill;
  const isPending = createMutation.isPending || updateMutation.isPending;

  // Reset form when dialog opens or skill changes
  useEffect(() => {
    if (skill) {
      setFormData({
        name: skill.name,
        description: skill.description,
        category: skill.category,
        instruction: skill.instruction,
        handlerType: skill.handlerType,
        handlerConfig: skill.handlerConfig ?? undefined,
        isPublic: skill.isPublic,
        icon: skill.icon ?? undefined,
      });
      setToolDefJson(
        skill.toolDefinition ? JSON.stringify(skill.toolDefinition, null, 2) : ""
      );
    } else {
      setFormData(defaultFormData);
      setToolDefJson("");
    }
  }, [skill, open]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!formData.name.trim() || !formData.description.trim() || !formData.instruction.trim()) {
      toast.error("请填写必填字段");
      return;
    }

    // Parse tool definition JSON if provided
    let toolDefinition = null;
    if (toolDefJson.trim()) {
      try {
        toolDefinition = JSON.parse(toolDefJson.trim());
      } catch {
        toast.error("工具定义 JSON 格式错误");
        return;
      }
    }

    const payload = { ...formData, toolDefinition };

    try {
      if (isEditing && skill) {
        await updateMutation.mutateAsync({ id: skill.id, data: payload });
        toast.success("更新成功");
      } else {
        await createMutation.mutateAsync(payload);
        toast.success("创建成功");
      }
      onOpenChange(false);
    } catch {
      toast.error(isEditing ? "更新失败" : "创建失败");
    }
  };

  const handleChange = (
    field: keyof CreateSkillRequest,
    value: string | boolean
  ) => {
    setFormData((prev) => ({ ...prev, [field]: value }));
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg max-h-[80vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{isEditing ? "编辑技能" : "创建技能"}</DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="name">名称 *</Label>
            <Input
              id="name"
              value={formData.name}
              onChange={(e) => handleChange("name", e.target.value)}
              placeholder="输入技能名称"
              maxLength={50}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="description">描述 *</Label>
            <Input
              id="description"
              value={formData.description}
              onChange={(e) => handleChange("description", e.target.value)}
              placeholder="简短描述技能的功能"
              maxLength={200}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="category">分类</Label>
            <Input
              id="category"
              value={formData.category}
              onChange={(e) => handleChange("category", e.target.value)}
              placeholder="如：检索、写作、开发"
              maxLength={50}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="handlerType">处理器类型</Label>
            <Select
              value={formData.handlerType}
              onValueChange={(v) => handleChange("handlerType", v)}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.entries(HANDLER_LABELS) as [SkillHandlerType, string][]).map(
                  ([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  )
                )}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label htmlFor="instruction">指令（System Prompt） *</Label>
            <textarea
              id="instruction"
              value={formData.instruction}
              onChange={(e) => handleChange("instruction", e.target.value)}
              placeholder="输入指令，定义 AI 在什么情况下使用此技能以及如何响应..."
              className="flex min-h-[100px] w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
              maxLength={5000}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="toolDef">工具定义（JSON，可选）</Label>
            <textarea
              id="toolDef"
              value={toolDefJson}
              onChange={(e) => setToolDefJson(e.target.value)}
              placeholder='{"name": "myTool", "description": "...", "parameters": {...}}'
              className="flex min-h-[100px] w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm font-mono shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
            />
            <p className="text-xs text-muted-foreground">
              定义 function calling 的工具签名。如果不提供，则仅注入指令到 system prompt。
            </p>
          </div>

          <div className="flex items-center gap-2">
            <input
              type="checkbox"
              id="isPublic"
              checked={formData.isPublic}
              onChange={(e) => handleChange("isPublic", e.target.checked)}
              className="h-4 w-4 rounded border-input"
            />
            <Label htmlFor="isPublic" className="font-normal">
              公开到 Skills 商店
            </Label>
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
            <Button type="submit" disabled={isPending}>
              {isPending ? "保存中..." : "保存"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
