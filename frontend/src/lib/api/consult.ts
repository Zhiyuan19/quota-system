import axios from "axios";
import Cookies from "js-cookie";

const CONSULT_BASE_URL =
  process.env.NEXT_PUBLIC_CONSULT_API_URL || "/consult-api";

const consultClient = axios.create({
  baseURL: CONSULT_BASE_URL,
  timeout: 60000,
  headers: { "Content-Type": "application/json" },
});

// Auth interceptor — mirrors the TeleChat apiClient pattern
consultClient.interceptors.request.use((config) => {
  const token = Cookies.get("accessToken");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Generic API response type (backend returns arbitrary JSON)
type ApiData = Record<string, unknown>;

// ==================== LLM 接口（统一走后端） ====================

export async function generate_section(params: {
  heading_level: number;
  title: string;
  article_title: string;
  parent_summary?: string;
}): Promise<{ success: boolean; content?: string; error?: string }> {
  const { data } = await consultClient.post("/generate_section", params);
  const body = data as ApiData;
  return {
    success: !!body.success,
    content: body.content as string | undefined,
    error: body.error as string | undefined,
  };
}

export async function ai_write(params: {
  text: string;
  mode: string;
  knowledge_ref?: string;
}): Promise<{ success: boolean; content?: string; error?: string }> {
  const { data } = await consultClient.post("/ai_write", params);
  const body = data as ApiData;
  return {
    success: !!body.success,
    content: body.content as string | undefined,
    error: body.error as string | undefined,
  };
}

export async function ai_chat(params: {
  message: string;
}): Promise<{ success: boolean; answer?: string; error?: string }> {
  const { data } = await consultClient.post("/ai_chat", params);
  const body = data as ApiData;
  return {
    success: !!body.success,
    answer: body.answer as string | undefined,
    error: body.error as string | undefined,
  };
}

export async function clean_transcript(params: {
  text: string;
}): Promise<{ success: boolean; cleaned_text?: string; error?: string }> {
  const { data } = await consultClient.post("/clean_transcript", params);
  const body = data as ApiData;
  return {
    success: !!body.success,
    cleaned_text: body.cleaned_text as string | undefined,
    error: body.error as string | undefined,
  };
}

// ==================== User & Membership ====================

export async function fetchNormalUserUsernames(): Promise<string[]> {
  const { data } = await consultClient.get("/admin/normaluser/usernames");
  const body = data as ApiData;
  const inner = body.data as ApiData | undefined;
  return (inner?.username as string[]) || [];
}

export async function get_user_memberships(
  username: string
): Promise<ApiData> {
  const res = await consultClient.get(
    `/project_members/user/${encodeURIComponent(username)}`
  );
  return res.data as ApiData;
}

// ==================== Project Members & Assignee Sections ====================

export async function get_project_members(
  project_id: string | number
): Promise<ApiData> {
  const res = await consultClient.get(`/projects/${project_id}/members`);
  return res.data as ApiData;
}

export async function get_project_assignee_sections(
  project_ids: Array<string | number>,
  username: string,
  page?: number,
  page_size?: number
): Promise<ApiData> {
  const payload: Record<string, unknown> = { project_ids };
  if (typeof page === "number") payload.page = page;
  if (typeof page_size === "number") payload.page_size = page_size;
  const res = await consultClient.post(
    `/projects/assignees/${encodeURIComponent(username)}/sections`,
    payload
  );
  return res.data as ApiData;
}

export async function get_all_assignee_sections(
  project_ids: Array<string | number>,
  username: string
): Promise<ApiData> {
  const res = await consultClient.post(
    `/assignees/${encodeURIComponent(username)}/all-sections`,
    { project_ids }
  );
  return res.data as ApiData;
}

// ==================== Knowledge Base Search ====================

export async function search_project_knowledge(
  project_id: string | number,
  query: string,
  dataset_id: string
): Promise<ApiData> {
  const res = await consultClient.post(`/projects/${project_id}/search`, {
    query,
    dataset_id,
  });
  return res.data as ApiData;
}

export async function search_llm_wiki(
  project_id: string | number,
  query: string
): Promise<ApiData> {
  const res = await consultClient.post(`/projects/${project_id}/llm-wiki/search`, {
    query,
  });
  return res.data as ApiData;
}

// ==================== Table of Contents (TOC) ====================

export async function generate_table_of_content(params: {
  title: string;
  keywords?: string;
  details?: string;
  file_ids?: Array<number | string>;
  urls?: string[];
}): Promise<string | null> {
  const res = await consultClient.post("/table_of_content", params);
  const body = res.data as ApiData;
  const inner = body.data as ApiData | undefined;
  const answer = inner?.answer ?? body.answer ?? null;
  return typeof answer === "string" ? answer : null;
}

// ==================== Document Outline CRUD ====================

export async function save_document_outline(
  payload: Record<string, unknown>,
  options: { projectId?: number; userId?: string; createdBy?: string }
): Promise<ApiData> {
  const body: Record<string, unknown> = { ...payload };
  if (typeof options.projectId === "number") {
    body.project_id = options.projectId;
    delete body.user_id;
  } else if (options.userId) {
    body.user_id = options.userId;
    delete body.project_id;
  }
  const createdBy = (options.createdBy ?? options.userId)?.trim();
  if (!createdBy) {
    throw new Error("缺少创建者：请先登录");
  }
  body.created_by = createdBy;
  const res = await consultClient.post("/document_outlines", body);
  const data = res.data as ApiData;
  if (data?.success === false) {
    throw new Error(
      (typeof data.error === "string" && data.error) || "保存文档大纲失败",
    );
  }
  return data;
}

export async function get_document_outline(
  outline_id: string | number
): Promise<ApiData> {
  const res = await consultClient.get(`/document_outlines/${outline_id}`);
  return res.data as ApiData;
}

export async function update_document_section(
  section_id: string | number,
  content: string,
  expected_updated_at?: string
): Promise<ApiData> {
  const body: Record<string, unknown> = { content };
  if (expected_updated_at) body.expected_updated_at = expected_updated_at;
  const res = await consultClient.put(
    `/document_sections/${section_id}`,
    body
  );
  return res.data as ApiData;
}

export async function delete_document_section(
  section_id: string | number
): Promise<ApiData> {
  const res = await consultClient.delete(`/document_sections/${section_id}`);
  return res.data as ApiData;
}

export async function delete_document_outline(
  outline_id: string | number
): Promise<ApiData> {
  const res = await consultClient.delete(`/document_outlines/${outline_id}`);
  return res.data as ApiData;
}

// ==================== Keywords ====================

export async function extract_keywords(
  text_content: string
): Promise<ApiData> {
  const res = await consultClient.post("/extract_keywords", { text_content });
  return res.data as ApiData;
}

// ==================== File Management ====================

export async function list_uploaded_files(
  params?: Record<string, unknown>
): Promise<ApiData> {
  const res = await consultClient.get("/list_files", { params });
  return res.data as ApiData;
}

export async function delete_uploaded_file(
  filename: string
): Promise<ApiData | null> {
  try {
    const form = new FormData();
    form.append("filename", filename);
    const res = await consultClient.post("/delete_file", form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return res.data as ApiData;
  } catch (error) {
    console.error("Error deleting uploaded file:", error);
    return null;
  }
}

export async function uploads_recording(
  file: File,
  user: string
): Promise<ApiData> {
  const form = new FormData();
  form.append("file", file);
  form.append("uploader", user);
  const res = await consultClient.post("/upload_file", form, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 120000,
  });
  return res.data as ApiData;
}

// ==================== Audio Transcription ====================

export async function convert_to_word(
  filename: string,
  engine: string = "funasr"
): Promise<ApiData> {
  const res = await consultClient.post("/convert_to_word", { filename, engine });
  return res.data as ApiData;
}

export async function get_task_status(
  taskId: string
): Promise<{ status: string; success: boolean } | null> {
  if (!taskId) return null;
  try {
    const res = await consultClient.get(
      `/task_status/${encodeURIComponent(taskId)}`
    );
    return res.data as { status: string; success: boolean };
  } catch (error) {
    console.error("Error getting task status:", error);
    return null;
  }
}

// ==================== Web Search & Favorites ====================

export async function searchEngineQuery(
  q: string,
  pageno: number = 1,
  categories: string = "general",
  format: "json" | "html" = "json"
): Promise<ApiData | string> {
  const searchEngineUrl =
    process.env.NEXT_PUBLIC_SEARCH_ENGINE_URL || "/search-engine";
  const form = new URLSearchParams();
  form.append("q", q);
  form.append("format", format);
  form.append("pageno", String(pageno));
  form.append("categories", categories);
  const res = await fetch(`${searchEngineUrl}/search`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return format === "json" ? res.json() : res.text();
}

export async function getUserFavorites(
  username: string
): Promise<ApiData> {
  const res = await consultClient.get(
    `/news/favorite?username=${encodeURIComponent(username)}`
  );
  return res.data as ApiData;
}

// ==================== Project Management ====================

export async function create_project(payload: {
  name: string;
  created_by: string;
  members: string[];
  ai_outline?: unknown;
  file_ids?: string[];
}): Promise<ApiData> {
  const name = payload.name?.trim();
  const created_by = payload.created_by?.trim();
  const members = (payload.members ?? [])
    .map((m) => String(m).trim())
    .filter(Boolean);
  const { ai_outline = null, file_ids = [] } = payload;

  if (!name || !created_by || members.length === 0) {
    throw new Error(
      "参数错误：name、created_by、members 为必填，且 members 需为非空数组",
    );
  }

  const res = await consultClient.post("/projects", {
    name,
    created_by,
    owner: created_by,
    ai_outline,
    members,
    file_ids,
  });
  const data = res.data as ApiData;

  const nested = data?.project as ApiData | undefined;
  if (nested && nested.success === false) {
    throw new Error(
      (typeof nested.error === "string" && nested.error) || "项目创建失败",
    );
  }
  if (data?.success === false) {
    throw new Error(
      (typeof data.error === "string" && data.error) || "项目创建失败",
    );
  }

  return data;
}

export async function update_project_member_role(
  project_id: string | number,
  username: string,
  role: "owner" | "editor" | "viewer"
): Promise<ApiData | null> {
  if (!project_id) throw new Error("参数错误：project_id 不能为空");
  if (!username || String(username).trim() === "") throw new Error("参数错误：username 不能为空");
  if (!role) throw new Error("参数错误：role 不能为空");
  try {
    const res = await consultClient.put(
      `/projects/${project_id}/members/${encodeURIComponent(username)}`,
      { role }
    );
    return res.data as ApiData;
  } catch (error) {
    console.error("Error updating member role:", error);
    return null;
  }
}

// ==================== News / Search Favorites ====================

export async function favoriteSearchResult(
  username: string,
  url: string,
  title?: string,
  content?: string,
  engine?: string
): Promise<ApiData | null> {
  try {
    const res = await consultClient.post("/news/favorite", {
      username,
      url,
      title,
      content,
      engine,
    });
    return res.data as ApiData;
  } catch (error) {
    console.error("Error favoriting search result:", error);
    return null;
  }
}

// ==================== Recycle Bin ====================

export async function list_recycle_bin_files(
  username: string,
  page?: number,
  page_size?: number
): Promise<ApiData | null> {
  try {
    const params = new URLSearchParams({ uploader: username });
    if (page !== undefined) params.append("page", String(page));
    if (page_size !== undefined) params.append("page_size", String(page_size));
    const res = await fetch(
      `${CONSULT_BASE_URL}/list_recycle_bin?${params.toString()}`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error fetching recycle bin files:", error);
    return null;
  }
}

export async function restore_file(file_id: number): Promise<ApiData | null> {
  if (!file_id || file_id <= 0) throw new Error("file_id不能为空且必须大于0");
  try {
    const formData = new URLSearchParams();
    formData.append("file_id", String(file_id));
    const res = await fetch(`${CONSULT_BASE_URL}/restore_file`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: formData.toString(),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error restoring file:", error);
    return null;
  }
}

export async function permanently_delete_file(
  file_id: number
): Promise<ApiData | null> {
  if (!file_id || file_id <= 0) throw new Error("file_id不能为空且必须大于0");
  try {
    const formData = new URLSearchParams();
    formData.append("file_id", String(file_id));
    const res = await fetch(`${CONSULT_BASE_URL}/permanently_delete_file`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: formData.toString(),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error permanently deleting file:", error);
    return null;
  }
}

// ==================== User Projects ====================

export async function get_project(
  project_id: string | number
): Promise<ApiData | null> {
  if (!project_id) throw new Error("project_id 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error getting project:", error);
    return null;
  }
}

export async function get_user_projects(
  username: string
): Promise<ApiData | null> {
  if (!username) throw new Error("username 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/user/${encodeURIComponent(username)}`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error getting user projects:", error);
    return null;
  }
}

// ==================== Project Todos ====================

export async function get_user_todos(
  username: string,
  params?: { page?: number; page_size?: number; project_id?: string | number }
): Promise<ApiData | null> {
  if (!username) throw new Error("username 不能为空");
  try {
    const sp = new URLSearchParams({ username });
    if (typeof params?.page === "number") sp.append("page", String(params.page));
    if (typeof params?.page_size === "number")
      sp.append("page_size", String(params.page_size));
    if (params?.project_id !== undefined && params?.project_id !== null)
      sp.append("project_id", String(params.project_id));
    const res = await fetch(`${CONSULT_BASE_URL}/todos?${sp.toString()}`, {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error fetching user todos:", error);
    return null;
  }
}

export async function get_project_todos(
  project_id: string | number,
  params?: { page?: number; page_size?: number; created_by?: string }
): Promise<ApiData | null> {
  if (!project_id) throw new Error("project_id 不能为空");
  try {
    const sp = new URLSearchParams();
    if (typeof params?.page === "number") sp.append("page", String(params.page));
    if (typeof params?.page_size === "number")
      sp.append("page_size", String(params.page_size));
    if (typeof params?.created_by === "string" && params.created_by.trim())
      sp.append("created_by", params.created_by);
    const query = sp.toString();
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/todos${query ? `?${query}` : ""}`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error fetching project todos:", error);
    return null;
  }
}

export async function create_project_todo(
  project_id: string | number,
  payload: {
    title: string;
    content: string;
    duration_type: string;
    created_by: string;
    members: string[];
  }
): Promise<ApiData | null> {
  if (!project_id) throw new Error("project_id 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/todos`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error creating project todo:", error);
    return null;
  }
}

export async function update_todo_member_status(
  to_do_id: string | number,
  username: string,
  status: "pending" | "in_progress" | "completed" | "cancelled",
  completed_at?: string
): Promise<ApiData | null> {
  if (!to_do_id) throw new Error("to_do_id 不能为空");
  if (!username || String(username).trim() === "") throw new Error("username 不能为空");
  if (!status || !["pending", "in_progress", "completed", "cancelled"].includes(status)) {
    throw new Error("status 必须为 pending/in_progress/completed/cancelled 之一");
  }
  if (status === "completed" && (!completed_at || String(completed_at).trim() === "")) {
    throw new Error("当 status 为 completed 时，completed_at 不能为空");
  }
  try {
    const encodedUsername = encodeURIComponent(username);
    const body: Record<string, string> = { status };
    if (status === "completed" && completed_at) body.completed_at = completed_at;
    const res = await fetch(
      `${CONSULT_BASE_URL}/todos/${to_do_id}/members/${encodedUsername}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    );
    if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
    return await res.json();
  } catch (error) {
    console.error("Error updating todo member status:", error);
    console.warn("Failed to update todo member status. Please check the server.");
    return null;
  }
}

export async function generate_todo_content(payload: {
  title: string;
}): Promise<ApiData | null> {
  if (!payload?.title || String(payload.title).trim() === "") {
    throw new Error("参数错误：title 不能为空");
  }
  try {
    const res = await fetch(`${CONSULT_BASE_URL}/todos/generate_content`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
    const data = await res.json();
    return data;
  } catch (error) {
    console.error("Error generating todo content:", error);
    console.warn("Failed to generate todo content. Please check the server.");
    return null;
  }
}

// ==================== Project Management ====================

export async function get_project_files(
  project_id: string | number
): Promise<ApiData | null> {
  if (!project_id) throw new Error("project_id 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/files`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error getting project files:", error);
    return null;
  }
}

export async function get_llm_wiki_queue_status(
  project_id: string | number
): Promise<{ items: Array<{ sourcePath: string; status: string; error?: string }> } | null> {
  if (!project_id) throw new Error("project_id 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/llm-wiki/queue`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const body = await res.json() as Record<string, unknown>;
    return { items: (body?.items as Array<{ sourcePath: string; status: string }>) || [] };
  } catch (error) {
    console.error("Error getting LLM Wiki queue status:", error);
    return null;
  }
}

export async function add_project_files(
  project_id: string | number,
  file_ids: number[],
  added_by: string
): Promise<ApiData | null> {
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/files`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_ids, added_by }),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error adding project files:", error);
    return null;
  }
}

export async function add_project_members(
  project_id: string | number,
  payload: { usernames: string[]; role: "owner" | "editor" | "viewer" }
): Promise<ApiData | null> {
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/members`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error adding project members:", error);
    return null;
  }
}

export async function remove_project_member(
  project_id: string | number,
  username: string
): Promise<ApiData | null> {
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}/members/${encodeURIComponent(username)}`,
      { method: "DELETE", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error removing project member:", error);
    return null;
  }
}

export async function update_project(
  project_id: string | number,
  payload: { name?: string; status?: number }
): Promise<ApiData | null> {
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error updating project:", error);
    return null;
  }
}

export async function delete_project(
  project_id: string | number
): Promise<ApiData | null> {
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/projects/${project_id}`,
      { method: "DELETE", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error deleting project:", error);
    return null;
  }
}

export async function get_project_document_outlines(
  project_id: string | number,
  page: number = 1,
  page_size: number = 10
): Promise<ApiData> {
  const params = new URLSearchParams({
    project_id: String(project_id),
    page: String(page),
    page_size: String(page_size),
  });
  const res = await consultClient.get(
    `/document_outlines?${params.toString()}`
  );
  return res.data as ApiData;
}

// ==================== Transcription Preview & AI Content ====================

function withAuthHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = Cookies.get("accessToken");
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...extra,
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

export async function preview_transcribed_text(
  filename: string
): Promise<{ content: string; success: boolean } | null> {
  if (!filename) throw new Error("filename 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/preview/${encodeURIComponent(filename)}`,
      { method: "GET", headers: withAuthHeaders() }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as { content: string; success: boolean };
  } catch (error) {
    console.error("Error previewing transcribed text:", error);
    return null;
  }
}

export async function generate_content(
  file_path: string,
  type: string,
  notes: string = "",
  force: string = "0"
): Promise<ApiData | null> {
  try {
    const res = await fetch(`${CONSULT_BASE_URL}/generate_content`, {
      method: "POST",
      headers: withAuthHeaders(),
      body: JSON.stringify({ file_path, type, notes, force }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error generating content:", error);
    return null;
  }
}

// ==================== Feishu / WebCatch ====================

export async function getFeishuMappings(type?: string): Promise<ApiData> {
  const params = type ? { type } : undefined;
  const res = await consultClient.get("/feishu/mappings", { params });
  return res.data as ApiData;
}

export async function getFeishuTableRecords(
  mapping_id: number
): Promise<ApiData> {
  const res = await consultClient.post("/feishu/table_records", {
    mapping_id,
  });
  return res.data as ApiData;
}


// ==================== LLM Wiki Graph ====================

export interface GraphNode {
  id: string;
  label: string;
  nodeType: string;
  path: string;
  linkCount: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  weight: number;
}

export interface GraphData {
  success: boolean;
  nodes?: GraphNode[];
  edges?: GraphEdge[];
  projectId?: string;
  error?: string;
}

export async function get_llm_wiki_graph(
  dataset_id: string
): Promise<GraphData | null> {
  if (!dataset_id) throw new Error("dataset_id 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/llm-wiki/graph?dataset_id=${encodeURIComponent(dataset_id)}`,
      { method: "GET", headers: { "Content-Type": "application/json" } }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as GraphData;
  } catch (error) {
    console.error("Error getting LLM Wiki graph:", error);
    return null;
  }
}

export async function upload_files_to_dify(
  dataset_id: string,
  file_ids: number[]
): Promise<ApiData | null> {
  if (!dataset_id) throw new Error("dataset_id 不能为空");
  if (!file_ids || file_ids.length === 0) throw new Error("file_ids 不能为空");
  try {
    const res = await fetch(
      `${CONSULT_BASE_URL}/dify/upload-files`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dataset_id, file_ids }),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as ApiData;
  } catch (error) {
    console.error("Error uploading files to Dify:", error);
    return null;
  }
}
