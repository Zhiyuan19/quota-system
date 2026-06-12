"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { DocumentList, KnowledgeGraph } from "@/components/knowledgebase";
import { ArrowLeft, FileText, GitBranch } from "lucide-react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";

type TabKey = "docs" | "graph";

const TAB_OPTIONS: { key: TabKey; label: string; icon: React.ReactNode }[] = [
  { key: "docs", label: "文档", icon: <FileText className="h-4 w-4" /> },
  { key: "graph", label: "图谱", icon: <GitBranch className="h-4 w-4" /> },
];

export default function DocumentPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const id = searchParams.get("id");
  const [activeTab, setActiveTab] = useState<TabKey>("docs");

  if (!id) {
    return (
      <div className="flex h-full flex-col overflow-hidden">
        <div className="flex h-14 items-center gap-3 border-b px-4">
          <Button variant="ghost" size="icon" onClick={() => router.back()}>
            <ArrowLeft className="h-4 w-4" />
          </Button>
          <h1 className="text-base font-medium">文档</h1>
        </div>
        <div className="flex flex-1 items-center justify-center">
          <p className="text-sm text-muted-foreground">缺少知识库ID</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex h-14 items-center gap-3 border-b px-4">
        <Button variant="ghost" size="icon" onClick={() => router.back()}>
          <ArrowLeft className="h-4 w-4" />
        </Button>
        <h1 className="text-base font-medium">文档</h1>
      </div>
      <div className="flex-1 overflow-y-auto">
        {/* Header with Segmented Control */}
        <div className="flex items-start justify-between px-6 pt-10 pb-6">
          <div>
            <h1 className="text-3xl font-bold">文档</h1>
            <p className="mt-2 text-muted-foreground">知识库的所有文件都在这里显示。</p>
          </div>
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

        {/* Tab Content */}
        {activeTab === "docs" ? (
          <DocumentList datasetId={id} />
        ) : (
          <KnowledgeGraph datasetId={id} />
        )}
      </div>
    </div>
  );
}

