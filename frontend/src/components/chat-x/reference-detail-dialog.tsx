"use client";

import Link from "next/link";
import { FileText, Globe, ExternalLink } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import type { ReferenceEntry } from "@/lib/chat-reference-tags";

interface ReferenceDetailDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  entry: ReferenceEntry | null;
}

export function ReferenceDetailDialog({
  open,
  onOpenChange,
  entry,
}: ReferenceDetailDialogProps) {
  if (!entry) return null;

  const isKb = entry.kind === "kb";
  const difyBaseUrlRaw =
    entry.difyBaseUrl?.trim() || process.env.NEXT_PUBLIC_DIFY_BASE_URL;
  const difyConsoleBaseUrl = difyBaseUrlRaw?.replace(/\/v1\/?$/, "");
  const kbDocUrl =
    difyConsoleBaseUrl && entry.datasetId && entry.documentId
      ? `${difyConsoleBaseUrl}/datasets/${encodeURIComponent(
          entry.datasetId
        )}/documents/${encodeURIComponent(entry.documentId)}`
      : null;
  const webUrl = entry.sourceUrl?.trim() || null;
  const hasScore = typeof entry.score === "number" && Number.isFinite(entry.score);
  const scoreValue = hasScore ? Math.max(0, Math.min(1, entry.score!)) : 0;
  const scoreText = hasScore ? scoreValue.toFixed(4).replace(/0+$/, "").replace(/\.$/, "") : "";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] gap-0 overflow-hidden p-0 sm:max-w-lg">
        <DialogHeader className="border-b bg-muted/40 px-4 py-3 text-left">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-background">
              {isKb ? (
                <FileText className="h-6 w-6 text-red-500" />
              ) : (
                <Globe className="h-6 w-6 text-primary" />
              )}
            </div>
            <div className="min-w-0 flex-1 space-y-1">
              <DialogTitle className="text-left text-sm font-medium leading-snug">
                {entry.title}
              </DialogTitle>
              <p className="text-xs text-muted-foreground">
                {isKb ? "知识库文档" : "网络参考"}
              </p>
            </div>
          </div>
        </DialogHeader>

        <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="inline-flex items-center rounded-md border border-border bg-muted/50 px-2 py-0.5 font-mono text-xs text-muted-foreground">
              # {entry.num}
            </span>
            {hasScore && (
              <div
                className="w-24"
                title={`召回得分: ${scoreText}`}
                aria-label={`召回得分: ${scoreText}`}
              >
                <div className="text-[11px] leading-none text-muted-foreground">
                  {scoreText}
                </div>
                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-primary/80"
                    style={{ width: `${scoreValue * 100}%` }}
                  />
                </div>
              </div>
            )}
          </div>
          {isKb ? (
            <Button variant="link" className="h-auto gap-1 px-0 text-xs" asChild>
              <Link
                href={kbDocUrl || "/knowledgebase"}
                target="_blank"
                rel="noreferrer"
              >
                {kbDocUrl ? "跳转至知识文档" : "跳转至知识库"}
                <ExternalLink className="h-3.5 w-3.5" />
              </Link>
            </Button>
          ) : (
            <Button variant="link" className="h-auto gap-1 px-0 text-xs" asChild>
              <a
                href={
                  webUrl ||
                  `https://www.google.com/search?q=${encodeURIComponent(
                    entry.title
                  )}`
                }
                target="_blank"
                rel="noreferrer noopener"
              >
                {webUrl ? "打开来源网址" : "搜索相关内容"}
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
            </Button>
          )}
        </div>

        <ScrollArea className="max-h-[min(420px,50vh)] px-4 py-3">
          <div className="rounded-md bg-muted/30 p-3 text-xs leading-relaxed text-muted-foreground">
            <p className="mb-2 font-medium text-foreground">引用原文</p>
            {entry.detailMarkdown ? (
              <div className="text-foreground">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm, remarkBreaks]}
                  skipHtml
                  components={{
                    p: ({ children }) => (
                      <p className="mb-2 text-xs leading-relaxed last:mb-0">
                        {children}
                      </p>
                    ),
                    a: ({ href, children }) => (
                      <a
                        href={href}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="text-primary underline underline-offset-2"
                      >
                        {children}
                      </a>
                    ),
                    img: ({ src, alt }) => (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={src ?? ""}
                        alt={alt ?? ""}
                        className="my-2 max-h-64 max-w-full rounded-md"
                      />
                    ),
                  }}
                >
                  {entry.detailMarkdown}
                </ReactMarkdown>
              </div>
            ) : (
              <pre className="whitespace-pre-wrap break-words font-sans text-foreground">
                {entry.fullLine}
              </pre>
            )}
            <p className="mt-3 text-[11px] text-muted-foreground">
              详细片段由模型根据检索结果整理；完整文档请在知识库或来源页面查看。
            </p>
          </div>
        </ScrollArea>
      </DialogContent>
    </Dialog>
  );
}
