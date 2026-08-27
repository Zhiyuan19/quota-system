"use client";

import { useState, useCallback, useMemo, useRef, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { ChevronLeft, ChevronRight, Send, Trash2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { useAuth } from "@/hooks/use-auth";
import { resolveConsultUsername } from "@/lib/consult-utils";
import {
  useGenerateToc,
  useExtractKeywords,
  useSaveOutline,
  useSearchEngine,
  useProjectMembers,
  useUserFavorites,
  useListUploadedFiles,
} from "@/hooks/use-consult";
import {
  getProjectAndDatasetIdsFromParams,
  getOutlineIdFromParams,
  extractOutlineId,
} from "@/lib/consult-utils";
import {
  generate_section,
  get_document_outline,
  update_document_section,
} from "@/lib/api/consult";
import Step1BasicInfo from "@/components/consult/steps/Step1BasicInfo";
import Step2SupplementInfo from "@/components/consult/steps/Step2SupplementInfo";
import Step3ReferenceData from "@/components/consult/steps/Step3ReferenceData";
import Step4OutlineConfirm from "@/components/consult/steps/Step4OutlineConfirm";
import RefFilesModal from "@/components/consult/modals/RefFilesModal";
import WebSearchModal from "@/components/consult/modals/WebSearchModal";
import SubmitProgressModal from "@/components/consult/modals/SubmitProgressModal";
import ConsultDashboard from "@/components/consult/ConsultDashboard";
import type {
  KeywordItem,
  RefItemData,
  NormalizedToc,
  TocNode,
  ArticleTypeOption,
  WebSearchResult,
} from "@/types/consult";

// ==================== Constants ====================

const ARTICLE_TYPE_OPTIONS: ArticleTypeOption[] = [
  { label: "规划咨询", value: "规划咨询" },
  { label: "数字化转型", value: "数字化转型", disabled: true },
  { label: "十五五规划", value: "十五五规划", disabled: true },
  { label: "滚动规划", value: "滚动规划", disabled: true },
];

const STEPS = [
  { title: "基本信息" },
  { title: "补充信息" },
  { title: "参考数据" },
  { title: "大纲确认" },
];

// ==================== Helpers ====================

function generateKeywordId(): string {
  return `kw-${Math.random().toString(36).slice(2, 8)}`;
}

function generateRefId(prefix: string): string {
  return `${prefix}-${Math.random().toString(36).slice(2, 8)}-${Date.now()}`;
}

function parseMarkdownToc(markdown: string): NormalizedToc | null {
  if (!markdown || typeof markdown !== "string") return null;

  // 1. Extract title: **标题**
  const titleMatch = markdown.match(/^\*\*(.+?)\*\*/);
  const articleTitle = titleMatch ? titleMatch[1].trim() : "";

  // 2. Remove title and separators
  let content = markdown
    .replace(/^\*\*(.+?)\*\*\s*\n*/m, "")
    .replace(/^---\s*\n*/gm, "");

  // 3. Parse lines into hierarchical structure
  const lines = content
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l);
  const catalog: TocNode[] = [];
  const stack: { item: TocNode; level: number }[] = [];

  for (const line of lines) {
    // Match h3: ### 1. Title
    const h3Match = line.match(/^###\s+(\d+)\.\s+(.+)$/);
    if (h3Match) {
      const level = `${h3Match[1]}.`;
      const title = h3Match[2].trim();
      const item: TocNode = {
        title,
        level,
        id: "",
        assignee: "",
        subheadings: [],
      };
      catalog.push(item);
      stack.length = 0;
      stack.push({ item, level: 1 });
      continue;
    }

    // Match level 2: 1.1. Title
    const l2Match = line.match(/^(\d+)\.(\d+)\.\s+(.+)$/);
    if (l2Match) {
      const level = `${l2Match[1]}.${l2Match[2]}`;
      const title = l2Match[3].trim();
      const item: TocNode = {
        title,
        level,
        id: "",
        assignee: "",
        subheadings: [],
      };
      while (stack.length > 0 && stack[stack.length - 1].level >= 2) {
        stack.pop();
      }
      if (stack.length > 0 && stack[stack.length - 1].level === 1) {
        stack[stack.length - 1].item.subheadings.push(item);
        stack.push({ item, level: 2 });
      }
      continue;
    }

    // Match level 3: 1.1.1. Title
    const l3Match = line.match(/^(\d+)\.(\d+)\.(\d+)\.\s+(.+)$/);
    if (l3Match) {
      const level = `${l3Match[1]}.${l3Match[2]}.${l3Match[3]}`;
      const title = l3Match[4].trim();
      const item: TocNode = {
        title,
        level,
        id: "",
        assignee: "",
        subheadings: [],
      };
      while (stack.length > 0 && stack[stack.length - 1].level >= 3) {
        stack.pop();
      }
      if (stack.length > 0 && stack[stack.length - 1].level === 2) {
        stack[stack.length - 1].item.subheadings.push(item);
        stack.push({ item, level: 3 });
      }
      continue;
    }
  }

  return { article_title: articleTitle, catalog };
}

function generateSectionId(): string {
  return `sec-${Math.random().toString(36).slice(2, 8)}`;
}

function enhanceTocNodes(
  nodes: TocNode[],
  username: string,
  parentId = ""
): TocNode[] {
  return nodes.map((node) => {
    const sub = Array.isArray(node.subheadings)
      ? enhanceTocNodes(node.subheadings, username, `${parentId}${node.level || ""}`)
      : [];
    const assignee =
      typeof node.assignee === "string" && node.assignee.trim()
        ? node.assignee
        : username || "";
    const content = typeof node.content === "string" ? node.content : "";
    const id =
      node.id ||
      `${parentId}${node.level || ""}`
        .replace(/[^0-9]+/g, "-")
        .replace(/^-+|-+$/g, "") ||
      generateSectionId();
    const level = node.level;
    let sortOrder = node.sort_order;
    if (sortOrder === undefined || sortOrder === null) {
      if (typeof level === "string") {
        const parts = level.split(".").filter((p) => p);
        if (parts.length > 0) {
          sortOrder = parseInt(parts[parts.length - 1], 10) || 0;
        }
      }
    }

    return {
      ...node,
      assignee,
      content,
      id,
      sort_order: sortOrder,
      subheadings: sub,
    };
  });
}

/**
 * Recursively renumber all TOC nodes based on their array position.
 * Mirrors van's _build_catalog_tree() — ignores stored level/sort_order
 * and computes fresh numbering. After any add/delete, call this to renumber.
 */
function renumberTocNodes(nodes: TocNode[], parentLevel: number[] = []): TocNode[] {
  return nodes.map((node, idx) => {
    const currentLevel = [...parentLevel, idx + 1];
    const levelStr = currentLevel.join(".") + ".";
    return {
      ...node,
      level: levelStr,
      sort_order: idx,
      subheadings: node.subheadings?.length
        ? renumberTocNodes(node.subheadings, currentLevel)
        : [],
    };
  });
}

function normalizeToc(
  raw: unknown,
  username?: string
): NormalizedToc | null {
  if (!raw) return null;

  let result: NormalizedToc | null = null;

  // Already structured
  const r = raw as Record<string, unknown>;
  if (r.article_title && Array.isArray(r.catalog)) {
    result = raw as NormalizedToc;
  } else if (typeof raw === "string") {
    // Try JSON first, fallback to markdown
    try {
      const parsed = JSON.parse(raw);
      return normalizeToc(parsed, username);
    } catch {
      result = parseMarkdownToc(raw);
    }
  } else if (Array.isArray(r.catalog)) {
    result = raw as NormalizedToc;
  } else if (Array.isArray(raw)) {
    result = { article_title: "", catalog: raw as unknown as TocNode[] };
  }

  if (!result || !Array.isArray(result.catalog)) return result;

  return {
    ...result,
    catalog: enhanceTocNodes(result.catalog, username || ""),
  };
}

// ==================== Component ====================

export default function NewConsultPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const username = resolveConsultUsername(user);

  // URL params
  const cardType = searchParams.get("cardType");
  const { projectId } = getProjectAndDatasetIdsFromParams(searchParams);
  const outlineId = getOutlineIdFromParams(searchParams);

  const isWizard = Boolean(cardType) || Boolean(outlineId);

  // Restore outline from DB when outline_id is present in URL
  const [restoringOutline, setRestoringOutline] = useState(false);
  useEffect(() => {
    if (!outlineId) return;
    setRestoringOutline(true);
    (async () => {
      try {
        const detail = await get_document_outline(outlineId);
        const body = detail as Record<string, unknown>;
        const outline = body.outline as Record<string, unknown>;
        const step1 = outline?.step1 as Record<string, unknown> | undefined;
        const step2 = outline?.step2 as Record<string, unknown> | undefined;
        const step3 = outline?.step3 as Record<string, unknown> | undefined;
        const step4 = outline?.step4 as Record<string, unknown> | undefined;
        const toc = step4?.toc as Record<string, unknown> | undefined;

        // Restore step 1 (cardType is from URL searchParams, preserved on refresh)
        if (step1) {
          setBasicType((step1.type as string) || "");
          setBasicTitle((step1.title as string) || "");
        }
        // Restore step 2
        if (step2) {
          const savedKeywords = step2.keywords as Array<{ value: string }> | undefined;
          if (savedKeywords?.length) {
            setKeywords(savedKeywords.map((k, i) => ({ id: `restore-${Date.now()}-${i}`, value: k.value, editing: false })));
          }
          setSupplementDetail((step2.detail as string) || "");
        }
        // Restore step 3
        if (step3) {
          setRefSelected((step3.selectedFiles as RefItemData[]) || []);
        }
        // Restore step 4
        if (toc) {
          setTocData(normalizeToc(toc, username));
          setArticleTitle((toc.article_title as string) || "");
        }

        setCurrentStep(3);
      } catch {
        toast.error("恢复大纲失败");
      } finally {
        setRestoringOutline(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [outlineId]);

  // --------------- Step state ---------------
  const [currentStep, setCurrentStep] = useState(0);

  // Step 1
  const selectedCardType: string | null = cardType || null;
  const [basicType, setBasicType] = useState("");
  const [basicTitle, setBasicTitle] = useState("");

  // Auto-select first enabled article type when cardType changes (matches van-nav)
  useEffect(() => {
    const options = getArticleTypeOptions();
    if (!options.length) return;
    const defaultOption = options.find((o) => !o.disabled);
    if (!defaultOption) return;
    if (!basicType || !options.some((o) => o.value === basicType)) {
      setBasicType(defaultOption.value);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedCardType]);

  // Step 2
  const [keywords, setKeywords] = useState<KeywordItem[]>([]);
  const [aiGenerating, setAiGenerating] = useState(false);
  const [supplementDetail, setSupplementDetail] = useState("");

  // Step 3
  const [refSelected, setRefSelected] = useState<RefItemData[]>([]);
  const [refModalVisible, setRefModalVisible] = useState(false);
  const [refTab, setRefTab] = useState("trans");
  const [refCheckedIds, setRefCheckedIds] = useState<Set<string>>(new Set());
  const [webSearchModalVisible, setWebSearchModalVisible] = useState(false);
  const [webSearchQuery, setWebSearchQuery] = useState("");
  const [webSearchResults, setWebSearchResults] = useState<WebSearchResult[]>(
    []
  );
  const [webSearchLoading, setWebSearchLoading] = useState(false);
  const [webSearchCheckedIds, setWebSearchCheckedIds] = useState<Set<string>>(
    new Set()
  );
  const localFileInputRef = useRef<HTMLInputElement>(null);

  // Step 4
  const [tocLoading, setTocLoading] = useState(false);
  const [tocData, setTocData] = useState<NormalizedToc | null>(null);
  const [articleTitle, setArticleTitle] = useState("");
  const [assignModalVisible, setAssignModalVisible] = useState(false);
  const [assignSelectedUser, setAssignSelectedUser] = useState("");
  const [currentAssignPath, setCurrentAssignPath] = useState<number[]>([]);

  // Submit
  const [submitResultVisible, setSubmitResultVisible] = useState(false);
  const [isGeneratingContent, setIsGeneratingContent] = useState(false);
  const [generationProgress, setGenerationProgress] = useState({
    completed: 0,
    total: 0,
    currentTitle: "",
  });
  const [submitStatus, setSubmitStatus] = useState<"success" | "error" | null>(
    null
  );
  const [submitError, setSubmitError] = useState("");
  const [savedOutlineId, setSavedOutlineId] = useState<number | null>(null);

  // --------------- Hooks ---------------
  const generateToc = useGenerateToc();
  const extractKeywords = useExtractKeywords();
  const saveOutline = useSaveOutline();
  const searchEngine = useSearchEngine();

  const { data: projectMembersData, isLoading: assignLoading } = useProjectMembers(
    projectId ? Number(projectId) : undefined
  );
  const projectMembers: string[] = useMemo(() => {
    const members = projectMembersData as Record<string, unknown> | undefined;
    const apiMembers: string[] = Array.isArray(members?.members)
      ? (members.members as Array<Record<string, unknown>>)
          .map((m) => (typeof m?.username === "string" ? m.username : ""))
          .filter((u) => u)
      : [];
    // 将当前登录用户置于首位，并去重（匹配 van 行为）
    const merged = [username, ...apiMembers].filter((v, i, arr) => v && arr.indexOf(v) === i);
    return merged;
  }, [projectMembersData, username]);

  const { data: favData, isLoading: favLoading } = useUserFavorites(username);
  const favorites = useMemo(() => {
    const f = favData as Record<string, unknown> | undefined;
    return Array.isArray(f?.favorites) ? f.favorites : [];
  }, [favData]);

  const { data: filesData } = useListUploadedFiles(
    projectId
      ? { project_id: Number(projectId) }
      : username
        ? { uploader: username }
        : undefined
  );
  const { transList, kbList } = useMemo(() => {
    const body = filesData as Record<string, unknown> | undefined;
    const files: Array<Record<string, unknown>> =
      (Array.isArray((body as Record<string, unknown>)?.files)
        ? (body as Record<string, unknown>)?.files
        : Array.isArray(body?.data)
          ? body?.data
          : []) as Array<Record<string, unknown>>;
    return {
      transList: files.filter((f) => f.file_type === "audio"),
      kbList: files.filter((f) => f.file_type !== "audio"),
    };
  }, [filesData]);

  // --------------- Step 1: Article type options ---------------
  const getArticleTypeOptions = useCallback((): ArticleTypeOption[] => {
    if (selectedCardType === "调研写作") {
      return [
        { label: "调研提纲", value: "调研提纲" },
        { label: "调研函", value: "调研函" },
      ];
    }
    if (selectedCardType === "规划咨询") {
      return ARTICLE_TYPE_OPTIONS;
    }
    return [];
  }, [selectedCardType]);

  // --------------- Step 2: Keyword operations ---------------
  const handleAddKeyword = useCallback(() => {
    setKeywords((prev) => {
      if (prev.length >= 10) return prev;
      return [
        ...prev,
        { id: generateKeywordId(), value: "", editing: true },
      ];
    });
  }, []);

  const handleAIWrite = useCallback(async () => {
    const textParts: string[] = [basicTitle, supplementDetail].filter(
      Boolean
    );
    const text = textParts.join(" ");
    if (!text.trim()) {
      toast.warning("请先填写文章标题或补充信息");
      return;
    }
    setAiGenerating(true);
    try {
      const result = await extractKeywords.mutateAsync(text);
      const body = result as Record<string, unknown>;
      const inner = body.data as Record<string, unknown> | undefined;
      const kwList: string[] = (
        Array.isArray(body?.keywords)
          ? body.keywords
          : Array.isArray(inner?.keywords)
            ? inner.keywords
            : []
      ) as string[];
      if (kwList.length === 0) {
        toast.info("AI 未提取到关键词");
        return;
      }
      setKeywords((prev) => {
        const existing = new Set(prev.map((k) => k.value));
        const newKws = kwList
          .filter((kw: string) => kw && !existing.has(kw))
          .slice(0, 10 - prev.length)
          .map((kw: string) => ({
            id: generateKeywordId(),
            value: kw,
            editing: false,
          }));
        return [...prev, ...newKws];
      });
    } catch {
      toast.error("AI 生成关键词失败");
    } finally {
      setAiGenerating(false);
    }
  }, [basicTitle, supplementDetail, extractKeywords]);

  const handleUpdateKeyword = useCallback(
    (id: string, value: string) => {
      setKeywords((prev) =>
        prev.map((k) => (k.id === id ? { ...k, value } : k))
      );
    },
    []
  );

  const handleConfirmKeyword = useCallback((id: string) => {
    setKeywords((prev) =>
      prev.map((k) =>
        k.id === id && k.value.trim() ? { ...k, editing: false } : k
      )
    );
  }, []);

  const handleRemoveKeyword = useCallback((id: string) => {
    setKeywords((prev) => prev.filter((k) => k.id !== id));
  }, []);

  const confirmedCount = useMemo(
    () => keywords.filter((k) => !k.editing && k.value.trim()).length,
    [keywords]
  );

  // --------------- Step 3: Reference data ---------------
  const handleOpenRefModal = useCallback(() => {
    setRefCheckedIds(new Set());
    setRefTab("trans");
    setRefModalVisible(true);
  }, []);

  const handleToggleRefChecked = useCallback((id: string) => {
    setRefCheckedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const handleConfirmRefSelection = useCallback(() => {
    const transItems = transList
      .filter((f: Record<string, unknown>) =>
        refCheckedIds.has(`trans-${f.id}`)
      )
      .map(
        (f: Record<string, unknown>): RefItemData => {
          const name = (f.original_name as string) || "未命名";
          const isTranscribed = Number(f.is_transcribed) === 1;
          const displayTitle = isTranscribed
            ? `${name} / ${name}_转写文件.docx`
            : `${name} / 未转写`;
          return {
            id: `trans-${f.id}`,
            title: displayTitle,
            type: "trans",
            ext: "docx",
          };
        }
      );

    const kbItems = kbList
      .filter((f: Record<string, unknown>) =>
        refCheckedIds.has(`kb-${f.id}`)
      )
      .map(
        (f: Record<string, unknown>): RefItemData => {
          const name = (f.original_name as string) || "未命名";
          const ext = name.includes(".")
            ? name.split(".").pop() || ""
            : (f.file_type as string) || "";
          return {
            id: `kb-${f.id}`,
            title: name,
            type: "kb",
            ext,
          };
        }
      );

    const favItems = (favorites as Array<Record<string, unknown>>)
      .filter((f) => refCheckedIds.has(`fav-${f.id}`))
      .map(
        (f: Record<string, unknown>): RefItemData => ({
          id: `fav-${f.id}`,
          title: (f.title as string) || (f.url as string) || "未命名",
          type: "web",
          ext: "html",
          url: f.url as string,
          engine: f.engine as string,
        })
      );

    setRefSelected((prev) => {
      const existing = new Set(prev.map((r) => r.id));
      const newItems = [...transItems, ...kbItems, ...favItems].filter(
        (item) => !existing.has(item.id)
      );
      return [...prev, ...newItems].slice(0, 10);
    });
    setRefModalVisible(false);
  }, [transList, kbList, favorites, refCheckedIds]);

  const handleTriggerLocalUpload = useCallback(() => {
    localFileInputRef.current?.click();
  }, []);

  const handleLocalFileChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      setRefSelected((prev) => {
        if (prev.length >= 10) return prev;
        return [
          ...prev,
          {
            id: generateRefId("local"),
            title: file.name,
            type: "local",
            ext: file.name.split(".").pop() || "unknown",
          },
        ];
      });
      if (localFileInputRef.current) {
        localFileInputRef.current.value = "";
      }
    },
    []
  );

  const handleOpenWebSearchModal = useCallback(() => {
    setWebSearchQuery("");
    setWebSearchResults([]);
    setWebSearchCheckedIds(new Set());
    setWebSearchModalVisible(true);
  }, []);

  const handleWebSearch = useCallback(async () => {
    if (!webSearchQuery.trim()) return;
    setWebSearchLoading(true);
    try {
      const result = await searchEngine.mutateAsync({
        q: webSearchQuery,
        format: "json",
      });
      const body = result as Record<string, unknown>;
      const results: WebSearchResult[] = Array.isArray(body?.results)
        ? body.results
        : [];
      setWebSearchResults(results);
    } catch {
      toast.error("搜索失败");
    } finally {
      setWebSearchLoading(false);
    }
  }, [webSearchQuery, searchEngine]);

  const handleToggleWebSearchChecked = useCallback((id: string) => {
    setWebSearchCheckedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const handleConfirmWebSearchSelection = useCallback(() => {
    const selected = webSearchResults
      .filter((item, idx) =>
        webSearchCheckedIds.has(`${item.url || ""}_${idx}`)
      )
      .map(
        (item, idx): RefItemData => ({
          id: `web-${item.url || idx}`,
          title: item.title || item.url || "未命名",
          type: "web",
          ext: "html",
          url: item.url,
          engine: item.engine,
        })
      );
    setRefSelected((prev) => {
      const existing = new Set(prev.map((r) => r.id));
      const newItems = selected.filter((item) => !existing.has(item.id));
      return [...prev, ...newItems].slice(0, 10);
    });
    setWebSearchModalVisible(false);
  }, [webSearchResults, webSearchCheckedIds]);

  const handleRemoveRefItem = useCallback((id: string) => {
    setRefSelected((prev) => prev.filter((r) => r.id !== id));
  }, []);

  // --------------- Step 4: TOC ---------------
  const handleArticleTitleChange = useCallback((value: string) => {
    setArticleTitle(value);
    setTocData((prev) =>
      prev ? { ...prev, article_title: value } : prev
    );
  }, []);

  const handleAssignOk = useCallback(() => {
    if (!assignSelectedUser) return;
    setTocData((prev) => {
      if (!prev) return prev;

      // 递归设置节点及其所有子节点的 assignee
      const setAssigneeRecursive = (node: TocNode): TocNode => ({
        ...node,
        assignee: assignSelectedUser,
        subheadings: node.subheadings?.map(setAssigneeRecursive) ?? [],
      });

      const updateAtPath = (nodes: TocNode[], path: number[]): TocNode[] => {
        if (path.length === 0) return nodes;
        const [current, ...rest] = path;
        return nodes.map((node, i) => {
          if (i === current) {
            if (rest.length === 0) {
              return setAssigneeRecursive(node);
            }
            return {
              ...node,
              subheadings: updateAtPath(node.subheadings, rest),
            };
          }
          return node;
        });
      };

      return {
        ...prev,
        catalog: updateAtPath(prev.catalog, currentAssignPath),
      };
    });
    setAssignModalVisible(false);
  }, [assignSelectedUser, currentAssignPath]);

  const handleAddChapter = useCallback(() => {
    setTocData((prev) => {
      if (!prev) return prev;
      const newNode: TocNode = {
        title: "新章节",
        level: "",
        id: `section-${Date.now()}`,
        assignee: "",
        subheadings: [],
      };
      return {
        ...prev,
        catalog: renumberTocNodes([...prev.catalog, newNode]),
      };
    });
  }, []);

  const handleAddSubChapter = useCallback((path: number[]) => {
    // 最多三级：path.length >= 3 表示已在第三级，不允许再添加子章节
    if (path.length >= 3) return;
    setTocData((prev) => {
      if (!prev) return prev;

      const newNode: TocNode = {
        title: "新章节",
        level: "",
        id: `section-${Date.now()}`,
        assignee: "",
        subheadings: [],
      };

      const addAtPath = (nodes: TocNode[], indices: number[]): TocNode[] => {
        if (indices.length === 0) return [...nodes, newNode];
        const [current, ...rest] = indices;
        return nodes.map((node, i) => {
          if (i === current) {
            return {
              ...node,
              subheadings: addAtPath(node.subheadings, rest),
            };
          }
          return node;
        });
      };

      const newCatalog = addAtPath(prev.catalog, path);
      return {
        ...prev,
        catalog: renumberTocNodes(newCatalog),
      };
    });
  }, []);

  const handleDeleteChapter = useCallback((path: number[]) => {
    setTocData((prev) => {
      if (!prev) return prev;

      const removeAtPath = (nodes: TocNode[], indices: number[]): TocNode[] => {
        if (indices.length === 0) return nodes;
        const [current, ...rest] = indices;
        if (rest.length === 0) {
          return nodes.filter((_, i) => i !== current);
        }
        return nodes.map((node, i) => {
          if (i === current) {
            return {
              ...node,
              subheadings: removeAtPath(node.subheadings, rest),
            };
          }
          return node;
        });
      };

      const newCatalog = removeAtPath(prev.catalog, path);
      return {
        ...prev,
        catalog: renumberTocNodes(newCatalog),
      };
    });
  }, []);

  // --------------- Navigation ---------------
  const handleNext = useCallback(async () => {
    if (currentStep === 0) {
      // If card type is already set and only one article type is enabled, auto-select it
      let effectiveType = basicType;
      if (!effectiveType && selectedCardType) {
        const options = getArticleTypeOptions();
        const enabledOptions = options.filter((o) => !o.disabled);
        if (enabledOptions.length === 1) {
          effectiveType = enabledOptions[0].value;
          setBasicType(effectiveType);
        }
      }
      if (!effectiveType || !basicTitle.trim()) {
        toast.warning("请选择文章类型并填写标题");
        return;
      }
      setCurrentStep(1);
    } else if (currentStep === 1) {
      setCurrentStep(2);
    } else if (currentStep === 2) {
      // Generate TOC
      setTocLoading(true);
      setCurrentStep(3);

      try {
        const confirmedKeywords = keywords
          .filter((k) => !k.editing && k.value.trim())
          .map((k) => k.value);

        const fileIds = refSelected
          .filter((r) => r.type !== "web")
          .map((r) => {
            const idPart = r.id.includes("-") ? r.id.split("-")[1] : r.id;
            return parseInt(idPart, 10) || idPart;
          })
          .filter(Boolean);

        const urls = refSelected
          .filter((r) => r.type === "web" && r.url)
          .map((r) => r.url!);

        const rawToc = await generateToc.mutateAsync({
          title: basicTitle,
          keywords: confirmedKeywords.join(","),
          details: supplementDetail,
          file_ids: fileIds as Array<number | string>,
          urls,
        });

        const toc = normalizeToc(rawToc, username);
        setTocData(toc);
        if (toc) {
          setArticleTitle(toc.article_title || basicTitle);
        }
      } catch {
        toast.error("生成大纲失败，请重试");
      } finally {
        setTocLoading(false);
      }
    }
  }, [
    currentStep,
    basicType,
    basicTitle,
    keywords,
    supplementDetail,
    refSelected,
    generateToc,
  ]);

  const handlePrev = useCallback(() => {
    if (currentStep > 0) {
      setCurrentStep((s) => s - 1);
    }
  }, [currentStep]);

  // --------------- Submit ---------------

  // 统一的文章生成流程（有项目点击"开始文档生成"、或无项目一键生成）
  const handleStartGeneration = useCallback(
    async (outlineId: number) => {
      setIsGeneratingContent(true);
      setSubmitResultVisible(true);
      setSubmitStatus(null);
      setSubmitError("");

      try {
        // 1. 获取大纲详情（拿到所有章节的 DB id）
        const detail = await get_document_outline(outlineId);
        const body = detail as Record<string, unknown>;
        const outline = body.outline as Record<string, unknown>;
        const step4 = outline?.step4 as Record<string, unknown>;
        const toc = step4?.toc as Record<string, unknown>;
        const catalog = (toc?.catalog as TocNode[]) || [];
        const genArticleTitle =
          (toc?.article_title as string) || articleTitle || basicTitle;

        // 2. 计算总章节数（递归）
        const countNodes = (nodes: TocNode[]): number => {
          let c = 0;
          for (const n of nodes) {
            c++;
            if (n.subheadings?.length) c += countNodes(n.subheadings);
          }
          return c;
        };
        const total = countNodes(catalog);
        let completed = 0;

        // 3. 递归生成（深度优先，父章节内容作为子章节的 parent_summary）
        const generateRecursive = async (
          nodes: TocNode[],
          parentSummary?: string
        ): Promise<void> => {
          for (const node of nodes) {
            const headingLevel = node.level.split(".").filter(Boolean).length;

            setGenerationProgress({
              completed,
              total,
              currentTitle: node.title,
            });

            try {
              const result = await generate_section({
                heading_level: headingLevel,
                title: node.title,
                article_title: genArticleTitle,
                parent_summary: parentSummary,
              });

              if (result.success && result.content) {
                const sectionId = parseInt(String(node.id), 10);
                if (!isNaN(sectionId)) {
                  await update_document_section(sectionId, result.content);
                }
                if (node.subheadings?.length) {
                  await generateRecursive(node.subheadings, result.content);
                }
              }
            } catch {
              // 单章节失败不中断整体流程
            }

            completed++;
          }
        };

        await generateRecursive(catalog);

        // 4. 跳转编辑器
        setSubmitResultVisible(false);
        setIsGeneratingContent(false);
        const params = new URLSearchParams();
        params.set("outlineId", String(outlineId));
        params.set("articleTitle", genArticleTitle || basicTitle);
        if (projectId) params.set("projectId", projectId);
        router.push(`/consult/editor-tiptap?${params.toString()}`);
      } catch (err: unknown) {
        setSubmitStatus("error");
        setSubmitError((err as Error)?.message || "生成失败");
        setIsGeneratingContent(false);
      }
    },
    [articleTitle, basicTitle, projectId, router]
  );

  const handleSubmit = useCallback(async () => {
    if (!tocData) return;

    // 恢复模式（已有 outlineId）：跳过创建新大纲，直接使用已有 ID
    if (outlineId) {
      setSavedOutlineId(outlineId);
      if (projectId) {
        setSubmitStatus("success");
        setSubmitResultVisible(true);
      } else {
        await handleStartGeneration(outlineId);
      }
      return;
    }

    try {
      const saveResult = await saveOutline.mutateAsync({
        payload: {
          step1: { type: basicType, title: basicTitle, cardType: selectedCardType },
          step2: {
            keywords: keywords
              .filter((k) => !k.editing && k.value.trim())
              .map((k) => k.value),
            detail: supplementDetail,
          },
          step3: { selectedFiles: refSelected },
          step4: { toc: { ...tocData, article_title: tocData?.article_title || articleTitle || basicTitle } },
        },
        options: {
          projectId: projectId ? Number(projectId) : undefined,
          userId: username,
          createdBy: username,
        },
      });
      const outlineId = extractOutlineId(saveResult as Record<string, unknown>);
      setSavedOutlineId(outlineId);

      if (projectId) {
        // 有项目：仅保存大纲，弹窗提示成功
        setSubmitStatus("success");
        setSubmitResultVisible(true);
      } else {
        // 无项目：直接开始生成文章
        if (outlineId) await handleStartGeneration(outlineId);
      }
    } catch (err: unknown) {
      if (projectId) {
        setSubmitStatus("error");
        setSubmitError((err as Error)?.message || "提交失败");
        setSubmitResultVisible(true);
      } else {
        toast.error("提交失败，请重试");
      }
    }
  }, [
    tocData,
    basicType,
    basicTitle,
    selectedCardType,
    keywords,
    supplementDetail,
    refSelected,
    projectId,
    username,
    saveOutline,
    handleStartGeneration,
  ]);

  // --------------- Step content ---------------
  const stepContent = useMemo(() => {
    switch (currentStep) {
      case 0:
        return (
          <Step1BasicInfo
            selectedCardType={selectedCardType}
            basicType={basicType}
            onTypeChange={setBasicType}
            basicTitle={basicTitle}
            onTitleChange={setBasicTitle}
            getArticleTypeOptions={getArticleTypeOptions}
          />
        );
      case 1:
        return (
          <Step2SupplementInfo
            keywords={keywords}
            aiGenerating={aiGenerating}
            confirmedCount={confirmedCount}
            supplementDetail={supplementDetail}
            onDetailChange={setSupplementDetail}
            onAddKeyword={handleAddKeyword}
            onAIWrite={handleAIWrite}
            onUpdateKeyword={handleUpdateKeyword}
            onConfirmKeyword={handleConfirmKeyword}
            onRemoveKeyword={handleRemoveKeyword}
          />
        );
      case 2:
        return (
          <Step3ReferenceData
            refSelected={refSelected}
            onOpenRefModal={handleOpenRefModal}
            onTriggerLocalUpload={handleTriggerLocalUpload}
            onOpenWebSearchModal={handleOpenWebSearchModal}
            onRemoveRefItem={handleRemoveRefItem}
          />
        );
      case 3:
        return (
          <Step4OutlineConfirm
            assignModalVisible={assignModalVisible}
            assignLoading={assignLoading}
            projectMembers={projectMembers}
            assignSelectedUser={assignSelectedUser}
            onAssignUserChange={setAssignSelectedUser}
            onAssignOk={handleAssignOk}
            onAssignCancel={() => setAssignModalVisible(false)}
            okButtonDisabled={!assignSelectedUser}
            tocLoading={tocLoading}
            articleTitle={articleTitle}
            onArticleTitleChange={handleArticleTitleChange}
            hasCatalogData={
              !!tocData && Array.isArray(tocData.catalog) && tocData.catalog.length > 0
            }
            tocDataExists={!!tocData}
            onAddChapter={handleAddChapter}
          >
            {(() => {
              const renderNode = (node: TocNode, path: number[], depth: number): React.ReactNode => (
                <div key={node.id || path.join("-")} className="space-y-1">
                  <div
                    className={`flex items-center gap-2 rounded-lg border bg-card p-2 transition-colors ${
                      projectId
                        ? "cursor-pointer hover:border-primary/50"
                        : "cursor-default"
                    } ${depth === 1 ? "ml-6" : depth >= 2 ? "ml-12" : ""}`}
                    onClick={() => {
                      if (!projectId) return;
                      setCurrentAssignPath(path);
                      const currentAssignee =
                        typeof node.assignee === "string" && node.assignee.trim()
                          ? node.assignee
                          : "";
                      setAssignSelectedUser(
                        currentAssignee && currentAssignee !== username
                          ? currentAssignee
                          : username
                      );
                      setAssignModalVisible(true);
                    }}
                    title={projectId ? "点击分配章节负责人" : undefined}
                  >
                    <span className="shrink-0 text-xs font-medium text-muted-foreground min-w-[2.5em]">
                      {node.level}
                    </span>
                    <span className="flex-1 text-sm truncate">{node.title}</span>
                    <span className="shrink-0 text-xs text-muted-foreground max-w-[5em] truncate">
                      {!node.assignee || node.assignee === username
                        ? "我"
                        : node.assignee}
                    </span>
                    {depth < 2 && (
                      <button
                        type="button"
                        className="shrink-0 p-0.5 text-muted-foreground hover:text-primary rounded transition-colors"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleAddSubChapter(path);
                        }}
                        title="添加子章节"
                      >
                        <Plus className="h-3 w-3" />
                      </button>
                    )}
                    <button
                      type="button"
                      className="shrink-0 p-0.5 text-muted-foreground hover:text-destructive rounded transition-colors"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteChapter(path);
                      }}
                      title="删除章节"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                  {node.subheadings?.map((sub, i) =>
                    renderNode(sub, [...path, i], depth + 1)
                  )}
                </div>
              );
              return tocData?.catalog?.map((node, idx) =>
                renderNode(node, [idx], 0)
              );
            })()}
          </Step4OutlineConfirm>
        );
      default:
        return null;
    }
  }, [
    currentStep,
    selectedCardType,
    basicType,
    basicTitle,
    getArticleTypeOptions,
    keywords,
    aiGenerating,
    confirmedCount,
    supplementDetail,
    handleAddKeyword,
    handleAIWrite,
    handleUpdateKeyword,
    handleConfirmKeyword,
    handleRemoveKeyword,
    refSelected,
    handleOpenRefModal,
    handleTriggerLocalUpload,
    handleOpenWebSearchModal,
    handleRemoveRefItem,
    assignModalVisible,
    assignLoading,
    projectMembers,
    assignSelectedUser,
    handleAssignOk,
    tocLoading,
    articleTitle,
    handleArticleTitleChange,
    tocData,
    handleAddChapter,
    handleDeleteChapter,
    handleAddSubChapter,
  ]);

  if (!isWizard) {
    return <ConsultDashboard />;
  }

  return (
    <div className="flex flex-1 flex-col overflow-auto">
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-6 py-8"
      >
        {/* Steps indicator */}
        <div className="mb-8">
          <div className="flex items-center justify-between">
            {STEPS.map((s, i) => (
              <div key={i} className="flex items-center">
                <div
                  className={`flex h-8 w-8 items-center justify-center rounded-full text-sm font-medium transition-colors ${
                    i <= currentStep
                      ? "bg-primary text-primary-foreground"
                      : "bg-muted text-muted-foreground"
                  }`}
                >
                  {i + 1}
                </div>
                <span
                  className={`ml-2 hidden text-sm sm:inline ${
                    i <= currentStep
                      ? "font-medium text-foreground"
                      : "text-muted-foreground"
                  }`}
                >
                  {s.title}
                </span>
                {i < STEPS.length - 1 && (
                  <div
                    className={`mx-2 hidden h-0.5 w-8 sm:block rounded-full ${
                      i < currentStep ? "bg-primary" : "bg-muted"
                    }`}
                  />
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Step content */}
        <div className="flex-1">
          {restoringOutline ? (
            <div className="flex items-center justify-center py-20">
              <p className="text-sm text-muted-foreground">正在恢复大纲...</p>
            </div>
          ) : (
          <AnimatePresence mode="wait">
            <motion.div
              key={currentStep}
              initial={{ opacity: 0, x: 20 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -20 }}
              transition={{ duration: 0.2 }}
            >
              {stepContent}
            </motion.div>
          </AnimatePresence>
          )}
        </div>

        {/* Navigation */}
        <div className="mt-8 flex items-center justify-between border-t pt-6">
          <Button
            variant="outline"
            onClick={currentStep === 0 ? () => router.back() : handlePrev}
          >
            <ChevronLeft className="mr-2 h-4 w-4" />
            {currentStep === 0
              ? "返回"
              : `上一步：${STEPS[currentStep - 1]?.title}`}
          </Button>

          {currentStep < STEPS.length - 1 ? (
            <Button onClick={handleNext}>
              下一步：{STEPS[currentStep + 1]?.title}
              <ChevronRight className="ml-2 h-4 w-4" />
            </Button>
          ) : (
            <Button
              onClick={handleSubmit}
              disabled={!tocData || isGeneratingContent || (!outlineId && saveOutline.isPending)}
            >
              {isGeneratingContent || saveOutline.isPending
                ? "提交中..."
                : outlineId
                  ? "继续生成文章"
                  : projectId
                    ? "提交大纲"
                    : "生成文章"}
              <Send className="ml-2 h-4 w-4" />
            </Button>
          )}
        </div>
      </motion.div>

      {/* Hidden file input */}
      <input
        ref={localFileInputRef}
        type="file"
        className="hidden"
        onChange={handleLocalFileChange}
      />

      {/* Modals */}
      <RefFilesModal
        open={refModalVisible}
        activeTab={refTab}
        onTabChange={setRefTab}
        onCancel={() => setRefModalVisible(false)}
        onOk={handleConfirmRefSelection}
        checkedIds={refCheckedIds}
        onToggleChecked={handleToggleRefChecked}
        transList={transList.map((f: Record<string, unknown>) => {
          const name = (f.original_name as string) || "";
          const isTranscribed = Number(f.is_transcribed) === 1;
          const displayTitle = isTranscribed
            ? `${name} / ${name}_转写文件.docx`
            : `${name} / 未转写`;
          return {
            id: `trans-${f.id}`,
            title: displayTitle,
            ext: "docx",
          };
        })}
        kbList={kbList.map((f: Record<string, unknown>) => {
          const name = (f.original_name as string) || "";
          const ext = name.includes(".") ? name.split(".").pop() || "" : (f.file_type as string) || "";
          return {
            id: `kb-${f.id}`,
            title: name,
            ext,
          };
        })}
        favList={(favorites as Array<Record<string, unknown>>).map(
          (f: Record<string, unknown>) => ({
            id: `fav-${f.id}`,
            title: (f.title as string) || (f.url as string) || "",
            url: (f.url as string) || "",
            engine: (f.engine as string) || "",
          })
        )}
        favLoading={favLoading}
      />

      <WebSearchModal
        open={webSearchModalVisible}
        searchQuery={webSearchQuery}
        onQueryChange={setWebSearchQuery}
        onSearch={handleWebSearch}
        onCancel={() => setWebSearchModalVisible(false)}
        onOk={handleConfirmWebSearchSelection}
        loading={webSearchLoading}
        results={webSearchResults}
        checkedIds={webSearchCheckedIds}
        onToggleChecked={handleToggleWebSearchChecked}
      />

      <SubmitProgressModal
        open={submitResultVisible}
        onCancel={() => setSubmitResultVisible(false)}
        isGenerating={isGeneratingContent}
        closable={!isGeneratingContent}
        generationProgress={generationProgress}
        submitStatus={submitStatus}
        submitError={submitError}
        onStartDoc={() => {
          if (savedOutlineId) {
            handleStartGeneration(savedOutlineId);
          }
        }}
        onBackToConsole={() => {
          setSubmitResultVisible(false);
          if (projectId) {
            router.push(`/consult/project?id=${projectId}`);
          } else {
            router.push("/consult");
          }
        }}
        hasProjectId={!!projectId}
      />
    </div>
  );
}
