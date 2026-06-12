"use client";

import { useEffect, useState, useCallback, useMemo } from "react";
import { useRouter } from "next/navigation";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  TooltipProvider,
} from "@/components/ui/tooltip";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import { useDeleteOutline } from "@/hooks/use-delete-outline";
import {
  get_user_todos,
  update_todo_member_status,
  get_user_memberships,
  get_project_assignee_sections,
  get_all_assignee_sections,
} from "@/lib/api/consult";

// ==================== Types ====================

interface TodoItem {
  to_do_id: number;
  title: string;
  content: string;
  status?: string;
  end_time?: string | null;
  members?: Array<{ username: string; status: string }>;
  created_by?: string;
  project_id?: number;
  created_at?: string;
  updated_at?: string;
  duration_type?: string;
  [key: string]: unknown;
}

interface TaskSectionItem {
  outline_id?: number;
  id?: number;
  article_title?: string;
  created_by?: string;
  updated_at?: string;
  project_id?: number;
  project_name?: string;
  has_content?: boolean;
  source_type?: "project" | "personal";
  sections?: Array<{ id?: number; title?: string; level?: string; assignee?: string }>;
  [key: string]: unknown;
}

// ==================== Helpers ====================

function formatDate(value?: string | null): string {
  if (!value) return "无限制";
  const d = new Date(value);
  if (isNaN(d.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const STATUS_BADGE_MAP: Record<string, { variant: "default" | "secondary" | "destructive" | "outline"; text: string }> = {
  pending: { variant: "secondary", text: "待处理" },
  in_progress: { variant: "default", text: "进行中" },
  processing: { variant: "default", text: "进行中" },
  completed: { variant: "outline", text: "已完成" },
  done: { variant: "outline", text: "已完成" },
  cancelled: { variant: "outline", text: "已取消" },
  closed: { variant: "outline", text: "已关闭" },
  overdue: { variant: "destructive", text: "超时" },
};

function getStatusBadge(status: string) {
  return STATUS_BADGE_MAP[String(status).toLowerCase()] || { variant: "outline" as const, text: status };
}

// ==================== Component ====================

export default function TasksPage() {
  const { user } = useAuth();
  const username = user?.username ?? "";
  const router = useRouter();

  const [activeTab, setActiveTab] = useState("todo");

  // Todo state
  const [todoData, setTodoData] = useState<TodoItem[]>([]);
  const [todoLoading, setTodoLoading] = useState(false);
  const [todoPage, setTodoPage] = useState(1);
  const [todoTotal, setTodoTotal] = useState(0);
  const todoPageSize = 10;

  // Task state
  const [taskData, setTaskData] = useState<TaskSectionItem[]>([]);
  const [taskLoading, setTaskLoading] = useState(false);
  const [taskPage, setTaskPage] = useState(1);
  const taskPageSize = 10;

  // Detail dialog
  const [detailTodo, setDetailTodo] = useState<TodoItem | null>(null);

  // ==================== Todo helpers ====================

  const getCurrentUserTodoStatus = useCallback(
    (todo: TodoItem): string | null => {
      const members = Array.isArray(todo?.members) ? todo.members : [];
      const mine = members.find((m) => m?.username === username);
      if (mine?.status) return String(mine.status).toLowerCase();
      if (todo?.user_status) return String(todo.user_status).toLowerCase();
      if (todo?.member_status) return String(todo.member_status).toLowerCase();
      if (todo?.status) {
        const s = String(todo.status).toLowerCase();
        if (["pending", "in_progress", "completed", "cancelled"].includes(s)) return s;
      }
      return null;
    },
    [username]
  );

  // ==================== Fetch Todos ====================

  const fetchTodos = useCallback(
    async (p: number = todoPage) => {
      if (!username) return;
      setTodoLoading(true);
      try {
        const res = await get_user_todos(username, { page: p, page_size: todoPageSize });
        const body = res as Record<string, unknown> | null;
        const items = (Array.isArray(body?.items) ? body.items : []) as TodoItem[];
        setTodoData(items);
        setTodoTotal(Number(body?.total ?? items.length ?? 0));
      } catch {
        toast.error("加载待办失败");
      } finally {
        setTodoLoading(false);
      }
    },
    [username, todoPage]
  );

  useEffect(() => {
    if (activeTab === "todo") {
      setTodoPage(1);
      fetchTodos(1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab]);

  // ==================== Fetch Tasks ====================

  const fetchTasks = useCallback(async () => {
    if (!username) return;
    setTaskLoading(true);
    try {
      const membershipsRes = await get_user_memberships(username);
      const membershipsBody = membershipsRes as Record<string, unknown>;
      const memberships = Array.isArray(membershipsBody?.memberships)
        ? membershipsBody.memberships
        : [];
      const projectIds = (memberships as Array<Record<string, unknown>>)
        .map((m) => m?.project_id)
        .filter((id) => id !== undefined && id !== null);
      const sectionsRes = await get_all_assignee_sections(projectIds as Array<string | number>, username);
      const body = sectionsRes as Record<string, unknown>;
      const sections = (Array.isArray(body?.items) ? body.items : []) as TaskSectionItem[];
      setTaskData(sections);
    } catch {
      setTaskData([]);
      toast.error("加载任务列表失败");
    } finally {
      setTaskLoading(false);
    }
  }, [username]);

  useEffect(() => {
    if (activeTab === "task") {
      fetchTasks();
    }
  }, [activeTab, fetchTasks]);

  // ==================== Todo Actions ====================

  const handleTodoConfirm = useCallback(
    async (todo: TodoItem) => {
      try {
        await update_todo_member_status(todo.to_do_id, username, "in_progress");
        toast.success("已确认");
        fetchTodos(todoPage);
      } catch {
        toast.error("操作失败");
      }
    },
    [fetchTodos, todoPage, username]
  );

  const handleTodoComplete = useCallback(
    async (todo: TodoItem) => {
      try {
        const now = new Date();
        const pad = (n: number) => String(n).padStart(2, "0");
        const completedAt = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
        await update_todo_member_status(todo.to_do_id, username, "completed", completedAt);
        toast.success("已完成");
        fetchTodos(todoPage);
      } catch {
        toast.error("操作失败");
      }
    },
    [fetchTodos, todoPage, username]
  );

  const handleTodoCancel = useCallback(
    async (todo: TodoItem) => {
      try {
        await update_todo_member_status(todo.to_do_id, username, "cancelled");
        toast.success("已取消");
        fetchTodos(todoPage);
      } catch {
        toast.error("操作失败");
      }
    },
    [fetchTodos, todoPage, username]
  );

  // ==================== Task Delete ====================

  const { deletingTaskId, handleDeleteTask } = useDeleteOutline(fetchTasks);

  // ==================== Pagination ====================

  const todoTotalPages = Math.max(1, Math.ceil(todoTotal / todoPageSize));
  const pagedTaskSections = useMemo(() => {
    const start = (taskPage - 1) * taskPageSize;
    return taskData.slice(start, start + taskPageSize);
  }, [taskData, taskPage]);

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

  // ==================== Render: Todo Table ====================

  const renderTodoTab = () => (
    <div>
      {todoLoading && todoData.length === 0 ? (
        <div className="space-y-3 py-8">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-12 w-full animate-pulse rounded bg-muted" />
          ))}
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-md border">
            <table className="w-full">
              <thead>
                <tr className="border-b bg-muted/50 text-left text-xs font-medium text-muted-foreground">
                  <th className="w-16 px-4 py-3">序号</th>
                  <th className="px-4 py-3">标题</th>
                  <th className="px-4 py-3">内容</th>
                  <th className="w-28 px-4 py-3">状态</th>
                  <th className="w-44 px-4 py-3">结束时间</th>
                  <th className="w-56 px-4 py-3 text-center">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {todoData.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground">
                      暂无数据
                    </td>
                  </tr>
                ) : (
                  todoData.map((item, idx) => {
                    const userStatus = getCurrentUserTodoStatus(item);
                    const statusKey = String(userStatus || item?.status || "").toLowerCase();
                    const badge = getStatusBadge(statusKey);
                    return (
                      <tr key={item.to_do_id} className="transition-colors hover:bg-muted/30">
                        <td className="px-4 py-3 text-sm text-muted-foreground">
                          {(todoPage - 1) * todoPageSize + idx + 1}
                        </td>
                        <td className="max-w-48 truncate px-4 py-3 text-sm font-medium">
                          {item.title || "-"}
                        </td>
                        <td className="max-w-64 truncate px-4 py-3 text-sm text-muted-foreground">
                          {item.content || "-"}
                        </td>
                        <td className="px-4 py-3">
                          <Badge variant={badge.variant}>{badge.text}</Badge>
                        </td>
                        <td className="px-4 py-3 text-sm text-muted-foreground">
                          {formatDate(item.end_time)}
                        </td>
                        <td className="px-4 py-3 text-center">
                          <div className="flex items-center justify-center gap-2">
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0"
                              onClick={() => setDetailTodo(item)}
                            >
                              详细
                            </Button>
                            {(userStatus === "pending" || userStatus === null) && (
                              <Button
                                variant="link"
                                size="sm"
                                className="h-auto p-0"
                                onClick={() => handleTodoConfirm(item)}
                              >
                                确认
                              </Button>
                            )}
                            {(userStatus === "in_progress" || userStatus === "overdue") && (
                              <>
                                <Button
                                  variant="link"
                                  size="sm"
                                  className="h-auto p-0"
                                  onClick={() => handleTodoComplete(item)}
                                >
                                  完成
                                </Button>
                                <Button
                                  variant="link"
                                  size="sm"
                                  className="h-auto p-0 text-red-500"
                                  onClick={() => handleTodoCancel(item)}
                                >
                                  取消
                                </Button>
                              </>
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
          {todoTotal > todoPageSize && (
            <div className="mt-4">
              {renderPagination(todoPage, todoTotalPages, (p) => {
                setTodoPage(p);
                fetchTodos(p);
              })}
            </div>
          )}
        </>
      )}

      {/* Detail Dialog */}
      <Dialog open={!!detailTodo} onOpenChange={(open) => !open && setDetailTodo(null)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>{detailTodo?.title || "待办详情"}</DialogTitle>
          </DialogHeader>
          <div className="grid grid-cols-3 gap-4 text-sm">
            <div>
              <span className="text-muted-foreground">标题：</span>
              {detailTodo?.title || "-"}
            </div>
            <div>
              <span className="text-muted-foreground">创建人：</span>
              {detailTodo?.created_by || "-"}
            </div>
            <div>
              <span className="text-muted-foreground">项目ID：</span>
              {String(detailTodo?.project_id ?? "-")}
            </div>
            <div>
              <span className="text-muted-foreground">完成时限：</span>
              {detailTodo?.duration_type || "-"}
            </div>
            <div>
              <span className="text-muted-foreground">状态：</span>
              {(() => {
                if (!detailTodo) return "-";
                const s = String(getCurrentUserTodoStatus(detailTodo) || detailTodo.status || "").toLowerCase();
                const b = getStatusBadge(s);
                return <Badge variant={b.variant}>{b.text}</Badge>;
              })()}
            </div>
            <div>
              <span className="text-muted-foreground">创建时间：</span>
              {formatDate(detailTodo?.created_at)}
            </div>
            <div>
              <span className="text-muted-foreground">更新时间：</span>
              {formatDate(detailTodo?.updated_at)}
            </div>
            <div className="col-span-2">
              <span className="text-muted-foreground">结束时间：</span>
              {formatDate(detailTodo?.end_time)}
            </div>
            <div className="col-span-3">
              <span className="text-muted-foreground">内容：</span>
              <p className="mt-1 whitespace-pre-wrap">{detailTodo?.content || "-"}</p>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );

  // ==================== Render: Task Table ====================

  const renderTaskTab = () => (
    <div>
      {taskLoading && taskData.length === 0 ? (
        <div className="space-y-3 py-8">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-12 w-full animate-pulse rounded bg-muted" />
          ))}
        </div>
      ) : (
        <TooltipProvider>
          <div className="overflow-x-auto rounded-md border">
            <table className="w-full">
              <thead>
                <tr className="border-b bg-muted/50 text-left text-xs font-medium text-muted-foreground">
                  <th className="w-16 px-4 py-3">序号</th>
                  <th className="px-4 py-3">任务文章标题</th>
                  <th className="w-36 px-4 py-3">任务创建者</th>
                  <th className="w-28 px-4 py-3">来源</th>
                  <th className="w-44 px-4 py-3">更新时间</th>
                  <th className="w-24 px-4 py-3 text-center">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {pagedTaskSections.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground">
                      暂无数据
                    </td>
                  </tr>
                ) : (
                  pagedTaskSections.map((item, idx) => {
                    const hasContent = !!item.has_content;
                    return (
                    <tr key={String(item.outline_id ?? item.id ?? idx)} className="transition-colors hover:bg-muted/30">
                      <td className="px-4 py-3 text-sm text-muted-foreground">
                        {(taskPage - 1) * taskPageSize + idx + 1}
                      </td>
                      <td className="max-w-80 whitespace-normal break-words px-4 py-3 text-sm font-medium">
                        <span className="inline-flex items-center gap-1.5">
                          <span
                            className={`inline-block h-2 w-2 shrink-0 rounded-full ${hasContent ? "bg-green-500" : "bg-amber-500"}`}
                            title={hasContent ? "有内容" : "仅标题"}
                          />
                          <span>{item.article_title || "-"}</span>
                          {!hasContent && (
                            <span className="ml-1 shrink-0 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                              待生成内容
                            </span>
                          )}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-sm text-muted-foreground">
                        {item.created_by || "-"}
                      </td>
                      <td className="px-4 py-3 text-sm">
                        {item.source_type === "project" ? (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400">
                                项目写作
                              </span>
                            </TooltipTrigger>
                            <TooltipContent>
                              所属项目：{item.project_name || "未知"}
                            </TooltipContent>
                          </Tooltip>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
                            个人写作
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-sm text-muted-foreground">
                        {formatDate(item.updated_at)}
                      </td>
                      <td className="px-4 py-3 text-center">
                        <div className="flex items-center justify-center gap-2">
                          {hasContent ? (
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0"
                              disabled={!item.outline_id && !item.id}
                              onClick={() => {
                                const outlineId = item.outline_id || item.id;
                                if (outlineId) {
                                  router.push(`/consult/editor-tiptap?outlineId=${outlineId}`);
                                }
                              }}
                            >
                              查看
                            </Button>
                          ) : (
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0 text-amber-600"
                              disabled={!item.outline_id && !item.id}
                              onClick={() => {
                                const outlineId = item.outline_id || item.id;
                                const projectId = item.project_id;
                                if (outlineId && projectId) {
                                  router.push(`/consult/new?project_id=${projectId}&outline_id=${outlineId}`);
                                }
                              }}
                            >
                              继续生成文章
                            </Button>
                          )}
                          <Button
                            variant="link"
                            size="sm"
                            className="h-auto p-0 text-red-500"
                            disabled={deletingTaskId === (item.outline_id || item.id)}
                            onClick={() => {
                              const oid = item.outline_id || item.id;
                              if (oid) handleDeleteTask(Number(oid));
                            }}
                          >
                            {deletingTaskId === (item.outline_id || item.id) ? "删除中..." : "删除"}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                }))}
              </tbody>
            </table>
          </div>
          {taskData.length > taskPageSize && (
            <div className="mt-4">
              {renderPagination(taskPage, Math.ceil(taskData.length / taskPageSize), setTaskPage)}
            </div>
          )}
        </TooltipProvider>
      )}
    </div>
  );

  // ==================== Main Render ====================

  return (
    <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
      <div className="mx-auto w-full max-w-5xl">
        <h1 className="mb-6 text-2xl font-bold">任务及待办事项</h1>
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <TabsList className="mb-6">
            <TabsTrigger value="todo">待办事项</TabsTrigger>
            <TabsTrigger value="task">任务列表</TabsTrigger>
          </TabsList>
          <TabsContent value="todo">{renderTodoTab()}</TabsContent>
          <TabsContent value="task">{renderTaskTab()}</TabsContent>
        </Tabs>
      </div>
    </div>
  );
}
