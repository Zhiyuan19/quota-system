"use client";

import { cn } from "@/lib/utils";

export type SkillTab = "all" | "mine";
export type SkillSort = "popular" | "latest";

interface SkillTabsProps {
  activeTab: SkillTab;
  sortBy: SkillSort;
  onTabChange: (tab: SkillTab) => void;
  onSortChange: (sort: SkillSort) => void;
}

const tabs: { value: SkillTab; label: string }[] = [
  { value: "all", label: "全部技能" },
  { value: "mine", label: "我创建的" },
];

export function SkillTabs({
  activeTab,
  sortBy,
  onTabChange,
  onSortChange,
}: SkillTabsProps) {
  return (
    <div className="flex items-center justify-between border-b px-6">
      <div className="flex gap-6">
        {tabs.map((tab) => (
          <button
            key={tab.value}
            onClick={() => onTabChange(tab.value)}
            className={cn(
              "relative py-3 text-sm font-medium transition-colors",
              activeTab === tab.value
                ? "text-foreground"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            {tab.label}
            {activeTab === tab.value && (
              <span className="absolute bottom-0 left-0 right-0 h-0.5 bg-primary" />
            )}
          </button>
        ))}
      </div>

      <select
        value={sortBy}
        onChange={(e) => onSortChange(e.target.value as SkillSort)}
        className="h-8 rounded-md border border-input bg-transparent px-2 text-sm text-muted-foreground"
      >
        <option value="latest">最新</option>
        <option value="popular">流行</option>
      </select>
    </div>
  );
}
