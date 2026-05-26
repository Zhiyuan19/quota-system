"use client";

import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import type { Skill } from "@/types/skill";

interface SkillCardProps {
  skill: Skill;
  enabled: boolean;
  onToggle: (skillId: string, enabled: boolean) => void;
  onClick?: () => void;
}

export function SkillCard({ skill, enabled, onToggle, onClick }: SkillCardProps) {
  const creatorName = skill.creator?.nickname ?? "系统";

  return (
    <Card
      className="group cursor-pointer p-4 transition-all duration-200 hover:bg-accent/50 hover:shadow-md"
      onClick={onClick}
    >
      <div className="flex flex-col gap-3">
        {/* Icon + toggle row */}
        <div className="flex items-start justify-between">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted text-lg">
            {skill.icon ?? "🧩"}
          </div>
          <Switch checked={enabled} onCheckedChange={() => onToggle(skill.id, !enabled)} />
        </div>

        {/* Info */}
        <div className="min-w-0 flex-1">
          <h3 className="truncate font-medium">{skill.name}</h3>
          <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">
            {skill.description}
          </p>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span className="rounded bg-muted px-1.5 py-0.5">{skill.category}</span>
          <span>By {creatorName}</span>
        </div>
      </div>
    </Card>
  );
}
