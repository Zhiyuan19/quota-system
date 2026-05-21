"use client";

import { useState, useCallback, useMemo, useRef, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { ChevronLeft, ChevronRight, Send } from "lucide-react";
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
  ArticleTypeOption,
  WebSearchResult,
} from "@/types/consult";

// ==================== Constants ====================

const ARTICLE_TYPE_OPTIONS: ArticleTypeOption[] = [
  { label: "通用公文", value: "通用公文" },
  { label: "调研报告", value: "调研报告" },
  { label: "政策研究", value: "政策研究" },
  { label: "行业分析", value: "行业分析" },
  { label: "企业研究", value: "企业研究" },
  { label: "其他", value: "其他" },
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

function normalizeToc(raw: unknown): NormalizedToc | null {
  if (!raw) return null;
  const r = raw as Record<string, unknown>;
  if (r.article_title && Array.isArray(r.catalog)) {
    return r as unknown as NormalizedToc;
  }
  if (typeof raw === "string") {
    try {
      const parsed = JSON.parse(raw);
      return normalizeToc(parsed);
    } catch {
      return null;
    }
  }
  return null;
}

// ==================== Component ====================

export default function NewConsultPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const username = resolveConsultUsername(user);

  // URL params
  const cardType = searchParams.get("cardType");

  const isWizard = Boolean(cardType);

  const { projectId } = getProjectAndDatasetIdsFromParams(searchParams);
  // Will be used for restoring outline state (Phase 3)
  void getOutlineIdFromParams(searchParams);

  // --------------- Step state ---------------
  const [currentStep, setCurrentStep] = useState(0);

  // Step 1
  const [selectedCardType] = useState<string | null>(cardType || null);
  const [basicType, setBasicType] = useState("");
  const [basicTitle, setBasicTitle] = useState("");

  // Auto-select first enabled article type when cardType changes (matches van-nav)
  useEffect(() => {
    const options = ARTICLE_TYPE_OPTIONS;
    if (!options.length) return;
    const defaultOption = options.find((o) => !o.disabled);
    if (!defaultOption) return;
    if (!basicType || !options.some((o) => o.value === basicType)) {
      setBasicType(defaultOption.value);
    }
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
  const [currentAssignPath] = useState<number[]>([]);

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

  const { data: projectMembersData } = useProjectMembers(
    projectId ? Number(projectId) : undefined
  );
  const projectMembers: string[] = useMemo(() => {
    const members = projectMembersData as Record<string, unknown> | undefined;
    return Array.isArray(members?.members) ? members.members : [];
  }, [projectMembersData]);

  const { data: favData, isLoading: favLoading } = useUserFavorites(username);
  const favorites = useMemo(() => {
    const f = favData as Record<string, unknown> | undefined;
    return Array.isArray(f?.favorites) ? f.favorites : [];
  }, [favData]);

  const { data: filesData } = useListUploadedFiles(
    projectId ? { project_id: Number(projectId) } : undefined
  );
  const { transList, kbList } = useMemo(() => {
    const body = filesData as Record<string, unknown> | undefined;
    const files: Array<Record<string, unknown>> = Array.isArray(body?.data)
      ? body.data
      : [];
    return {
      transList: files.filter((f) => f.file_type === "audio"),
      kbList: files.filter((f) => f.file_type !== "audio"),
    };
  }, [filesData]);

  // --------------- Step 1: Article type options ---------------
  const getArticleTypeOptions = useCallback((): ArticleTypeOption[] => {
    return ARTICLE_TYPE_OPTIONS;
  }, []);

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
        (f: Record<string, unknown>): RefItemData => ({
          id: `trans-${f.id}`,
          title: (f.original_name as string) || "未命名",
          type: "trans",
          ext: (f.file_type as string) || "docx",
        })
      );

    const kbItems = kbList
      .filter((f: Record<string, unknown>) =>
        refCheckedIds.has(`kb-${f.id}`)
      )
      .map(
        (f: Record<string, unknown>): RefItemData => ({
          id: `kb-${f.id}`,
          title: (f.original_name as string) || "未命名",
          type: "kb",
          ext: (f.file_type as string) || "docx",
        })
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
      const update = (nodes: typeof prev.catalog): typeof prev.catalog => {
        return nodes.map((node, idx) => {
          if (idx === currentAssignPath[0]) {
            if (currentAssignPath.length === 1) {
              return { ...node, assignee: assignSelectedUser };
            }
            return {
              ...node,
              subheadings: update(node.subheadings),
            };
          }
          return node;
        });
      };
      return { ...prev, catalog: update(prev.catalog) };
    });
    setAssignModalVisible(false);
  }, [assignSelectedUser, currentAssignPath]);

  const handleAddChapter = useCallback(() => {
    setTocData((prev) => {
      if (!prev) return prev;
      const idx = prev.catalog.length + 1;
      return {
        ...prev,
        catalog: [
          ...prev.catalog,
          {
            title: `新章节 ${idx}`,
            level: `${idx}.`,
            id: `section-${Date.now()}`,
            assignee: "",
            subheadings: [],
          },
        ],
      };
    });
  }, []);

  // --------------- Navigation ---------------
  const handleNext = useCallback(async () => {
    if (currentStep === 0) {
      if (!basicType || !basicTitle.trim()) {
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

        const toc = normalizeToc(rawToc);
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
  const handleSubmit = useCallback(async () => {
    if (!tocData) return;
    setIsGeneratingContent(true);
    setSubmitResultVisible(true);
    setSubmitStatus(null);
    setSubmitError("");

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
          step4: { toc: tocData },
        },
        options: {
          projectId: projectId ? Number(projectId) : undefined,
          userId: username,
          createdBy: username,
        },
      });
      const outlineId = extractOutlineId(saveResult as Record<string, unknown>);
      setSavedOutlineId(outlineId);

      // Simulate progress
      const catalog = tocData.catalog || [];
      const total = catalog.length;
      for (let i = 0; i < total; i++) {
        setGenerationProgress({
          completed: i + 1,
          total,
          currentTitle: catalog[i]?.title || "",
        });
        await new Promise((r) => setTimeout(r, 500));
      }

      setSubmitStatus("success");
    } catch (err: unknown) {
      setSubmitStatus("error");
      setSubmitError((err as Error)?.message || "提交失败");
    } finally {
      setIsGeneratingContent(false);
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
            assignLoading={false}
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
            {tocData?.catalog?.map((node, idx) => (
              <div key={node.id || idx} className="space-y-1">
                <div className="flex items-center gap-2 rounded-lg border bg-card p-2">
                  <span className="shrink-0 text-xs font-medium text-muted-foreground">
                    {node.level}
                  </span>
                  <span className="flex-1 text-sm">{node.title}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {node.assignee || "未分配"}
                  </span>
                </div>
                {node.subheadings?.map((sub) => (
                  <div
                    key={sub.id}
                    className="ml-6 flex items-center gap-2 rounded-lg border bg-card/50 p-2"
                  >
                    <span className="shrink-0 text-xs font-medium text-muted-foreground">
                      {sub.level}
                    </span>
                    <span className="flex-1 text-sm">{sub.title}</span>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {sub.assignee || "未分配"}
                    </span>
                  </div>
                ))}
              </div>
            ))}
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
    projectMembers,
    assignSelectedUser,
    handleAssignOk,
    tocLoading,
    articleTitle,
    handleArticleTitleChange,
    tocData,
    handleAddChapter,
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
              disabled={!tocData || isGeneratingContent}
            >
              {isGeneratingContent ? "提交中..." : "提交大纲"}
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
        transList={transList.map((f: Record<string, unknown>) => ({
          id: `trans-${f.id}`,
          title: (f.original_name as string) || "",
          ext: (f.file_type as string) || "",
        }))}
        kbList={kbList.map((f: Record<string, unknown>) => ({
          id: `kb-${f.id}`,
          title: (f.original_name as string) || "",
          ext: (f.file_type as string) || "",
        }))}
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
          setSubmitResultVisible(false);
          const params = new URLSearchParams();
          if (savedOutlineId) params.set("outlineId", String(savedOutlineId));
          params.set("articleTitle", articleTitle || basicTitle);
          if (projectId) params.set("projectId", projectId);
          router.push(`/consult/editor?${params.toString()}`);
        }}
        onBackToConsole={() => {
          setSubmitResultVisible(false);
          router.push("/consult");
        }}
        hasProjectId={!!projectId}
      />
    </div>
  );
}
