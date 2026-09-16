/**
 * 提供商元信息派生 —— 纯函数层（无 React / DOM 依赖）
 *
 * 后端 `LLMProviderInfo.description` 形如：
 *   "MiniMax M3 (支持 reasoning_content + 流式)"
 *   "阿里通义千问（OpenAI 兼容模式）"
 *   "Moonshot Kimi"
 *
 * 界面需要把它渲染成「摘要 + 能力标签」两部分。摘要取**去掉括号段后的剩余文本**，
 * 而不是原文：否则标签会成为摘要的子串，同一句话在界面上出现两遍。
 */

/** 半角 () 与全角（）括号及其内容 */
const BRACKET_RE = /[（(]([^）)]*)[）)]/g;

/**
 * @param {{ name?: string, description?: string, default_model?: string }|undefined} provider
 * @returns {{ summary: string, tags: string[] }}
 */
export function parseProvider(provider) {
  const source = provider || {};
  const fallback =
    String(source.default_model || '').trim() || String(source.name || '').trim();
  const description =
    typeof source.description === 'string' ? source.description.trim() : '';

  if (!description) {
    return { summary: fallback, tags: [] };
  }

  const tags = [];
  for (const match of description.matchAll(BRACKET_RE)) {
    const tag = (match[1] || '').trim();
    if (tag) tags.push(tag);
  }

  let summary = description.replace(BRACKET_RE, ' ').replace(/\s+/g, ' ').trim();
  // 整句都被括号占据时，摘要可能只剩分隔符（如 "·"）——视为无摘要
  if (!/[\p{L}\p{N}]/u.test(summary)) summary = '';

  return { summary: summary || fallback, tags };
}
