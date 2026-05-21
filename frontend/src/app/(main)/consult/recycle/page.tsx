"use client";

import { useEffect, useState, useCallback } from "react";
import { Search, RotateCcw } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import {
  list_recycle_bin_files,
  restore_file,
  permanently_delete_file,
} from "@/lib/api/consult";

// ==================== Types ====================

interface RecycleItem {
  key: number;
  id: number;
  original_name: string;
  size_bytes: number;
  deleted_at: string;
  filename?: string;
}

// ==================== Helpers ====================

function formatDate(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}.${pad(d.getMonth() + 1)}.${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

// ==================== Component ====================

export default function RecyclePage() {
  const { user } = useAuth();
  const username = user?.username ?? "";

  const [data, setData] = useState<RecycleItem[]>([]);
  const [totalItems, setTotalItems] = useState(0);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  // Restore dialog
  const [restoreTarget, setRestoreTarget] = useState<RecycleItem | null>(null);
  const [restoring, setRestoring] = useState(false);

  // Delete dialog
  const [deleteTarget, setDeleteTarget] = useState<RecycleItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  // ==================== Fetch ====================

  const fetchData = useCallback(async () => {
    if (!username) return;
    setLoading(true);
    try {
      const res = await list_recycle_bin_files(username, page, pageSize);
      if (res && res.items && Array.isArray(res.items)) {
        const total = (res.total as number) ?? (res.total_items as number) ?? 0;
        setTotalItems(total);
        let items: RecycleItem[] = (res.items as Record<string, unknown>[]).map(
          (item, idx) => ({
            key: (item.id as number) ?? idx,
            id: item.id as number,
            original_name: (item.original_name as string) || "未命名",
            size_bytes: (item.size_bytes as number) || 0,
            deleted_at: (item.deleted_at as string) || "",
            filename: item.filename as string | undefined,
          })
        );
        if (keyword.trim()) {
          const kw = keyword.toLowerCase();
          items = items.filter((item) =>
            item.original_name.toLowerCase().includes(kw)
          );
        }
        setData(items);
      } else {
        setData([]);
        setTotalItems(0);
      }
    } finally {
      setLoading(false);
    }
  }, [username, page, pageSize, keyword]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // ==================== Restore ====================

  const handleRestore = useCallback(async () => {
    if (!restoreTarget?.id) {
      toast.error("缺少文件ID");
      return;
    }
    setRestoring(true);
    try {
      const res = await restore_file(restoreTarget.id);
      const body = res as Record<string, unknown> | null;
      if (body?.success) {
        toast.success((body.message as string) || "文件已恢复");
        setRestoreTarget(null);
        fetchData();
      } else {
        toast.error("恢复文件失败");
      }
    } catch {
      toast.error("恢复文件失败");
    } finally {
      setRestoring(false);
    }
  }, [restoreTarget, fetchData]);

  // ==================== Permanent Delete ====================

  const handlePermanentlyDelete = useCallback(async () => {
    if (!deleteTarget?.id) {
      toast.error("缺少文件ID");
      return;
    }
    setDeleting(true);
    try {
      const res = await permanently_delete_file(deleteTarget.id);
      const body = res as Record<string, unknown> | null;
      if (body?.success) {
        toast.success((body.message as string) || "文件已永久删除");
        setDeleteTarget(null);
        fetchData();
      } else {
        toast.error("永久删除文件失败");
      }
    } catch {
      toast.error("永久删除文件失败");
    } finally {
      setDeleting(false);
    }
  }, [deleteTarget, fetchData]);

  // ==================== Pagination ====================

  const handleSearch = useCallback(() => {
    setPage(1);
    fetchData();
  }, [fetchData]);

  const handleReset = useCallback(() => {
    setKeyword("");
    setPage(1);
  }, []);

  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));

  const renderPagination = () => {
    const windowSize = 5;
    let start = Math.max(1, page - Math.floor(windowSize / 2));
    const end = Math.min(totalPages, start + windowSize - 1);
    start = Math.max(1, end - windowSize + 1);
    const pages: number[] = [];
    for (let n = start; n <= end; n++) pages.push(n);

    return (
      <div className="flex items-center justify-center gap-1">
        <Button
          variant="outline"
          size="sm"
          disabled={page === 1}
          onClick={() => setPage(page - 1)}
        >
          上一页
        </Button>
        {pages.map((n) => (
          <Button
            key={n}
            variant={page === n ? "default" : "outline"}
            size="sm"
            onClick={() => setPage(n)}
            className="h-8 w-8 p-0"
          >
            {n}
          </Button>
        ))}
        <Button
          variant="outline"
          size="sm"
          disabled={page >= totalPages}
          onClick={() => setPage(page + 1)}
        >
          下一页
        </Button>
        <select
          value={pageSize}
          onChange={(e) => {
            setPageSize(Number(e.target.value));
            setPage(1);
          }}
          className="ml-4 h-8 rounded border px-2 text-sm"
        >
          <option value={10}>10条/页</option>
          <option value={20}>20条/页</option>
          <option value={50}>50条/页</option>
        </select>
      </div>
    );
  };

  // ==================== Render ====================

  return (
    <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
      <div className="mx-auto w-full max-w-5xl">
        <h1 className="mb-6 text-2xl font-bold">回收站</h1>

        {/* Filters */}
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative flex-1" style={{ minWidth: 200, maxWidth: 300 }}>
            <Search className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <Input
              placeholder="搜索文件名..."
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSearch()}
              className="pl-8"
            />
          </div>
          <Button variant="outline" size="sm" onClick={handleSearch}>
            搜索
          </Button>
          <Button variant="ghost" size="sm" onClick={handleReset}>
            <RotateCcw className="mr-1 h-3.5 w-3.5" />
            清空
          </Button>
        </div>

        {/* Table */}
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full">
            <thead>
              <tr className="border-b bg-muted/50 text-left text-xs font-medium text-muted-foreground">
                <th className="w-16 px-4 py-3">序号</th>
                <th className="px-4 py-3">文件名称</th>
                <th className="w-24 px-4 py-3">大小</th>
                <th className="w-44 px-4 py-3">删除时间</th>
                <th className="w-40 px-4 py-3 text-center">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {loading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={i}>
                    <td colSpan={5} className="px-4 py-3">
                      <div className="h-8 w-full animate-pulse rounded bg-muted" />
                    </td>
                  </tr>
                ))
              ) : data.length === 0 ? (
                <tr>
                  <td
                    colSpan={5}
                    className="px-4 py-12 text-center text-muted-foreground"
                  >
                    暂无数据
                  </td>
                </tr>
              ) : (
                data.map((item, idx) => (
                  <tr
                    key={item.key}
                    className="transition-colors hover:bg-muted/30"
                  >
                    <td className="px-4 py-3 text-sm text-muted-foreground">
                      {(page - 1) * pageSize + idx + 1}
                    </td>
                    <td className="max-w-48 truncate px-4 py-3 text-sm font-medium">
                      {item.original_name}
                    </td>
                    <td className="px-4 py-3 text-sm text-muted-foreground">
                      {formatSize(item.size_bytes)}
                    </td>
                    <td className="px-4 py-3 text-sm text-muted-foreground">
                      {formatDate(item.deleted_at)}
                    </td>
                    <td className="px-4 py-3 text-center">
                      <div className="flex items-center justify-center gap-2">
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto p-0"
                          onClick={() => setRestoreTarget(item)}
                        >
                          恢复
                        </Button>
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto p-0 text-red-500"
                          onClick={() => setDeleteTarget(item)}
                        >
                          彻底删除
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalItems > pageSize && (
          <div className="mt-4">{renderPagination()}</div>
        )}

        {/* Restore Dialog */}
        <Dialog
          open={!!restoreTarget}
          onOpenChange={(open) => !open && setRestoreTarget(null)}
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>确认恢复</DialogTitle>
              <DialogDescription>
                确定要恢复文件{" "}
                <strong>
                  &ldquo;{restoreTarget?.original_name}&rdquo;
                </strong>{" "}
                吗？
                <br />
                <span className="text-green-600">
                  恢复后可在&ldquo;我的记录&rdquo;中查看
                </span>
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button variant="outline" onClick={() => setRestoreTarget(null)}>
                取消
              </Button>
              <Button onClick={handleRestore} disabled={restoring}>
                {restoring ? "恢复中..." : "确认恢复"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        {/* Permanent Delete Dialog */}
        <Dialog
          open={!!deleteTarget}
          onOpenChange={(open) => !open && setDeleteTarget(null)}
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>确认永久删除</DialogTitle>
              <DialogDescription>
                确定要永久删除文件{" "}
                <strong>
                  &ldquo;{deleteTarget?.original_name}&rdquo;
                </strong>{" "}
                吗？
                <br />
                <span className="text-red-500">
                  此操作不可撤销，文件将被永久删除
                </span>
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button variant="outline" onClick={() => setDeleteTarget(null)}>
                取消
              </Button>
              <Button
                variant="destructive"
                onClick={handlePermanentlyDelete}
                disabled={deleting}
              >
                {deleting ? "删除中..." : "彻底删除"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </div>
  );
}
