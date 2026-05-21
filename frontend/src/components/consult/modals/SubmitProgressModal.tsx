"use client";

import { CheckCircle, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
} from "@/components/ui/dialog";
import type { GenerationProgress } from "@/types/consult";

// ==================== Props ====================

interface SubmitProgressModalProps {
  open: boolean;
  onCancel: () => void;
  isGenerating: boolean;
  closable: boolean;
  generationProgress: GenerationProgress;
  submitStatus: "success" | "error" | null;
  submitError: string;
  onStartDoc: () => void;
  onBackToConsole: () => void;
  hasProjectId: boolean;
}

// ==================== Component ====================

export default function SubmitProgressModal({
  open,
  onCancel,
  isGenerating,
  closable,
  generationProgress,
  submitStatus,
  submitError,
  onStartDoc,
  onBackToConsole,
  hasProjectId,
}: SubmitProgressModalProps) {
  const percent =
    generationProgress.total > 0
      ? Math.min(
          100,
          Math.round(
            (generationProgress.completed / generationProgress.total) * 100
          )
        )
      : 0;

  return (
    <Dialog open={open} onOpenChange={closable ? onCancel : undefined}>
      <DialogContent className="max-w-sm text-center">
        {isGenerating ? (
          /* Generating state */
          <div className="flex flex-col items-center gap-4 py-4">
            {/* Circular progress */}
            <div className="relative inline-flex items-center justify-center">
              <svg className="h-24 w-24 -rotate-90" viewBox="0 0 100 100">
                <circle
                  className="text-muted/20 stroke-current"
                  strokeWidth="8"
                  fill="transparent"
                  r="42"
                  cx="50"
                  cy="50"
                />
                <circle
                  className="stroke-primary transition-all duration-500"
                  strokeWidth="8"
                  strokeLinecap="round"
                  fill="transparent"
                  r="42"
                  cx="50"
                  cy="50"
                  strokeDasharray={`${2 * Math.PI * 42}`}
                  strokeDashoffset={`${2 * Math.PI * 42 * (1 - percent / 100)}`}
                />
              </svg>
              <span className="absolute text-lg font-semibold">{percent}%</span>
            </div>

            <div className="text-sm text-muted-foreground">
              {generationProgress.currentTitle
                ? `正在生成：${generationProgress.currentTitle}`
                : "正在准备生成内容..."}
            </div>
          </div>
        ) : submitStatus !== null ? (
          /* Result state */
          <div className="flex flex-col items-center gap-3 py-4">
            {submitStatus === "success" ? (
              <CheckCircle className="h-14 w-14 text-emerald-500 dark:text-emerald-400" />
            ) : (
              <XCircle className="h-14 w-14 text-destructive" />
            )}

            <h3 className="text-lg font-semibold">
              {submitStatus === "success" ? "目录任务创建成功" : "目录提交失败"}
            </h3>

            <p className="text-sm text-muted-foreground">
              {submitStatus === "success"
                ? "已为当前项目提交大纲任务，后续可继续生成文档或返回项目控制台。"
                : submitError || "提交失败，请稍后重试。"}
            </p>

            <div className="mt-2 flex gap-2">
              {submitStatus === "success" && (
                <Button onClick={onStartDoc}>开始文档生成</Button>
              )}
              <Button variant="outline" onClick={onBackToConsole}>
                {hasProjectId ? "返回项目" : "返回"}
              </Button>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
