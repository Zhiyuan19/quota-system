"use client";

import {
  KnowledgeBaseGrid,
  KnowledgeBaseHeader,
  type KnowledgeBaseItem,
} from "@/components/knowledgebase";
import { useDifyDatasets } from "@/hooks/use-dify-datasets";
import { useMemo } from "react";
import { useRouter } from "next/navigation";
import { FileOutlined } from "@ant-design/icons";

function formatTimestamp(ts: number | undefined): string | undefined {
  if (!ts) return undefined;
  // 兼容秒/毫秒时间戳
  const ms = ts > 10_000_000_000 ? ts : ts * 1000;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return undefined;
  return d.toLocaleString("zh-CN", { hour12: false });
}

export default function KnowledgeBasePage() {
  const router = useRouter();

  const handleCreateClick = () => {
    // TODO: open create dialog
  };

  const handleSelect = (item: KnowledgeBaseItem) => {
    router.push(`/knowledgebase/document?id=${item.id}`);
  };

  const { data, isLoading, error } = useDifyDatasets({}, 20);

  const items: KnowledgeBaseItem[] = useMemo(() => {
    const datasets = data?.pages.flatMap((p) => p.items ?? []) ?? [];
    return datasets.map((ds) => ({
      id: ds.id,
      // 你要求的：卡片名字来自返回值中的 name
      title: ds.name,
      description: ds.description,
      tags: [
        ds.document_count != null
          ? (
              <span className="flex items-center gap-1">
                <FileOutlined className="h-3 w-3" />
                {ds.document_count}
              </span>
            )
          : null,
        ds.indexing_technique,
      ].filter(Boolean),
      author: ds.author_name ?? ds.created_by,
      updatedAt: formatTimestamp(ds.updated_at),
    }));
  }, [data]);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <KnowledgeBaseHeader onCreateClick={handleCreateClick} />
      {isLoading ? (
        <div className="flex flex-1 items-center justify-center px-6 pb-10">
          <p className="text-sm text-muted-foreground">加载中...</p>
        </div>
      ) : error ? (
        <div className="flex flex-1 items-center justify-center px-6 pb-10">
          <p className="text-sm text-destructive">
            加载失败：{(error as Error).message}
          </p>
        </div>
      ) : (
        <KnowledgeBaseGrid items={items} onSelect={handleSelect} />
      )}
    </div>
  );
}

