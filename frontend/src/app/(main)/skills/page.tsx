"use client";

import { useState, useMemo, useCallback } from "react";
import {
  SkillHeader,
  SkillTabs,
  SkillGrid,
  SkillFormDialog,
  SkillDetailDialog,
  type SkillTab,
  type SkillSort,
} from "@/components/skill";
import { useSkills, useEnabledSkills, useToggleSkill } from "@/hooks/use-skills";
import { useAuth } from "@/hooks/use-auth";
import type { Skill } from "@/types/skill";

export default function SkillsPage() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<SkillTab>("all");
  const [sortBy, setSortBy] = useState<SkillSort>("latest");
  const [formDialogOpen, setFormDialogOpen] = useState(false);
  const [detailDialogOpen, setDetailDialogOpen] = useState(false);
  const [selectedSkill, setSelectedSkill] = useState<Skill | null>(null);

  const queryParams = useMemo(
    () => ({
      ...(activeTab !== "all" ? { scope: activeTab as "mine" } : {}),
      sortBy,
    }),
    [activeTab, sortBy]
  );

  const { data, isLoading } = useSkills(queryParams);
  const { data: enabledData } = useEnabledSkills();
  const toggleMutation = useToggleSkill();

  const skills = useMemo(() => data?.items ?? [], [data]);
  const enabledMap = useMemo(() => {
    const map = new Map<string, boolean>();
    if (enabledData) {
      enabledData.forEach((e) => map.set(e.skillId, e.enabled));
    }
    return map;
  }, [enabledData]);

  const handleToggle = useCallback(
    (skillId: string, enabled: boolean) => {
      toggleMutation.mutate({ skillId, enabled });
    },
    [toggleMutation]
  );

  const handleCreateClick = () => {
    setSelectedSkill(null);
    setFormDialogOpen(true);
  };

  const handleSkillSelect = (skill: Skill) => {
    setSelectedSkill(skill);
    setDetailDialogOpen(true);
  };

  const handleEditFromDetail = (skill: Skill) => {
    setSelectedSkill(skill);
    setDetailDialogOpen(false);
    setFormDialogOpen(true);
  };

  const isOwnSkill = (skill: Skill | null) => {
    return skill?.creatorId === user?.id;
  };

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <SkillHeader onCreateClick={handleCreateClick} />
      <SkillTabs
        activeTab={activeTab}
        sortBy={sortBy}
        onTabChange={setActiveTab}
        onSortChange={setSortBy}
      />
      <SkillGrid
        skills={skills}
        enabledMap={enabledMap}
        isLoading={isLoading}
        onToggle={handleToggle}
        onSelect={handleSkillSelect}
      />
      <SkillFormDialog
        open={formDialogOpen}
        onOpenChange={setFormDialogOpen}
        skill={selectedSkill}
      />
      <SkillDetailDialog
        open={detailDialogOpen}
        onOpenChange={setDetailDialogOpen}
        skill={selectedSkill}
        enabled={selectedSkill ? enabledMap.get(selectedSkill.id) ?? false : false}
        onToggle={handleToggle}
        onEdit={handleEditFromDetail}
        canEdit={isOwnSkill(selectedSkill)}
      />
    </div>
  );
}
