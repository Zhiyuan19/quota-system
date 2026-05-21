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
import { useCreateExpert, useUpdateExpert } from "@/hooks/use-experts";
import { toast } from "sonner";
import type { ExpertWithCreator, CreateExpertRequest } from "@/types/expert";

interface ExpertFormDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  expert?: ExpertWithCreator | null;
}

const defaultFormData: CreateExpertRequest = {
  name: "",
  description: "",
  systemPrompt: "",
  category: "general",
  isPublic: false,
};

export function ExpertFormDialog({
  open,
  onOpenChange,
  expert,
}: ExpertFormDialogProps) {
  const [formData, setFormData] = useState<CreateExpertRequest>(defaultFormData);

  const createMutation = useCreateExpert();
  const updateMutation = useUpdateExpert();

  const isEditing = !!expert;
  const isPending = createMutation.isPending || updateMutation.isPending;

  useEffect(() => {
    if (expert) {
      setFormData({
        name: expert.name,
        description: expert.description,
        systemPrompt: expert.systemPrompt,
        category: expert.category,
        isPublic: expert.isPublic,
        avatar: expert.avatar ?? undefined,
      });
    } else {
      setFormData(defaultFormData);
    }
  }, [expert, open]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!formData.name.trim() || !formData.description.trim() || !formData.systemPrompt.trim()) {
      toast.error("请填写必填字段");
      return;
    }

    try {
      if (isEditing && expert) {
        await updateMutation.mutateAsync({ id: expert.id, data: formData });
        toast.success("更新成功");
      } else {
        await createMutation.mutateAsync(formData);
        toast.success("创建成功");
      }
      onOpenChange(false);
    } catch {
      toast.error(isEditing ? "更新失败" : "创建失败");
    }
  };

  const handleChange = (
    field: keyof CreateExpertRequest,
    value: string | boolean
  ) => {
    setFormData((prev) => ({ ...prev, [field]: value }));
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{isEditing ? "编辑专家" : "创建专家"}</DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="name">名称 *</Label>
            <Input
              id="name"
              value={formData.name}
              onChange={(e) => handleChange("name", e.target.value)}
              placeholder="输入专家名称"
              maxLength={50}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="description">描述 *</Label>
            <Input
              id="description"
              value={formData.description}
              onChange={(e) => handleChange("description", e.target.value)}
              placeholder="简短描述专家的功能"
              maxLength={200}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="systemPrompt">系统提示词 *</Label>
            <textarea
              id="systemPrompt"
              value={formData.systemPrompt}
              onChange={(e) => handleChange("systemPrompt", e.target.value)}
              placeholder="输入系统提示词..."
              className="flex min-h-[120px] w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
              maxLength={10000}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="category">分类</Label>
            <Input
              id="category"
              value={formData.category}
              onChange={(e) => handleChange("category", e.target.value)}
              placeholder="如：general, coding, writing"
              maxLength={50}
            />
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
              公开到专家社区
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
