"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { useRouter } from "next/navigation";
import { Mic, BookOpen, Globe, Search, RotateCcw, Upload, Loader2 } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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
  list_uploaded_files,
  delete_uploaded_file,
  uploads_recording,
  convert_to_word,
  get_task_status,
  getUserFavorites,
  favoriteSearchResult,
} from "@/lib/api/consult";

// ==================== Types ====================

interface FileRecord {
  key: number;
  id: number;
  original_name: string;
  is_transcribed: number;
  file_type: string;
  size_bytes: number;
  updated_at: string;
  filename?: string;
  transcribed_filename?: string;
  task_id?: string;
  task_status?: string;
}

const TASK_STATUS_LABELS: Record<string, string> = {
  pending: "等待中",
  processing: "处理中",
  completed: "已完成",
  failed: "失败",
};

const TASK_STATUS_COLORS: Record<string, string> = {
  pending: "bg-yellow-100 text-yellow-800",
  processing: "bg-blue-100 text-blue-800",
  completed: "bg-green-100 text-green-800",
  failed: "bg-red-100 text-red-800",
};

interface FavItem {
  id?: number;
  url: string;
  title: string;
  content: string;
  engine: string;
  created_at?: string;
}

// ==================== Helpers ====================

function formatDate(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}.${pad(d.getMonth() + 1)}.${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function formatSize(bytes: number): string {
  return `${Math.round(bytes / 1024)} KB`;
}

// ==================== Component ====================

export default function RecordPage() {
  const { user } = useAuth();
  const router = useRouter();
  const username = user?.username ?? "";

  // Tab state
  const [activeTab, setActiveTab] = useState("audio");

  // File list state
  const [data, setData] = useState<FileRecord[]>([]);
  const [totalItems, setTotalItems] = useState(0);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 10;

  // Upload state
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Transcribe state
  const [transcribingKeys, setTranscribingKeys] = useState<Set<number>>(new Set());
  const [taskStatuses, setTaskStatuses] = useState<Record<number, string>>({});

  // Delete state
  const [deleteTarget, setDeleteTarget] = useState<FileRecord | null>(null);
  const [deleting, setDeleting] = useState(false);

  // Favorites state
  const [favData, setFavData] = useState<FavItem[]>([]);
  const [favLoading, setFavLoading] = useState(false);
  const [favoriteUrls, setFavoriteUrls] = useState<Set<string>>(new Set());
  const [favPage, setFavPage] = useState(1);
  const favPageSize = 10;

  // ==================== Fetch Files ====================

  const fetchFiles = useCallback(async () => {
    setLoading(true);
    try {
      const fileType =
        activeTab === "audio" ? "audio" : "docx,pdf,txt";
      const params: Record<string, unknown> = {
        username,
        p: page,
        ps: pageSize,
        file_type: fileType,
      };
      const res = await list_uploaded_files(params);
      const body = res as Record<string, unknown>;
      if (body?.success) {
        const total =
          (body.total as number) ?? (body.total_items as number) ?? 0;
        setTotalItems(total);
        let items: FileRecord[] = (
          Array.isArray(body.files) ? body.files : []
        ).map((f: Record<string, unknown>, idx: number) => ({
          key: (f.id as number) ?? idx,
          id: f.id as number,
          original_name: (f.original_name as string) || "未命名",
          is_transcribed: f.is_transcribed as number,
          file_type: (f.file_type as string) || "",
          size_bytes: (f.size_bytes as number) || 0,
          updated_at: (f.updated_at as string) || "",
          filename: f.filename as string | undefined,
          transcribed_filename: f.transcribed_filename as string | undefined,
          task_id: f.task_id as string | undefined,
          task_status: f.task_status as string | undefined,
        }));

        // Client-side filters
        if (keyword.trim()) {
          const kw = keyword.toLowerCase();
          items = items.filter((item) =>
            item.original_name.toLowerCase().includes(kw)
          );
        }
        if (dateFrom) {
          const from = new Date(dateFrom);
          items = items.filter((item) => new Date(item.updated_at) >= from);
        }
        if (dateTo) {
          const to = new Date(dateTo);
          to.setHours(23, 59, 59, 999);
          items = items.filter((item) => new Date(item.updated_at) <= to);
        }
        if (statusFilter !== "all") {
          items = items.filter((item) => {
            if (statusFilter === "completed") return item.is_transcribed === 1;
            if (statusFilter === "pending") return item.task_status === "pending" || (!item.task_status && item.is_transcribed === 0);
            if (statusFilter === "processing") return item.task_status === "processing";
            if (statusFilter === "failed") return item.task_status === "failed";
            return true;
          });
        }

        setData(items);
      } else {
        setData([]);
        setTotalItems(0);
      }
    } finally {
      setLoading(false);
    }
  }, [activeTab, username, page, pageSize, keyword, statusFilter, dateFrom, dateTo]);

  useEffect(() => {
    if (activeTab !== "favorites") {
      fetchFiles();
    }
  }, [activeTab, page, fetchFiles]);

  // ==================== Upload ====================

  const handleUpload = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file || !username) return;

      const allowedTypes = [
        "audio/mpeg", "audio/mp4", "audio/x-m4a",
        "video/x-matroska", "audio/x-matroska",
      ];
      if (!allowedTypes.includes(file.type)) {
        toast.error("仅支持 mp3/mp4/m4a/mkv 格式的音频文件");
        return;
      }
      if (file.size > 300 * 1024 * 1024) {
        toast.error("文件大小不能超过 300MB");
        return;
      }

      setUploading(true);
      try {
        const res = await uploads_recording(file, username);
        const body = res as Record<string, unknown>;
        if (body?.success) {
          toast.success("上传成功，可点击转写按钮开始转写");
          fetchFiles();
        } else {
          toast.error((body?.message as string) || "上传失败");
        }
      } catch {
        toast.error("上传失败");
      } finally {
        setUploading(false);
        if (fileInputRef.current) fileInputRef.current.value = "";
      }
    },
    [username, fetchFiles]
  );

  // ==================== Transcribe ====================

  const handleTranscribe = useCallback(
    async (item: FileRecord) => {
      const filename =
        item.transcribed_filename || item.filename || item.original_name;
      if (!filename) {
        toast.error("缺少文件名，无法转写");
        return;
      }
      setTranscribingKeys((prev) => new Set(prev).add(item.id));
      try {
        const res = await convert_to_word(filename);
        const body = res as Record<string, unknown>;
        if (body?.success) {
          toast.success("转写任务已提交");
          const taskId = body.task_id as string | undefined;
          if (taskId) {
            setTaskStatuses((prev) => ({ ...prev, [item.id]: "pending" }));
          }
          // Refresh to get updated task_id
          fetchFiles();
        } else {
          toast.error((body?.message as string) || "转写失败");
          setTranscribingKeys((prev) => {
            const next = new Set(prev);
            next.delete(item.id);
            return next;
          });
        }
      } catch {
        toast.error("转写请求失败");
        setTranscribingKeys((prev) => {
          const next = new Set(prev);
          next.delete(item.id);
          return next;
        });
      }
    },
    [fetchFiles]
  );

  // ==================== Task Status Polling ====================

  useEffect(() => {
    if (activeTab !== "audio") return;

    // Collect all item IDs that have a task_id and are in pending/processing state
    const activeItems = data.filter((item) => {
      const status = taskStatuses[item.id] ?? item.task_status;
      return item.task_id && (!status || status === "pending" || status === "processing");
    });

    if (activeItems.length === 0) return;

    const interval = setInterval(async () => {
      let changed = false;
      const newStatuses = { ...taskStatuses };

      for (const item of activeItems) {
        if (!item.task_id) continue;
        try {
          const res = await get_task_status(item.task_id);
          if (res?.success && res.status) {
            newStatuses[item.id] = res.status;
            if (res.status !== taskStatuses[item.id]) {
              changed = true;
            }
            // Remove from transcribingKeys if completed or failed
            if (res.status === "completed" || res.status === "failed") {
              setTranscribingKeys((prev) => {
                const next = new Set(prev);
                next.delete(item.id);
                return next;
              });
            }
          }
        } catch {
          // Silently continue polling
        }
      }

      if (changed) {
        setTaskStatuses({ ...newStatuses });
        // Refresh file list to get updated is_transcribed status
        if (Object.values(newStatuses).some((s) => s === "completed")) {
          fetchFiles();
        }
      }
    }, 5000);

    return () => clearInterval(interval);
  }, [activeTab, data, taskStatuses, fetchFiles]);

  // ==================== Delete ====================

  const handleDelete = useCallback(async () => {
    if (!deleteTarget?.filename) {
      toast.error("缺少文件名，无法删除");
      return;
    }
    setDeleting(true);
    try {
      const res = await delete_uploaded_file(deleteTarget.filename);
      if (res) {
        toast.success("删除成功");
        setDeleteTarget(null);
        fetchFiles();
      } else {
        toast.error("删除失败");
      }
    } catch {
      toast.error("删除失败");
    } finally {
      setDeleting(false);
    }
  }, [deleteTarget, fetchFiles]);

  // ==================== Favorites ====================

  const fetchFavorites = useCallback(async () => {
    if (!username) return;
    setFavLoading(true);
    try {
      const resp = await getUserFavorites(username);
      const body = resp as Record<string, unknown>;
      if (body?.success && Array.isArray(body.favorites)) {
        const items = body.favorites as FavItem[];
        setFavData(items);
        setFavoriteUrls(new Set(items.map((f) => f.url)));
      } else {
        setFavData([]);
      }
    } finally {
      setFavLoading(false);
    }
  }, [username]);

  useEffect(() => {
    if (activeTab === "favorites") {
      fetchFavorites();
    }
  }, [activeTab, fetchFavorites]);

  const handleFavToggle = useCallback(
    async (item: FavItem) => {
      if (!username || !item.url) return;
      try {
        const resp = await favoriteSearchResult(
          username,
          item.url,
          item.title,
          item.content,
          item.engine
        );
        const body = resp as Record<string, unknown> | null;
        if (body?.success) {
          const wasFav = favoriteUrls.has(item.url);
          setFavoriteUrls((prev) => {
            const next = new Set(prev);
            if (wasFav) next.delete(item.url);
            else next.add(item.url);
            return next;
          });
          if (wasFav) {
            setFavData((prev) => prev.filter((f) => f.url !== item.url));
          }
          toast.success(
            (body.message as string) || (wasFav ? "已取消收藏" : "已收藏")
          );
        }
      } catch {
        toast.error("操作失败");
      }
    },
    [favoriteUrls, username]
  );

  // ==================== Pagination ====================

  const handleSearch = useCallback(() => {
    setPage(1);
    fetchFiles();
  }, [fetchFiles]);

  const handleReset = useCallback(() => {
    setKeyword("");
    setStatusFilter("all");
    setDateFrom("");
    setDateTo("");
    setPage(1);
  }, []);

  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));

  // Favorites pagination
  const favTotalPages = Math.max(1, Math.ceil(favData.length / favPageSize));
  const favPageItems = favData.slice(
    (favPage - 1) * favPageSize,
    favPage * favPageSize
  );

  const renderPagination = (
    currentPage: number,
    total: number,
    onPageChange: (p: number) => void
  ) => {
    const windowSize = 5;
    let start = Math.max(1, currentPage - Math.floor(windowSize / 2));
    const end = Math.min(total, start + windowSize - 1);
    start = Math.max(1, end - windowSize + 1);
    const pages: number[] = [];
    for (let n = start; n <= end; n++) pages.push(n);

    return (
      <div className="flex items-center justify-center gap-1">
        <Button
          variant="outline"
          size="sm"
          disabled={currentPage === 1}
          onClick={() => onPageChange(currentPage - 1)}
        >
          上一页
        </Button>
        {pages.map((n) => (
          <Button
            key={n}
            variant={currentPage === n ? "default" : "outline"}
            size="sm"
            onClick={() => onPageChange(n)}
            className="h-8 w-8 p-0"
          >
            {n}
          </Button>
        ))}
        <Button
          variant="outline"
          size="sm"
          disabled={currentPage >= total}
          onClick={() => onPageChange(currentPage + 1)}
        >
          下一页
        </Button>
      </div>
    );
  };

  const renderFileTable = () => (
    <div>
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
        <Select value={statusFilter} onValueChange={setStatusFilter}>
          <SelectTrigger className="w-32">
            <SelectValue placeholder="转写状态" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部</SelectItem>
            <SelectItem value="completed">已完成</SelectItem>
            <SelectItem value="pending">等待中</SelectItem>
            <SelectItem value="processing">处理中</SelectItem>
            <SelectItem value="failed">失败</SelectItem>
          </SelectContent>
        </Select>
        <Input
          type="date"
          value={dateFrom}
          onChange={(e) => setDateFrom(e.target.value)}
          className="w-36"
          placeholder="开始日期"
        />
        <span className="text-muted-foreground">-</span>
        <Input
          type="date"
          value={dateTo}
          onChange={(e) => setDateTo(e.target.value)}
          className="w-36"
          placeholder="结束日期"
        />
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
              <th className="px-4 py-3">文件名</th>
              <th className="w-20 px-4 py-3">类型</th>
              <th className="w-24 px-4 py-3">大小</th>
              {activeTab === "audio" && (
                <th className="w-20 px-4 py-3">状态</th>
              )}
              <th className="w-44 px-4 py-3">修改时间</th>
              <th className="w-40 px-4 py-3 text-center">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {loading ? (
              Array.from({ length: 5 }).map((_, i) => (
                <tr key={i}>
                  <td colSpan={activeTab === "audio" ? 7 : 6} className="px-4 py-3">
                    <div className="h-8 w-full animate-pulse rounded bg-muted" />
                  </td>
                </tr>
              ))
            ) : data.length === 0 ? (
              <tr>
                <td colSpan={activeTab === "audio" ? 7 : 6} className="px-4 py-12 text-center text-muted-foreground">
                  暂无数据
                </td>
              </tr>
            ) : (
              data.map((item, idx) => (
                <tr key={item.key} className="transition-colors hover:bg-muted/30">
                  <td className="px-4 py-3 text-sm text-muted-foreground">
                    {(page - 1) * pageSize + idx + 1}
                  </td>
                  <td className="max-w-48 truncate px-4 py-3 text-sm font-medium">
                    {item.original_name}
                  </td>
                  <td className="px-4 py-3 text-sm text-muted-foreground">
                    {item.file_type}
                  </td>
                  <td className="px-4 py-3 text-sm text-muted-foreground">
                    {formatSize(item.size_bytes)}
                  </td>
                  {activeTab === "audio" && (
                    <td className="px-4 py-3">
                      {(() => {
                        const ts = taskStatuses[item.id] ?? item.task_status;
                        if (item.is_transcribed === 1 || ts === "completed") {
                          return (
                            <span className="inline-block rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800">
                              已完成
                            </span>
                          );
                        }
                        if (ts && TASK_STATUS_COLORS[ts]) {
                          return (
                            <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${TASK_STATUS_COLORS[ts]}`}>
                              {TASK_STATUS_LABELS[ts] || ts}
                            </span>
                          );
                        }
                        return (
                          <span className="inline-block rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-800">
                            未转写
                          </span>
                        );
                      })()}
                    </td>
                  )}
                  <td className="px-4 py-3 text-sm text-muted-foreground">
                    {formatDate(item.updated_at)}
                  </td>
                  <td className="px-4 py-3 text-center">
                    <div className="flex items-center justify-center gap-2">
                      {activeTab === "audio" && item.is_transcribed === 1 && item.transcribed_filename && (
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto p-0"
                          onClick={() => {
                            const name = item.transcribed_filename || item.filename || item.original_name;
                            router.push(`/consult/record/preview?file=${encodeURIComponent(name)}`);
                          }}
                        >
                          查看
                        </Button>
                      )}
                      {activeTab === "audio" && item.is_transcribed === 0 && (
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto p-0"
                          disabled={transcribingKeys.has(item.id)}
                          onClick={() => handleTranscribe(item)}
                        >
                          {transcribingKeys.has(item.id) ? "提交中..." : "转写"}
                        </Button>
                      )}
                      <Button
                        variant="link"
                        size="sm"
                        className="h-auto p-0 text-red-500"
                        onClick={() => setDeleteTarget(item)}
                      >
                        删除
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
        <div className="mt-4">
          {renderPagination(page, totalPages, setPage)}
        </div>
      )}

      {/* Delete Dialog */}
      <Dialog
        open={!!deleteTarget}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认删除</DialogTitle>
            <DialogDescription>
              确定要删除文件{" "}
              <strong>&ldquo;{deleteTarget?.original_name || deleteTarget?.filename}&rdquo;</strong>{" "}
              吗？
              <br />
              删除后可在回收站找回
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>
              取消
            </Button>
            <Button
              variant="destructive"
              onClick={handleDelete}
              disabled={deleting}
            >
              {deleting ? "删除中..." : "删除"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );

  const renderFavoritesTab = () => (
    <div>
      {favLoading ? (
        <div className="space-y-3 py-8">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-24 w-full animate-pulse rounded-lg bg-muted" />
          ))}
        </div>
      ) : favPageItems.length === 0 ? (
        <div className="py-16 text-center text-muted-foreground">暂无收藏</div>
      ) : (
        <div className="space-y-4">
          {favPageItems.map((item, idx) => (
            <div
              key={item.id || idx}
              className="rounded-lg border bg-card p-4 transition-colors hover:bg-muted/30"
            >
              {item.url && (
                <p className="mb-1 text-xs text-muted-foreground break-all">
                  {item.url}
                </p>
              )}
              <h3 className="mb-1 text-base font-medium">
                {item.url ? (
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-blue-600 hover:underline dark:text-blue-400"
                  >
                    {item.title || item.url}
                  </a>
                ) : (
                  item.title || "无标题"
                )}
              </h3>
              {item.created_at && (
                <p className="mb-1 text-xs text-muted-foreground">
                  收藏时间：{formatDate(item.created_at)}
                </p>
              )}
              {item.content && (
                <p className="mb-2 text-sm text-muted-foreground line-clamp-3">
                  {item.content}
                </p>
              )}
              <div className="flex items-center justify-between">
                <span className="text-xs text-muted-foreground">
                  {item.engine}
                </span>
                <button
                  onClick={() => handleFavToggle(item)}
                  className={`text-lg ${
                    favoriteUrls.has(item.url)
                      ? "text-yellow-500"
                      : "text-gray-300 hover:text-yellow-500"
                  }`}
                  title={favoriteUrls.has(item.url) ? "取消收藏" : "收藏"}
                >
                  ★
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Favorites Pagination */}
      {favData.length > favPageSize && (
        <div className="mt-4">
          {renderPagination(favPage, favTotalPages, setFavPage)}
        </div>
      )}
    </div>
  );

  return (
    <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
      <div className="mx-auto w-full max-w-5xl">
        <h1 className="mb-6 text-2xl font-bold">个人资料库</h1>
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <div className="mb-6 flex items-center justify-between">
            <TabsList>
              <TabsTrigger value="audio">
                <Mic className="mr-1.5 h-4 w-4" />
                录音转写
              </TabsTrigger>
              <TabsTrigger value="knowledge">
                <BookOpen className="mr-1.5 h-4 w-4" />
                知识库
              </TabsTrigger>
              <TabsTrigger value="favorites">
                <Globe className="mr-1.5 h-4 w-4" />
                网页收藏
              </TabsTrigger>
            </TabsList>
            {activeTab === "audio" && (
              <div className="flex items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="audio/mpeg,audio/mp4,audio/x-m4a,video/x-matroska,audio/x-matroska"
                  className="hidden"
                  onChange={handleUpload}
                />
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={uploading}
                >
                  {uploading ? (
                    <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Upload className="mr-1.5 h-3.5 w-3.5" />
                  )}
                  {uploading ? "上传中..." : "上传音频文件"}
                </Button>
              </div>
            )}
          </div>
          <TabsContent value="audio">{renderFileTable()}</TabsContent>
          <TabsContent value="knowledge">{renderFileTable()}</TabsContent>
          <TabsContent value="favorites">{renderFavoritesTab()}</TabsContent>
        </Tabs>
      </div>
    </div>
  );
}
