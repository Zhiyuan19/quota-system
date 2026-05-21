"use client";

import {
  FileText,
  Upload,
  Globe,
  FileArchive,
  FileType,
  FileText as FileWord,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import type { RefItemData } from "@/types/consult";

// ==================== Helpers ====================

function getRefIcon(item: RefItemData) {
  if (item.type === "web") {
    return { className: "text-blue-500 dark:text-blue-400", icon: Globe };
  }
  if (item.ext === "pdf") {
    return { className: "text-red-500 dark:text-red-400", icon: FileType };
  }
  if (item.ext === "txt") {
    return { className: "text-muted-foreground", icon: FileText };
  }
  return { className: "text-blue-600 dark:text-blue-400", icon: FileWord };
}

function getRefLabel(item: RefItemData): string {
  switch (item.type) {
    case "trans":
      return "转写文件";
    case "kb":
      return "知识库";
    case "local":
      return "本地上传";
    case "web":
      return "联网搜索";
    default:
      return item.type;
  }
}

// ==================== Props ====================

interface Step3ReferenceDataProps {
  refSelected: RefItemData[];
  onOpenRefModal: () => void;
  onTriggerLocalUpload: () => void;
  onOpenWebSearchModal: () => void;
  onRemoveRefItem: (id: string) => void;
}

// ==================== Component ====================

export default function Step3ReferenceData({
  refSelected,
  onOpenRefModal,
  onTriggerLocalUpload,
  onOpenWebSearchModal,
  onRemoveRefItem,
}: Step3ReferenceDataProps) {
  return (
    <div className="flex flex-col gap-6">
      <div className="text-lg font-semibold">参考数据</div>

      {/* Toolbar */}
      <div className="flex items-center justify-between">
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={onOpenRefModal}>
            <FileText className="mr-2 h-4 w-4" />
            我的文件收藏
          </Button>
          <Button variant="outline" onClick={onTriggerLocalUpload}>
            <Upload className="mr-2 h-4 w-4" />
            本地上传
          </Button>
          <Button variant="outline" onClick={onOpenWebSearchModal}>
            <Globe className="mr-2 h-4 w-4" />
            联网搜索
          </Button>
        </div>
        <span className="text-xs text-muted-foreground">
          已添加 {refSelected.length}/10
        </span>
      </div>

      {/* Selected files */}
      {refSelected.length === 0 ? (
        <div className="flex flex-col items-center gap-3 py-12 text-muted-foreground">
          <FileArchive className="h-10 w-10 opacity-30" />
          <p className="text-sm">暂无添加参考文件</p>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {refSelected.map((item) => {
            const { icon: Icon, className: iconCls } = getRefIcon(item);
            return (
              <div
                key={item.id}
                className="flex items-center gap-3 rounded-lg border bg-card p-3"
              >
                <div
                  className={`flex h-9 w-9 items-center justify-center rounded-md bg-muted ${iconCls}`}
                >
                  <Icon className="h-5 w-5" />
                </div>

                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium">
                    {item.type === "web" && item.url ? (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        className="hover:underline"
                      >
                        {item.title}
                      </a>
                    ) : (
                      item.title
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                    {getRefLabel(item)}
                    {item.type === "web" && item.engine && (
                      <span className="ml-1 opacity-60">({item.engine})</span>
                    )}
                  </span>

                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground hover:text-destructive"
                    onClick={() => onRemoveRefItem(item.id)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
