"use client";

import { useEffect, useMemo, useState, useCallback, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import TextAlign from "@tiptap/extension-text-align";
import { TextStyle } from "@tiptap/extension-text-style";
import { Color } from "@tiptap/extension-color";
import { FontFamily } from "@tiptap/extension-font-family";
import { FontSize } from "@tiptap/extension-text-style";
import { Table } from "@tiptap/extension-table";
import TableRow from "@tiptap/extension-table-row";
import TableCell from "@tiptap/extension-table-cell";
import TableHeader from "@tiptap/extension-table-header";
import Placeholder from "@tiptap/extension-placeholder";
import {
  ArrowLeft,
  Download,
  Save,
  Loader2,
  ListTree,
  MessageSquare,
  ChevronLeft,
  ChevronRight,
  Lock,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { useDocumentOutline } from "@/hooks/use-consult";
import { useAuth } from "@/hooks/use-auth";
import { useAgent } from "@/hooks/use-agent";
import {
  get_project,
  update_document_section,
  get_document_outline,
} from "@/lib/api/consult";
import { useQuery } from "@tanstack/react-query";
import CustomHeading from "@/components/consult/editor/TipTapHeadingExtension";
import { CitationMark } from "@/components/consult/editor/CitationMark";
import { SelectionHighlight } from "@/components/consult/editor/SelectionHighlight";
import TipTapToolbar from "@/components/consult/editor/TipTapToolbar";
import AgentChat from "@/components/consult/editor/AgentChat";

import { catalogToTipTapJSON, PARA_SEP, type TipTapNode } from "@/lib/tiptap-convert";
import { exportToWord } from "@/lib/word-export";
import { ReferenceDetailDialog } from "@/components/chat-x/reference-detail-dialog";
import type { ReferenceEntry, CitationPayload } from "@/lib/chat-reference-tags";
import type { TocNode } from "@/types/consult";

// ==================== Parse API response ====================

function parseOutlineData(outlineData: unknown): {
  articleTitle: string;
  catalog: TocNode[];
  updatedAt: string;
} {
  if (!outlineData) return { articleTitle: "", catalog: [], updatedAt: "" };
  const body = outlineData as Record<string, unknown>;

  // API returns: { outline: { step4: { toc: { article_title, catalog } } } }
  const outline = (body.outline ?? body.data ?? body) as Record<string, unknown>;

  // Try outline.step4.toc path first, then fallback to old patterns
  const step4 = (outline?.step4 ?? outline?.toc_data ?? outline) as Record<string, unknown>;
  const toc = (step4?.toc ?? step4) as Record<string, unknown>;

  const articleTitle = (toc?.article_title as string) ?? "";
  const catalog = (toc?.catalog as TocNode[]) ?? (toc?.children as TocNode[]) ?? [];
  const updatedAt = (outline?.updated_at as string) ?? "";

  return {
    articleTitle,
    catalog: Array.isArray(catalog) ? catalog : [],
    updatedAt,
  };
}

// ==================== Citation persistence helpers ====================

const CITE_MARKER = "__cite__";

/**
 * Encode section content preserving paragraph structure and citation payload.
 * Always returns a JSON string so paragraph boundaries survive the save/load cycle.
 * The backend stores this as plain text (no schema change).
 */
function encodeSectionContent(
  paragraphs: string[],
  citationAttrs: Record<string, Record<string, unknown>>,
  richBlocks?: object[]
): string {
  const clean: Record<string, Record<string, unknown>> = {};
  for (const [id, attrs] of Object.entries(citationAttrs)) {
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    const { id: _id, ...rest } = attrs;
    if (Object.keys(rest).length > 0) {
      clean[id] = rest;
    }
  }
  const obj: Record<string, unknown> = {
    [CITE_MARKER]: true,
    p: paragraphs,
  };
  if (Object.keys(clean).length > 0) {
    obj.c = clean;
  }
  if (richBlocks && richBlocks.length > 0) {
    obj.b = richBlocks;
  }
  return JSON.stringify(obj);
}

/**
 * Decode section content that was encoded with encodeSectionContent.
 * Returns null for plain text (old format, no citations/paragraphs encoded).
 */
function decodeSectionContent(content: string): {
  text: string;
  paragraphs: string[];
  citations: Record<string, Record<string, unknown>>;
  richBlocks?: object[];
} | null {
  if (!content || !content.startsWith("{")) return null;
  try {
    const parsed = JSON.parse(content);
    if (parsed[CITE_MARKER]) {
      const paragraphs: string[] = Array.isArray(parsed.p) ? parsed.p : [parsed.t ?? ""];
      return {
        text: paragraphs.join("\n\n"),
        paragraphs,
        citations: parsed.c ?? {},
        richBlocks: Array.isArray(parsed.b) ? (parsed.b as object[]) : undefined,
      };
    }
  } catch {
    // Not JSON — plain text
  }
  return null;
}

/**
 * Extract comparable plain text for diff — strips citation encoding if present.
 */
function getComparableContent(content: string): string {
  if (!content) return "";
  const decoded = decodeSectionContent(content);
  if (!decoded) return content;
  // Include rich blocks in comparison so table changes are detected
  if (decoded.richBlocks?.length) {
    return decoded.text + JSON.stringify(decoded.richBlocks);
  }
  return decoded.text;
}

// ==================== Component ====================

type SidebarTab = "toc" | "ai";

export default function TipTapEditorPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const outlineId = searchParams.get("outlineId");
  const docTitleParam = searchParams.get("articleTitle") || "";

  const [docTitle, setDocTitle] = useState(docTitleParam);
  const [activeSectionId, setActiveSectionId] = useState<string | null>(null);
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>("toc");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(280);
  const [sidebarDragging, setSidebarDragging] = useState(false);
  const SIDEBAR_MIN = 200;
  const SIDEBAR_MAX = 600;

  // Citation dialog state
  const [citationDialogOpen, setCitationDialogOpen] = useState(false);
  const [citationDialogEntry, setCitationDialogEntry] = useState<ReferenceEntry | null>(null);

  // Auto-save state
  const [lastSavedTime, setLastSavedTime] = useState<string | null>(null);
  const [hasUserEdited, setHasUserEdited] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const previousContentRef = useRef<Map<string, string>>(new Map());
  const editorChangeDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(
    null
  );
  const savedCitationMapRef = useRef<Record<string, CitationPayload>>({});
  const [selectionInfo, setSelectionInfo] = useState<{ text: string; from: number; to: number } | null>(null);

  // Current user
  const { user } = useAuth();
  const username = user?.username ?? "";

  // Load outline
  const { data: outlineData, isLoading: outlineLoading } = useDocumentOutline(
    outlineId || undefined
  );

  // Parse catalog + article title from API response
  const { articleTitle, catalog, updatedAt: initialUpdatedAt } = useMemo(
    () => parseOutlineData(outlineData),
    [outlineData]
  );

  // Track outline updated_at for optimistic locking
  const [outlineUpdatedAt, setOutlineUpdatedAt] = useState(initialUpdatedAt);
  useEffect(() => {
    if (initialUpdatedAt) setOutlineUpdatedAt(initialUpdatedAt);
  }, [initialUpdatedAt]);

  // Extract project_id from outline data
  const projectId = useMemo(() => {
    if (!outlineData) return null;
    const body = outlineData as Record<string, unknown>;
    const outline = body.outline as Record<string, unknown> | undefined;
    const pid = outline?.project_id;
    return pid ? Number(pid) : null;
  }, [outlineData]);

  // Fetch project to get dify_dataset_id for knowledge base
  const { data: projectData } = useQuery({
    queryKey: ["consult", "project", projectId],
    queryFn: () => (projectId ? get_project(projectId) : null),
    enabled: !!projectId,
  });

  const datasetId = useMemo(() => {
    if (!projectData) return undefined;
    const body = projectData as Record<string, unknown>;
    const project = (body.project ?? body.data ?? body) as Record<string, unknown>;
    return (project?.dify_dataset_id as string) ?? undefined;
  }, [projectData]);

  const llmWikiProjectId = useMemo(() => {
    if (!projectData) return undefined;
    const body = projectData as Record<string, unknown>;
    const project = (body.project ?? body.data ?? body) as Record<string, unknown>;
    return (project?.llm_wiki_project_id as string) ?? undefined;
  }, [projectData]);

  // TipTap editor — created empty, content set via effect after data loads
  const editor = useEditor({
    immediatelyRender: false,
    extensions: [
      StarterKit.configure({
        heading: false,
      }),
      CustomHeading,
      CitationMark,
      TextAlign.configure({ types: ["heading", "paragraph"] }),
      TextStyle,
      Color,
      FontFamily,
      FontSize,
      Table.configure({ resizable: true }),
      TableRow,
      TableCell,
      TableHeader,
      Placeholder.configure({ placeholder: "开始编写文档内容..." }),
      SelectionHighlight,
    ],
    editorProps: {
      attributes: {
        class:
          "prose prose-sm max-w-none outline-none min-h-[600px] px-4 py-6 doc-content",
      },
    },
  });

  // Decode citation payload and rich blocks from saved content BEFORE setting editor content
  const richBlockMapRef = useRef<Map<string, TipTapNode[]>>(new Map());
  useEffect(() => {
    if (!catalog.length) return;
    const citations: Record<string, CitationPayload> = {};
    const blockMap = new Map<string, TipTapNode[]>();
    const walk = (items: TocNode[]) => {
      for (const item of items) {
        if (item.content) {
          const decoded = decodeSectionContent(item.content);
          if (decoded) {
            // Store rich blocks (tables, etc.) for direct insertion
            if (decoded.richBlocks?.length) {
              blockMap.set(String(item.id), decoded.richBlocks as TipTapNode[]);
            }
            // Use decoded.text (which preserves \n\n paragraph separation),
            // then convert to PARA_SEP so processCatalogItem can restore
            // separate <paragraph> nodes on load.
            item.content = decoded.text
              .split("\n\n")
              .map((p) => p.trim())
              .filter(Boolean)
              .join(PARA_SEP);
            for (const [id, attrs] of Object.entries(decoded.citations)) {
              const kind = id.startsWith("WEB") ? "web" : "kb";
              const num = id.replace(/^(KB|WEB)/, "");
              citations[id] = {
                kind: (attrs.kind as "kb" | "web") || kind,
                num: (attrs.num as string) || num,
                title: (attrs.title as string) || `引用 ${id}`,
                bodyMarkdown: (attrs.bodyMarkdown as string) || "",
                score: attrs.score as number | undefined,
                documentName: attrs.documentName as string | undefined,
                datasetId: attrs.datasetId as string | undefined,
                documentId: attrs.documentId as string | undefined,
              };
            }
          } else if (item.content.includes("\n\n")) {
            // Legacy plain-text content — convert \n\n to PARA_SEP
            // so paragraph structure is preserved.
            item.content = item.content
              .split("\n\n")
              .map((p) => p.trim())
              .filter(Boolean)
              .join(PARA_SEP);
          }
        }
        if (item.subheadings?.length) walk(item.subheadings);
      }
    };
    walk(catalog);
    richBlockMapRef.current = blockMap;
    savedCitationMapRef.current = citations;
  }, [catalog]);

  // Set editor content when data loads or editor becomes ready
  useEffect(() => {
    if (!editor || outlineLoading) return;
    if (catalog.length > 0) {
      editor.commands.setContent(
        catalogToTipTapJSON(articleTitle, catalog, richBlockMapRef.current) as never
      );
    }
  }, [editor, outlineLoading, catalog, articleTitle]);

  // Apply visual locking styles to sections assigned to other users.
  // Listens on editor "update" event so DOM is guaranteed rendered.
  useEffect(() => {
    if (!editor || !username || catalog.length === 0) return;

    const applyLockStyles = () => {
      const dom = editor.view.dom;

      // Build a flat map of sectionId → assignee from catalog
      const assigneeMap = new Map<string, string>();
      const walk = (nodes: TocNode[]) => {
        nodes.forEach((node) => {
          const aid = typeof node.assignee === "string" ? node.assignee : "";
          assigneeMap.set(String(node.id), aid);
          if (node.subheadings?.length) walk(node.subheadings);
        });
      };
      walk(catalog);

      // Remove all existing lock styles first (clean slate for re-apply)
      dom.querySelectorAll(".locked-section-heading").forEach((el) => {
        el.classList.remove("locked-section-heading");
      });
      dom.querySelectorAll(".locked-section-content").forEach((el) => {
        el.classList.remove("locked-section-content");
      });

      // Find all heading elements with data-section-id
      const headings = dom.querySelectorAll<HTMLElement>(
        "[data-section-id]"
      );
      headings.forEach((heading) => {
        const sectionId = heading.getAttribute("data-section-id") || "";
        const assignee = assigneeMap.get(sectionId) || "";
        const isLocked = !!assignee && assignee !== username;

        if (isLocked) {
          heading.classList.add("locked-section-heading");

          // Mark all following siblings until next heading
          let next = heading.nextElementSibling as HTMLElement | null;
          while (next && !next.hasAttribute("data-section-id")) {
            next.classList.add("locked-section-content");
            next = next.nextElementSibling as HTMLElement | null;
          }
        }
      });
    };

    // Apply on document changes only — skip pure selection moves (cursor clicks)
    const handleTransaction = (props: { transaction: { docChanged: boolean } }) => {
      if (props.transaction.docChanged) applyLockStyles();
    };
    editor.on("transaction", handleTransaction);

    return () => {
      editor.off("transaction", handleTransaction);
    };
  }, [editor, username, catalog]);

  // Extract section contents for diff-based auto-save,
  // preserving paragraph structure, tables and citation mark payloads.
  const extractSectionContents = useCallback(() => {
    if (!editor) return new Map<string, string>();
    const sectionContents = new Map<string, string>();
    let currentSectionId: string | null = null;
    let contentParagraphs: string[] = [];
    let contentBlocks: object[] = [];
    const sectionCitationAttrs: Record<string, Record<string, unknown>> = {};

    editor.state.doc.descendants((node) => {
      if (!node.isBlock) return;

      if (node.type.name === "heading" && node.attrs.sectionId) {
        if (currentSectionId) {
          sectionContents.set(
            currentSectionId,
            encodeSectionContent(contentParagraphs, sectionCitationAttrs, contentBlocks)
          );
        }
        currentSectionId = node.attrs.sectionId as string;
        contentParagraphs = [];
        contentBlocks = [];
        Object.keys(sectionCitationAttrs).forEach(
          (k) => delete sectionCitationAttrs[k]
        );
      } else if (currentSectionId) {
        if (node.type.name === "paragraph" && node.textContent?.trim()) {
          contentParagraphs.push(node.textContent.trim());
          // Collect citation mark attributes from inline nodes
          node.descendants((inlineNode) => {
            if (inlineNode.isText && inlineNode.marks) {
              inlineNode.marks.forEach((mark) => {
                if (mark.type.name === "citation" && mark.attrs.id) {
                  const id = mark.attrs.id as string;
                  if (!sectionCitationAttrs[id]) {
                    // Copy mark attributes — after loading from catalog the mark
                    // may only have { id }, so enrich with savedCitationMapRef.
                    const attrs: Record<string, unknown> = { ...mark.attrs };
                    const hasPayload = Object.keys(attrs).some(
                      (k) => k !== "id" && attrs[k] != null
                    );
                    if (!hasPayload) {
                      const saved = savedCitationMapRef.current[id];
                      if (saved) {
                        attrs.title = saved.title;
                        attrs.bodyMarkdown = saved.bodyMarkdown;
                        attrs.score = saved.score;
                        attrs.documentName = saved.documentName;
                        attrs.datasetId = saved.datasetId;
                        attrs.documentId = saved.documentId;
                      }
                    }
                    sectionCitationAttrs[id] = attrs;
                  }
                }
              });
            }
          });
        } else if (node.type.name !== "paragraph" && node.childCount > 0) {
          // Non-paragraph rich block (table, etc.) — store as JSON
          contentBlocks.push(node.toJSON());
        }
      }
    });

    if (currentSectionId) {
      sectionContents.set(
        currentSectionId,
        encodeSectionContent(contentParagraphs, sectionCitationAttrs, contentBlocks)
      );
    }

    return sectionContents;
  }, [editor]);

  // Auto-save: monitor editor changes with 2s debounce
  useEffect(() => {
    if (!editor || !outlineId) return;

    const handleUpdate = () => {
      setHasUserEdited(true);

      if (editorChangeDebounceRef.current) {
        clearTimeout(editorChangeDebounceRef.current);
      }

      editorChangeDebounceRef.current = setTimeout(() => {
        const currentContents = extractSectionContents();
        const previousContents = previousContentRef.current;

        // Find changed sections (compare decoded plain text for backward compat)
        const changedSections: Array<{
          id: string;
          newContent: string;
        }> = [];
        for (const [sectionId, newContent] of Array.from(
          currentContents.entries()
        )) {
          const oldContent = previousContents.get(sectionId) || "";
          if (getComparableContent(oldContent) !== getComparableContent(newContent)) {
            changedSections.push({ id: sectionId, newContent });
          }
        }

        // Also detect deleted sections
        for (const sectionId of Array.from(previousContents.keys())) {
          if (!currentContents.has(sectionId)) {
            changedSections.push({ id: sectionId, newContent: "" });
          }
        }

        if (changedSections.length === 0) return;

        // Perform save with VERSION_CONFLICT retry
        (async () => {
          setIsSaving(true);
          try {
            // Refresh outline updated_at for optimistic locking
            let currentUpdatedAt = outlineUpdatedAt;
            if (outlineId) {
              try {
                const resp = await get_document_outline(outlineId);
                const body = resp as Record<string, unknown>;
                const outline = (body.outline ?? body) as Record<
                  string,
                  unknown
                >;
                if (outline?.updated_at) {
                  currentUpdatedAt = outline.updated_at as string;
                  setOutlineUpdatedAt(currentUpdatedAt);
                }
              } catch {
                // Use cached updated_at
              }
            }

            const saveWithRetry = async (
              id: string,
              content: string,
              expectedUpdatedAt: string | null,
              maxRetries = 3
            ) => {
              let currentExpected = expectedUpdatedAt;
              for (let attempt = 1; attempt <= maxRetries; attempt++) {
                try {
                  await update_document_section(
                    id,
                    content,
                    currentExpected ?? undefined
                  );
                  return { success: true, attempts: attempt };
                } catch (error: unknown) {
                  const err = error as Record<string, unknown>;
                  if (
                    err?.error_code === "VERSION_CONFLICT" &&
                    err?.current_version
                  ) {
                    currentExpected = err.current_version as string;
                    if (attempt < maxRetries) {
                      await new Promise((r) =>
                        setTimeout(r, 100 * attempt)
                      );
                      continue;
                    }
                  }
                  if (attempt >= maxRetries) {
                    console.error(
                      `Section ${id} save failed after ${maxRetries} attempts:`,
                      error
                    );
                    return { success: false, attempts: attempt };
                  }
                }
              }
              return { success: false, attempts: maxRetries };
            };

            const results = await Promise.all(
              changedSections.map((s) =>
                saveWithRetry(s.id, s.newContent, currentUpdatedAt)
              )
            );

            const successCount = results.filter((r) => r.success).length;
            if (successCount > 0) {
              setLastSavedTime(new Date().toLocaleString("zh-CN"));
            }
          } catch (error) {
            console.error("自动保存失败:", error);
          } finally {
            setIsSaving(false);
          }
        })();

        previousContentRef.current = new Map(currentContents);
      }, 2000);
    };

    editor.on("update", handleUpdate);
    return () => {
      editor.off("update", handleUpdate);
      if (editorChangeDebounceRef.current) {
        clearTimeout(editorChangeDebounceRef.current);
      }
    };
  }, [editor, outlineId, outlineUpdatedAt, extractSectionContents]);

  // Sync docTitle from API data
  useEffect(() => {
    if (articleTitle && articleTitle !== docTitle) {
      setDocTitle(articleTitle);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [articleTitle]);

  // Lock editor when cursor enters a section assigned to someone else
  useEffect(() => {
    if (!editor || !username) return;

    // Update selectionInfo for AgentChat on every selection change.
    // NOTE: persistent visual highlight is handled by SelectionHighlight
    // extension which reads state.selection directly — no need for a ref.
    const handleSelectionUpdate = () => {
      const { from, to } = editor.state.selection;
      const selectedText = editor.state.doc.textBetween(from, to, " ", " ");

      if (selectedText && from !== to) {
        setSelectionInfo({ text: selectedText, from, to });
      }
      // Never clear selectionInfo here — the persistent highlight would be
      // destroyed when the editor loses focus (e.g. user clicks AI chat).
      // Clearing is handled by mousedown on the editor DOM (see below).

      // Lock logic
      let isLocked = false;
      editor.state.doc.nodesBetween(0, from, (node) => {
        if (node.type.name === "heading" && node.attrs.assignee) {
          const assignee = (node.attrs.assignee as string) || "";
          isLocked = assignee !== "" && assignee !== username;
        }
      });
      if (isLocked) {
        editor.setEditable(false);
      }
    };

    // Clear selectionInfo when user explicitly clicks inside the editor
    // at a collapsed cursor position (not drag-selecting).
    const handleMouseDown = () => {
      requestAnimationFrame(() => {
        if (!editor.view.hasFocus()) return;
        const { from, to } = editor.state.selection;
        if (from === to) {
          setSelectionInfo(null);
        }
      });
    };

    editor.on("selectionUpdate", handleSelectionUpdate);
    editor.view.dom.addEventListener("mousedown", handleMouseDown);

    return () => {
      editor.off("selectionUpdate", handleSelectionUpdate);
      editor.view.dom.removeEventListener("mousedown", handleMouseDown);
    };
  }, [editor, username]);

  // Re-enable editing when clicking on an owned section
  useEffect(() => {
    if (!editor || !username) return;

    const dom = editor.view.dom;

    const handleMouseDown = (event: MouseEvent) => {
      // Small delay so ProseMirror resolves the click position first
      requestAnimationFrame(() => {
        const coords = { left: event.clientX, top: event.clientY };
        const pos = editor.view.posAtCoords(coords);
        if (!pos) return;

        let isLocked = false;
        editor.state.doc.nodesBetween(0, pos.pos, (node) => {
          if (node.type.name === "heading" && node.attrs.assignee) {
            const assignee = (node.attrs.assignee as string) || "";
            isLocked = assignee !== "" && assignee !== username;
          }
        });

        if (!isLocked) {
          editor.setEditable(true);
        }
      });
    };

    dom.addEventListener("mousedown", handleMouseDown);
    return () => {
      dom.removeEventListener("mousedown", handleMouseDown);
    };
  }, [editor, username]);

  // Sidebar scroll to section
  const handleScrollToSection = useCallback(
    (sectionId: string) => {
      setActiveSectionId(sectionId);
      if (!editor) return;
      const el = editor.view.dom.querySelector(
        `[data-section-id="${sectionId}"]`
      );
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    },
    [editor]
  );

  // Agent
  const agentCatalog = useMemo(
    () =>
      catalog.map((item) => ({
        id: String(item.id),
        level: item.level,
        title: item.title || "",
        assignee: typeof item.assignee === "string" ? item.assignee : "",
      })),
    [catalog]
  );

  const agent = useAgent({
    editor,
    catalog: agentCatalog,
    outlineId,
    datasetId,
    llmWikiProjectId,
    projectId: projectId ? String(projectId) : null,
    docTitle: docTitle || articleTitle,
    username,
    selectionInfo,
  });

  // Citation click handler — event delegation on editor DOM
  useEffect(() => {
    if (!editor) return;
    const dom = editor.view.dom;

    const handleClick = (e: MouseEvent) => {
      const target = e.target as HTMLElement;
      const citationEl = target.closest<HTMLElement>("span[data-citation]");
      if (!citationEl) return;

      const id = citationEl.getAttribute("data-citation");
      if (!id) return;

      e.preventDefault();
      e.stopPropagation();

      // Look up citation data from agent or saved citations
      const data: CitationPayload | undefined =
        agent.citationMap[id] || savedCitationMapRef.current[id];

      const kind = id.startsWith("WEB") ? "web" : "kb";
      const num = id.replace(/^(KB|WEB)/, "");
      const entry: ReferenceEntry = data
        ? {
            kind: data.kind,
            num: data.num,
            title: data.title || `知识库引用 ${id}`,
            fullLine: `[${id}] ${data.title || ""}`,
            detailMarkdown: data.bodyMarkdown,
            documentName: data.documentName,
            score: data.score,
            datasetId: data.datasetId,
            documentId: data.documentId,
          }
        : {
            kind: kind as "kb" | "web",
            num,
            title: `引用 ${id}`,
            fullLine: `[${id}]`,
          };
      setCitationDialogEntry(entry);
      setCitationDialogOpen(true);
    };

    dom.addEventListener("click", handleClick);
    return () => dom.removeEventListener("click", handleClick);
  }, [editor, agent.citationMap]);

  // Export
  const handleExport = useCallback(async () => {
    try {
      const title = docTitle || articleTitle || "文档";
      await exportToWord(editor, title);
      toast.success("导出成功");
    } catch (error: unknown) {
      const msg = (error as Error)?.message || "导出失败";
      toast.error(msg);
    }
  }, [editor, docTitle, articleTitle]);

  // Sidebar drag-to-resize handler
  const handleSidebarDragStart = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      setSidebarDragging(true);
      const startX = e.clientX;
      const startWidth = sidebarWidth;

      const onMouseMove = (me: MouseEvent) => {
        const newWidth = Math.min(
          SIDEBAR_MAX,
          Math.max(SIDEBAR_MIN, startWidth - (me.clientX - startX))
        );
        setSidebarWidth(newWidth);
      };
      const onMouseUp = () => {
        setSidebarDragging(false);
        document.removeEventListener("mousemove", onMouseMove);
        document.removeEventListener("mouseup", onMouseUp);
      };
      document.addEventListener("mousemove", onMouseMove);
      document.addEventListener("mouseup", onMouseUp);
    },
    [sidebarWidth]
  );

  // Prevent text selection during sidebar drag
  useEffect(() => {
    if (sidebarDragging) {
      document.body.style.userSelect = "none";
    } else {
      document.body.style.userSelect = "";
    }
    return () => {
      document.body.style.userSelect = "";
    };
  }, [sidebarDragging]);

  // Manual save — immediately flush pending changes
  const handleSave = useCallback(() => {
    if (!editor || !outlineId) {
      toast.success("文档已保存");
      return;
    }

    // Clear pending debounce so we don't double-save
    if (editorChangeDebounceRef.current) {
      clearTimeout(editorChangeDebounceRef.current);
      editorChangeDebounceRef.current = null;
    }

    const currentContents = extractSectionContents();
    const previousContents = previousContentRef.current;

    const changedSections: Array<{ id: string; newContent: string }> = [];
    for (const [sectionId, newContent] of Array.from(
      currentContents.entries()
    )) {
      const oldContent = previousContents.get(sectionId) || "";
      if (getComparableContent(oldContent) !== getComparableContent(newContent)) {
        changedSections.push({ id: sectionId, newContent });
      }
    }

    if (changedSections.length === 0) {
      toast.success("文档无变更");
      return;
    }

    setIsSaving(true);
    (async () => {
      try {
        const results = await Promise.all(
          changedSections.map((s) =>
            update_document_section(s.id, s.newContent)
          )
        );
        const now = new Date().toLocaleString("zh-CN");
        setLastSavedTime(now);
        previousContentRef.current = new Map(currentContents);
        toast.success(`已保存 ${results.length} 个章节`);
      } catch {
        toast.error("保存失败");
      } finally {
        setIsSaving(false);
      }
    })();
  }, [editor, outlineId, extractSectionContents]);

  // Build flattened TOC for sidebar (with ownership info)
  const tocItems = useMemo(() => {
    const result: {
      id: string;
      level: string;
      title: string;
      indent: number;
      assignee: string;
      isLocked: boolean;
    }[] = [];
    const walk = (nodes: TocNode[], depth: number) => {
      nodes.forEach((node) => {
        const assignee =
          typeof node.assignee === "string" ? node.assignee : "";
        const isLocked =
          !!projectId && !!username && !!assignee && assignee !== username;
        result.push({
          id: String(node.id),
          level: node.level,
          title: node.title || "未命名章节",
          indent: depth,
          assignee,
          isLocked,
        });
        if (node.subheadings?.length) walk(node.subheadings, depth + 1);
      });
    };
    walk(catalog, 0);
    return result;
  }, [catalog, projectId, username]);

  if (outlineLoading) {
    return (
      <div className="flex flex-1 items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      {/* Top bar */}
      <div className="flex items-center gap-3 border-b bg-card px-4 py-2">
        <Button
          variant="ghost"
          size="icon"
          className="h-8 w-8"
          onClick={() => router.back()}
        >
          <ArrowLeft className="h-4 w-4" />
        </Button>

        <Input
          value={docTitle}
          onChange={(e) => setDocTitle(e.target.value)}
          placeholder="输入文档标题..."
          className="h-8 max-w-md border-transparent bg-transparent text-sm font-medium hover:border-input focus:border-input"
        />

        <div className="flex-1" />

        {/* Save status indicator */}
        <div className="flex items-center gap-3">
          {isSaving ? (
            <span className="flex items-center gap-1 text-xs text-muted-foreground">
              <Loader2 className="h-3 w-3 animate-spin" />
              保存中...
            </span>
          ) : lastSavedTime ? (
            <span className="text-xs text-muted-foreground">
              已保存 {lastSavedTime}
            </span>
          ) : hasUserEdited ? (
            <span className="text-xs text-muted-foreground">
              等待保存...
            </span>
          ) : outlineUpdatedAt ? (
            <span className="text-xs text-muted-foreground">
              最近编辑：
              {new Date(outlineUpdatedAt).toLocaleString("zh-CN")}
            </span>
          ) : null}

          <Button
            variant="outline"
            size="sm"
            className="h-8 gap-1.5"
            onClick={handleExport}
          >
            <Download className="h-3.5 w-3.5" />
            导出Word
          </Button>

          <Button size="sm" className="h-8 gap-1.5" onClick={handleSave}>
            <Save className="h-3.5 w-3.5" />
            保存
          </Button>
        </div>
      </div>

      {/* Editor body */}
      <div className="flex flex-1 overflow-hidden">
        {/* Editor area */}
        <div className="flex flex-1 flex-col overflow-hidden">
          {editor && <TipTapToolbar editor={editor} projectId={projectId != null ? String(projectId) : undefined} datasetId={datasetId} />}
          <div className="flex-1 overflow-auto">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="mx-auto max-w-3xl"
            >
              <EditorContent editor={editor} />
            </motion.div>
          </div>
        </div>

        {/* Sidebar */}
        <div className="relative flex h-full">
          {/* Drag handle */}
          {!sidebarCollapsed && (
            <div
              className="absolute left-0 top-0 z-20 h-full w-[5px] cursor-col-resize hover:bg-primary/20 active:bg-primary/30"
              onMouseDown={handleSidebarDragStart}
            />
          )}

          <AnimatePresence initial={false}>
            {!sidebarCollapsed && (
              <motion.div
                initial={{ width: 0, opacity: 0 }}
                animate={{ width: sidebarWidth, opacity: 1 }}
                exit={{ width: 0, opacity: 0 }}
                transition={{
                  width: {
                    duration: sidebarDragging ? 0 : 0.2,
                    ease: "easeInOut",
                  },
                  opacity: { duration: 0.15 },
                }}
                className="overflow-hidden border-l bg-card"
              >
                <div className="flex h-full flex-col">
                  {/* Tabs */}
                  <div className="flex border-b">
                    <button
                      type="button"
                      className={cn(
                        "flex-1 py-2.5 text-xs font-medium transition-colors",
                        sidebarTab === "toc"
                          ? "border-b-2 border-primary text-primary"
                          : "text-muted-foreground hover:text-foreground"
                      )}
                      onClick={() => setSidebarTab("toc")}
                    >
                      <ListTree className="mr-1 inline-block h-3.5 w-3.5" />
                      目录
                    </button>
                    <button
                      type="button"
                      className={cn(
                        "flex-1 py-2.5 text-xs font-medium transition-colors",
                        sidebarTab === "ai"
                          ? "border-b-2 border-primary text-primary"
                          : "text-muted-foreground hover:text-foreground"
                      )}
                      onClick={() => setSidebarTab("ai")}
                    >
                      <MessageSquare className="mr-1 inline-block h-3.5 w-3.5" />
                      AI助手
                    </button>
                  </div>

                  {/* Content */}
                  <div className="flex-1 overflow-auto p-3">
                    {sidebarTab === "toc" && (
                      <div className="space-y-2">
                        <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                          文档大纲
                        </h4>
                        <p className="text-sm font-medium leading-tight">
                          {articleTitle || "未命名文档"}
                        </p>
                        {tocItems.length === 0 ? (
                          <p className="py-8 text-center text-xs text-muted-foreground">
                            暂无目录内容
                          </p>
                        ) : (
                          <div className="mt-3 space-y-0.5">
                            {tocItems.map((item) => (
                              <button
                                key={item.id}
                                type="button"
                                className={cn(
                                  "w-full rounded px-2 py-1.5 text-left text-xs transition-colors",
                                  item.isLocked
                                    ? "opacity-50 cursor-default"
                                    : "hover:bg-muted cursor-pointer",
                                  activeSectionId === item.id &&
                                    !item.isLocked &&
                                    "bg-primary/10 text-primary font-medium"
                                )}
                                style={{
                                  paddingLeft: 8 + item.indent * 16,
                                }}
                                onClick={() => {
                                  if (item.isLocked) return;
                                  handleScrollToSection(item.id);
                                }}
                                title={
                                  item.isLocked
                                    ? `此章节由 ${item.assignee} 负责`
                                    : undefined
                                }
                              >
                                <span className="text-muted-foreground mr-1">
                                  {item.level}
                                </span>
                                {item.title}
                                {item.isLocked && (
                                  <Lock className="ml-1 inline-block h-3 w-3 text-muted-foreground" />
                                )}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {sidebarTab === "ai" && (
                      <AgentChat
                        messages={agent.messages}
                        pendingEdits={agent.pendingEdits}
                        isRunning={agent.isRunning}
                        onSendMessage={agent.sendMessage}
                        onAcceptEdit={agent.acceptEdit}
                        onRejectEdit={agent.rejectEdit}
                        onClear={agent.clearMessages}
                        selectionInfo={selectionInfo}
                      />
                    )}
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Toggle button */}
          <Button
            variant="ghost"
            size="icon"
            className="absolute left-0 top-2 z-10 h-7 w-7 -translate-x-full rounded-full shadow"
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
          >
            {sidebarCollapsed ? (
              <ChevronLeft className="h-4 w-4" />
            ) : (
              <ChevronRight className="h-4 w-4" />
            )}
          </Button>
        </div>
      </div>

      {/* Locked section styles */}
      <style jsx>{`
        :global(.locked-section-heading) {
          color: #a1a1aa !important;
        }
        :global(.locked-section-heading)::before {
          content: "🔒 ";
          font-size: 0.75em;
        }
        :global(.locked-section-content) {
          opacity: 0.55;
          pointer-events: none;
          user-select: none;
        }
      `}</style>

      {/* Persistent selection highlight — stays visible when editor loses focus */}
      <style jsx global>{`
        .persistent-selection-highlight {
          background-color: rgba(59, 130, 246, 0.12);
          border-bottom: 2px solid rgba(59, 130, 246, 0.35);
          border-radius: 2px;
        }
      `}</style>

      {/* Table styles — required for @tiptap/extension-table to render visibly */}
      <style jsx global>{`
        .doc-content table {
          border-collapse: collapse;
          table-layout: fixed;
          width: 100%;
          margin: 0.5rem 0;
        }
        .doc-content td,
        .doc-content th {
          border: 1px solid #d1d5db;
          min-width: 1em;
          padding: 6px 10px;
          vertical-align: top;
          box-sizing: border-box;
          position: relative;
        }
        .doc-content th {
          background-color: #f3f4f6;
          font-weight: 600;
          text-align: left;
        }
        .doc-content .tableWrapper {
          overflow-x: auto;
        }
        .dark .doc-content td,
        .dark .doc-content th {
          border-color: #4b5563;
        }
        .dark .doc-content th {
          background-color: #1f2937;
        }
      `}</style>

      {/* Citation mark styles */}
      <style jsx global>{`
        span[data-citation] {
          cursor: pointer;
          border-radius: 4px;
          border: 1px solid hsl(var(--primary) / 0.3);
          background-color: hsl(var(--primary) / 0.05);
          padding: 0 5px;
          margin: 0 1px;
          font-size: 0.75rem;
          font-weight: 500;
          color: hsl(var(--primary));
          vertical-align: baseline;
          line-height: 1.4;
          transition: background-color 0.15s;
        }
        span[data-citation]:hover {
          background-color: hsl(var(--primary) / 0.12);
        }
      `}</style>

      {/* Citation detail dialog */}
      <ReferenceDetailDialog
        open={citationDialogOpen}
        onOpenChange={(open) => {
          setCitationDialogOpen(open);
          if (!open) setCitationDialogEntry(null);
        }}
        entry={citationDialogEntry}
      />
    </div>
  );
}
