"use client";

import { useState, useMemo } from "react";
import {
  ExpertHeader,
  ExpertTabs,
  ExpertGrid,
  ExpertFormDialog,
  ExpertDetailDialog,
  type ExpertTab,
  type SortBy,
} from "@/components/expert";
import { useExperts } from "@/hooks/use-experts";
import { useAuth } from "@/hooks/use-auth";
import type { ExpertWithCreator } from "@/types/expert";

export default function ExpertsPage() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<ExpertTab>("community");
  const [sortBy, setSortBy] = useState<SortBy>("popular");
  const [formDialogOpen, setFormDialogOpen] = useState(false);
  const [detailDialogOpen, setDetailDialogOpen] = useState(false);
  const [selectedExpert, setSelectedExpert] = useState<ExpertWithCreator | null>(null);

  const queryParams = useMemo(
    () => ({
      scope: activeTab,
      sortBy,
    }),
    [activeTab, sortBy]
  );

  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useExperts(queryParams);

  const experts = useMemo(
    () => data?.pages.flatMap((page) => page.items ?? []).filter(Boolean) ?? [],
    [data]
  );

  const handleCreateClick = () => {
    setSelectedExpert(null);
    setFormDialogOpen(true);
  };

  const handleExpertSelect = (expert: ExpertWithCreator) => {
    setSelectedExpert(expert);
    setDetailDialogOpen(true);
  };

  const handleEditFromDetail = (expert: ExpertWithCreator) => {
    setSelectedExpert(expert);
    setDetailDialogOpen(false);
    setFormDialogOpen(true);
  };

  const isOwnExpert = (expert: ExpertWithCreator | null) => {
    return expert?.creatorId === user?.id;
  };

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <ExpertHeader onCreateClick={handleCreateClick} />
      <ExpertTabs
        activeTab={activeTab}
        sortBy={sortBy}
        onTabChange={setActiveTab}
        onSortChange={setSortBy}
      />
      <ExpertGrid
        experts={experts}
        isLoading={isLoading}
        isFetchingNextPage={isFetchingNextPage}
        hasNextPage={hasNextPage}
        onLoadMore={() => fetchNextPage()}
        onSelect={handleExpertSelect}
      />
      <ExpertFormDialog
        open={formDialogOpen}
        onOpenChange={setFormDialogOpen}
        expert={selectedExpert}
      />
      <ExpertDetailDialog
        open={detailDialogOpen}
        onOpenChange={setDetailDialogOpen}
        expert={selectedExpert}
        onEdit={handleEditFromDetail}
        canEdit={isOwnExpert(selectedExpert)}
      />
    </div>
  );
}
