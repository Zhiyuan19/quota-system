export type CitationKind = 'kb' | 'web';

export type CitationPayload = {
  kind: CitationKind;
  /** "1" / "2" ... */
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

type AggregatedResultItem = {
  content?: string;
  title?: string;
  source?: string;
  query_type?: string;
  document_name?: string;
  score?: number;
  url?: string;
  dataset_id?: string;
  document_id?: string;
};

function IsRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

function ToString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined;
}

function ToNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function ParseAggregatedResults(value: unknown): AggregatedResultItem[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => (IsRecord(item) ? item : null))
    .filter(Boolean)
    .map((item) => ({
      content: ToString(item.content),
      title: ToString(item.title),
      source: ToString(item.source),
      query_type: ToString(item.query_type),
      document_name: ToString(item.document_name),
      score: ToNumber(item.score),
      url: ToString(item.url),
      dataset_id: ToString(item.dataset_id),
      document_id: ToString(item.document_id),
    }));
}

/**
 * 从 Dify SSE 的 node_finished + array2string(array2*) 节点中提取引用详情。
 * 返回的 key 为 "kb-1" / "web-1" 用于与正文里的 [KB1]/[WEB1] 对齐。
 */
export function ParseDifyCitationBundle(
  payload: unknown,
): Record<string, CitationPayload> | null {
  if (!IsRecord(payload)) return null;
  if (payload.event !== 'node_finished') return null;

  const data = payload.data;
  if (!IsRecord(data)) return null;
  const title = ToString(data.title);
  if (!title || !title.toLowerCase().includes('array2')) return null;

  const inputs = data.inputs;
  if (!IsRecord(inputs)) return null;
  const aggregated = ParseAggregatedResults(inputs.aggregated_results);
  if (aggregated.length === 0) return null;

  let kbIndex = 0;
  let webIndex = 0;
  const citations: Record<string, CitationPayload> = {};

  for (const item of aggregated) {
    const source = item.source ?? '';
    const isKb = source === 'knowledge_base';
    const isWeb = source === 'web_search';
    if (!isKb && !isWeb) continue;

    const kind: CitationKind = isKb ? 'kb' : 'web';
    const num = String(isKb ? ++kbIndex : ++webIndex);
    const key = `${kind}-${num}`;

    citations[key] = {
      kind,
      num,
      title: item.title ?? (isKb ? `知识库引用 [KB${num}]` : `网络参考 [WEB${num}]`),
      bodyMarkdown: item.content ?? '',
      documentName: item.document_name,
      score: item.score,
      sourceUrl: item.url,
      queryType: item.query_type,
      datasetId: item.dataset_id,
      documentId: item.document_id,
    };
  }

  return Object.keys(citations).length ? citations : null;
}

