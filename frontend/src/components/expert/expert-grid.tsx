"use client";

import { useCallback } from "react";
import { Loader2 } from "lucide-react";
import { ExpertCard } from "./expert-card";
import type { ExpertWithCreator } from "@/types/expert";

interface ExpertGridProps {
  experts: ExpertWithCreator[];
  isLoading?: boolean;
  isFetchingNextPage?: boolean;
  hasNextPage?: boolean;
  onLoadMore?: () => void;
  onSelect?: (expert: ExpertWithCreator) => void;
}

export function ExpertGrid({
  experts,
  isLoading,
  isFetchingNextPage,
  hasNextPage,
  onLoadMore,
  onSelect,
}: ExpertGridProps) {
  const handleScroll = useCallback(
    (e: React.UIEvent<HTMLDivElement>) => {
      const target = e.target as HTMLDivElement;
      const { scrollTop, scrollHeight, clientHeight } = target;
      if (
        scrollHeight - scrollTop - clientHeight < 200 &&
        hasNextPage &&
        !isFetchingNextPage
      ) {
        onLoadMore?.();
      }
    },
    [hasNextPage, isFetchingNextPage, onLoadMore]
  );

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (experts.length === 0) {
    return (
      <div className="py-20 text-center text-muted-foreground">
        暂无专家数据
      </div>
    );
  }

  return (
    <div
      className="flex-1 overflow-y-auto px-6 pt-4 pb-6"
      onScroll={handleScroll}
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {experts.map((expert) => (
          <ExpertCard
            key={expert.id}
            expert={expert}
            onClick={() => onSelect?.(expert)}
          />
        ))}
      </div>
      {isFetchingNextPage && (
        <div className="flex justify-center py-4">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      )}
    </div>
  );
}
