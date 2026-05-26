"use client";

import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";

interface SkillHeaderProps {
  onCreateClick?: () => void;
}

export function SkillHeader({ onCreateClick }: SkillHeaderProps) {
  return (
    <div className="flex items-start justify-between px-6 pt-10 pb-6">
      <div>
        <h1 className="text-3xl font-bold">Skills 商店</h1>
        <p className="mt-2 text-muted-foreground">
          浏览和添加技能，让 AI 助手能调用更多工具和知识。
        </p>
      </div>
      <Button onClick={onCreateClick}>
        <Plus className="mr-1 h-4 w-4" />
        创建技能
      </Button>
    </div>
  );
}
