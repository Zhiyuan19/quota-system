"use client";

import { useCallback } from "react";
import { Loader2 } from "lucide-react";
import { SkillCard } from "./skill-card";
import type { Skill } from "@/types/skill";

interface SkillGridProps {
  skills: Skill[];
  enabledMap: Map<string, boolean>;
  isLoading?: boolean;
  onToggle: (skillId: string, enabled: boolean) => void;
  onSelect?: (skill: Skill) => void;
}

export function SkillGrid({
  skills,
  enabledMap,
  isLoading,
  onToggle,
  onSelect,
}: SkillGridProps) {
  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (skills.length === 0) {
    return (
      <div className="py-20 text-center text-muted-foreground">
        暂无技能
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-6 pt-4 pb-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {skills.map((skill) => (
          <SkillCard
            key={skill.id}
            skill={skill}
            enabled={enabledMap.get(skill.id) ?? false}
            onToggle={onToggle}
            onClick={() => onSelect?.(skill)}
          />
        ))}
      </div>
    </div>
  );
}
