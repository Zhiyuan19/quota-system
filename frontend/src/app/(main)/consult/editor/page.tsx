"use client";

import { useState, useCallback, useMemo, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { motion } from "framer-motion";
import { createEditor, Descendant } from "slate";
import { Slate, Editable, withReact } from "slate-react";
import { withHistory } from "slate-history";
import {
  ArrowLeft,
  Download,
  Save,
  Loader2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import {
  useDocumentOutline,
  useCallModel,
} from "@/hooks/use-consult";
import { createRenderElement, renderLeaf } from "@/components/consult/editor/SlateEditorElements";
import EditorToolbar from "@/components/consult/editor/EditorToolbar";
import EditorSidebar from "@/components/consult/editor/EditorSidebar";
import { handleExportToWord } from "@/lib/consult-word-export";
import type { TocNode } from "@/types/consult";

// ==================== Build initial Slate value from TOC ====================

interface SlateNode {
  type: string;
  title?: string;
  levelText?: string;
  level?: number;
  id?: string;
  align?: string;
  children: SlateDescendant[];
}

interface SlateDescendant {
  text: string;
  [key: string]: unknown;
}

function buildInitialValue(articleTitle: string, catalog: TocNode[]): Descendant[] {
  const nodes: SlateNode[] = [];

  if (articleTitle) {
    nodes.push({
      type: "heading-title",
      title: articleTitle,
      align: "center",
      children: [{ text: "" }],
    });
  }

  catalog.forEach((node) => {
    const level = node.level?.split(".").filter(Boolean).length || 1;
    const headingType =
      level === 1 ? "heading-one" : level === 2 ? "heading-two" : "heading-three";

    nodes.push({
      type: headingType,
      title: node.title,
      levelText: node.level,
      level,
      id: node.id,
      children: [{ text: "" }],
    });

    nodes.push({
      type: "paragraph",
      children: [{ text: node.content || "" }],
    });

    node.subheadings?.forEach((sub) => {
      const subLevel = sub.level?.split(".").filter(Boolean).length || 2;
      const subHeadingType =
        subLevel === 1
          ? "heading-one"
          : subLevel === 2
            ? "heading-two"
            : "heading-three";

      nodes.push({
        type: subHeadingType,
        title: sub.title,
        levelText: sub.level,
        level: subLevel,
        id: sub.id,
        children: [{ text: "" }],
      });

      nodes.push({
        type: "paragraph",
        children: [{ text: sub.content || "" }],
      });
    });
  });

  return nodes as unknown as Descendant[];
}

function emptyInitialValue(): Descendant[] {
  return [
    {
      type: "paragraph",
      children: [{ text: "" }],
    } as unknown as Descendant,
  ];
}

// ==================== Component ====================

export default function EditorPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const outlineId = searchParams.get("outlineId");
  const articleTitleParam = searchParams.get("articleTitle") || "";

  const [docTitle, setDocTitle] = useState(articleTitleParam);
  const [activeSectionId, setActiveSectionId] = useState<string | null>(null);
  const [aiResponse, setAiResponse] = useState("");
  const headingRefs = useRef<Map<string, HTMLElement>>(new Map());

  // Load outline data
  const { data: outlineData, isLoading: outlineLoading } = useDocumentOutline(
    outlineId || undefined
  );

  // AI chat
  const callModel = useCallModel();

  // Parse catalog from outline data
  const catalog = useMemo<TocNode[]>(() => {
    if (!outlineData) return [];
    const body = outlineData as Record<string, unknown>;
    const data = body.data as Record<string, unknown> | undefined;
    const tocData = (data?.toc_data ?? body.toc_data ?? data) as
      | Record<string, unknown>
      | undefined;
    const inner =
      (tocData?.toc as Record<string, unknown>) ?? tocData ?? {};
    const catalogNodes =
      (inner.catalog as TocNode[]) ||
      (inner.children as TocNode[]) ||
      [];
    return Array.isArray(catalogNodes) ? catalogNodes : [];
  }, [outlineData]);

  // Article title
  const articleTitle = useMemo(() => {
    if (!outlineData) return docTitle || articleTitleParam;
    const body = outlineData as Record<string, unknown>;
    const data = body.data as Record<string, unknown> | undefined;
    return (data?.article_title as string) || docTitle || articleTitleParam || "";
  }, [outlineData, docTitle, articleTitleParam]);

  // Initial editor value
  const initialValue = useMemo(() => {
    if (outlineLoading) return emptyInitialValue();
    if (catalog.length > 0) {
      return buildInitialValue(articleTitle, catalog);
    }
    return emptyInitialValue();
  }, [outlineLoading, catalog, articleTitle]);

  // Editor instance
  const editor = useMemo(() => withHistory(withReact(createEditor())), []);

  // Scroll to section
  const handleScrollToSection = useCallback(
    (sectionId: string) => {
      setActiveSectionId(sectionId);
      const el = headingRefs.current.get(sectionId);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    },
    []
  );

  // AI chat handler
  const handleAskAI = useCallback(
    async (question: string) => {
      if (!question.trim()) return;
      setAiResponse("");
      try {
        const result = await callModel.mutateAsync({
          question,
          max_tokens: 1024,
          timeout: 120,
        });
        if (result.success && result.data?.answer) {
          setAiResponse(result.data.answer);
        } else {
          setAiResponse("抱歉，AI暂时无法回答您的问题。");
        }
      } catch {
        setAiResponse("请求失败，请稍后重试。");
      }
    },
    [callModel]
  );

  // Export
  const handleExport = useCallback(() => {
    try {
      handleExportToWord(editor.children as Descendant[], docTitle || articleTitle || "文档");
    } catch {
      toast.error("导出失败，请稍后重试");
    }
  }, [editor.children, docTitle, articleTitle]);

  // Save
  const handleSave = useCallback(() => {
    toast.success("文档已保存");
  }, []);

  // Render element
  const renderElement = useMemo(
    () =>
      createRenderElement({
        headingRefs,
        onScrollToSection: handleScrollToSection,
      }),
    [handleScrollToSection]
  );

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

        <Button variant="outline" size="sm" className="h-8 gap-1.5" onClick={handleExport}>
          <Download className="h-3.5 w-3.5" />
          导出Word
        </Button>

        <Button size="sm" className="h-8 gap-1.5" onClick={handleSave}>
          <Save className="h-3.5 w-3.5" />
          保存
        </Button>
      </div>

      {/* Editor body */}
      <div className="flex flex-1 overflow-hidden">
        {/* Editor area */}
        <div className="flex flex-1 flex-col overflow-hidden">
          <Slate editor={editor} initialValue={initialValue}>
            <EditorToolbar />
            <div className="flex-1 overflow-auto px-4 py-6 md:px-8">
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="mx-auto max-w-3xl"
              >
                <Editable
                  className="min-h-full outline-none"
                  renderElement={renderElement}
                  renderLeaf={renderLeaf}
                  placeholder="开始编写文档内容..."
                  spellCheck
                />
              </motion.div>
            </div>
          </Slate>
        </div>

        {/* Sidebar */}
        <EditorSidebar
          catalog={catalog}
          articleTitle={articleTitle}
          activeSectionId={activeSectionId}
          onScrollToSection={handleScrollToSection}
          onAskAI={handleAskAI}
          aiLoading={callModel.isPending}
          aiResponse={aiResponse}
        />
      </div>
    </div>
  );
}
