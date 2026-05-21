"use client";

import { KnowledgeBaseCard, type KnowledgeBaseItem } from "./knowledgebase-card";

interface KnowledgeBaseGridProps {
  items: KnowledgeBaseItem[];
  onSelect?: (item: KnowledgeBaseItem) => void;
}

export function KnowledgeBaseGrid({ items, onSelect }: KnowledgeBaseGridProps) {
  if (items.length === 0) {
    return (
      <div className="flex flex-1 items-center justify-center px-6 pb-10">
        <p className="text-sm text-muted-foreground">暂无知识库内容</p>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-6 pt-4 pb-10">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {items.map((item) => (
          <KnowledgeBaseCard
            key={item.id}
            item={item}
            onClick={() => onSelect?.(item)}
          />
        ))}
      </div>
    </div>
  );
}


