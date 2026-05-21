"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import {
  get_user_projects,
  get_user_memberships,
  delete_project,
} from "@/lib/api/consult";

// ==================== Types ====================

interface ProjectItem {
  project_id?: number;
  id?: number;
  name: string;
  status: number;
  created_at: string;
  updated_at: string;
  created_by?: string;
  dify_dataset_id?: string;
  [key: string]: unknown;
}

// ==================== Helpers ====================

function formatDate(dateStr: string): string {
  if (!dateStr) return "-";
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return dateStr;
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch {
    return dateStr;
  }
}

function getStatusInfo(status: number): { text: string; variant: "default" | "secondary" | "destructive" | "outline" } {
  switch (status) {
    case 1: return { text: "已创建", variant: "secondary" };
    case 2: return { text: "进行中", variant: "default" };
    case 3: return { text: "已完成", variant: "outline" };
    default: return { text: "未知", variant: "outline" };
  }
}

// ==================== Component ====================

export default function ProjectListPage() {
  const { user } = useAuth();
  const username = user?.username ?? "";
  const router = useRouter();

  // List state
  const [activeTab, setActiveTab] = useState<"joined" | "created">("joined");
  const [tableData, setTableData] = useState<ProjectItem[]>([]);
  const [projectQuery, setProjectQuery] = useState("");
  const [phaseFilters, setPhaseFilters] = useState<Set<string>>(new Set(["all"]));
  const [deletingIds, setDeletingIds] = useState<Set<string | number>>(new Set());
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  // Delete dialog
  const [deleteTarget, setDeleteTarget] = useState<ProjectItem | null>(null);

  // ==================== Fetch Project List ====================

  const fetchList = useCallback(async () => {
    if (!username) return;
    try {
      if (activeTab === "created") {
        const res = await get_user_projects(username);
        const body = res as Record<string, unknown> | null;
        setTableData((Array.isArray(body?.projects) ? body.projects : []) as ProjectItem[]);
      } else {
        const res = await get_user_memberships(username);
        const body = res as Record<string, unknown>;
        setTableData((Array.isArray(body?.memberships) ? body.memberships : []) as ProjectItem[]);
      }
    } catch {
      setTableData([]);
    }
  }, [activeTab, username]);

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  // Reset page when tab or filters change
  useEffect(() => {
    setPage(1);
  }, [activeTab, projectQuery, phaseFilters]);

  // ==================== Actions ====================

  const handleOpen = (record: ProjectItem) => {
    const projectId = record?.project_id || record?.id;
    if (!projectId) {
      toast.error("项目ID不存在");
      return;
    }
    const datasetId = record?.dify_dataset_id;
    let url = `/consult/project?project_id=${projectId}`;
    if (datasetId) url += `&dataset_id=${datasetId}`;
    router.push(url);
  };

  const handleDelete = useCallback(
    async (record: ProjectItem) => {
      const projectId = record?.project_id || record?.id;
      if (!projectId) return;
      setDeletingIds((prev) => new Set(prev).add(projectId));
      try {
        const res = await delete_project(projectId);
        if (res) {
          toast.success("删除成功");
          setDeleteTarget(null);
          fetchList();
        } else {
          toast.error("删除失败");
        }
      } catch {
        toast.error("删除失败");
      } finally {
        setDeletingIds((prev) => {
          const next = new Set(prev);
          next.delete(projectId);
          return next;
        });
      }
    },
    [fetchList]
  );

  // ==================== Filtering ====================

  const filteredData = tableData.filter((item) => {
    if (projectQuery) {
      const name = item?.name || "";
      if (!name.toLowerCase().includes(projectQuery.toLowerCase())) return false;
    }
    if (phaseFilters.size > 0 && !phaseFilters.has("all")) {
      const statusMap: Record<string, number> = { pre: 1, in: 2, post: 3 };
      const selectedStatuses = Array.from(phaseFilters)
        .map((p) => statusMap[p])
        .filter((s) => s !== undefined);
      if (selectedStatuses.length > 0 && !selectedStatuses.includes(item.status)) return false;
    }
    return true;
  });

  // ---- Pagination ----
  const totalFiltered = filteredData.length;
  const totalPages = Math.max(1, Math.ceil(totalFiltered / pageSize));
  const safePage = Math.min(page, totalPages);
  const paginatedData = filteredData.slice((safePage - 1) * pageSize, safePage * pageSize);

  const togglePhase = (phase: string) => {
    setPhaseFilters((prev) => {
      const next = new Set(prev);
      if (phase === "all") {
        if (next.has("all")) return next;
        return new Set(["all"]);
      }
      next.delete("all");
      if (next.has(phase)) {
        next.delete(phase);
      } else {
        next.add(phase);
      }
      if (next.size === 0) return new Set(["all"]);
      return next;
    });
  };

  // ==================== List View ====================

  return (
    <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
      <div className="mx-auto w-full max-w-5xl">
        <h1 className="mb-6 text-2xl font-bold">项目列表</h1>

        {/* Tab switcher */}
        <div className="mb-4 inline-flex rounded-lg bg-muted p-1">
          <button
            onClick={() => setActiveTab("joined")}
            className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
              activeTab === "joined"
                ? "bg-background shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            我参与的项目
          </button>
          <button
            onClick={() => setActiveTab("created")}
            className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
              activeTab === "created"
                ? "bg-background shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            我创建的项目
          </button>
        </div>

        {/* Filters */}
        <div className="mb-4 flex flex-wrap items-center gap-4">
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted-foreground">项目状态：</span>
            {[
              { key: "all", label: "全部项目" },
              { key: "pre", label: "已创建" },
              { key: "in", label: "进行中" },
              { key: "post", label: "已完成" },
            ].map(({ key, label }) => (
              <label key={key} className="flex items-center gap-1 text-sm">
                <input
                  type="checkbox"
                  checked={phaseFilters.has(key)}
                  onChange={() => togglePhase(key)}
                  className="h-3.5 w-3.5"
                />
                {label}
              </label>
            ))}
          </div>
          <div className="relative" style={{ minWidth: 240 }}>
            <Search className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <Input
              placeholder="搜索项目名称..."
              value={projectQuery}
              onChange={(e) => setProjectQuery(e.target.value)}
              className="pl-8"
            />
          </div>
        </div>

        {/* Table */}
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b bg-muted/50 text-left text-xs font-medium text-muted-foreground">
                    <th className="w-16 px-4 py-3">序号</th>
                    <th className="px-4 py-3">项目名称</th>
                    <th className="w-24 px-4 py-3">状态</th>
                    <th className="w-44 px-4 py-3">创建时间</th>
                    <th className="w-44 px-4 py-3">更新时间</th>
                    <th className="w-40 px-4 py-3 text-center">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {paginatedData.length === 0 ? (
                    <tr>
                      <td
                        colSpan={6}
                        className="px-4 py-12 text-center text-muted-foreground"
                      >
                        暂无数据
                      </td>
                    </tr>
                  ) : (
                    paginatedData.map((item, idx) => {
                      const { text, variant } = getStatusInfo(item.status);
                      const projectId = item?.project_id || item?.id;
                      const globalIndex = (safePage - 1) * pageSize + idx;
                      return (
                        <tr key={projectId ?? idx} className="text-sm transition-colors hover:bg-muted/30">
                          <td className="px-4 py-3 text-muted-foreground">
                            {globalIndex + 1}
                          </td>
                          <td className="max-w-48 truncate px-4 py-3 font-medium">
                            {item.name}
                          </td>
                          <td className="px-4 py-3">
                            <Badge variant={variant}>{text}</Badge>
                          </td>
                          <td className="px-4 py-3 text-muted-foreground">
                            {formatDate(item.created_at)}
                          </td>
                          <td className="px-4 py-3 text-muted-foreground">
                            {formatDate(item.updated_at)}
                          </td>
                          <td className="px-4 py-3 text-center">
                            <div className="flex items-center justify-center gap-2">
                              <Button
                                variant="link"
                                size="sm"
                                className="h-auto p-0"
                                onClick={() => handleOpen(item)}
                              >
                                打开项目
                              </Button>
                              {activeTab === "created" && (
                                <Button
                                  variant="link"
                                  size="sm"
                                  className="h-auto p-0 text-red-500"
                                  disabled={deletingIds.has(projectId ?? "")}
                                  onClick={() => setDeleteTarget(item)}
                                >
                                  删除
                                </Button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>

        {/* Pagination Controls */}
        {totalFiltered > 0 && (
          <div className="mt-4 flex items-center justify-between text-sm">
            <div className="text-muted-foreground">
              共 {totalFiltered} 条，第 {safePage}/{totalPages} 页
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                上一页
              </Button>
              {/* Page number buttons */}
              <div className="flex items-center gap-1">
                {Array.from({ length: totalPages }, (_, i) => i + 1)
                  .filter((p) => {
                    // Show first, last, and pages around current
                    if (totalPages <= 7) return true;
                    if (p === 1 || p === totalPages) return true;
                    if (Math.abs(p - safePage) <= 1) return true;
                    return false;
                  })
                  .map((p, i, arr) => {
                    const showEllipsis = i > 0 && p - arr[i - 1] > 1;
                    return (
                      <span key={p} className="flex items-center">
                        {showEllipsis && (
                          <span className="px-1 text-muted-foreground">...</span>
                        )}
                        <Button
                          variant={p === safePage ? "default" : "outline"}
                          size="sm"
                          className="h-8 w-8 p-0"
                          onClick={() => setPage(p)}
                        >
                          {p}
                        </Button>
                      </span>
                    );
                  })}
              </div>
              <Button
                variant="outline"
                size="sm"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                下一页
              </Button>
              <Select
                value={String(pageSize)}
                onValueChange={(v) => { setPageSize(Number(v)); setPage(1); }}
              >
                <SelectTrigger className="h-8 w-24 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {[10, 20, 50].map((sz) => (
                    <SelectItem key={sz} value={String(sz)}>
                      {sz} 条/页
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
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
                确定要删除项目
                <strong>&ldquo;{deleteTarget?.name}&rdquo;</strong>吗？此操作不可恢复。
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button variant="outline" onClick={() => setDeleteTarget(null)}>
                取消
              </Button>
              <Button variant="destructive" onClick={() => deleteTarget && handleDelete(deleteTarget)}>
                确定删除
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </div>
  );
}
