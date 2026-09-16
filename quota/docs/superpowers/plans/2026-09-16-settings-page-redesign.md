# 模型提供商设置页重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `/settings`（模型提供商配置）从单列 antd Card 重构成参考图的双列布局——左栏配置表单 + 右栏「当前激活 / 可用提供商 / 配置说明」三张卡片，右栏提供商可点击切换。

**Architecture:** 纯前端、零后端改动。新增一个纯函数层 `lib/providerMeta.js`（把后端 `description` 拆成「摘要 + 能力标签」）与一个作用域化样式文件 `settingsPage.css`（所有规则挂在 `.settings-page` 下）；`SettingsPage.jsx` 整体重写为「数据容器 + 双列渲染」。卡片用纯 `div` 而非 antd `Card`，以规避 `agentPage.css` 全局给 `.ant-layout .ant-card` 加的玻璃拟态与入场动画。

**Tech Stack:** React 19、antd 6.3.7（无 `ConfigProvider`，默认主题）、vite 8、eslint 10；验证用 pytest + Playwright（系统 python3）复用 `quota/e2e/` 隔离基建。

**Spec:** `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md`

---

## 全局约定（每个 Task 都必须遵守）

🔴 **本仓库绝对禁令**

1. **绝不 `git stash` / `git stash pop`**。`quota/data/quota.db` 被跟踪且常年 `M`，stash 会替换它的 inode，运行中的后端连接池会开始报 `attempt to write a readonly database`（界面表现为"保存修改 500"），只能靠重启后端恢复。需要临时还原工作区时，用 `git diff > /tmp/xxx.patch` 或只操作明确列出的文件。
2. **绝不提交 `quota/data/quota.db`**。只按显式文件清单 `git add <path>`，**绝不** `git add -A` / `git add .` / `git commit -a`。后端启动会写这个文件，它的改动不是本次工作的一部分。
3. **git 根目录是 `/home/clawhelper/telechat-latest`**（不是 `quota/`），所有 `git` 命令的路径都带 `quota/` 前缀。

**命令与环境**

```bash
# 所有 git 命令
cd /home/clawhelper/telechat-latest

# 前端静态检查（唯一的前端验收手段；不要跑 npx vite build，慢且易超时）
cd /home/clawhelper/telechat-latest/quota/frontend
npx eslint <file>

# e2e（系统 python3，不是 backend/.venv）
cd /home/clawhelper/telechat-latest/quota/e2e
python3 -m pytest test_settings_page.py -v
```

**若需要跑起本地前后端做目视检查**

```bash
# 后端 8000（若已在跑就不要重复启动）
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 & disown
# 前端 5173
cd /home/clawhelper/telechat-latest/quota/frontend && nohup npx vite --host 0.0.0.0 --port 5173 > /tmp/quota-vite.log 2>&1 & disown
# 入口：http://localhost:5173/settings
```

---

## File Structure

| 文件 | 职责 | 动作 |
|---|---|---|
| `quota/frontend/src/lib/providerMeta.js` | `parseProvider(provider) -> { summary, tags }`。纯函数，无 React 依赖 | **新建** |
| `quota/frontend/src/settingsPage.css` | 设置页全部样式，每条规则以 `.settings-page` 为前缀 | **新建** |
| `quota/frontend/src/pages/SettingsPage.jsx` | 数据加载 / 保存 / 测试 + 双列渲染 | **整体重写** |
| `quota/e2e/test_settings_page.py` | 设置页 e2e 用例（隔离副本库） | **新建** |
| `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md` | 设计（已提交） | 已存在，仅 Task 4 末尾更新执行记录 |

**不改动**：`AppLayout.jsx`、`App.jsx`、`agentPage.css`、任何后端文件、任何模板文件。

---

## Task 1: `parseProvider` 纯函数

**Files:**
- Create: `quota/frontend/src/lib/providerMeta.js`
- Test: `/tmp/verify_provider_meta.mjs`（临时，本 Task 结束前删除）

背景：后端返回的 `description` 形如 `"MiniMax M3 (支持 reasoning_content + 流式)"`。界面要把它拆成「摘要 + 能力标签」两部分。注意**不能**直接把原文当摘要——那样标签会成为摘要的子串，同一句话渲染两遍。

- [ ] **Step 1: 写临时验证脚本（先让它失败）**

创建 `/tmp/verify_provider_meta.mjs`：

```js
import test from 'node:test';
import assert from 'node:assert/strict';

const MODULE_PATH = '/home/clawhelper/telechat-latest/quota/frontend/src/lib/providerMeta.js';
const { parseProvider } = await import(MODULE_PATH);

// 真实数据（backend/app/api/settings.py:38-71 的 LLM_PROVIDERS）
const CASES = [
  ['OpenAI 官方 (GPT-4o / 4o-mini / o1)', { summary: 'OpenAI 官方', tags: ['GPT-4o / 4o-mini / o1'] }],
  ['深度求索 DeepSeek (支持 reasoning_content)', { summary: '深度求索 DeepSeek', tags: ['支持 reasoning_content'] }],
  ['MiniMax M3 (支持 reasoning_content + 流式)', { summary: 'MiniMax M3', tags: ['支持 reasoning_content + 流式'] }],
  ['智谱 GLM-4 系列', { summary: '智谱 GLM-4 系列', tags: [] }],
  ['Moonshot Kimi', { summary: 'Moonshot Kimi', tags: [] }],
  ['阿里通义千问（OpenAI 兼容模式）', { summary: '阿里通义千问', tags: ['OpenAI 兼容模式'] }],
  ['本地 Ollama，无需 API key', { summary: '本地 Ollama，无需 API key', tags: [] }],
  ['任意 OpenAI 兼容协议端点', { summary: '任意 OpenAI 兼容协议端点', tags: [] }],
];

for (const [description, expected] of CASES) {
  test(`description: ${description}`, () => {
    assert.deepEqual(parseProvider({ name: 'X', description, default_model: 'm' }), expected);
  });
}

test('多个括号都抽成标签', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: 'A (甲) 和 B (乙)', default_model: 'm' }),
    { summary: 'A 和 B', tags: ['甲', '乙'] },
  );
});

test('全角括号', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: '智谱（GLM）', default_model: 'm' }),
    { summary: '智谱', tags: ['GLM'] },
  );
});

test('description 为空 -> 回退 default_model', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: '', default_model: 'gpt-4o-mini' }),
    { summary: 'gpt-4o-mini', tags: [] },
  );
});

test('description 缺字段 -> 回退 default_model', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', default_model: 'gpt-4o-mini' }),
    { summary: 'gpt-4o-mini', tags: [] },
  );
});

test('default_model 也为空 -> 回退 name', () => {
  assert.deepEqual(parseProvider({ name: 'X', description: '' }), { summary: 'X', tags: [] });
});

test('摘要被括号吃光 -> 回退 default_model', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: '  (A)  (B)  ', default_model: 'm' }),
    { summary: 'm', tags: ['A', 'B'] },
  );
});

test('括号内为空 -> 忽略该标签', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: 'A ()', default_model: 'm' }),
    { summary: 'A', tags: [] },
  );
});

test('入参为 undefined 不炸', () => {
  assert.deepEqual(parseProvider(undefined), { summary: '', tags: [] });
});

test('括号摘除后残留的分隔符要去掉', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: 'A (甲) · (乙)', default_model: 'm' }),
    { summary: 'A', tags: ['甲', '乙'] },
  );
});

test('整句只剩分隔符 -> 回退', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: '(甲) · (乙)', default_model: 'm' }),
    { summary: 'm', tags: ['甲', '乙'] },
  );
});

test('括号紧贴非空白字符时不应把两侧文本粘起来', () => {
  assert.deepEqual(
    parseProvider({ name: 'X', description: 'A(B)C', default_model: 'm' }),
    { summary: 'A C', tags: ['B'] },
  );
});

test('不修改入参', () => {
  const input = { name: 'X', description: 'A (B)', default_model: 'm' };
  const snapshot = JSON.stringify(input);
  parseProvider(input);
  assert.equal(JSON.stringify(input), snapshot);
});
```

- [ ] **Step 2: 运行脚本，确认失败**

Run: `node --test /tmp/verify_provider_meta.mjs`
Expected: FAIL —— `Cannot find module '/home/clawhelper/telechat-latest/quota/frontend/src/lib/providerMeta.js'`（模块还不存在）

- [ ] **Step 3: 实现 `parseProvider`**

创建 `quota/frontend/src/lib/providerMeta.js`：

```js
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
const EDGE_TRAILING_RE = /[\s·、，/|-]+$/;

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
```

- [ ] **Step 4: 运行脚本，确认全绿**

Run: `node --test /tmp/verify_provider_meta.mjs`
Expected: `pass 20` / `fail 0`

（计划初版这里写 `pass 14` 是数错了：8 条参数化 + 9 条独立用例 = 17，本版又补了 3 条 = 20。以实际输出为准。）

- [ ] **Step 5: 反证（必须做，防止用例形同虚设）**

先备份实现：

```bash
cp /home/clawhelper/telechat-latest/quota/frontend/src/lib/providerMeta.js /tmp/providerMeta.bak
```

然后把 summary 的计算改坏成**"直接用原文当摘要"**（正是本设计要避免的写法）——把这一段：

```js
  let summary = description.replace(BRACKET_RE, ' ').replace(/\s+/g, ' ').trim();
  summary = summary.replace(/^[\s·、,，/|-]+/, '').replace(/[\s·、，/|-]+$/, '').trim();
```

改成一行：

```js
  const summary = description;
```

Run: `node --test /tmp/verify_provider_meta.mjs`
Expected: **8 条 FAILED**（所有带括号的用例）

⚠️ **不要**用"把 `.replace(BRACKET_RE, ' ')` 的 `' '` 改成 `''`"来做反证：实测它在上述用例集上几乎语义等价（`trim()` 会吃掉边缘空格），只有 `'A(B)C'` 那一条能咬住 ⇒ 咬不住实现，形同虚设。反证必须真正改变语义。

还原并校验：

```bash
cp /tmp/providerMeta.bak /home/clawhelper/telechat-latest/quota/frontend/src/lib/providerMeta.js
rm -f /tmp/providerMeta.bak
node --test /tmp/verify_provider_meta.mjs
```

Expected: `pass 20` / `fail 0`

- [ ] **Step 6: 静态检查**

Run: `cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/providerMeta.js`
Expected: 无输出（0 error）。若报 `\p{L}` 相关语法错，说明 eslint 的 `ecmaVersion` 太低——**不要降级实现**，改为把该判断换成 `/[\p{L}\p{N}]/u` 之外的等价写法前先读 `eslint.config.js` 确认解析器配置，并在执行记录中写明。

- [ ] **Step 7: 删除临时脚本并提交**

```bash
rm -f /tmp/verify_provider_meta.mjs
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/lib/providerMeta.js
git commit -m "feat(web): 新增 providerMeta 纯函数（description 拆摘要 + 能力标签）"
```

---

## Task 2: `settingsPage.css` 样式层

**Files:**
- Create: `quota/frontend/src/settingsPage.css`

**注意**：本文件是纯样式，无法独立验证。它的正确性由 Task 3 的目视检查与 Task 4 的 T5 视觉用例覆盖。

**不要重复定义**：按钮圆角 / hover / 主按钮渐变、输入框圆角与 focus 蓝光——这些由 `agentPage.css` 全局提供（见 spec §2 的 F4/F5）。

- [ ] **Step 1: 创建样式文件**

创建 `quota/frontend/src/settingsPage.css`：

```css
/* ============================================================
   settingsPage.css — 模型提供商设置页（/settings）
   作用域：所有规则限定在 .settings-page 内，不外泄到其它页面。
   基调对齐 budgetEditor.css 的 .budget-section：
     白卡片 + #e4e8ef 边框 + 10px 圆角 + 两级轻阴影。
   不重复定义按钮/输入框（由 agentPage.css 全局提供）。
   ============================================================ */

.settings-page {
  max-width: 1120px;
  margin: 0 auto;
  box-sizing: border-box;
}

.settings-page *,
.settings-page *::before,
.settings-page *::after {
  box-sizing: border-box;
}

/* ---------- 页头 ---------- */
.settings-page__header {
  margin-bottom: 16px;
}
.settings-page__title {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: #1f2d3d;
  letter-spacing: 0.2px;
}
.settings-page__subtitle {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.5;
  color: #8a94a6;
}

/* ---------- 顶部提示条 ---------- */
.settings-page__notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 16px;
  padding: 10px 14px;
  background: #f0f7ff;
  border: 1px solid #d6e7fb;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.6;
  color: #2f6fb2;
}
.settings-page__notice .anticon {
  margin-top: 2px;
  flex: none;
}

/* ---------- 双列骨架 ---------- */
.settings-page__grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 16px;
  align-items: start;
}
@media (max-width: 1100px) {
  .settings-page__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

/* ---------- 卡片 ---------- */
.settings-page__card {
  padding: 20px 22px;
  background: #fff;
  border: 1px solid #e4e8ef;
  border-radius: 10px;
  box-shadow: 0 1px 2px rgba(30, 41, 59, 0.04), 0 1px 4px rgba(30, 41, 59, 0.05);
}
.settings-page__side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.settings-page__card-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}
.settings-page__card-title h2 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: #1f2d3d;
}

/* ---------- 胶囊 chip ---------- */
.settings-page__chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11px;
  line-height: 18px;
  white-space: nowrap;
}
.settings-page__chip--current {
  background: #f0f5ff;
  color: #2f6fb2;
}
.settings-page__chip--live {
  background: #f6ffed;
  color: #52c41a;
}
.settings-page__chip--ok {
  background: #f6ffed;
  color: #389e0d;
}
.settings-page__chip--fail {
  max-width: 280px;
  overflow: hidden;
  background: #fff2f0;
  color: #cf1322;
}
/* 单行省略号必须由**子元素**承担：.settings-page__chip 是 inline-flex，
   文本会成为匿名 flex 项（overflow 仍为 visible、min-width:auto 不收缩到
   min-content 以下），省略号没有绘制位置 —— 直接写在容器上只会硬裁切。 */
.settings-page__chip .anticon {
  flex: none;
}
.settings-page__chip--fail > .settings-page__chip-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.settings-page__chip--tag {
  background: #f0f5ff;
  color: #2f6fb2;
}

/* ---------- 「当前激活」键值行 ---------- */
.settings-page__kv {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.settings-page__kv-row {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  align-items: baseline;
  gap: 8px;
}
.settings-page__kv-label {
  font-size: 12px;
  color: #8a94a6;
}
.settings-page__kv-value {
  font-size: 13px;
  line-height: 1.5;
  color: #1f2d3d;
  word-break: break-all;
}
.settings-page__kv-value--mono {
  font-family: var(--mono);
  font-size: 12px;
}

/* ---------- 「可用提供商」列表 ---------- */
.settings-page__provider-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.settings-page__provider-item {
  position: relative;
  display: block;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
  transition: background-color 0.2s ease, border-color 0.2s ease;
}
.settings-page__provider-item:hover {
  background: #f7fafd;
}
.settings-page__provider-item--selected {
  background: #f0f7ff;
  border-color: #cfe3f7;
}
/* 选中项悬停时**保持**高亮：:hover 的特异性 (0,2,0) 高于 --selected (0,1,0)，
   不写这条会让"正在编辑"的高亮在指针移上去的一刻消失（D6/§5.3 的语义就丢了）。 */
.settings-page__provider-item--selected:hover {
  background: #e8f2fd;
}
.settings-page__provider-item:focus-visible {
  outline: 2px solid rgba(47, 111, 178, 0.4);
  outline-offset: 1px;
}
.settings-page__provider-item--saved::before {
  content: '';
  position: absolute;
  left: 0;
  top: 8px;
  bottom: 8px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: #2f6fb2;
}
.settings-page__provider-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.settings-page__provider-name {
  font-size: 13px;
  font-weight: 600;
  color: #1f2d3d;
}
.settings-page__provider-summary {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.5;
  color: #8a94a6;
}
.settings-page__provider-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}

/* ---------- 「配置说明」 ---------- */
.settings-page__notes {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.settings-page__notes li {
  display: flex;
  gap: 8px;
  font-size: 13px;
  line-height: 1.7;
  color: #5b6b7c;
}
.settings-page__note-index {
  flex: none;
  width: 18px;
  height: 18px;
  margin-top: 2px;
  border-radius: 50%;
  background: #f0f5ff;
  color: #2f6fb2;
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}

/* ---------- 操作条 ---------- */
.settings-page__actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.settings-page__actions-main {
  display: flex;
  align-items: center;
  gap: 12px;
}
.settings-page__actions-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}

/* ---------- 空态 ---------- */
.settings-page__empty {
  padding: 8px 0;
  font-size: 13px;
  line-height: 1.6;
  color: #a9b2c0;
}

/* ---------- 下拉项富渲染 ---------- */
.settings-page__option {
  display: flex;
  align-items: center;
  gap: 8px;
}
.settings-page__option-name {
  font-weight: 500;
}
.settings-page__option-summary {
  font-size: 12px;
  color: #8a94a6;
}
```

- [ ] **Step 2: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/settingsPage.css
git commit -m "feat(web): 新增设置页样式层（作用域 .settings-page，白卡片 + 双列栅格）"
```

---

## Task 3: 重写 `SettingsPage.jsx`

**Files:**
- Modify（整体重写）: `quota/frontend/src/pages/SettingsPage.jsx`

**先决策一件事**：`optionRender` 是 antd 5.11+ 的 Select API，本步骤必须核实它在 antd 6.3.7 里确实存在。

- [ ] **Step 0: 核实 `optionRender` 在本仓库实装的 antd 版本里可用**

⚠️ **先取实际版本**：`package.json` 写的是 `^6.3.7`，caret 会漂移 —— 实测装的是 **6.4.3**。
用 `node -p "require('antd/package.json').version"` 取真值，**不要照抄计划里的版本号**。

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && node -p "require('antd/package.json').version" && grep -rn "optionRender" node_modules/@rc-component/select/es/Select.d.ts | head -5
```
Expected: 打印出实际版本；并出现 `optionRender?: (oriOption: FlattenOptionData<OptionType>, info: { index: number }) => React.ReactNode`。

🔴 **不要**用 `node_modules/rc-select/...` 这条路径 —— antd 6 已把 `rc-select` 换成 `@rc-component/select`，该文件不存在。更阴的是：`grep` 一个不存在的文件会**静默返回空 + exit 0**，极易被误读成"`optionRender` 不存在"从而错误地走退路。

- 若**有** ⇒ 按下面 Step 1 的代码写。
- 若**没有** ⇒ 删掉 `optionRender` 属性，并把 `providerOptions` 改成纯文本 label：
  ```js
  const providerOptions = providers.map((p) => {
    const meta = parseProvider(p);
    const label = meta.summary ? `${p.name} · ${meta.summary}` : p.name;
    return { value: p.id, label, summary: meta.summary, tags: meta.tags };
  });
  ```
  同时在执行记录里写明"退回纯文本 label（antd 6 无 optionRender）"。

- [ ] **Step 1: 整体重写页面**

把 `quota/frontend/src/pages/SettingsPage.jsx` 的**全部内容**替换为：

```jsx
import React, { useCallback, useEffect, useState } from 'react';
import {
  Button, Col, Form, Input, Row, Select, Skeleton, Tooltip, message,
} from 'antd';
import {
  ApiOutlined, CheckCircleOutlined, CloseCircleOutlined,
  InfoCircleOutlined, LoadingOutlined,
} from '@ant-design/icons';
import api from '../api';
import { parseProvider } from '../lib/providerMeta';
import '../settingsPage.css';

const NOTES = [
  'API Key 会被加密存储在本地，不会上传到任何第三方服务',
  '未配置时，系统会回退到环境变量中的默认模型',
  '配置仅对当前登录账号生效，不影响其他用户',
];

const SettingsPage = () => {
  const [providers, setProviders] = useState([]);
  const [activeConfig, setActiveConfig] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [form] = Form.useForm();

  // 表单里正在编辑的 provider —— 驱动右栏高亮
  const selectedProviderId = Form.useWatch('provider', form);
  // 已保存生效的 provider —— 驱动「当前」chip 与「当前激活」卡片
  const activeProviderId = activeConfig?.provider || '';
  const activeProvider = providers.find((p) => p.id === activeProviderId);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      // 刻意不在这里 setLoading(true)：loading 初值已经是 true，
      // 而在 effect 体内同步 setState 会触发 eslint 的 react-hooks/set-state-in-effect。
      try {
        const [provRes, cfgRes] = await Promise.all([
          api.get('/settings/llm/providers'),
          api.get('/settings/llm/active'),
        ]);
        if (cancelled) return;
        const list = Array.isArray(provRes.data) ? provRes.data : [];
        const cfg = cfgRes.data || null;
        setProviders(list);
        setActiveConfig(cfg);
        if (cfg && cfg.provider) {
          form.setFieldsValue({
            provider: cfg.provider,
            base_url: cfg.base_url,
            model: cfg.model,
            api_key: cfg.api_key_masked || '',
          });
        }
      } catch (e) {
        if (!cancelled) message.error('加载配置失败：' + (e.message || ''));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [form]);

  /**
   * 选定提供商：左栏下拉与右栏列表共用同一条路径。
   *
   * 必须显式清 testResult：`form.setFieldsValue`（source: 'external'）**不会**触发
   * Form 的 onValuesChange —— 只有用户直接操作控件才会。少了这行，"从右栏点另一个
   * provider"这条路径上的测试结果会原样残留（而左栏下拉路径会被 onValuesChange 清掉）。
   */
  const selectProvider = useCallback((providerId) => {
    const prov = providers.find((p) => p.id === providerId);
    if (!prov) return;
    setTestResult(null);
    form.setFieldsValue({
      provider: providerId,
      base_url: prov.default_base_url || '',
      model: prov.default_model || '',
    });
  }, [providers, form]);

  /**
   * key 未改动：字段值就是后端回给我们的掩码，且确实存过 key。
   * 此时保存/测试都传空串，由后端保留旧值。
   */
  const isKeyUnchanged = useCallback((value) => (
    Boolean(activeConfig?.api_key_set)
    && Boolean(value)
    && value === activeConfig.api_key_masked
  ), [activeConfig]);

  const buildPayload = (values) => ({
    provider: values.provider,
    base_url: values.base_url || '',
    model: values.model || '',
    api_key: isKeyUnchanged(values.api_key) ? '' : (values.api_key || ''),
  });

  const handleTest = async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      message.warning('请先填写完整表单');
      return;
    }
    setTesting(true);
    setTestResult(null);
    try {
      const res = await api.post('/settings/llm/test', buildPayload(values));
      setTestResult(res.data || null);
    } catch (e) {
      message.error('测试失败：' + (e.message || ''));
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      message.warning('请先填写完整表单');
      return;
    }
    setSaving(true);
    let saved = false;
    try {
      const res = await api.put('/settings/llm/active', buildPayload(values));
      setActiveConfig(res.data || null);
      saved = true;
      message.success('已保存配置，下次请求生效');
    } catch (e) {
      const detail = e.response?.data?.detail || e.message;
      message.error('保存失败：' + detail);
    }
    // 保存成功后再刷新掩码。这一步失败**不能**被报成"保存失败"（保存其实已经生效了），
    // 所以必须出上面的 try —— 否则用户会以为没保存、重复操作。
    if (saved) {
      try {
        const cfgRes = await api.get('/settings/llm/active');
        setActiveConfig(cfgRes.data || null);
        form.setFieldsValue({ api_key: cfgRes.data?.api_key_masked || '' });
        setTestResult(null);
      } catch {
        // 掩码没刷新不影响保存结果，保持现状即可
      }
    }
    setSaving(false);
  };

  const handleProviderKeyDown = (event, providerId) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      selectProvider(providerId);
    }
  };

  const providerOptions = providers.map((p) => {
    const meta = parseProvider(p);
    return { value: p.id, label: p.name, summary: meta.summary, tags: meta.tags };
  });

  return (
    <div className="settings-page">
      <header className="settings-page__header">
        <h1 className="settings-page__title">模型提供商配置</h1>
        <p className="settings-page__subtitle">
          为 Agent 选择推理服务商，并配置访问凭据与默认模型。
        </p>
      </header>

      <div className="settings-page__notice">
        <InfoCircleOutlined />
        <span>切换模型提供商后，下次 Agent 请求立即生效，无需重启服务。</span>
      </div>

      <div className="settings-page__grid">
        <section className="settings-page__card">
          {loading ? (
            <Skeleton active paragraph={{ rows: 6 }} />
          ) : (
            <Form
              form={form}
              layout="vertical"
              requiredMark="optional"
              onValuesChange={() => setTestResult(null)}
            >
              <Form.Item
                name="provider"
                label="提供商"
                rules={[{ required: true, message: '请选择提供商' }]}
              >
                <Select
                  placeholder="选择模型提供商"
                  style={{ width: '100%' }}
                  onChange={selectProvider}
                  options={providerOptions}
                  optionRender={(option) => (
                    <div className="settings-page__option">
                      <span className="settings-page__option-name">{option.data.label}</span>
                      {option.data.summary ? (
                        <span className="settings-page__option-summary">{option.data.summary}</span>
                      ) : null}
                      {option.data.tags.map((tag) => (
                        <span key={tag} className="settings-page__chip settings-page__chip--tag">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                />
              </Form.Item>

              <Form.Item
                name="api_key"
                label="API Key"
                tooltip="已配置过的 Key 会以掩码显示，不修改请直接保存"
              >
                <Input.Password placeholder="sk-..." autoComplete="off" />
              </Form.Item>

              <Row gutter={16}>
                <Col xs={24} md={14}>
                  <Form.Item
                    name="base_url"
                    label="Base URL"
                    rules={[{ required: true, message: '请填写 Base URL' }]}
                  >
                    <Input placeholder="https://api.example.com/v1" />
                  </Form.Item>
                </Col>
                <Col xs={24} md={10}>
                  <Form.Item
                    name="model"
                    label="模型"
                    rules={[{ required: true, message: '请填写模型名称' }]}
                  >
                    <Input placeholder="gpt-4o-mini" />
                  </Form.Item>
                </Col>
              </Row>

              <div className="settings-page__actions">
                <div className="settings-page__actions-main">
                  <Button
                    icon={testing ? <LoadingOutlined /> : <ApiOutlined />}
                    onClick={handleTest}
                    loading={testing}
                  >
                    测试连接
                  </Button>
                  <Button type="primary" onClick={handleSave} loading={saving}>
                    保存配置
                  </Button>
                  {testResult ? (
                    testResult.ok ? (
                      <span className="settings-page__chip settings-page__chip--ok">
                        <CheckCircleOutlined />
                        {testResult.message}
                      </span>
                    ) : (
                      <Tooltip title={testResult.message}>
                        <span className="settings-page__chip settings-page__chip--fail">
                          <CloseCircleOutlined />
                          <span className="settings-page__chip-text">{testResult.message}</span>
                        </span>
                      </Tooltip>
                    )
                  ) : null}
                </div>
                <div className="settings-page__actions-right">
                  <span className="settings-page__chip settings-page__chip--current">
                    {activeProviderId
                      ? `当前激活 · ${activeProviderId} / ${activeConfig?.model || '—'}`
                      : '当前未配置'}
                  </span>
                </div>
              </div>
            </Form>
          )}
        </section>

        <aside className="settings-page__side">
          <div className="settings-page__card">
            <div className="settings-page__card-title">
              <h2>当前激活</h2>
              {activeProviderId ? (
                <span className="settings-page__chip settings-page__chip--live">已生效</span>
              ) : null}
            </div>
            {activeProviderId ? (
              <div className="settings-page__kv">
                <div className="settings-page__kv-row">
                  <span className="settings-page__kv-label">提供商</span>
                  <span className="settings-page__kv-value" data-testid="active-provider">
                    {activeProvider?.name || activeProviderId}
                  </span>
                </div>
                <div className="settings-page__kv-row">
                  <span className="settings-page__kv-label">模型</span>
                  <span className="settings-page__kv-value" data-testid="active-model">
                    {activeConfig?.model || '—'}
                  </span>
                </div>
                <div className="settings-page__kv-row">
                  <span className="settings-page__kv-label">Base URL</span>
                  <span
                    className="settings-page__kv-value settings-page__kv-value--mono"
                    data-testid="active-base-url"
                  >
                    {activeConfig?.base_url || '—'}
                  </span>
                </div>
              </div>
            ) : (
              <div className="settings-page__empty">尚未配置，保存一次配置后在此显示。</div>
            )}
          </div>

          <div className="settings-page__card">
            <div className="settings-page__card-title">
              <h2>可用提供商</h2>
            </div>
            {providers.length === 0 ? (
              <div className="settings-page__empty">暂无可用的提供商信息。</div>
            ) : (
              <div className="settings-page__provider-list" data-testid="provider-list">
                {providers.map((p) => {
                  const meta = parseProvider(p);
                  const isSaved = p.id === activeProviderId;
                  const isSelected = p.id === selectedProviderId;
                  const className = [
                    'settings-page__provider-item',
                    isSelected ? 'settings-page__provider-item--selected' : '',
                    isSaved ? 'settings-page__provider-item--saved' : '',
                  ].filter(Boolean).join(' ');
                  return (
                    <div
                      key={p.id}
                      role="button"
                      tabIndex={0}
                      data-provider-id={p.id}
                      className={className}
                      onClick={() => selectProvider(p.id)}
                      onKeyDown={(event) => handleProviderKeyDown(event, p.id)}
                    >
                      <div className="settings-page__provider-head">
                        <span className="settings-page__provider-name">{p.name}</span>
                        {isSaved ? (
                          <span className="settings-page__chip settings-page__chip--current">当前</span>
                        ) : null}
                      </div>
                      {meta.summary ? (
                        <div className="settings-page__provider-summary">{meta.summary}</div>
                      ) : null}
                      {meta.tags.length > 0 ? (
                        <div className="settings-page__provider-tags">
                          {meta.tags.map((tag) => (
                            <span key={tag} className="settings-page__chip settings-page__chip--tag">
                              {tag}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className="settings-page__card">
            <div className="settings-page__card-title">
              <h2>配置说明</h2>
            </div>
            <ol className="settings-page__notes">
              {NOTES.map((text, index) => (
                <li key={text}>
                  <span className="settings-page__note-index">{index + 1}</span>
                  <span>{text}</span>
                </li>
              ))}
            </ol>
          </div>
        </aside>
      </div>
    </div>
  );
};

export default SettingsPage;
```

- [ ] **Step 2: 静态检查**

Run: `cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/pages/SettingsPage.jsx src/lib/providerMeta.js`
Expected: 无输出（0 error）。

**已知必须偏离计划的一处（实测）**：计划 Step 1 的代码块开头是
`import React, { useCallback, useEffect, useState } from 'react';`
但本仓库用 vite 的 automatic JSX runtime，`React` 从不被引用 ⇒ eslint 报：
```
  1:8  error  'React' is defined but never used  no-unused-vars
```
**修法：删掉默认导入**，写成 `import { useCallback, useEffect, useState } from 'react';`。
（全仓另有 15 条同类存量错误与本次无关，**不要**顺手清。）

若仍报 `react-hooks/set-state-in-effect`：说明 effect 体内还有**同步**的 setState。**不要**用 `eslint-disable` 掩盖——把那个 setState 挪到 `await` 之后，或改用 state 初值来表达。最终处理方式写进 Task 4 的执行记录。

- [ ] **Step 3: 目视检查（真浏览器）**

确保前后端都在跑（见「全局约定」），打开 `http://localhost:5173/settings`，逐项确认：

1. 页面是**双列**：左侧表单卡、右侧三张卡（当前激活 / 可用提供商 / 配置说明）
2. 右栏「当前激活」显示的值与数据库一致
3. 右栏「可用提供商」列出 **8 个** provider，当前生效的那个带「当前」蓝 chip 和左侧蓝竖条
4. 点另一个 provider ⇒ 左栏下拉、Base URL、模型同步变成该项默认值；「当前」chip 仍在原项
5. 卡片是**实心白**、圆角 10px、无入场动画（若卡片半透明或有动画，说明用了 antd Card 或被 `agentPage.css` 命中）
6. 页面无横向滚动条
7. 把窗口缩到 1000px 宽 ⇒ 右栏折到表单下方

- [ ] **Step 4: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/pages/SettingsPage.jsx
git commit -m "refactor(web): 模型提供商设置页重构为双列布局（右栏当前激活/可用提供商/配置说明）"
```

---

## Task 4: e2e 用例入库 + 视觉比对

**Files:**
- Create: `quota/e2e/test_settings_page.py`
- Modify: `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md`（末尾追加执行记录）

**为什么可以入库**：`quota/e2e/conftest.py` 的隔离后端跑在**副本库**上（`conftest.py:80-110`），所以「保存配置」只写副本，真实库零写入。

**先读**：`quota/e2e/README.md`，了解既有用例的约定（尤其 antd 会给两个汉字的按钮自动插空格 ⇒ 按钮定位要用 `re.compile(r"搜\s*索")` 这种正则）。

- [ ] **Step 0: 记录真实库指纹（用于最后确认零写入）**

Run: `cd /home/clawhelper/telechat-latest && md5sum quota/data/quota.db`
把输出**原样记下来**，Step 4 要用。

- [ ] **Step 1: 创建用例文件**

创建 `quota/e2e/test_settings_page.py`：

```python
"""模型提供商设置页（/settings）的端到端用例。

复用 e2e/conftest.py 的隔离基建：
  - 隔离后端跑在**副本库**上，所以「保存配置」只写副本，真实库零写入。
  - 登录态由 token fixture 直接签 JWT（username=GPDI），不需要密码。
"""
import re

import pytest

TEST_BUTTON = re.compile(r"测\s*试\s*连\s*接")
SAVE_BUTTON = re.compile(r"保\s*存\s*配\s*置")
#: 后端 description 里的括号段（与前端 providerMeta 的 BRACKET_RE 同口径）
DESC_BRACKET_RE = re.compile(r"[（(]([^）)]*)[）)]")


def open_settings(page, frontend_url):
    """打开设置页并等到右栏提供商列表渲染出来。"""
    page.goto(f"{frontend_url}/settings")
    page.wait_for_selector('[data-testid="provider-list"]')


@pytest.fixture
def providers(api):
    resp = api.get("/api/settings/llm/providers")
    assert resp.ok, resp.text
    return resp.json()


@pytest.fixture
def active_config(api):
    resp = api.get("/api/settings/llm/active")
    assert resp.ok, resp.text
    return resp.json()


def test_active_config_matches_api(page, frontend_url, active_config):
    """T1：右栏「当前激活」三行值 == GET /api/settings/llm/active 的真值。"""
    open_settings(page, frontend_url)

    if active_config.get("provider"):
        assert page.get_by_test_id("active-provider").inner_text().strip()
        assert page.get_by_test_id("active-model").inner_text().strip() == active_config["model"]
        assert (
            page.get_by_test_id("active-base-url").inner_text().strip()
            == active_config["base_url"]
        )
        assert page.locator(".settings-page__chip--live").count() == 1
    else:
        assert page.locator(".settings-page__chip--live").count() == 0


def test_clicking_side_provider_syncs_form(page, frontend_url, providers, active_config):
    """T2：点右栏提供商 ⇒ 左栏表单同步默认值；「当前」chip 不动，高亮跟随。"""
    original = active_config.get("provider") or ""
    target_id = "ollama" if original != "ollama" else "deepseek"
    target = next(p for p in providers if p["id"] == target_id)

    open_settings(page, frontend_url)
    page.locator(f'[data-provider-id="{target_id}"]').click()

    # 左栏下拉显示该 provider 的名称
    assert (
        page.locator(".settings-page__provider-item").count() == len(providers)
    ), "右栏应渲染后端返回的全部 provider"
    # ⚠️ antd 6 单选态的 DOM 类名是 `.ant-select-content`；旧版的 `.ant-select-selection-item`
    # 在 antd 6 只由**多选**生成（`@rc-component/select/.../MultipleContent.js`），
    # 用它做 locator 会命中 0 个节点 ⇒ 超时失败而非断言失败。
    assert page.locator(".ant-select-content").inner_text().strip() == target["name"]

    # Base URL / 模型被填成该 provider 的默认值
    assert page.get_by_label("Base URL", exact=True).input_value() == target["default_base_url"]
    assert page.get_by_label("模型", exact=True).input_value() == target["default_model"]

    # 高亮跟到新项
    assert "provider-item--selected" in (
        page.locator(f'[data-provider-id="{target_id}"]').get_attribute("class") or ""
    )

    # 「当前」chip 仍在原来那个 provider 上（未保存，不迁移）
    if original:
        assert (
            page.locator(f'[data-provider-id="{original}"] .settings-page__chip--current').count()
            == 1
        )
    assert page.locator(f'[data-provider-id="{target_id}"] .settings-page__chip--current').count() == 0

    # 选中项被 hover 时不能丢掉高亮（:hover 的特异性 (0,2,0) 高于 --selected (0,1,0)，
    # 不显式兜住就会在指针移上去的一刻把"正在编辑"的高亮抹掉）
    item = page.locator(f'[data-provider-id="{target_id}"]')
    item.hover()
    page.wait_for_timeout(300)  # 等 0.2s 过渡结束
    bg = item.evaluate("el => getComputedStyle(el).backgroundColor")
    assert bg != "rgb(247, 250, 253)", f"悬停时选中高亮被 :hover 覆盖（实际 {bg}）"


def test_failed_test_result_cleared_by_edit(page, frontend_url, providers):
    """T3：失败结果被清除（两条路径都覆盖）+ 省略号必须落在子元素上。"""
    open_settings(page, frontend_url)

    def make_failure():
        # 不可达的 base_url ⇒ 连接被拒，快速失败（不用等 10s 超时）
        page.get_by_label("Base URL", exact=True).fill("http://127.0.0.1:9/v1")
        page.get_by_role("button", name=TEST_BUTTON).click()
        page.wait_for_selector(".settings-page__chip--fail", timeout=30000)

    make_failure()

    # 单行省略号必须落在**子元素**上并真正生效：容器是 inline-flex，
    # 把 text-overflow 写在容器上不会生效（只会硬裁切）。这三个是必要前提。
    text_el = page.locator(".settings-page__chip--fail > .settings-page__chip-text")
    assert text_el.count() == 1, "失败 chip 的文案必须包在 .settings-page__chip-text 里"
    cs = text_el.evaluate(
        "el => { const s = getComputedStyle(el);"
        " return { tf: s.textOverflow, ov: s.overflowX, mw: s.minWidth }; }"
    )
    assert cs["tf"] == "ellipsis", cs
    assert cs["ov"] == "hidden", cs
    assert cs["mw"] == "0px", cs

    # 路径一：改表单字段 ⇒ 清除（靠 Form.onValuesChange）
    page.get_by_label("模型", exact=True).fill("settings-e2e-temp-model")
    assert page.locator(".settings-page__chip--fail").count() == 0

    # 路径二：从**右栏点击**切 provider ⇒ 也必须清除。
    # `form.setFieldsValue` 是 source:'external'，**不会**触发 onValuesChange，
    # 这条路径只能靠 `selectProvider` 里显式 `setTestResult(null)` 兜住。
    make_failure()
    page.locator(f'[data-provider-id="{providers[0]["id"]}"]').click()
    assert page.locator(".settings-page__chip--fail").count() == 0, (
        "右栏点击切 provider 后测试结果应被清除（setFieldsValue 不触发 onValuesChange）"
    )


def test_save_and_persist_after_reload(page, frontend_url, api, providers):
    """T4：保存配置 ⇒「当前」chip 迁移；reload 后仍生效，且服务端真值同步。"""
    # ollama 不需要 API Key ⇒ 避开「新 provider 且无 key ⇒ 400」
    target = next(p for p in providers if p["id"] == "ollama")

    open_settings(page, frontend_url)
    page.locator('[data-provider-id="ollama"]').click()
    page.get_by_role("button", name=SAVE_BUTTON).click()

    # 等右栏「当前激活」刷新为新模型（保存成功后组件会重新拉一次 /active）
    page.wait_for_function(
        "expected => {"
        " const el = document.querySelector('[data-testid=\"active-model\"]');"
        " return !!el && el.textContent.trim() === expected;"
        " }",
        arg=target["default_model"],
        timeout=15000,
    )

    cfg = api.get("/api/settings/llm/active").json()
    assert cfg["provider"] == "ollama"
    assert cfg["model"] == target["default_model"]

    # 刷新后仍生效
    page.reload()
    page.wait_for_selector('[data-testid="provider-list"]')
    assert page.get_by_test_id("active-model").inner_text().strip() == target["default_model"]
    assert (
        page.locator('[data-provider-id="ollama"] .settings-page__chip--current').count() == 1
    )


def test_cards_opaque_no_glass_no_h_scroll_and_stacks(page, frontend_url):
    """T5：卡片实心白（证明没用 antd Card ⇒ 没被 agentPage.css 玻璃化）、无横滚、窄屏单列。"""
    open_settings(page, frontend_url)

    styles = page.locator(".settings-page__card").first.evaluate(
        "el => { const s = getComputedStyle(el);"
        " return { bg: s.backgroundColor, bd: s.backdropFilter }; }"
    )
    assert styles["bg"] == "rgb(255, 255, 255)", f"卡片应为实心白，实际 {styles['bg']}"
    assert styles["bd"] in ("none", ""), f"卡片不应有 backdrop-filter，实际 {styles['bd']}"

    assert page.evaluate(
        "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    ), "不应出现横向滚动条"

    # 宽视口两列
    wide = page.locator(".settings-page__grid").evaluate(
        "el => getComputedStyle(el).gridTemplateColumns"
    )
    assert len(wide.split()) == 2, f"宽视口应为两列，实际 {wide}"

    # 窄视口单列
    page.set_viewport_size({"width": 1000, "height": 900})
    narrow = page.locator(".settings-page__grid").evaluate(
        "el => getComputedStyle(el).gridTemplateColumns"
    )
    assert len(narrow.split()) == 1, f"窄视口应折为单列，实际 {narrow}"

    # 留档截图，供与参考图人工比对
    page.set_viewport_size({"width": 1700, "height": 1000})
    page.screenshot(path="/tmp/settings-page.png", full_page=True)


def test_provider_meta_invariants(page, frontend_url, providers):
    """T6 / D5 的持久保护：标签口径与 description 括号内容一致，且摘要不含标签。

    这是 `providerMeta.parseProvider` 唯一的长期回归保护 —— 它的临时 node 用例按计划
    不入库（项目前端无测试框架）。把实现改成"直接用原文当摘要"时本用例必须变红
    （同一改法在临时用例上会让 11 条 FAILED）。
    """
    open_settings(page, frontend_url)
    for p in providers:
        item = page.locator(f'[data-provider-id="{p["id"]}"]')

        got = [t.strip() for t in item.locator(".settings-page__chip--tag").all_inner_texts()]
        expected = [
            t.strip()
            for t in DESC_BRACKET_RE.findall(p.get("description") or "")
            if t.strip()
        ]
        assert got == expected, f'{p["id"]}: 标签应为 {expected}，实际 {got}'

        summary_el = item.locator(".settings-page__provider-summary")
        if summary_el.count():
            text = summary_el.inner_text().strip()
            for tag in got:
                assert tag not in text, (
                    f'{p["id"]}: 摘要 "{text}" 含标签 "{tag}" ⇒ D5 回归（同一句话渲染两遍）'
                )


def test_select_dropdown_rich_render(page, frontend_url, providers, active_config):
    """T7：下拉项富渲染真的生效 + 选中态保持纯文本（§4.4 的三处渲染口径）。

    Task 3 Step 0 的整个决策押在 antd 的 `optionRender` 上（存在才走富渲染），
    这里给它一个持久断言 —— 若哪天升 antd 把它拿掉，退路会自动暴露。
    """
    open_settings(page, frontend_url)

    page.get_by_label("提供商", exact=True).click()
    page.wait_for_selector(".settings-page__option", timeout=10000)

    options = page.locator(".settings-page__option")
    assert options.count() == len(providers), "下拉项数量应等于 provider 数量"

    for p in providers:
        expected = [
            t.strip()
            for t in DESC_BRACKET_RE.findall(p.get("description") or "")
            if t.strip()
        ]
        opt = options.filter(
            has=page.locator(f'.settings-page__option-name:text-is("{p["name"]}")')
        )
        assert opt.count() == 1, f'{p["id"]}: 下拉项应恰有 1 个'
        assert opt.locator(".settings-page__option-name").inner_text().strip() == p["name"]
        assert opt.locator(".settings-page__chip--tag").count() == len(expected), (
            f'{p["id"]}: 下拉项标签数应为 {len(expected)}'
        )

    # 关掉下拉，断言**触发器**只显示名称（说明 label 传的是纯文本，没回显富内容）
    page.keyboard.press("Escape")
    expected_name = next(
        (p["name"] for p in providers if p["id"] == active_config.get("provider")),
        providers[0]["name"],
    )
    assert page.locator(".ant-select-content").inner_text().strip() == expected_name, (
        "下拉选中态必须只显示名称（label 传纯文本），否则会把整行富内容回显到触发器里"
    )
```

- [ ] **Step 2: 跑用例，确认全绿**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -v
```
Expected: `7 passed`（首次启动隔离前后端会慢一些）

- [ ] **Step 3: 反证（必须做）**

**反证 A —— 表单变更清除测试结果**

把 `SettingsPage.jsx` 里的 `onValuesChange={() => setTestResult(null)}` 临时删掉，重跑：

Run: `python3 -m pytest test_settings_page.py::test_failed_test_result_cleared_by_edit -v`
Expected: **FAILED**（chip 没有被清除）

**反证 B —— D5 持久保护真的咬得住（这条最重要）**

把 `quota/frontend/src/lib/providerMeta.js` 里 summary 的计算改成 `const summary = description;`（即"直接用原文当摘要"），重跑：

Run: `python3 -m pytest test_settings_page.py::test_provider_meta_invariants -v`
Expected: **FAILED**（摘要里出现了标签）

⚠️ 这条必须真做。`test_provider_meta_invariants` 是 `parseProvider` **唯一**的长期回归保护（它的临时 node 用例不入库）；如果连它都咬不住，这个模块就没有任何回归网了。

**还原两条改动**，再跑全量确认通过：

Run: `python3 -m pytest test_settings_page.py -v`
Expected: `7 passed`

- [ ] **Step 4: 确认真实库零写入**

Run:
```bash
cd /home/clawhelper/telechat-latest && md5sum quota/data/quota.db
```
Expected: 与 **Step 0** 记录的 md5 **完全一致**。若不一致 ⇒ 隔离没生效，停下来排查，不要继续。

- [ ] **Step 5: 视觉比对**

看 `/tmp/settings-page.png`，与用户提供的参考图《模型提供商配置界面_v2》逐块比对：
结构（页头 / 提示条 / 双列）、右栏三卡顺序与内容、chip 配色、列表选中态。把差异记进执行记录（差异不必然是缺陷——参考图里 provider 只画了 4 个，实际有 8 个）。

- [ ] **Step 6: 静态检查收尾**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/pages/SettingsPage.jsx src/lib/providerMeta.js
```
Expected: 无输出。

- [ ] **Step 7: 同步 `quota/e2e/README.md`**

读一遍 `quota/e2e/README.md`：如果里面有 e2e 用例文件的清单，把 `test_settings_page.py`（7 条：当前激活 / 点击联动 / 结果清除 / 保存持久化 / 视觉回归 / D5 元信息不变式 / 下拉富渲染）补进去，格式照抄既有条目。若 README 没有文件清单，跳过本步并在执行记录里写明"README 无文件清单，未改"。

- [ ] **Step 8: 在 spec 末尾追加执行记录**

在 `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md` 末尾追加一个 `## 11. 执行记录` 章节。

**逐项写实测结论**，不要留空、不要写"符合预期"这类无信息量的话。必须覆盖：

1. Task 1：临时用例总条数与通过数；反证时具体是哪条用例 FAILED
2. Task 2：如实写明"C 纯样式，无独立验证"
3. Task 3：eslint 结果；`react-hooks/set-state-in-effect` 是否出现、如何处理；目视 7 项里是否有不通过的
4. Task 4：e2e 总用例数与通过数；反证时 FAILED 的用例名；真实库 md5 是否未变
5. `optionRender` 在 antd 6.3.7 的核实结论（存在 / 不存在 + 是否退回了纯文本 label）
6. 与参考图的差异清单（截图 vs 参考图逐块比对的结果）
7. 本计划与实际的偏离（若有）

- [ ] **Step 9: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/e2e/test_settings_page.py quota/e2e/README.md quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md
git commit -m "test(e2e): 设置页用例入库（7 条：当前激活/点击联动/结果清除/保存持久化/视觉回归/D5 元信息不变式/下拉富渲染）; docs(spec): 执行记录"
```

提交后用 `git show --stat HEAD` 确认**只有这 3 个文件**，`quota/data/quota.db` 不在其中。

---

## 完成判定

- [ ] `parseProvider` 有临时用例覆盖并通过反证（脚本已删除）
- [ ] `SettingsPage.jsx` 重写完成；`npx eslint` 对两个前端文件均 0 error
- [ ] `quota/e2e/test_settings_page.py` 7 用例全过，且 **T3 与 T6 都通过反证**
- [ ] `quota/data/quota.db` 的 md5 全程未变
- [ ] 每个 Task 各自成一次提交；`git status --porcelain` 中除 `quota/data/quota.db` 外无未提交改动
- [ ] spec 第 11 节执行记录已填写（无占位符）
