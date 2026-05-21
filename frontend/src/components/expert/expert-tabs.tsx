"use client";

import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { ChevronDown } from "lucide-react";

export type ExpertTab = "community" | "mine";
export type SortBy = "popular" | "latest";

interface ExpertTabsProps {
  activeTab: ExpertTab;
  sortBy: SortBy;
  onTabChange: (tab: ExpertTab) => void;
  onSortChange: (sort: SortBy) => void;
}

const tabs: { value: ExpertTab; label: string }[] = [
  { value: "community", label: "专家社区" },
  { value: "mine", label: "我的专家" },
];

const sortOptions: { value: SortBy; label: string }[] = [
  { value: "popular", label: "流行" },
  { value: "latest", label: "最新" },
];

export function ExpertTabs({
  activeTab,
  sortBy,
  onTabChange,
  onSortChange,
}: ExpertTabsProps) {
  const currentSort = sortOptions.find((o) => o.value === sortBy);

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

      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="sm" className="gap-1">
            {currentSort?.label}
            <ChevronDown className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {sortOptions.map((option) => (
            <DropdownMenuItem
              key={option.value}
              onClick={() => onSortChange(option.value)}
            >
              {option.label}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
