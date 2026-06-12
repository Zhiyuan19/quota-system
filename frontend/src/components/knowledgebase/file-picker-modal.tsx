"use client";

import { useState, useCallback, useEffect } from "react";
import { Loader2, ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { list_uploaded_files } from "@/lib/api/consult";
import { useAuthStore } from "@/stores/auth-store";
import { toast } from "sonner";

interface FileTreeNode {
  key: string;
  label: string;
  fileId?: number;
  children?: FileTreeNode[];
}

interface FilePickerModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (fileIds: number[]) => Promise<void>;
  title?: string;
  confirmText?: string;
}

export function FilePickerModal({
  open,
  onOpenChange,
  onSubmit,
  title = "选择文件",
  confirmText = "确认",
}: FilePickerModalProps) {
  const username = useAuthStore((s) => s.user?.username);
  const [fileTree, setFileTree] = useState<FileTreeNode[]>([]);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const fetchFiles = useCallback(async () => {
    if (!open) return;
    setLoading(true);
    setChecked(new Set());
    setExpanded(new Set());
    try {
      const res = await list_uploaded_files({ uploader: username, all: 1 });
      const allFiles = Array.isArray((res as Record<string, unknown>)?.files)
        ? (res as Record<string, unknown>).files as Record<string, unknown>[]
        : Array.isArray((res as Record<string, unknown>)?.items)
          ? (res as Record<string, unknown>).items as Record<string, unknown>[]
          : [];
      const audioFiles = allFiles.filter((f) => f.file_type === "audio");
      const knowledgeFiles = allFiles.filter((f) => f.file_type !== "audio");
      setFileTree([
        {
          key: "audio-group",
          label: "录音转写文件",
          children: audioFiles.map((f) => ({
            key: `file-${f.id || f.file_id}`,
            label: (f.original_name || f.filename || "未知文件") as string,
            fileId: (f.id || f.file_id) as number,
          })),
        },
        {
          key: "knowledge-group",
          label: "知识库文件",
          children: knowledgeFiles.map((f) => ({
            key: `file-${f.id || f.file_id}`,
            label: (f.original_name || f.filename || "未知文件") as string,
            fileId: (f.id || f.file_id) as number,
          })),
        },
      ]);
    } catch {
      toast.error("获取文件列表失败");
    } finally {
      setLoading(false);
    }
  }, [open, username]);

  useEffect(() => {
    fetchFiles();
  }, [fetchFiles]);

  const handleToggleExpand = (key: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const handleToggleCheck = (key: string) => {
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const handleSubmit = async () => {
    if (checked.size === 0) {
      toast.warning("请选择文件");
      return;
    }
    setSubmitting(true);
    try {
      const fileIds: number[] = [];
      for (const key of Array.from(checked)) {
        const match = key.match(/^file-(.+)$/);
        if (match) {
          const id = parseInt(match[1], 10);
          if (!isNaN(id)) fileIds.push(id);
        }
      }
      if (fileIds.length === 0) {
        toast.warning("未识别到有效文件ID");
        return;
      }
      await onSubmit(fileIds);
      onOpenChange(false);
    } catch {
      toast.error("操作失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <div>
          {loading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          ) : (
            <div className="max-h-[400px] overflow-y-auto">
              {fileTree.map((group) => {
                const isExpanded = expanded.has(group.key);
                return (
                  <div key={group.key}>
                    <div className="flex items-center gap-2 rounded-md px-2 py-2 hover:bg-muted/50">
                      <button
                        onClick={() => handleToggleExpand(group.key)}
                        className="flex items-center gap-1.5 flex-1 text-left text-sm font-medium"
                      >
                        {isExpanded ? (
                          <ChevronDown className="h-4 w-4 text-muted-foreground" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-muted-foreground" />
                        )}
                        {group.label}
                      </button>
                      <span className="text-xs text-muted-foreground">
                        {group.children?.length || 0} 个文件
                      </span>
                    </div>
                    {isExpanded && group.children && (
                      <div className="ml-6 space-y-0.5">
                        {group.children.length === 0 ? (
                          <p className="py-2 text-xs text-muted-foreground">暂无文件</p>
                        ) : (
                          group.children.map((child) => (
                            <label
                              key={child.key}
                              className="flex items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-muted/50 cursor-pointer"
                            >
                              <input
                                type="checkbox"
                                checked={checked.has(child.key)}
                                onChange={() => handleToggleCheck(child.key)}
                                className="h-3.5 w-3.5"
                              />
                              <span className="break-all">{child.label}</span>
                            </label>
                          ))
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {checked.size > 0 && (
            <p className="mt-3 text-sm text-muted-foreground">
              已选择 {checked.size} 个文件
            </p>
          )}
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => {
              onOpenChange(false);
              setChecked(new Set());
            }}
          >
            取消
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={submitting || checked.size === 0}
          >
            {submitting ? `${confirmText}中...` : confirmText}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
