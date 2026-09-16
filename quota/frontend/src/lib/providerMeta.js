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

/**
 * 半角 () 与全角（）括号及其内容。
 *
 * ⚠️ 只用于 `matchAll` / `replace`，**切勿**对这个共享实例调用 `.test()` / `.exec()`：
 * 带 `g` 的正则会保留 `lastIndex`，而 `matchAll` 会读取它，导致后续匹配从脏索引开始、
 * 静默漏掉前面的标签（eslint 与 e2e 都抓不到）。
 *
 * 不做括号配对解析：`"A (B (C))"` 会得到 `tags: ["B (C"]`。嵌套括号属非目标。
 */
const BRACKET_RE = /[（(]([^）)]*)[）)]/g;

/**
 * 括号被摘除后，摘要首尾可能残留的分隔符集合（权威定义见设计 §4.3 规则 2）。
 *
 * 首尾各写一份字面量而不是拼一个 `new RegExp`：两个字符类相邻，便于逐字符对照。
 * 修改时必须**两处同时改** —— 这里曾经漏掉过半角的 `,`。
 */
const EDGE_LEADING_RE = /^[\s·、,，/|-]+/;
const EDGE_TRAILING_RE = /[\s·、,，/|-]+$/;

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

  // "A (甲) · (乙)" → "A ·" → 把悬空的分隔符也去掉 → "A"
  const summary = description
    .replace(BRACKET_RE, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(EDGE_LEADING_RE, '')
    .replace(EDGE_TRAILING_RE, '')
    .trim();

  return { summary: summary || fallback, tags };
}
