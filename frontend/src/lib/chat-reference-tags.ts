/**
 * 解析助手回复中的参考文献行，例如：
 * [KB1] 沙利文：xxx.pdf
 * [WEB29] 标题...
 */
export type ReferenceEntry = {
  kind: "kb" | "web";
  /** 编号，如 "1" / "29" */
  num: string;
  /** 展示标题（文件名或网页标题） */
  title: string;
  /** 原始整行，用于弹窗摘要区 */
  fullLine: string;
  /** 引用详情（Markdown，含图片） */
  detailMarkdown?: string;
  documentName?: string;
  score?: number;
  sourceUrl?: string;
  queryType?: string;
  datasetId?: string;
  documentId?: string;
  difyBaseUrl?: string;
};

export type CitationPayload = {
  kind: "kb" | "web";
  num: string;
  title: string;
  bodyMarkdown: string;
  documentName?: string;
  score?: number;
  sourceUrl?: string;
  queryType?: string;
  datasetId?: string;
  documentId?: string;
  difyBaseUrl?: string;
};

const KB_LINE = /^\[KB(\d+)\]\s*(.*)$/;
const WEB_LINE = /^\[WEB(\d+)\]\s*(.*)$/;

export function parseReferenceIndex(content: string): Map<string, ReferenceEntry> {
  const map = new Map<string, ReferenceEntry>();
  const lines = content.split(/\r?\n/);
  for (const line of lines) {
    const trimmed = line.trim();
    const kb = trimmed.match(KB_LINE);
    if (kb) {
      const num = kb[1];
      const rest = kb[2].trim();
      map.set(`kb-${num}`, {
        kind: "kb",
        num,
        title: rest || `知识库引用 ${num}`,
        fullLine: trimmed,
      });
      continue;
    }
    const web = trimmed.match(WEB_LINE);
    if (web) {
      const num = web[1];
      const rest = web[2].trim();
      map.set(`web-${num}`, {
        kind: "web",
        num,
        title: rest || `网络参考 ${num}`,
        fullLine: trimmed,
      });
    }
  }
  return map;
}

/**
 * 将正文中的 [KB1]、[WEB29] 转为 Markdown 链接。
 * 已是 `[KB1](http...)` 形式的引用链接不替换，避免破坏 Dify 等返回的完整链接。
 */
export function preprocessReferenceLinks(markdown: string): string {
  return markdown
    .replace(/\[KB(\d+)\](?!\()/g, "[KB$1](ref:kb:$1)")
    .replace(/\[WEB(\d+)\](?!\()/g, "[WEB$1](ref:web:$1)");
}

export function lookupReference(
  index: Map<string, ReferenceEntry>,
  kind: "kb" | "web",
  num: string
): ReferenceEntry | undefined {
  return index.get(`${kind}-${num}`);
}

/** 合并正文解析结果与 citations（来自 SSE/历史消息落库） */
export function mergeReferenceWithCitation(
  base: ReferenceEntry | undefined,
  kind: "kb" | "web",
  num: string,
  citations?: Record<string, CitationPayload> | null
): ReferenceEntry {
  const key = `${kind}-${num}`;
  const c = citations?.[key];
  if (!c) {
    return (
      base ?? {
        kind,
        num,
        title: kind === "kb" ? `知识库引用 [KB${num}]` : `网络参考 [WEB${num}]`,
        fullLine: kind === "kb" ? `[KB${num}]` : `[WEB${num}]`,
      }
    );
  }

  return {
    kind: c.kind,
    num: c.num,
    title: c.title || base?.title || "",
    fullLine:
      base?.fullLine ??
      `[${c.kind === "kb" ? "KB" : "WEB"}${c.num}] ${c.title}`,
    detailMarkdown: c.bodyMarkdown,
    documentName: c.documentName,
    score: c.score,
    sourceUrl: c.sourceUrl,
    queryType: c.queryType,
    datasetId: c.datasetId,
    documentId: c.documentId,
    difyBaseUrl: c.difyBaseUrl,
  };
}
