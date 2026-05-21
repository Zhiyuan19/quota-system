"use client";

import { useSearchParams } from "next/navigation";
import { KnowledgeBaseHeader, DocumentList } from "@/components/knowledgebase";
import { ArrowLeft } from "lucide-react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";

export default function DocumentPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const id = searchParams.get("id");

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
        <KnowledgeBaseHeader title="文档" description="知识库的所有文件都在这里显示。" />
        <DocumentList datasetId={id} />
      </div>
    </div>
  );
}

