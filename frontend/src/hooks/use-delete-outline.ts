"use client";

import { useState, useCallback } from "react";
import { delete_document_outline } from "@/lib/api/consult";
import { toast } from "sonner";

export function useDeleteOutline(onSuccess?: () => void) {
  const [deletingTaskId, setDeletingTaskId] = useState<number | null>(null);

  const handleDeleteTask = useCallback(
    async (outlineId: number) => {
      if (!confirm("确定要删除这篇文章吗？此操作不可撤销。")) return;
      setDeletingTaskId(outlineId);
      try {
        await delete_document_outline(outlineId);
        toast.success("文章已删除");
        onSuccess?.();
      } catch {
        toast.error("删除失败");
      } finally {
        setDeletingTaskId(null);
      }
    },
    [onSuccess]
  );

  return { deletingTaskId, handleDeleteTask };
}
