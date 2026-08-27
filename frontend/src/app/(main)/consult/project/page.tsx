"use client";

import { useEffect, useState, useRef, Suspense, useCallback } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import {
  ArrowLeft,
  LayoutDashboard,
  FileText,
  Search,
  PenLine,
  Tag,
  File,
  FolderOpen,
  Plus,
  Play,
  Pencil,
  Share2,
  Loader2,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import { useDeleteOutline } from "@/hooks/use-delete-outline";
import {
  get_user_projects,
  get_user_memberships,
  get_user_todos,
  get_project_assignee_sections,
  get_project,
  get_project_members,
  get_project_files,
  get_project_document_outlines,
  get_project_todos,
  update_project,
  add_project_members,
  remove_project_member,
  update_project_member_role,
  create_project_todo,
  add_project_files,
  generate_todo_content,
  update_todo_member_status,
  get_llm_wiki_queue_status,
} from "@/lib/api/consult";
import { getUsers } from "@/lib/api/users";
import { difyApi } from "@/lib/api/dify";
import { FilePickerModal } from "@/components/knowledgebase/file-picker-modal";

// ==================== Types ====================

interface ProjectDetail {
  id?: number;
  project_id?: number;
  name: string;
  status: number;
  created_at: string;
  updated_at: string;
  created_by?: string;
  description?: string;
  dify_dataset_id?: string;
  llm_wiki_project_id?: string;
  [key: string]: unknown;
}

interface MemberItem {
  username: string;
  role: string;
  added_at?: string;
  [key: string]: unknown;
}

interface FileItem {
  file_id?: number;
  id?: number;
  file_type?: string;
  original_name?: string;
  added_by?: string;
  added_at?: string;
  is_transcribed?: number;
  transcribed_filename?: string;
  display_status?: string;
  llm_wiki_status?: string;
  [key: string]: unknown;
}

// Dify 处理状态映射
const DIFY_STATUS_MAP: Record<string, { dot: string; text: string; label: string }> = {
  available: { dot: "bg-green-500", text: "text-green-600", label: "已启用" },
  queuing: { dot: "bg-orange-500", text: "text-orange-600", label: "排队中" },
  indexing: { dot: "bg-blue-500", text: "text-blue-600", label: "索引中" },
  error: { dot: "bg-red-500", text: "text-red-600", label: "错误" },
};

const DIFY_STATUS_DEFAULT = { dot: "bg-gray-400", text: "text-gray-500", label: "待同步" };

const LLM_WIKI_STATUS_MAP: Record<string, { dot: string; text: string; label: string }> = {
  completed: { dot: "bg-green-500", text: "text-green-600", label: "已完成" },
  processing: { dot: "bg-blue-500", text: "text-blue-600", label: "处理中" },
  pending: { dot: "bg-orange-500", text: "text-orange-600", label: "等待中" },
  failed: { dot: "bg-red-500", text: "text-red-600", label: "失败" },
};
const LLM_WIKI_STATUS_DEFAULT = { dot: "bg-gray-400", text: "text-gray-500", label: "待接入" };

function getLlmWikiStatus(status?: string) {
  return LLM_WIKI_STATUS_MAP[status || ""] || LLM_WIKI_STATUS_DEFAULT;
}

function getDifyStatus(status?: string) {
  return DIFY_STATUS_MAP[status || ""] || DIFY_STATUS_DEFAULT;
}

interface TodoItem {
  to_do_id: number;
  title: string;
  content: string;
  status?: string;
  end_time?: string | null;
  created_by?: string;
  duration_type?: string;
  created_at?: string;
  members?: Array<{ username: string; status: string }>;
  [key: string]: unknown;
}

interface DocOutlineItem {
  id?: number;
  outline_id?: number;
  article_title?: string;
  created_by?: string;
  created_at?: string;
  updated_at?: string;
  has_content?: boolean;
  [key: string]: unknown;
}

interface TaskSectionItem {
  outline_id?: number;
  id?: number;
  article_title?: string;
  created_by?: string;
  updated_at?: string;
  has_content?: boolean;
  [key: string]: unknown;
}

type DetailTab = "overview" | "pre" | "in" | "post";
type OperationMenuKey =
  | "my-tasks"
  | "todo-created"
  | "todo-project"
  | "project-results"
  | "shared-files-audio"
  | "shared-files-knowledge";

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

function getTodoStatusBadge(status: string): { text: string; variant: "default" | "secondary" | "destructive" | "outline" } {
  const s = String(status).toLowerCase();
  if (s === "pending") return { text: "待处理", variant: "secondary" };
  if (s === "in_progress" || s === "processing") return { text: "处理中", variant: "default" };
  if (s === "completed" || s === "done") return { text: "已完成", variant: "outline" };
  if (s === "cancelled" || s === "closed") return { text: "已取消", variant: "outline" };
  return { text: status || "未知", variant: "outline" };
}


const TAB_OPTIONS: { key: DetailTab; label: string; icon: React.ReactNode }[] = [
  { key: "overview", label: "项目概览", icon: <LayoutDashboard className="h-4 w-4" /> },
  { key: "pre", label: "线下调研模块", icon: <FileText className="h-4 w-4" /> },
  { key: "in", label: "桌面研究模块", icon: <Search className="h-4 w-4" /> },
  { key: "post", label: "文本编制模块", icon: <PenLine className="h-4 w-4" /> },
];

const OPERATION_MENU: { key: OperationMenuKey; label: string; icon: React.ReactNode; children?: { key: OperationMenuKey; label: string }[] }[] = [
  { key: "my-tasks", label: "我的任务", icon: <Tag className="h-3.5 w-3.5" /> },
  {
    key: "todo-project" as OperationMenuKey,
    label: "待办事项",
    icon: <FileText className="h-3.5 w-3.5" />,
    children: [
      { key: "todo-created" as OperationMenuKey, label: "我创建的待办事项" },
      { key: "todo-project" as OperationMenuKey, label: "我的项目待办事项" },
    ],
  },
  { key: "project-results", label: "项目成果文件", icon: <File className="h-3.5 w-3.5" /> },
  {
    key: "shared-files-audio" as OperationMenuKey,
    label: "共享文件",
    icon: <FolderOpen className="h-3.5 w-3.5" />,
    children: [
      { key: "shared-files-audio" as OperationMenuKey, label: "录音转写文件" },
      { key: "shared-files-knowledge" as OperationMenuKey, label: "知识库文件" },
    ],
  },
];

// ==================== Project Detail View ====================

function ProjectDetailView({ projectId }: { projectId: string }) {
  const { user } = useAuth();
  const username = user?.username ?? "";
  const router = useRouter();

  const [activeTab, setActiveTab] = useState<DetailTab>("overview");
  const [operationMenuKey, setOperationMenuKey] = useState<OperationMenuKey>("todo-project");
  const [expandedMenus, setExpandedMenus] = useState<Set<string>>(new Set(["todo-project", "shared-files-audio"]));

  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [files, setFiles] = useState<FileItem[]>([]);
  const [difyDocStatusMap, setDifyDocStatusMap] = useState<Record<string, string>>({});
  const [llmWikiStatusMap, setLlmWikiStatusMap] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);

  // Operation panel data
  const [projectTodos, setProjectTodos] = useState<TodoItem[]>([]);
  const [createdTodos, setCreatedTodos] = useState<TodoItem[]>([]);
  const [projectResults, setProjectResults] = useState<DocOutlineItem[]>([]);
  const [myTasks, setMyTasks] = useState<TaskSectionItem[]>([]);

  // Start project
  const [startingProject, setStartingProject] = useState(false);

  // Start writing modal
  const [writingModalOpen, setWritingModalOpen] = useState(false);
  const [writingType, setWritingType] = useState<"规划咨询" | null>(null);

  // Edit project name modal
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editProjectName, setEditProjectName] = useState("");
  const [savingProject, setSavingProject] = useState(false);

  // Manage members modal
  const [memberModalOpen, setMemberModalOpen] = useState(false);
  const [availableUsers, setAvailableUsers] = useState<string[]>([]);
  const [newMemberNames, setNewMemberNames] = useState<string[]>([]);
  const [newMemberRole, setNewMemberRole] = useState<"editor" | "viewer">("viewer");
  const [memberActionLoading, setMemberActionLoading] = useState(false);

  // Create todo modal
  const [todoModalOpen, setTodoModalOpen] = useState(false);
  const [todoReceivers, setTodoReceivers] = useState<string[]>([]);
  const [todoDueTime, setTodoDueTime] = useState("无限制");
  const [todoTitle, setTodoTitle] = useState("");
  const [todoContent, setTodoContent] = useState("");
  const [todoSubmitting, setTodoSubmitting] = useState(false);
  const [todoAiGenerating, setTodoAiGenerating] = useState(false);
  const [todoDetailItem, setTodoDetailItem] = useState<TodoItem | null>(null);
  const [todoActionLoading, setTodoActionLoading] = useState(false);

  // Share file modal
  const [shareModalOpen, setShareModalOpen] = useState(false);

  // Task overview chart
  const [chartData, setChartData] = useState<{
    myTasks: number;
    todosPending: number;
    todosProcessing: number;
    todosCompleted: number;
    todosCancelled: number;
    todosNearTimeout: number;
    sharedFiles: number;
    resultsFiles: number;
  }>({ myTasks: 0, todosPending: 0, todosProcessing: 0, todosCompleted: 0, todosCancelled: 0, todosNearTimeout: 0, sharedFiles: 0, resultsFiles: 0 });

  const isProjectCreator = project?.created_by === username;
  const currentUserRole = members.find((m) => m.username === username)?.role || (isProjectCreator ? "owner" : "viewer");
  const isOwner = currentUserRole === "owner";
  const canEditProject = currentUserRole === "owner" || currentUserRole === "editor";
  const ownerUsername = members.find((m) => m.role === "owner")?.username || project?.created_by || "";

  // ==================== Fetch Main Data ====================

  const fetchMain = useCallback(async () => {
    if (!projectId) return;
    setLoading(true);
    try {
      const [projRes, membersRes, filesRes] = await Promise.all([
        get_project(projectId),
        get_project_members(projectId),
        get_project_files(projectId),
      ]);
      const pBody = projRes as Record<string, unknown> | null;
      setProject((pBody?.project as ProjectDetail) || (pBody as unknown as ProjectDetail) || null);
      const mBody = membersRes as Record<string, unknown>;
      setMembers((Array.isArray(mBody?.members) ? mBody.members : []) as MemberItem[]);
      const fBody = filesRes as Record<string, unknown> | null;
      setFiles((Array.isArray(fBody?.files) ? fBody.files : []) as FileItem[]);
    } catch {
      setProject(null);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    fetchMain();
  }, [fetchMain]);

  // 获取 Dify 知识库文档状态映射
  const fetchDifyDocuments = useCallback(async (datasetId: string) => {
    try {
      const res = await difyApi.listDocuments(datasetId, { page: 1, limit: 200 });
      const map: Record<string, string> = {};
      for (const doc of res.data) {
        map[doc.name] = doc.display_status;
      }
      setDifyDocStatusMap(map);
    } catch {
      // Dify 查询失败不影响主流程
    }
  }, []);

  useEffect(() => {
    if (project?.dify_dataset_id) {
      fetchDifyDocuments(project.dify_dataset_id);
    }
  }, [project?.dify_dataset_id, fetchDifyDocuments]);

  // 获取 LLM Wiki 队列处理状态
  const fetchLlmWikiQueue = useCallback(async (projectId: string) => {
    try {
      const res = await get_llm_wiki_queue_status(projectId);
      if (!res) return;
      const map: Record<string, string> = {};
      for (const item of res.items) {
        // sourcePath 格式: "raw/sources/filename.pdf"
        const parts = item.sourcePath.split("/");
        const filename = parts[parts.length - 1];
        if (filename) {
          map[filename] = item.status;
        }
      }
      setLlmWikiStatusMap(map);
    } catch {
      // LLM Wiki 查询失败不影响主流程
    }
  }, []);

  useEffect(() => {
    if (project?.llm_wiki_project_id && projectId) {
      fetchLlmWikiQueue(projectId);
    }
  }, [project?.llm_wiki_project_id, projectId, fetchLlmWikiQueue]);

  // ==================== Fetch Operation Panel Data ====================

  const fetchTodos = useCallback(async () => {
    try {
      const res = await get_project_todos(projectId, { page: 1, page_size: 50 });
      const body = res as Record<string, unknown> | null;
      setProjectTodos((Array.isArray(body?.items) ? body.items : []) as TodoItem[]);
    } catch {
      setProjectTodos([]);
    }
  }, [projectId]);

  const fetchCreatedTodos = useCallback(async () => {
    if (!username) return;
    try {
      const res = await get_project_todos(projectId, {
        page: 1,
        page_size: 50,
        created_by: username,
      });
      const body = res as Record<string, unknown> | null;
      setCreatedTodos((Array.isArray(body?.items) ? body.items : []) as TodoItem[]);
    } catch {
      setCreatedTodos([]);
    }
  }, [projectId, username]);

  const fetchResults = useCallback(async () => {
    try {
      const res = await get_project_document_outlines(projectId, 1, 50);
      const body = res as Record<string, unknown>;
      setProjectResults(
        (Array.isArray(body?.outlines)
          ? body.outlines
          : Array.isArray(body?.items)
            ? body.items
            : []) as DocOutlineItem[]
      );
    } catch {
      setProjectResults([]);
    }
  }, [projectId]);

  const fetchMyTasks = useCallback(async () => {
    if (!username) return;
    try {
      const res = await get_project_assignee_sections([projectId], username);
      const body = res as Record<string, unknown>;
      const sections = (
        Array.isArray(body?.items) ? body.items :
        Array.isArray(body?.sections) ? body.sections :
        Array.isArray(body?.data) ? body.data :
        []
      ) as TaskSectionItem[];
      setMyTasks(sections);
    } catch {
      setMyTasks([]);
    }
  }, [projectId, username]);

  useEffect(() => {
    if (!projectId) return;
    fetchTodos();
    fetchResults();
    fetchMyTasks();
  }, [projectId, fetchTodos, fetchResults, fetchMyTasks]);

  useEffect(() => {
    if (operationMenuKey === "todo-created") fetchCreatedTodos();
  }, [operationMenuKey, fetchCreatedTodos]);

  // Fetch task overview chart data
  const fetchChartData = useCallback(async () => {
    if (!projectId || !username) return;
    try {
      const [todosRes, tasksRes] = await Promise.all([
        get_user_todos(username, { project_id: projectId, page: 1, page_size: 1000 }),
        get_project_assignee_sections([projectId], username),
      ]);
      const todos = Array.isArray((todosRes as Record<string, unknown>)?.items)
        ? (todosRes as Record<string, unknown>).items as TodoItem[]
        : [];
      const tasksItems = Array.isArray((tasksRes as Record<string, unknown>)?.items)
        ? (tasksRes as Record<string, unknown>).items as Record<string, unknown>[]
        : [];

      const now = new Date();
      let pending = 0, processing = 0, completed = 0, cancelled = 0, nearTimeout = 0;
      todos.forEach((todo) => {
        const todoMembers = Array.isArray(todo.members) ? todo.members : [];
        const mine = todoMembers.find((m) => m?.username === username);
        const status = String(mine?.status || todo.status || "").toLowerCase();
        if (status === "in_progress" || status === "processing") processing++;
        else if (status === "pending") pending++;
        else if (status === "completed" || status === "done") completed++;
        else if (status === "cancelled" || status === "closed") cancelled++;
        if (status !== "completed" && status !== "done" && status !== "cancelled" && status !== "closed") {
          if (todo.end_time) {
            try {
              const end = new Date(todo.end_time).getTime();
              const diff = (end - now.getTime()) / (1000 * 60 * 60 * 24);
              if (diff < 1 && diff > 0) nearTimeout++;
            } catch { /* ignore */ }
          }
        }
      });

      setChartData({
        myTasks: tasksItems.length,
        todosPending: pending,
        todosProcessing: processing,
        todosCompleted: completed,
        todosCancelled: cancelled,
        todosNearTimeout: nearTimeout,
        sharedFiles: files.length,
        resultsFiles: projectResults.length || 0,
      });
    } catch { /* ignore */ }
  }, [projectId, username, files.length, projectResults.length]);

  useEffect(() => {
    fetchChartData();
  }, [fetchChartData]);

  // ==================== Actions ====================

  const { deletingTaskId, handleDeleteTask } = useDeleteOutline(fetchMyTasks);

  const handleStartProject = async () => {
    setStartingProject(true);
    try {
      const res = await update_project(projectId, { status: 2 });
      if (res) {
        setProject((prev) => (prev ? { ...prev, status: 2 } : prev));
        toast.success("项目已开始！");
      } else {
        toast.error("项目开始失败");
      }
    } catch {
      toast.error("项目开始失败");
    } finally {
      setStartingProject(false);
    }
  };

  // ---- Edit project name ----
  const handleOpenEditModal = () => {
    setEditProjectName(project?.name || "");
    setEditModalOpen(true);
  };

  const handleSaveProjectName = async () => {
    const trimmed = editProjectName.trim();
    if (!trimmed) { toast.warning("项目名称不能为空"); return; }
    if (trimmed === project?.name) { setEditModalOpen(false); return; }
    setSavingProject(true);
    try {
      const res = await update_project(projectId, { name: trimmed });
      if (res) {
        setProject((prev) => (prev ? { ...prev, name: trimmed } : prev));
        toast.success("项目名称更新成功");
        setEditModalOpen(false);
      } else { toast.error("更新失败"); }
    } catch { toast.error("更新失败"); }
    finally { setSavingProject(false); }
  };

  // ---- Manage members ----
  const handleOpenMemberModal = async () => {
    setMemberModalOpen(true);
    setNewMemberNames([]);
    setNewMemberRole("viewer");
    try {
      const res = await getUsers({ pageSize: 10000 });
      const existingNames = new Set(members.map((m) => m.username));
      setAvailableUsers(
        (Array.isArray(res?.items) ? res.items.map((u) => u.username) : []).filter(
          (n) => !existingNames.has(n)
        )
      );
    } catch { setAvailableUsers([]); }
  };

  const handleAddMembers = async () => {
    if (newMemberNames.length === 0) { toast.warning("请选择成员"); return; }
    setMemberActionLoading(true);
    try {
      const res = await add_project_members(projectId, { usernames: newMemberNames, role: newMemberRole });
      if (res) {
        toast.success("成员添加成功");
        setNewMemberNames([]);
        fetchMain(); // refresh members
      } else { toast.error("添加失败"); }
    } catch { toast.error("添加失败"); }
    finally { setMemberActionLoading(false); }
  };

  const handleRemoveMember = async (memberUsername: string, role: string) => {
    if (role === "owner") {
      const ownerCount = members.filter((m) => m.role === "owner").length;
      if (ownerCount <= 1) { toast.warning("项目必须至少保留一个管理员"); return; }
    }
    setMemberActionLoading(true);
    try {
      const res = await remove_project_member(projectId, memberUsername);
      if (res) { toast.success("成员已移除"); fetchMain(); }
      else { toast.error("移除失败"); }
    } catch { toast.error("移除失败"); }
    finally { setMemberActionLoading(false); }
  };

  const handleChangeMemberRole = async (memberUsername: string, newRole: "owner" | "editor" | "viewer") => {
    try {
      const res = await update_project_member_role(projectId, memberUsername, newRole);
      if (res) { toast.success("权限已更新"); fetchMain(); }
      else { toast.error("更新失败"); }
    } catch { toast.error("更新失败"); }
  };

  const handleStartWriting = () => {
    if (!writingType) {
      toast.warning("请选择写作类型");
      return;
    }
    const did = project?.dify_dataset_id;
    let url = `/consult/new?project_id=${projectId}&cardType=${writingType}`;
    if (did) url += `&dataset_id=${did}`;
    router.push(url);
    setWritingModalOpen(false);
  };

  // ---- Create Todo ----
  const TODO_DUE_OPTIONS = ["无限制", "1天", "2天", "3天", "5天", "7天", "14天", "30天"];

  const handleOpenCreateTodoModal = () => {
    setTodoReceivers([]);
    setTodoDueTime("无限制");
    setTodoTitle("");
    setTodoContent("");
    setTodoModalOpen(true);
  };

  const handleTodoAiGenerate = async () => {
    const title = todoTitle.trim();
    if (!title) { toast.warning("请先输入待办事项标题"); return; }
    setTodoAiGenerating(true);
    try {
      const res = await generate_todo_content({ title });
      if (res?.content) {
        setTodoContent(String(res.content));
        toast.success("AI内容生成成功");
      } else {
        toast.error("AI内容生成失败");
      }
    } catch (error) {
      console.error("AI生成待办内容失败:", error);
      toast.error("AI生成待办内容失败");
    } finally { setTodoAiGenerating(false); }
  };

  const handleSubmitTodo = async () => {
    const title = todoTitle.trim();
    if (!title) { toast.warning("请输入待办事项标题"); return; }
    setTodoSubmitting(true);
    try {
      const res = await create_project_todo(projectId, {
        title,
        content: todoContent,
        duration_type: todoDueTime,
        created_by: username,
        members: todoReceivers.length > 0 ? todoReceivers : [username],
      });
      if (res) {
        toast.success("待办事项已创建");
        setTodoModalOpen(false);
        fetchTodos();
        fetchChartData();
      } else { toast.error("创建失败"); }
    } catch { toast.error("创建失败"); }
    finally { setTodoSubmitting(false); }
  };

  // ---- Todo actions (detail / confirm / complete / cancel) ----
  const handleTodoDetail = (todo: TodoItem) => {
    setTodoDetailItem(todo);
  };

  const handleTodoConfirm = async (todo: TodoItem) => {
    if (!todo.to_do_id) { toast.error("待办事项ID不存在"); return; }
    setTodoActionLoading(true);
    try {
      await update_todo_member_status(todo.to_do_id, username, "in_progress");
      toast.success("已确认");
      fetchTodos();
    } catch { toast.error("操作失败"); }
    finally { setTodoActionLoading(false); }
  };

  const handleTodoComplete = async (todo: TodoItem) => {
    if (!todo.to_do_id) { toast.error("待办事项ID不存在"); return; }
    setTodoActionLoading(true);
    try {
      const now = new Date();
      const pad = (n: number) => String(n).padStart(2, "0");
      const completedAt = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
      await update_todo_member_status(todo.to_do_id, username, "completed", completedAt);
      toast.success("已完成");
      fetchTodos();
    } catch { toast.error("操作失败"); }
    finally { setTodoActionLoading(false); }
  };

  const handleTodoCancel = async (todo: TodoItem) => {
    if (!todo.to_do_id) { toast.error("待办事项ID不存在"); return; }
    setTodoActionLoading(true);
    try {
      await update_todo_member_status(todo.to_do_id, username, "cancelled");
      toast.success("已取消");
      fetchTodos();
    } catch { toast.error("操作失败"); }
    finally { setTodoActionLoading(false); }
  };

  // ---- Share File ----
  const handleOpenShareFileModal = () => setShareModalOpen(true);

  const handleShareFileSubmit = async (fileIds: number[]) => {
    const res = await add_project_files(projectId, fileIds, username);
    if (res) {
      toast.success(`已共享 ${fileIds.length} 个文件`);
      fetchMain();
      fetchChartData();
    } else {
      throw new Error("共享失败");
    }
  };

  const toggleMenu = (key: string) => {
    setExpandedMenus((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const getCurrentUserTodoStatus = (todo: TodoItem): string | null => {
    const todoMembers = Array.isArray(todo?.members) ? todo.members : [];
    const mine = todoMembers.find((m) => m?.username === username);
    if (mine?.status) return String(mine.status).toLowerCase();
    if (todo?.status) return String(todo.status).toLowerCase();
    return null;
  };

  // ==================== Loading / Not Found ====================

  if (loading) {
    return (
      <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
        <div className="mx-auto w-full max-w-5xl">
          <div className="space-y-3 py-8">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-16 w-full animate-pulse rounded bg-muted" />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (!project) {
    return (
      <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
        <div className="mx-auto w-full max-w-5xl">
          <div className="mb-6 flex items-center gap-3">
            <Button variant="ghost" size="sm" onClick={() => router.push("/consult/project-list")}>
              <ArrowLeft className="mr-1 h-4 w-4" />
              返回项目列表
            </Button>
          </div>
          <Card>
            <CardContent className="flex items-center justify-center p-12">
              <p className="text-muted-foreground">项目不存在或已被删除</p>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  const statusInfo = getStatusInfo(project.status);

  // ==================== Operations Content ====================

  const renderOperationContent = () => {
    switch (operationMenuKey) {
      // ---- 我的项目待办事项 ----
      case "todo-project":
        return (
          <div className="space-y-2">
            {projectTodos.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">暂无待办事项</p>
            ) : (
              projectTodos.map((item, idx) => {
                const userStatus = getCurrentUserTodoStatus(item);
                const badge = getTodoStatusBadge(userStatus || item.status || "");
                return (
                  <div key={item.to_do_id ?? idx} className="rounded-lg border p-3 text-sm">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs">
                            {idx + 1}
                          </span>
                          <span className="font-medium truncate" title={item.title}>
                            {item.title || "-"}
                          </span>
                        </div>
                        {item.content && (
                          <p className="mt-1 truncate pl-7 text-xs text-muted-foreground">
                            {item.content}
                          </p>
                        )}
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5">
                        <Badge variant={badge.variant} className="text-xs">{badge.text}</Badge>
                      </div>
                    </div>
                    <div className="mt-2 flex items-center justify-between pl-7">
                      <span className="text-xs text-muted-foreground">
                        结束时间：{item.end_time ? formatDate(item.end_time) : "无限制"}
                      </span>
                      <span className="flex items-center gap-2 text-xs">
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto p-0 text-xs"
                          onClick={() => handleTodoDetail(item)}
                        >
                          详细
                        </Button>
                        {(userStatus === "pending" || userStatus === null) && (
                          <>
                            <span className="text-border">|</span>
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0 text-xs"
                              onClick={() => handleTodoConfirm(item)}
                              disabled={todoActionLoading}
                            >
                              确认
                            </Button>
                          </>
                        )}
                        {(userStatus === "in_progress" || userStatus === "processing") && (
                          <>
                            <span className="text-border">|</span>
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0 text-xs"
                              onClick={() => handleTodoComplete(item)}
                              disabled={todoActionLoading}
                            >
                              完成
                            </Button>
                            <span className="text-border">|</span>
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0 text-xs"
                              onClick={() => handleTodoCancel(item)}
                              disabled={todoActionLoading}
                            >
                              取消
                            </Button>
                          </>
                        )}
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        );

      // ---- 我创建的待办事项 ----
      case "todo-created":
        return (
          <div className="space-y-2">
            {createdTodos.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">暂无创建的待办事项</p>
            ) : (
              createdTodos.map((item, idx) => (
                <div key={item.to_do_id ?? idx} className="rounded-lg border p-3 text-sm">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs">
                          {idx + 1}
                        </span>
                        <span className="font-medium truncate" title={item.title}>
                          {item.title || "-"}
                        </span>
                      </div>
                      {item.content && (
                        <p className="mt-1 truncate pl-7 text-xs text-muted-foreground">
                          {item.content}
                        </p>
                      )}
                    </div>
                  </div>
                  <div className="mt-2 flex items-center justify-between pl-7">
                    <span className="text-xs text-muted-foreground">
                      结束时间：{item.end_time ? formatDate(item.end_time) : "无限制"}
                    </span>
                    <span className="flex items-center gap-2 text-xs">
                      <Button
                        variant="link"
                        size="sm"
                        className="h-auto p-0 text-xs"
                        onClick={() => handleTodoDetail(item)}
                      >
                        详细
                      </Button>
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>
        );

      // ---- 项目成果文件 ----
      case "project-results":
        return (
          <div className="space-y-2">
            {projectResults.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">暂无项目成果文件</p>
            ) : (
              projectResults.map((item, idx) => {
                const outlineId = item.id ?? item.outline_id;
                const hasContent = !!item.has_content;
                return (
                  <div key={outlineId ?? idx} className="rounded-lg border p-3 text-sm">
                    <div className="flex items-center justify-between">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs">
                            {idx + 1}
                          </span>
                          <span className={`h-2 w-2 shrink-0 rounded-full ${hasContent ? "bg-green-500" : "bg-amber-500"}`} />
                          <span className="font-medium truncate" title={item.article_title}>
                            {item.article_title || "未命名文档"}
                          </span>
                        </div>
                        <div className="mt-1 pl-7 text-xs text-muted-foreground">
                          创建时间: {formatDate(item.created_at || "")}
                          &nbsp;|&nbsp;创建者: {item.created_by || "-"}
                          {!hasContent && <span className="ml-2 text-amber-500">待生成内容</span>}
                        </div>
                      </div>
                      {outlineId && hasContent && (
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto p-0"
                          onClick={() =>
                            router.push(`/consult/editor-tiptap?outlineId=${outlineId}&articleTitle=${encodeURIComponent(item.article_title || "")}`)
                          }
                        >
                          查看
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        );

      // ---- 共享文件：录音转写文件 ----
      case "shared-files-audio":
        return (
          <div className="space-y-2">
            {files.filter((f) => f.file_type === "audio").length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">暂无录音转写文件</p>
            ) : (
              files
                .filter((f) => f.file_type === "audio")
                .map((item, idx) => {
                  const hasTranscribed = Number(item.is_transcribed) === 1 && item.transcribed_filename;
                  const rightText = hasTranscribed
                    ? `${item.original_name}_转写文件.docx`
                    : "未转写";
                  return (
                    <div key={item.id ?? idx} className="rounded-lg border p-3 text-sm">
                      <div className="flex items-start justify-between gap-4">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs">
                              {idx + 1}
                            </span>
                            <span className="font-medium truncate">
                              {item.original_name} / {rightText}
                            </span>
                          </div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            上传者: {item.added_by || "-"}
                            &nbsp;|&nbsp;上传时间: {item.added_at ? formatDate(item.added_at) : "-"}
                          </div>
                        </div>
                        <div className="flex flex-col items-end gap-0.5 text-xs shrink-0">
                          <span className="flex items-center gap-1">
                            <span className={`h-2 w-2 rounded-full ${getDifyStatus(difyDocStatusMap[item.original_name || ""] || item.display_status).dot}`} />
                            <span className={getDifyStatus(difyDocStatusMap[item.original_name || ""] || item.display_status).text}>
                              Dify: {getDifyStatus(difyDocStatusMap[item.original_name || ""] || item.display_status).label}
                            </span>
                          </span>
                          <span className="flex items-center gap-1">
                            <span className={`h-2 w-2 rounded-full ${getLlmWikiStatus(llmWikiStatusMap[item.original_name || ""] || item.llm_wiki_status).dot}`} />
                            <span className={getLlmWikiStatus(llmWikiStatusMap[item.original_name || ""] || item.llm_wiki_status).text}>
                              LLM Wiki: {getLlmWikiStatus(llmWikiStatusMap[item.original_name || ""] || item.llm_wiki_status).label}
                            </span>
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })
            )}
          </div>
        );

      // ---- 共享文件：知识库文件 ----
      case "shared-files-knowledge":
        return (
          <div className="space-y-2">
            {files.filter((f) => f.file_type !== "audio").length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">暂无知识库文件</p>
            ) : (
              files
                .filter((f) => f.file_type !== "audio")
                .map((item, idx) => {
                  const ds = getDifyStatus(difyDocStatusMap[item.original_name || ""] || item.display_status);
                  const ws = getLlmWikiStatus(llmWikiStatusMap[item.original_name || ""] || item.llm_wiki_status);
                  return (
                  <div key={item.id ?? idx} className="rounded-lg border p-3 text-sm">
                    <div className="flex items-start justify-between gap-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs">
                            {idx + 1}
                          </span>
                          <span className="font-medium truncate">
                            {item.original_name || "未命名文件"}
                          </span>
                        </div>
                        <div className="mt-1 text-xs text-muted-foreground">
                          上传者: {item.added_by || "-"}
                          &nbsp;|&nbsp;上传时间: {item.added_at ? formatDate(item.added_at) : "-"}
                        </div>
                      </div>
                      <div className="flex flex-col items-end gap-0.5 text-xs shrink-0">
                        <span className="flex items-center gap-1">
                          <span className={`h-2 w-2 rounded-full ${ds.dot}`} />
                          <span className={ds.text}>Dify: {ds.label}</span>
                        </span>
                        <span className="flex items-center gap-1">
                          <span className={`h-2 w-2 rounded-full ${ws.dot}`} />
                          <span className={ws.text}>LLM Wiki: {ws.label}</span>
                        </span>
                      </div>
                    </div>
                  </div>
                )})
            )}
          </div>
        );

      // ---- 我的任务 ----
      case "my-tasks":
        return (
          <div className="space-y-2">
            {myTasks.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">暂无任务</p>
            ) : (
              myTasks.map((item, idx) => {
                const outlineId = item.outline_id ?? item.id;
                const hasContent = !!item.has_content;
                return (
                  <div key={outlineId ?? idx} className="rounded-lg border p-3 text-sm">
                    <div className="flex items-center justify-between">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs">
                            {idx + 1}
                          </span>
                          <span className={`h-2 w-2 shrink-0 rounded-full ${hasContent ? "bg-green-500" : "bg-amber-500"}`} />
                          <span className="font-medium truncate" title={item.article_title}>
                            {item.article_title || "未命名文档"}
                          </span>
                        </div>
                        <div className="mt-1 pl-7 text-xs text-muted-foreground">
                          创建者: {item.created_by || "-"}
                          &nbsp;|&nbsp;更新时间: {item.updated_at ? formatDate(item.updated_at) : "-"}
                          {!hasContent && <span className="ml-2 text-amber-500">待生成内容</span>}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {outlineId && !hasContent && (
                          <Button
                            variant="link"
                            size="sm"
                            className="h-auto p-0 text-amber-500"
                            onClick={() =>
                              router.push(`/consult/new?project_id=${projectId}&outline_id=${outlineId}`)
                            }
                          >
                            继续生成文章
                          </Button>
                        )}
                        {outlineId && hasContent && (
                          <Button
                            variant="link"
                            size="sm"
                            className="h-auto p-0"
                            onClick={() =>
                              router.push(`/consult/editor-tiptap?outlineId=${outlineId}&articleTitle=${encodeURIComponent(item.article_title || "")}`)
                            }
                          >
                            编辑
                          </Button>
                        )}
                        {outlineId && (
                          <Button
                            variant="link"
                            size="sm"
                            className="h-auto p-0 text-red-500"
                            disabled={deletingTaskId === outlineId}
                            onClick={() => handleDeleteTask(Number(outlineId))}
                          >
                            {deletingTaskId === outlineId ? "删除中..." : "删除"}
                          </Button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        );

      default:
        return <p className="py-8 text-center text-sm text-muted-foreground">敬请期待更多功能</p>;
    }
  };

  // ==================== Status-based content for pre/in/post tabs ====================

  const renderStatusGate = (children: React.ReactNode) => {
    if (project.status === 1) {
      return (
        <div className="flex min-h-[400px] items-center justify-center">
          {isOwner ? (
            <Button size="lg" onClick={handleStartProject} disabled={startingProject}>
              <Play className="mr-2 h-5 w-5" />
              {startingProject ? "启动中..." : "开始项目"}
            </Button>
          ) : (
            <div className="text-center text-muted-foreground">
              项目尚未开始，请联系管理员：{ownerUsername}
            </div>
          )}
        </div>
      );
    }
    if (currentUserRole === "viewer") {
      return (
        <div className="flex min-h-[400px] items-center justify-center">
          <div className="text-center text-muted-foreground">
            您暂无权限查看，请联系管理员：{ownerUsername}
          </div>
        </div>
      );
    }
    return <>{children}</>;
  };

  // ==================== Render ====================

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      {/* Header */}
      <div className="border-b bg-card px-6 py-4">
        <div className="mx-auto w-full max-w-5xl">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <Button variant="ghost" size="sm" onClick={() => router.push("/consult/project-list")}>
                <ArrowLeft className="mr-1 h-4 w-4" />
                返回项目列表
              </Button>
              <h1 className="text-xl font-bold">{project.name}</h1>
              <Badge variant={statusInfo.variant} className="text-xs">
                {statusInfo.text}
              </Badge>
            </div>

            {/* Tab switcher (Segmented style) */}
            <div className="inline-flex rounded-lg bg-muted p-1">
              {TAB_OPTIONS.map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setActiveTab(tab.key)}
                  className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                    activeTab === tab.key
                      ? "bg-background shadow-sm text-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {tab.icon}
                  {tab.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Tab Content */}
      <div className="flex-1 overflow-auto px-6 py-6">
        <div className="mx-auto w-full max-w-5xl">
          {/* ============ 项目概览 ============ */}
          {activeTab === "overview" && (
            <>
              {/* Info Cards */}
              <div className="mb-4 grid grid-cols-1 gap-4 md:grid-cols-3">
                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between mb-3">
                      <h3 className="text-sm font-medium">项目信息</h3>
                      {canEditProject && (
                        <Button variant="link" size="sm" className="h-auto p-0" onClick={handleOpenEditModal}>
                          <Pencil className="mr-1 h-3.5 w-3.5" />编辑
                        </Button>
                      )}
                    </div>
                    <div className="space-y-2 text-sm">
                      <div><span className="text-muted-foreground">项目名称：</span>{project.name || "-"}</div>
                      <div><span className="text-muted-foreground">项目ID：</span>{projectId}</div>
                      <div><span className="text-muted-foreground">创建时间：</span>{formatDate(project.created_at)}</div>
                    </div>
                  </CardContent>
                </Card>
                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between mb-3">
                      <h3 className="text-sm font-medium">项目文件及成员</h3>
                      {canEditProject && (
                        <Button variant="link" size="sm" className="h-auto p-0" onClick={handleOpenMemberModal}>
                          <Pencil className="mr-1 h-3.5 w-3.5" />编辑
                        </Button>
                      )}
                    </div>
                    <div className="space-y-2 text-sm">
                      <div><span className="text-muted-foreground">管理员：</span>{project.created_by || "-"}</div>
                      <div><span className="text-muted-foreground">成员数量：</span>{members.length}</div>
                      <div><span className="text-muted-foreground">文件数量：</span>{files.length}</div>
                    </div>
                  </CardContent>
                </Card>
                <Card>
                  <CardContent className="p-5">
                    <h3 className="mb-3 text-sm font-medium">项目阶段</h3>
                    <div className="flex items-center justify-center gap-0 py-6">
                      {[
                        { step: 1, label: "阶段一", desc: "项目初始创建" },
                        { step: 2, label: "阶段二", desc: "项目进行中" },
                        { step: 3, label: "阶段三", desc: "项目关闭" },
                      ].map(({ step, label, desc }, i) => (
                        <div key={step} className="flex items-center">
                          <div className="flex flex-col items-center">
                            <div
                              className={`h-3 w-3 rounded-full ${
                                project.status >= step
                                  ? "bg-primary"
                                  : "bg-muted"
                              } ${project.status === step ? "ring-2 ring-primary ring-offset-2" : ""}`}
                            />
                            <span className="mt-2 text-xs font-medium">{label}</span>
                            <span className="text-[11px] text-muted-foreground">{desc}</span>
                          </div>
                          {i < 2 && (
                            <div
                              className={`mx-2 h-0.5 w-16 rounded self-start mt-6 ${
                                project.status > step ? "bg-primary" : "bg-border"
                              }`}
                            />
                          )}
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              </div>

              {/* Task Overview Chart */}
              <Card className="mb-4">
                <CardContent className="p-5">
                  <h3 className="mb-4 text-sm font-medium">任务及待办事项总览</h3>
                  <div className="space-y-3">
                    {[
                      { label: "我的任务", data: [chartData.myTasks], colors: ["#ff7a00"] },
                      {
                        label: "我的待办事项",
                        data: [
                          chartData.todosProcessing,
                          chartData.todosNearTimeout,
                          chartData.todosCompleted,
                          chartData.todosCancelled,
                        ],
                        colors: ["#1890ff", "#f73335", "#52c41a", "#8c8c8c"],
                      },
                      { label: "共享文件", data: [chartData.sharedFiles], colors: ["#ff7a00"] },
                      { label: "项目成果文件", data: [chartData.resultsFiles], colors: ["#ff7a00"] },
                    ].map((row) => {
                      const total = row.data.reduce((a, b) => a + b, 0);
                      return (
                        <div key={row.label} className="flex items-center gap-3">
                          <span className="w-24 shrink-0 text-right text-xs text-muted-foreground">
                            {row.label}
                          </span>
                          <div className="flex-1">
                            <div className="flex h-6 w-full overflow-hidden rounded">
                              {total === 0 ? (
                                <div className="flex-1 bg-muted" />
                              ) : (
                                row.data.map((val, i) =>
                                  val > 0 ? (
                                    <div
                                      key={i}
                                      style={{
                                        flex: val,
                                        backgroundColor: row.colors[i] || row.colors[0],
                                      }}
                                      className="flex items-center justify-center text-xs text-white font-medium"
                                      title={`${row.label}: ${val}`}
                                    >
                                      {val}
                                    </div>
                                  ) : null
                                )
                              )}
                            </div>
                          </div>
                          <span className="w-12 shrink-0 text-xs text-muted-foreground">{total}</span>
                        </div>
                      );
                    })}
                    {/* Legend */}
                    <div className="flex flex-wrap gap-3 pt-2">
                      {[
                        { color: "#1890ff", label: "处理中" },
                        { color: "#f73335", label: "即将超时" },
                        { color: "#52c41a", label: "完成" },
                        { color: "#8c8c8c", label: "已取消" },
                        { color: "#ff7a00", label: "文件/任务数量" },
                      ].map((item) => (
                        <div key={item.label} className="flex items-center gap-1 text-xs text-muted-foreground">
                          <span
                            className="inline-block h-3 w-3 rounded-sm"
                            style={{ backgroundColor: item.color }}
                          />
                          {item.label}
                        </div>
                      ))}
                    </div>
                  </div>
                </CardContent>
              </Card>

              {/* Operation Panel Header */}
              <div className="mb-4 flex items-center justify-between">
                <h3 className="text-base font-semibold">项目操作台</h3>
                <div className="flex items-center gap-2">
                  <Button size="sm" onClick={handleOpenCreateTodoModal}>
                    <Plus className="mr-1 h-4 w-4" />
                    创建待办事项
                  </Button>
                  {currentUserRole !== "viewer" && (
                    <Button size="sm" variant="outline" onClick={handleOpenShareFileModal}>
                      <Share2 className="mr-1 h-4 w-4" />
                      共享文件
                    </Button>
                  )}
                </div>
              </div>

              {/* Operation Panel: Left Menu + Right Content */}
              <div className="flex gap-0 rounded-lg border" style={{ height: 520 }}>
                {/* Left Menu */}
                <div className="w-48 shrink-0 overflow-y-auto border-r p-2">
                  {OPERATION_MENU.map((item) => {
                    const hasChildren = item.children && item.children.length > 0;
                    const isExpanded = expandedMenus.has(item.key);
                    // Check if any child or self is active
                    const isActive =
                      operationMenuKey === item.key ||
                      item.children?.some((c) => c.key === operationMenuKey);

                    return (
                      <div key={item.key}>
                        <button
                          onClick={() => {
                            if (hasChildren) {
                              toggleMenu(item.key);
                            } else {
                              setOperationMenuKey(item.key);
                            }
                          }}
                          className={`flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm transition-colors ${
                            isActive
                              ? "bg-primary/10 font-medium text-primary"
                              : "text-muted-foreground hover:bg-muted hover:text-foreground"
                          }`}
                        >
                          {item.icon}
                          <span className="truncate text-xs">{item.label}</span>
                        </button>
                        {hasChildren && isExpanded && (
                          <div className="ml-3 mt-0.5 space-y-0.5 border-l-2 border-border pl-3">
                            {item.children!.map((child) => (
                              <button
                                key={child.key}
                                onClick={() => setOperationMenuKey(child.key)}
                                className={`block w-full rounded px-2 py-1.5 text-left text-xs transition-colors ${
                                  operationMenuKey === child.key
                                    ? "bg-primary/10 font-medium text-primary"
                                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                                }`}
                              >
                                {child.label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                {/* Right Content */}
                <div className="min-w-0 flex-1 overflow-y-auto p-4" style={{ wordBreak: "break-word" }}>
                  {renderOperationContent()}
                </div>
              </div>
            </>
          )}

          {/* ============ 线下调研模块 ============ */}
          {activeTab === "pre" &&
            renderStatusGate(
              <div>
                <div className="mb-6">
                  <div className="inline-flex rounded-lg bg-muted p-1">
                    {["调研前", "调研中", "调研后"].map((label, i) => (
                      <button
                        key={label}
                        className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
                          i === 0
                            ? "bg-background shadow-sm"
                            : "text-muted-foreground"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                <Card>
                  <CardContent className="flex items-center justify-center p-12">
                    <p className="text-muted-foreground">调研前内容（待开发）</p>
                  </CardContent>
                </Card>
              </div>
            )}

          {/* ============ 桌面研究模块 ============ */}
          {activeTab === "in" &&
            renderStatusGate(
              <Card>
                <CardContent className="p-5">
                  <h3 className="mb-3 text-sm font-medium">项目进行阶段</h3>
                  <div className="flex items-center justify-center p-12">
                    <p className="text-muted-foreground">项目进行阶段内容（待开发）</p>
                  </div>
                </CardContent>
              </Card>
            )}

          {/* ============ 文本编制模块 ============ */}
          {activeTab === "post" &&
            renderStatusGate(
              <Card>
                <CardContent className="flex items-center justify-center p-12">
                  <Button size="lg" onClick={() => setWritingModalOpen(true)}>
                    <Plus className="mr-2 h-5 w-5" />
                    开始写作
                  </Button>
                </CardContent>
              </Card>
            )}
        </div>
      </div>

      {/* Create Todo Modal */}
      <Dialog open={todoModalOpen} onOpenChange={setTodoModalOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>创建待办事项</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            {currentUserRole === "owner" && (
              <div>
                <Label className="mb-1.5 block text-sm">接收者</Label>
                <Select
                  value={todoReceivers[0] || ""}
                  onValueChange={(v) => setTodoReceivers(v ? [v] : [])}
                  disabled={todoSubmitting}
                >
                  <SelectTrigger className="h-9 w-full text-sm">
                    <SelectValue placeholder="请选择接收者（默认自己）" />
                  </SelectTrigger>
                  <SelectContent>
                    {members.map((m) => (
                      <SelectItem key={m.username} value={m.username}>{m.username}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div>
              <Label className="mb-1.5 block text-sm">完成时间</Label>
              <Select value={todoDueTime} onValueChange={setTodoDueTime} disabled={todoSubmitting}>
                <SelectTrigger className="h-9 w-full text-sm">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TODO_DUE_OPTIONS.map((opt) => (
                    <SelectItem key={opt} value={opt}>{opt}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="mb-1.5 block text-sm">待办事项标题</Label>
              <Input
                placeholder="请输入待办事项标题"
                value={todoTitle}
                onChange={(e) => setTodoTitle(e.target.value)}
                maxLength={100}
                disabled={todoSubmitting}
              />
            </div>
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <Label className="text-sm">待办事项内容</Label>
                <Button
                  variant="link"
                  size="sm"
                  className="h-auto p-0"
                  onClick={handleTodoAiGenerate}
                  disabled={todoAiGenerating}
                >
                  {todoAiGenerating ? (
                    <>
                      <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" />
                      AI生成中
                    </>
                  ) : (
                    "AI帮我写"
                  )}
                </Button>
              </div>
              <textarea
                className="w-full min-h-[100px] rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
                placeholder="请输入待办事项内容"
                value={todoContent}
                onChange={(e) => setTodoContent(e.target.value)}
                maxLength={500}
                disabled={todoSubmitting}
              />
              <p className="mt-1 text-right text-xs text-muted-foreground">
                {todoContent.length}/500
              </p>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setTodoModalOpen(false)} disabled={todoSubmitting}>
              取消
            </Button>
            <Button onClick={handleSubmitTodo} disabled={todoSubmitting || !todoTitle.trim()}>
              {todoSubmitting ? "下发中..." : "下发待办事项"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Todo Detail Dialog */}
      <Dialog open={!!todoDetailItem} onOpenChange={(open) => { if (!open) setTodoDetailItem(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{todoDetailItem?.title || "待办详情"}</DialogTitle>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
            <div>
              <span className="font-medium text-muted-foreground">创建人</span>
              <p className="mt-0.5">{todoDetailItem?.created_by || "-"}</p>
            </div>
            <div>
              <span className="font-medium text-muted-foreground">项目ID</span>
              <p className="mt-0.5">{String(todoDetailItem?.project_id ?? projectId)}</p>
            </div>
            <div>
              <span className="font-medium text-muted-foreground">完成时限</span>
              <p className="mt-0.5">{todoDetailItem?.duration_type || "-"}</p>
            </div>
            <div>
              <span className="font-medium text-muted-foreground">创建时间</span>
              <p className="mt-0.5">{todoDetailItem?.created_at ? formatDate(todoDetailItem.created_at) : "-"}</p>
            </div>
            <div>
              <span className="font-medium text-muted-foreground">结束时间</span>
              <p className="mt-0.5">{todoDetailItem?.end_time ? formatDate(todoDetailItem.end_time) : "无限制"}</p>
            </div>
            <div>
              <span className="font-medium text-muted-foreground">状态</span>
              <p className="mt-0.5">
                <Badge variant={getTodoStatusBadge(todoDetailItem?.status || "").variant} className="text-xs">
                  {getTodoStatusBadge(todoDetailItem?.status || "").text}
                </Badge>
              </p>
            </div>
            <div className="col-span-2">
              <span className="font-medium text-muted-foreground">内容</span>
              <p className="mt-0.5 whitespace-pre-wrap">{todoDetailItem?.content || "-"}</p>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setTodoDetailItem(null)}>关闭</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Share File Modal */}
      <FilePickerModal
        open={shareModalOpen}
        onOpenChange={setShareModalOpen}
        onSubmit={handleShareFileSubmit}
        title="共享文件"
        confirmText="确认共享"
      />

      {/* Edit Project Name Modal */}
      <Dialog open={editModalOpen} onOpenChange={setEditModalOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>编辑项目名称</DialogTitle>
          </DialogHeader>
          <div className="py-4">
            <Input
              value={editProjectName}
              onChange={(e) => setEditProjectName(e.target.value)}
              placeholder="请输入项目名称"
              maxLength={100}
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditModalOpen(false)} disabled={savingProject}>
              取消
            </Button>
            <Button onClick={handleSaveProjectName} disabled={savingProject}>
              {savingProject ? "保存中..." : "保存"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Manage Members Modal */}
      <Dialog open={memberModalOpen} onOpenChange={setMemberModalOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>管理项目成员</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            {/* Members table */}
            <div className="overflow-x-auto rounded-md border">
              <table className="w-full">
                <thead>
                  <tr className="border-b bg-muted/50 text-left text-xs font-medium text-muted-foreground">
                    <th className="px-4 py-2">成员</th>
                    <th className="w-32 px-4 py-2">权限</th>
                    <th className="w-16 px-4 py-2 text-center">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {members.length === 0 ? (
                    <tr>
                      <td colSpan={3} className="px-4 py-4 text-center text-muted-foreground text-sm">暂无成员</td>
                    </tr>
                  ) : (
                    members.map((m) => {
                      const isOnlyOwner = m.role === "owner" && members.filter((x) => x.role === "owner").length <= 1;
                      return (
                        <tr key={m.username} className="text-sm">
                          <td className="px-4 py-2 font-medium">{m.username}</td>
                          <td className="px-4 py-2">
                            {canEditProject ? (
                              <Select
                                value={m.role}
                                onValueChange={(v) => handleChangeMemberRole(m.username, v as "owner" | "editor" | "viewer")}
                                disabled={memberActionLoading || isOnlyOwner}
                              >
                                <SelectTrigger className="h-8 w-28 text-xs">
                                  <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                  <SelectItem value="owner">管理员</SelectItem>
                                  <SelectItem value="editor">编辑</SelectItem>
                                  <SelectItem value="viewer">仅查看</SelectItem>
                                </SelectContent>
                              </Select>
                            ) : (
                              <span className="text-muted-foreground">
                                {m.role === "owner" ? "管理员" : m.role === "editor" ? "编辑" : "仅查看"}
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2 text-center">
                            {canEditProject && (
                              <Button
                                variant="link"
                                size="sm"
                                className="h-auto p-0 text-red-500"
                                disabled={memberActionLoading || isOnlyOwner}
                                onClick={() => handleRemoveMember(m.username, m.role)}
                              >
                                移除
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
            {/* Add members */}
            <div>
              <div className="mb-2 text-sm font-medium">新增成员</div>
              <div className="flex items-center gap-2">
                <Select
                  value={newMemberNames[0] || ""}
                  onValueChange={(v) => setNewMemberNames(v ? [v] : [])}
                  disabled={memberActionLoading}
                >
                  <SelectTrigger className="h-8 flex-1 text-xs">
                    <SelectValue placeholder="请选择成员" />
                  </SelectTrigger>
                  <SelectContent>
                    {availableUsers.map((u) => (
                      <SelectItem key={u} value={u}>{u}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Select
                  value={newMemberRole}
                  onValueChange={(v) => setNewMemberRole(v as "editor" | "viewer")}
                  disabled={memberActionLoading}
                >
                  <SelectTrigger className="h-8 w-28 text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="editor">编辑</SelectItem>
                    <SelectItem value="viewer">仅查看</SelectItem>
                  </SelectContent>
                </Select>
                <Button size="sm" onClick={handleAddMembers} disabled={memberActionLoading || newMemberNames.length === 0}>
                  {memberActionLoading ? "添加中..." : "添加"}
                </Button>
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setMemberModalOpen(false)} disabled={memberActionLoading}>
              关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Start Writing Modal */}
      <Dialog open={writingModalOpen} onOpenChange={setWritingModalOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>选择写作类型</DialogTitle>
          </DialogHeader>
          <div className="py-4">
            <p className="mb-4 text-sm font-medium">请选择写作类型：</p>
            <RadioGroup
              value={writingType || ""}
              onValueChange={(v) => setWritingType(v as "规划咨询")}
            >
              <div className="flex items-center space-x-2 py-1">
                <RadioGroupItem value="调研写作" id="type-research" disabled />
                <Label htmlFor="type-research" className="text-sm text-muted-foreground">
                  调研写作
                </Label>
              </div>
              <div className="flex items-center space-x-2 py-1">
                <RadioGroupItem value="规划咨询" id="type-planning" />
                <Label htmlFor="type-planning" className="text-sm">
                  规划咨询
                </Label>
              </div>
            </RadioGroup>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setWritingModalOpen(false)}>
              取消
            </Button>
            <Button onClick={handleStartWriting}>确认</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ==================== Dashboard View (no project_id) ====================

function ProjectDashboard() {
  const { user } = useAuth();
  const username = user?.username ?? "";

  const [activeTab, setActiveTab] = useState<"joined" | "created">("joined");

  const [createdProjectsCount, setCreatedProjectsCount] = useState(0);
  const [preCount, setPreCount] = useState(0);
  const [inCount, setInCount] = useState(0);
  const [postCount, setPostCount] = useState(0);

  const [joinedProjectsCount, setJoinedProjectsCount] = useState(0);
  const [joinedPreCount, setJoinedPreCount] = useState(0);
  const [joinedInCount, setJoinedInCount] = useState(0);
  const [joinedPostCount, setJoinedPostCount] = useState(0);

  const [calendarProjectsData, setCalendarProjectsData] = useState<Array<Record<string, unknown>>>([]);

  const [totalChars, setTotalChars] = useState(0);
  const [todoTotal, setTodoTotal] = useState(0);
  const [taskSectionTotal, setTaskSectionTotal] = useState(0);
  const [nearOverdueCount, setNearOverdueCount] = useState(0);

  const calendarRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (activeTab !== "created" || !username) return;
    (async () => {
      try {
        const res = await get_user_projects(username);
        const body = res as Record<string, unknown> | null;
        const projects = Array.isArray(body?.projects) ? body.projects : [];
        setCreatedProjectsCount(projects.length);
        setCalendarProjectsData(projects);
        let p1 = 0, p2 = 0, p3 = 0;
        for (const p of projects) {
          const s = (p as Record<string, unknown>).status as number;
          if (s === 1) p1++;
          else if (s === 2) p2++;
          else if (s === 3) p3++;
        }
        setPreCount(p1); setInCount(p2); setPostCount(p3);
      } catch {
        setCreatedProjectsCount(0); setPreCount(0); setInCount(0); setPostCount(0);
      }
    })();
  }, [activeTab, username]);

  useEffect(() => {
    if (activeTab !== "joined" || !username) return;
    (async () => {
      try {
        const res = await get_user_memberships(username);
        const body = res as Record<string, unknown>;
        const memberships = Array.isArray(body?.memberships) ? body.memberships : [];
        setJoinedProjectsCount(memberships.length);
        setCalendarProjectsData(memberships);
        let p1 = 0, p2 = 0, p3 = 0;
        for (const m of memberships) {
          const s = (m as Record<string, unknown>).status as number;
          if (s === 1) p1++;
          else if (s === 2) p2++;
          else if (s === 3) p3++;
        }
        setJoinedPreCount(p1); setJoinedInCount(p2); setJoinedPostCount(p3);
      } catch {
        setJoinedProjectsCount(0); setJoinedPreCount(0); setJoinedInCount(0); setJoinedPostCount(0);
      }
    })();
  }, [activeTab, username]);

  useEffect(() => {
    if (!username) return;
    (async () => {
      try {
        const todosRes = await get_user_todos(username, { page: 1, page_size: 1 });
        const todosBody = todosRes as Record<string, unknown> | null;
        const items = Array.isArray(todosBody?.items) ? todosBody.items : [];
        const total = Number(todosBody?.total ?? items.length ?? 0);
        setTodoTotal(Number.isFinite(total) ? total : 0);
        const now = Date.now();
        const oneDayMs = 24 * 60 * 60 * 1000;
        const nearCount = (items as Array<Record<string, unknown>>).reduce((count, item) => {
          const status = String(item?.status || "").toLowerCase();
          if (["completed", "cancelled"].includes(status)) return count;
          if (!item?.end_time) return count;
          const endTime = new Date(item.end_time as string).getTime();
          if (isNaN(endTime)) return count;
          const diff = endTime - now;
          return diff > 0 && diff <= oneDayMs ? count + 1 : count;
        }, 0);
        setNearOverdueCount(nearCount);
      } catch {
        setTodoTotal(0); setNearOverdueCount(0);
      }
      try {
        const membershipsRes = await get_user_memberships(username);
        const body = membershipsRes as Record<string, unknown>;
        const memberships = Array.isArray(body?.memberships) ? body.memberships : [];
        const projectIds = (memberships as Array<Record<string, unknown>>)
          .map((m) => m?.project_id)
          .filter((id) => id !== undefined && id !== null);
        if (projectIds.length === 0) { setTaskSectionTotal(0); setTotalChars(0); return; }
        const sectionsRes = await get_project_assignee_sections(projectIds as Array<string | number>, username);
        const secBody = sectionsRes as Record<string, unknown>;
        const sections =
          Array.isArray(secBody?.items) ? secBody.items :
          Array.isArray(secBody?.sections) ? secBody.sections :
          Array.isArray(secBody?.data) ? secBody.data :
          Array.isArray(sectionsRes) ? sectionsRes : [];
        setTaskSectionTotal((sections as Array<unknown>).length);
        const chars =
          typeof secBody?.total_chars === "number" ? secBody.total_chars :
          secBody?.data && typeof (secBody.data as Record<string, unknown>)?.total_chars === "number"
            ? (secBody.data as Record<string, unknown>).total_chars as number : 0;
        setTotalChars(Number(chars) || 0);
      } catch {
        setTaskSectionTotal(0); setTotalChars(0);
      }
    })();
  }, [username]);

  const now = new Date();
  const year = now.getFullYear();
  const month = now.getMonth();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const firstDayOfWeek = new Date(year, month, 1).getDay();

  const dateProjectsMap: Record<string, string[]> = {};
  for (const item of calendarProjectsData) {
    const dateStr = activeTab === "created"
      ? item?.created_at as string
      : (item as Record<string, unknown>)?.added_at as string || item?.created_at as string;
    if (!dateStr) continue;
    try {
      const d = new Date(dateStr);
      if (d.getFullYear() === year && d.getMonth() === month) {
        const key = String(d.getDate());
        if (!dateProjectsMap[key]) dateProjectsMap[key] = [];
        dateProjectsMap[key].push((item?.name as string) || "未知项目");
      }
    } catch { /* skip */ }
  }

  const weekDays = ["日", "一", "二", "三", "四", "五", "六"];
  const formatCount = (n: number) => {
    if (n >= 10000) return (n / 10000).toFixed(1) + "万";
    return n.toLocaleString();
  };

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      <div className="mx-auto w-full max-w-5xl px-6 py-6">
        <h1 className="mb-6 text-2xl font-bold">项目总览</h1>
        <div className="mb-4 inline-flex rounded-lg bg-muted p-1">
          <button
            onClick={() => setActiveTab("joined")}
            className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${activeTab === "joined" ? "bg-background shadow-sm" : "text-muted-foreground hover:text-foreground"}`}
          >
            我参与的项目
          </button>
          <button
            onClick={() => setActiveTab("created")}
            className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${activeTab === "created" ? "bg-background shadow-sm" : "text-muted-foreground hover:text-foreground"}`}
          >
            我创建的项目
          </button>
        </div>

        <div className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-4">
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">{activeTab === "created" ? "我创建的项目总数" : "参与的项目总数"}</span><span className="text-2xl font-bold">{activeTab === "created" ? createdProjectsCount : joinedProjectsCount}</span></CardContent></Card>
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">已创建的项目</span><span className="text-2xl font-bold">{activeTab === "created" ? preCount : joinedPreCount}</span></CardContent></Card>
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">进行中的项目</span><span className="text-2xl font-bold">{activeTab === "created" ? inCount : joinedInCount}</span></CardContent></Card>
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">已完成的项目</span><span className="text-2xl font-bold">{activeTab === "created" ? postCount : joinedPostCount}</span></CardContent></Card>
        </div>

        <div className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-4">
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">输出成果文件</span><span className="text-2xl font-bold">{formatCount(taskSectionTotal)}</span></CardContent></Card>
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">生成字符数</span><span className="text-2xl font-bold">{formatCount(totalChars)}</span></CardContent></Card>
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">完成待办事项</span><span className="text-2xl font-bold">{formatCount(todoTotal)}</span></CardContent></Card>
          <Card><CardContent className="flex flex-col gap-2 p-5"><span className="text-sm text-muted-foreground">处理任务</span><span className="text-2xl font-bold">{formatCount(taskSectionTotal)}</span></CardContent></Card>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
          <Card className="lg:col-span-3">
            <CardContent className="flex h-full flex-col p-4">
              <h3 className="mb-3 text-sm font-medium">项目任务日历</h3>
              <div ref={calendarRef}>
                <div className="mb-1 grid grid-cols-7">
                  {weekDays.map((d) => <div key={d} className="text-center text-xs text-muted-foreground">{d}</div>)}
                </div>
                <div className="grid grid-cols-7 gap-1">
                  {Array.from({ length: firstDayOfWeek }).map((_, i) => <div key={`empty-${i}`} className="aspect-square" />)}
                  {Array.from({ length: daysInMonth }).map((_, i) => {
                    const day = i + 1;
                    const projects = dateProjectsMap[String(day)] || [];
                    const hasProjects = projects.length > 0;
                    return (
                      <div key={day} className={`flex aspect-square items-center justify-center rounded text-xs font-medium ${hasProjects ? "bg-red-500 text-white" : "bg-blue-50 text-gray-600 dark:bg-blue-950 dark:text-gray-400"}`} title={hasProjects ? projects.join("\n") : "无项目"}>
                        {day}
                      </div>
                    );
                  })}
                </div>
                <div className="mt-2 flex items-center gap-4 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1"><span className="inline-block h-3 w-3 rounded bg-blue-50 dark:bg-blue-950" /> 无项目</span>
                  <span className="flex items-center gap-1"><span className="inline-block h-3 w-3 rounded bg-red-500" /> 有项目</span>
                </div>
              </div>
            </CardContent>
          </Card>
          <Card className="flex h-full flex-col lg:col-span-1">
            <CardContent className="flex flex-1 flex-col items-center justify-center p-6">
              <h3 className="mb-4 text-sm font-medium">待办预警</h3>
              <div className="flex h-28 w-28 items-center justify-center rounded-full border-4 border-red-500 shadow-lg">
                <span className="text-3xl font-bold text-red-500">{nearOverdueCount}</span>
              </div>
              <p className="mt-3 text-center text-sm text-muted-foreground">即将超时的待办事项</p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

// ==================== Page Root ====================

function ProjectPageContent() {
  const searchParams = useSearchParams();
  const projectId = searchParams.get("project_id");

  if (projectId) {
    return <ProjectDetailView projectId={projectId} />;
  }
  return <ProjectDashboard />;
}

export default function ProjectPage() {
  return (
    <Suspense
      fallback={
        <div className="flex flex-1 flex-col overflow-auto px-6 py-6">
          <div className="mx-auto w-full max-w-5xl">
            <div className="space-y-3 py-8">
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="h-16 w-full animate-pulse rounded bg-muted" />
              ))}
            </div>
          </div>
        </div>
      }
    >
      <ProjectPageContent />
    </Suspense>
  );
}
