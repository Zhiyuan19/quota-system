import type { TocNode } from "@/types/consult";
import type { User } from "@/types/auth";

// ==================== User / API response helpers ====================

/** 咨询模块 API 使用的创建者标识（优先 username）。 */
export function resolveConsultUsername(
  user: Pick<User, "username" | "nickname" | "id"> | null | undefined,
): string {
  const username = user?.username?.trim();
  if (username) return username;
  const nickname = user?.nickname?.trim();
  if (nickname) return nickname;
  return user?.id?.trim() ?? "";
}

export function parseConsultProjectCreateResult(
  resp: Record<string, unknown> | null | undefined,
): { projectId: number | string | null; error: string | null } {
  if (!resp) {
    return { projectId: null, error: "接口无响应" };
  }

  const nested = resp.project as Record<string, unknown> | undefined;
  const payload =
    nested && typeof nested === "object" ? nested : resp;

  if (payload.success === false) {
    const err =
      (typeof payload.error === "string" && payload.error) ||
      (typeof resp.error === "string" && resp.error) ||
      "项目创建失败";
    return { projectId: null, error: err };
  }

  if (resp.success === false) {
    return {
      projectId: null,
      error:
        (typeof resp.error === "string" && resp.error) || "项目创建失败",
    };
  }

  const projectId =
    payload.project_id ?? payload.id ?? resp.project_id ?? resp.id ?? null;

  if (projectId == null || projectId === "") {
    return { projectId: null, error: "未获取到项目 ID" };
  }

  return { projectId: projectId as number | string, error: null };
}

// ==================== Section / ID Utilities ====================

export const generateSectionId = (): string =>
  `section-${Math.random().toString(36).slice(2, 8)}-${Date.now()}`;

export const extractOutlineId = (
  resp: Record<string, unknown> | null | undefined
): number | null => {
  if (!resp) return null;
  if (typeof resp.outline_id === "number") return resp.outline_id as number;
  if (resp.outline && typeof (resp.outline as Record<string, unknown>).id === "number") {
    return (resp.outline as Record<string, unknown>).id as number;
  }
  if (typeof resp.id === "number") return resp.id as number;
  return null;
};

// ==================== URL Parameter Utilities ====================

export const getOutlineIdFromParams = (
  searchParams: URLSearchParams
): number | null => {
  const val = searchParams.get("outline_id");
  if (val && !Number.isNaN(Number(val))) return Number(val);
  return null;
};

export const getProjectIdFromParams = (
  searchParams: URLSearchParams
): string | null => {
  const pid = searchParams.get("project_id");
  return pid && pid.trim() ? pid : null;
};

export const getDatasetIdFromParams = (
  searchParams: URLSearchParams
): string | null => {
  const did = searchParams.get("dataset_id");
  return did && did.trim() ? did : null;
};

export const getProjectAndDatasetIdsFromParams = (
  searchParams: URLSearchParams
): { projectId: string | null; datasetId: string | null } => {
  return {
    projectId: getProjectIdFromParams(searchParams),
    datasetId: getDatasetIdFromParams(searchParams),
  };
};

// ==================== Navigation URL Builder ====================

export const buildConsultUrl = (
  outlineId: string | number,
  projectId?: string | number | null,
  datasetId?: string | number | null
): string => {
  const params = new URLSearchParams();
  params.set("outline_id", String(outlineId));
  if (projectId) params.set("project_id", String(projectId));
  if (datasetId) params.set("dataset_id", String(datasetId));
  return `/consult?${params.toString()}`;
};

// ==================== TOC / Heading Utilities ====================

export const getHeadingLevelFromString = (
  level?: string,
  fallback: number = 1
): number => {
  if (!level) return fallback;
  const cleaned = level.replace(/\s+/g, "");
  if (/^\d+\.$/.test(cleaned)) return 1;
  const parts = cleaned.split(".").filter(Boolean);
  return Math.min(parts.length, 3) || fallback;
};

export const countTocNodes = (nodes: TocNode[] = []): number => {
  let count = 0;
  nodes.forEach((node) => {
    count += 1;
    if (Array.isArray(node?.subheadings) && node.subheadings.length > 0) {
      count += countTocNodes(node.subheadings);
    }
  });
  return count;
};

// ==================== Prompt Building ====================

export const buildContentPrompt = (
  headingLevel: number,
  title: string,
  articleTitle?: string,
  parentSummary?: string
): string => {
  if (!title) return "";
  if (headingLevel === 1) {
    return `文章主题：${articleTitle || "综合研究主题"}

请围绕"${title}"生成一段200字以内的内容，要求：
1. 观点明确、结构清晰；
2. 结合宏观背景与关键数据；
3. 为下级目录提供上下文。`;
  }
  if (headingLevel === 2) {
    return `上文摘要：${parentSummary || "暂无"}

请结合摘要，围绕"${title}"生成一段150~200字的内容，要求：
1. 与上文保持逻辑衔接；
2. 给出关键论据或案例；
3. 为下级目录提供上下文。`;
  }
  return `上文摘要：${parentSummary || "暂无"}

请围绕"${title}"生成一段100~150字的具体内容，要求：
1. 结合实际案例或数据；
2. 语言简洁，突出重点；
3. 结尾给出小结。`;
};

export const removeSummaryLineFromContent = (text: string): string => {
  if (!text) return text;
  const filtered = text
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(
      (line) =>
        line.length > 0 &&
        !/^(\*\*)?小结[:：]/.test(line.replace(/^[\*\s]+/, ""))
    );
  return filtered.join("\n\n");
};

// ==================== File Tree Utilities ====================

interface FileRecord {
  id?: number;
  file_type?: string;
  original_name?: string;
  is_transcribed?: number;
  [key: string]: unknown;
}

export interface FileTreeNode {
  key: string;
  title: string;
  isLeaf?: boolean;
  raw?: FileRecord;
  children?: FileTreeNode[];
}

export const buildFileTree = (
  files: FileRecord[] = [],
  existingFileIds: Set<number> = new Set()
): FileTreeNode[] => {
  const audio = files.filter((f) => f.file_type === "audio");
  const knowledge = files.filter((f) => f.file_type !== "audio");

  const audioTransNodes = audio
    .filter((f) => !existingFileIds.has(f.id ?? 0))
    .map((f) => {
      const hasTranscribed = Number(f.is_transcribed) === 1;
      const rightText = hasTranscribed
        ? `${f.original_name}_转写文件.docx`
        : "未转写";
      return {
        key: `audiotrans-${f.id ?? f.original_name}`,
        title: `${f.original_name} / ${rightText}`,
        isLeaf: true,
        raw: f,
      };
    });

  const knowledgeNodes = knowledge
    .filter((f) => !existingFileIds.has(f.id ?? 0))
    .map((f) => ({
      key: `kb-${f.id ?? f.original_name}`,
      title: f.original_name ?? "未命名文件",
      isLeaf: true,
      raw: f,
    }));

  return [
    {
      key: "root-audiotrans",
      title: "录音转写文件",
      children: audioTransNodes,
    },
    { key: "root-kb", title: "知识库文件", children: knowledgeNodes },
  ];
};

export const extractFileIdsFromTree = (
  checkedKeys: React.Key[],
  treeData: FileTreeNode[]
): number[] => {
  const fileIds: number[] = [];

  const searchKey = (
    nodes: FileTreeNode[],
    target: string
  ): FileTreeNode | null => {
    for (const node of nodes) {
      if (node.key === target && node.raw?.id) return node;
      if (node.children) {
        const found = searchKey(node.children, target);
        if (found) return found;
      }
    }
    return null;
  };

  checkedKeys.forEach((key) => {
    if (typeof key === "string") {
      const node = searchKey(treeData, key);
      if (node?.raw?.id) {
        fileIds.push(node.raw.id);
      } else {
        const idx = key.indexOf("-");
        if (idx >= 0) {
          const idStr = key.slice(idx + 1);
          const numId = parseInt(idStr, 10);
          if (!isNaN(numId) && numId > 0) {
            fileIds.push(numId);
          }
        }
      }
    }
  });

  return fileIds;
};

export const extractFileIdsFromKeys = (
  checkedKeys: React.Key[]
): string[] => {
  return (checkedKeys || [])
    .map((k) => String(k))
    .map((k) => {
      const idx = k.indexOf("-");
      return idx >= 0 ? k.slice(idx + 1) : k;
    })
    .filter((id) => {
      const numId = parseInt(id, 10);
      return !isNaN(numId) && numId > 0;
    });
};
