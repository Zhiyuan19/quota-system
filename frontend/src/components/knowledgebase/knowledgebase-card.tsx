"use client";

import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export interface KnowledgeBaseItem {
  id: string;
  title: string;
  description: string;
  tags?: (string | React.ReactNode)[];
  author?: string;
  updatedAt?: string;
}

interface KnowledgeBaseCardProps {
  item: KnowledgeBaseItem;
  onClick?: () => void;
}

export function KnowledgeBaseCard({ item, onClick }: KnowledgeBaseCardProps) {
  return (
    <Card
      className="group cursor-pointer p-4 transition-all duration-200 hover:-translate-y-[1px] hover:bg-accent/50 hover:shadow-md"
      onClick={onClick}
    >
      <div className="flex flex-col gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-base font-semibold">{item.title}</h3>
          <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">
            {item.description}
          </p>
        </div>

        {item.tags && item.tags.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {item.tags.map((tag, index) => (
              <Badge
                key={index}
                variant="secondary"
                className="border border-border/60 px-2 py-0.5 text-xs"
              >
                {tag}
              </Badge>
            ))}
          </div>
        )}

        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>{item.author ?? "未署名"}</span>
          <span>{item.updatedAt ?? "刚刚更新"}</span>
        </div>
      </div>
    </Card>
  );
}


