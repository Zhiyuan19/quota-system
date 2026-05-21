"use client";

import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";

interface ExpertHeaderProps {
  onCreateClick?: () => void;
}

export function ExpertHeader({ onCreateClick }: ExpertHeaderProps) {
  return (
    <div className="flex items-start justify-between px-6 pt-10 pb-6">
      <div>
        <h1 className="text-3xl font-bold">专家</h1>
        <p className="mt-2 text-muted-foreground">
          探索和创建专家，让生活和工作更高效。
        </p>
      </div>
      <Button onClick={onCreateClick}>
        <Plus className="mr-1 h-4 w-4" />
        创建
      </Button>
    </div>
  );
}
