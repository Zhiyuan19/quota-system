"use client";

import {
  useCallback,
  useMemo,
  useState,
  isValidElement,
  type ReactNode,
} from "react";
import ReactMarkdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import {
  type CitationPayload,
  lookupReference,
  mergeReferenceWithCitation,
  parseReferenceIndex,
  preprocessReferenceLinks,
  type ReferenceEntry,
} from "@/lib/chat-reference-tags";
import { ReferenceDetailDialog } from "./reference-detail-dialog";

interface MarkdownContentProps {
  content: string;
  /** 将 [KB1]、[WEB29] 等渲染为可点击标签并弹出详情 */
  referenceTags?: boolean;
  /** 引用详情（来自 SSE/历史消息落库） */
  citations?: Record<string, CitationPayload> | null;
}

const refTagButtonClass =
  "mx-0.5 inline-flex cursor-pointer items-center rounded-md border border-primary/30 bg-primary/5 px-1.5 py-0.5 align-baseline text-xs font-medium text-primary transition-colors hover:bg-primary/10";

function normalizeHref(href?: string): string {
  if (!href) return "";
  try {
    return decodeURIComponent(href);
  } catch {
    return href;
  }
}

function linkTextToPlain(children: ReactNode): string {
  if (children == null || typeof children === "boolean") return "";
  if (typeof children === "string" || typeof children === "number") {
    return String(children);
  }
  if (Array.isArray(children)) {
    return children.map(linkTextToPlain).join("");
  }
  if (isValidElement(children) && children.props && "children" in children.props) {
    return linkTextToPlain(
      (children.props as { children?: ReactNode }).children
    );
  }
  return "";
}

export function MarkdownContent({
  content,
  referenceTags = false,
  citations,
}: MarkdownContentProps) {
  const [activeEntry, setActiveEntry] = useState<ReferenceEntry | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);

  const index = useMemo(() => parseReferenceIndex(content), [content]);
  const displayContent = useMemo(
    () => (referenceTags ? preprocessReferenceLinks(content) : content),
    [content, referenceTags]
  );

  const openRef = useCallback(
    (kind: "kb" | "web", num: string) => {
      const found = lookupReference(index, kind, num);
      setActiveEntry(mergeReferenceWithCitation(found, kind, num, citations));
      setDialogOpen(true);
    },
    [index, citations]
  );

  const components = useMemo(
    () => ({
      p: ({ children }: { children?: React.ReactNode }) => (
        <p className="mb-2 leading-7 last:mb-0">{children}</p>
      ),
      h1: ({ children }: { children?: React.ReactNode }) => (
        <h1 className="mb-2 text-base font-semibold">{children}</h1>
      ),
      h2: ({ children }: { children?: React.ReactNode }) => (
        <h2 className="mb-2 text-sm font-semibold">{children}</h2>
      ),
      h3: ({ children }: { children?: React.ReactNode }) => (
        <h3 className="mb-2 text-sm font-semibold">{children}</h3>
      ),
      h4: ({ children }: { children?: React.ReactNode }) => (
        <h4 className="mb-2 text-sm font-semibold">{children}</h4>
      ),
      h5: ({ children }: { children?: React.ReactNode }) => (
        <h5 className="mb-2 text-sm font-semibold">{children}</h5>
      ),
      h6: ({ children }: { children?: React.ReactNode }) => (
        <h6 className="mb-2 text-sm font-semibold">{children}</h6>
      ),
      ul: ({ children }: { children?: React.ReactNode }) => (
        <ul className="mb-2 list-disc space-y-1 pl-5 last:mb-0">{children}</ul>
      ),
      ol: ({ children }: { children?: React.ReactNode }) => (
        <ol className="mb-2 list-decimal space-y-1 pl-5 last:mb-0">{children}</ol>
      ),
      li: ({ children }: { children?: React.ReactNode }) => (
        <li className="leading-7">{children}</li>
      ),
      blockquote: ({ children }: { children?: React.ReactNode }) => (
        <blockquote className="my-2 border-l-2 border-muted pl-3 text-muted-foreground">
          {children}
        </blockquote>
      ),
      code: (props: {
        inline?: boolean;
        children?: React.ReactNode;
      }) => {
        const { inline, children } = props;
        if (!inline) {
          return (
            <code className="block whitespace-pre-wrap break-words text-xs">
              {children}
            </code>
          );
        }
        return (
          <code className="rounded bg-muted/60 px-1 py-0.5 font-mono text-xs">
            {children}
          </code>
        );
      },
      pre: ({ children }: { children?: React.ReactNode }) => (
        <pre className="my-2 overflow-auto rounded-md bg-muted/60 p-3 last:mb-0">
          {children}
        </pre>
      ),
      a: ({
        href,
        children,
      }: {
        href?: string;
        children?: React.ReactNode;
      }) => {
        if (referenceTags) {
          const h = normalizeHref(href);
          const lower = h.toLowerCase();
          const text = linkTextToPlain(children).trim();

          const refKb = lower.match(/^ref:kb:(\d+)$/);
          if (refKb) {
            const num = refKb[1];
            return (
              <button
                type="button"
                className={refTagButtonClass}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  openRef("kb", num);
                }}
              >
                [KB{num}]
              </button>
            );
          }
          const refWeb = lower.match(/^ref:web:(\d+)$/);
          if (refWeb) {
            const num = refWeb[1];
            return (
              <button
                type="button"
                className={refTagButtonClass}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  openRef("web", num);
                }}
              >
                [WEB{num}]
              </button>
            );
          }

          // Dify 等返回的 [KB5](https://...)：拦截为弹窗，避免整页跳转
          const kbFromText = text.match(/^\[?KB(\d+)\]?$/i);
          if (kbFromText) {
            const num = kbFromText[1];
            return (
              <button
                type="button"
                className={refTagButtonClass}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  openRef("kb", num);
                }}
              >
                [KB{num}]
              </button>
            );
          }
          const webFromText = text.match(/^\[?WEB(\d+)\]?$/i);
          if (webFromText) {
            const num = webFromText[1];
            return (
              <button
                type="button"
                className={refTagButtonClass}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  openRef("web", num);
                }}
              >
                [WEB{num}]
              </button>
            );
          }
        }

        return (
          <a
            href={href}
            target="_blank"
            rel="noreferrer noopener"
            className="text-primary underline underline-offset-2"
            onClick={(e) => {
              if (referenceTags && href) {
                const h = normalizeHref(href).toLowerCase();
                if (h.startsWith("ref:kb:") || h.startsWith("ref:web:")) {
                  e.preventDefault();
                }
              }
            }}
          >
            {children}
          </a>
        );
      },
      table: ({ children }: { children?: React.ReactNode }) => (
        <div className="my-2 overflow-auto last:mb-0">
          <table className="w-full border-collapse text-left text-xs">
            {children}
          </table>
        </div>
      ),
      th: ({ children }: { children?: React.ReactNode }) => (
        <th className="border border-border bg-muted/40 px-2 py-1 font-medium">
          {children}
        </th>
      ),
      td: ({ children }: { children?: React.ReactNode }) => (
        <td className="border border-border px-2 py-1">{children}</td>
      ),
      hr: () => <hr className="my-3 border-border" />,
      img: ({ src, alt }: { src?: string; alt?: string }) => (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src ?? ""}
          alt={alt ?? ""}
          className="my-2 max-h-64 max-w-full rounded-md"
        />
      ),
    }),
    [referenceTags, openRef]
  );

  return (
    <>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkBreaks]}
        skipHtml
        components={components}
      >
        {displayContent}
      </ReactMarkdown>
      {referenceTags && (
        <ReferenceDetailDialog
          open={dialogOpen}
          onOpenChange={(open) => {
            setDialogOpen(open);
            if (!open) setActiveEntry(null);
          }}
          entry={activeEntry}
        />
      )}
    </>
  );
}
