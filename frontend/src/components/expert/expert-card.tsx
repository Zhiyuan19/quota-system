"use client";

import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Card } from "@/components/ui/card";
import type { ExpertWithCreator } from "@/types/expert";

interface ExpertCardProps {
  expert: ExpertWithCreator;
  onClick?: () => void;
}

export function ExpertCard({ expert, onClick }: ExpertCardProps) {
  const creatorName = expert.creator?.nickname ?? "系统";

  return (
    <Card
      className="group cursor-pointer p-4 transition-all duration-200 hover:bg-accent/50 hover:shadow-md"
      onClick={onClick}
    >
      <div className="flex flex-col gap-3">
        <Avatar className="h-10 w-10 rounded-lg">
          <AvatarImage src={expert.avatar ?? undefined} alt={expert.name} />
          <AvatarFallback className="rounded-lg bg-muted text-lg">
            {expert.name.charAt(0)}
          </AvatarFallback>
        </Avatar>

        <div className="min-w-0 flex-1">
          <h3 className="truncate font-medium">{expert.name}</h3>
          <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">
            {expert.description}
          </p>
        </div>

        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>By {creatorName}</span>
          {expert.viewCount !== undefined && (
            <span>{expert.viewCount} 浏览量</span>
          )}
        </div>
      </div>
    </Card>
  );
}
