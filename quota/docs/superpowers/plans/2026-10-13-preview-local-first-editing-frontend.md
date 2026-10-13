# 预览页行编辑「本地先行 + 保存时提交」· 计划 2（前端 + E2E）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让预览页的「插行 / 删行 / 调序」都变成 Univer 本地命令（因此可被 Ctrl+Z 逐条撤销），与格编辑一起在点「保存修改」时按行提交；修掉「点了撤销行不消失」这个报障。

**Architecture:** 引入"本地行序模型"（网格行索引 → 行身份 key），行操作全部落到网格里（Univer 命令），React 侧只通过**行 mutation 监听**对账，保证用户撤销/重做与程序化操作走同一条对账路径；保存时把每张表的「最终行序 + 每行改过的字段」提交给计划 1 已落地的 `POST /preview/save`；实例创建后清空撤销栈，使静止状态下撤销键是灰的。

**Tech Stack:** React 19 + antd + Univer 0.25.1（`@univerjs/preset-sheets-core`）+ Vite；E2E 用系统 python3 + playwright + pytest（`quota/e2e/`）。

---

## Scope Check（为什么拆成两个计划）

spec `docs/superpowers/specs/2026-10-12-preview-local-first-editing-design.md` 覆盖"后端契约"与"前端本地先行"两个子系统，各自能独立产出可运行、可测的软件：

- 计划 1（后端，**已完成**，`quota/docs/superpowers/plans/2026-10-12-preview-local-first-editing-backend.md`）：新保存载荷、单事务、baseline 陈旧快照保护、段/块排序、旧端点退场。
- 计划 2（本文件）：前端本地行序模型、行操作本地化与撤销语义、保存对接、工具条规则、E2E 重写。

**当前仓库状态（重要）**：后端已是新契约、前端仍是旧实现 ⇒ 预览页的「保存修改」与行操作**现在就是坏的**（前端仍在打已删除的 `/preview/rows`，保存仍发旧的 `{changes}`）。本计划做完后两端才重新自洽。

---

## File Structure

| 文件 | 动作 | 职责 |
|---|---|---|
| `quota/frontend/src/lib/univer/undo.js` | **新建** | 撤销栈封装：`clearUndoRedo` / `withBatchedUndo`（唯一碰 `IUndoRedoService` 的地方） |
| `quota/frontend/src/lib/preview/localRows.js` | **新建** | 纯逻辑（零 import）：行身份、基线、脏判据、顺序约束、保存载荷、错误文案 |
| `quota/frontend/src/lib/univer/rowCommands.js` | **新建** | 本地行操作的**执行**（插/删/调序）+ 行 mutation 的**对账** |
| `quota/frontend/src/components/BudgetWorkbook.jsx` | 修改 | 接线：状态、监听、保存、离开拦截判据 |
| `quota/frontend/src/components/PreviewRowToolbar.jsx` | 修改 | 置灰规则与文案（跨段/跨大类） |
| `quota/frontend/src/lib/api/preview.js` | 修改 | `savePreview` 换新载荷；删 `rowOp` |
| `quota/frontend/src/lib/preview/rowOps.js` | 修改 | 退场：删 `buildInsertPayload` / `rowEntryOf` / `hasAnyRecord`；`ERR_TEXT` 换新错误码 |
| `quota/e2e/helpers.py` | 修改 | 删 `insert_row_via_api` / `delete_row_via_api`；加撤销/行序断言工具 |
| `quota/e2e/test_row_ops.py` | 重写 | 行操作改为"本地生效、不写库、可撤销" |
| `quota/e2e/test_local_undo.py` | **新建** | 报障验收：插行→撤销→行消失；零操作撤销键灰 |
| `quota/e2e/test_save_local.py` | **新建** | 保存对接：新载荷、行序、baseline、失败保留 |

---

## 已核实的现状事实（写任务时依赖，**不要重新调查**）

### 计划 1 交接（后端已实现）

| 项 | 内容 |
|---|---|
| 保存端点 | `POST /api/agent/sessions/{id}/preview/save`，体 = `{sheets: {表名: {baseline: [record_id…], rows: [{record_id, cells: {列字母: 值}, quota_no?, work_item?, attr?}]}}}`；响应 = `GET /preview` 同形 + `applied` |
| `baseline` 语义 | 客户端进页面时看到的该表 record_id 集合；与 DB 不一致 → 400 `stale_snapshot`（DB 零变化） |
| 删除语义 | 提交的既有行集合比 DB 少谁删谁（**删除没有独立表达**） |
| 新行 | `record_id: null` + 解析键：表三甲/三丙 `quota_no`；细表 `work_item` + `attr`；主材/设备无解析键 |
| 错误体 | `JSONResponse(400, {rejected: [{sheet, record_id?, row_index?, col?, reason?}], detail: "…"})`；`row_index` = 提交 `rows` 下标（0 基），仅新行/预填行用 |
| 错误码表 | `malformed_payload` / `unknown_sheet` / `stale_snapshot` / `unknown_record` / `duplicate_record` / `formula_column` / `not_editable` / `invalid_value` / `text_too_long` / `missing_quota_no` / `quota_not_found` / `missing_work_item` / `workload_unresolved` / `missing_supply_type` / `unknown_category` |
| 已删除的接口 | `POST /preview/rows`（旧行操作即时写库）—— 前端 `rowOp()` 与 E2E `insert_row_via_api` 打它就是 404 |
| `/preview` 响应 | 未变：`{snapshot, editable, coord_map, generated_at}` |
| `editable` 形状 | `{[表名]: {[行号(1 基, 字符串)]: [列字母…]}}`（行号是**加载那一刻**的行号） |

### T0 前置验证（本次实测，证据在 `e2e/` 的临时探针里跑出，探针已删）

| # | 结论 | 证据 |
|---|---|---|
| T0-1 | `insertRowAfter(r)` 后**新行自动继承锚点行样式**（含只读灰底 `#f2f2f2`、边框、宋体 10、数字格式），值全空 | 探针对比两行 `getBackgrounds()` 与 `getCellStyleData()` 完全一致 |
| T0-1 | 插入点**以下的公式自动平移且并入合计区间**：`=SUM(I8:I28)` → `=SUM(I8:I28)`（终点随新行扩展）、行内 `=F12*E12` 等行号随行下移 | 插行前后 `getFormulas()` 全表比对 |
| T0-1 | 插行后**按 1 次 Ctrl+Z 就能撤掉新行**（插行本身占且仅占一条撤销记录） | 探针实测 B 列序列回到插行前 |
| T0-2 | facade 真实方法名：`getValues/getFormulas/getCellDatas/getBackgrounds/getValue/getDisplayValue`、`setValues/setValue/setFormula/setBackgroundColor/setBorder/setWrap/setVerticalAlignment/setHorizontalAlignment`；行操作 `insertRowAfter/insertRowBefore/insertRowsAfter/deleteRow/deleteRows` | `@univerjs/sheets@0.25.1/lib/types/facade/f-range.d.ts`、`f-worksheet.d.ts` |
| T0-3 | 撤销服务可达：`univerAPI._injector` 是运行时对象，`univer.__getInjector().get(IUndoRedoService)` 取到服务（`@univerjs/core` 导出该 token） | 探针 `window.__univerAPI._injector` 为 object |
| T0-3 | `clearUndoRedo(unitId)` 有效：零操作页面栈深 **20 → 0**（`unitId` 用 `univerAPI.getActiveWorkbook().getId()`） | 探针实测 |
| T0-3 | `IUndoRedoService.__tempBatchingUndoRedo(unitId)` 能把一批写入合成**一条**撤销记录（栈深 = 1，一次撤销全还原） | 探针实测 |
| T0-4 | 撤销栈容量 `STACK_CAPACITY = 20`（`@univerjs/core/lib/es/index.js:18407`），运行时零操作页面正好 20 条（都是只读底纹命令） | 静态 + 探针双证 |
| T0-5 | facade `moveRows()` **弃用**：命令 handler 实际移动"当前选中的整行"，先 `getRange('k:k').activate()` 再调仍 no-op（实测序列不变） | 探针两次实测 |
| T0-5 | 调序改用「**交换可编辑列的值**、公式列留在本行」：数据行里只读且非公式的列**只有 A 列（序号/分类号）与空列 K/M**，A 列本就不该随行移动 ⇒ 交换可编辑列即可 | 探针逐表打印数据行 13 列（值/公式/底纹） |
| T0-5 | ⚠️ `getCellDatas()` 返回的是**活对象**：把 A 行数据写进 B 行后，A 行的数组内容被就地改写 ⇒ 必须**先深拷贝值再写**，否则两行会写成同一份数据 | 探针 v5 实测（交换后两行同值） |
| 额外 | 前端只读拦截是**命令级**的：一条写命令里只要有一格越权，**整条命令被 cancel**（`BudgetWorkbook.jsx:495-499`）⇒ 本地写行必须只覆盖白名单列 | 探针 v4/v5 对照（含 A 列的段整条失效） |
| 额外 | 数据带内的公式**全部是行内自引用**：表三甲 `=F10*E10`、表三丙 `=E10*G10`、表四主材 `=E10*F10`、表四设备 `=F44*E44`、细表 `="2."&ROW()-10` / `=G11*H11` | 探针逐表打印 |

---

## Task 1: 撤销栈封装与「静止状态栈为空」

**Files:**
- Create: `quota/frontend/src/lib/univer/undo.js`
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`（实例创建 effect 里画完底纹后清栈）
- Test: `quota/e2e/test_local_undo.py`（本 Task 只加第一条用例）

- [ ] **Step 1: 写失败用例（E2E）**

Create `quota/e2e/test_local_undo.py`：

```python
"""撤销语义 E2E：静止状态栈为空；本地插行后 Ctrl+Z 能撤掉那一行。

真值来源：`window.__univerAPI.undo()` 的返回值（撤销栈是否还有料）+ 网格 B 列业务键序列。
"""
import pytest

from helpers import open_workbook, preview, rows_sorted

SHEET = "表三甲"


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def undo_stack_depth(page, cap=100):
    """数撤销栈深度（销毁式）。返回耗尽前成功撤销的次数。"""
    return page.evaluate(
        """async (cap) => {
          let n = 0;
          while (n < cap) { if (!(await window.__univerAPI.undo())) break; n += 1; }
          return n;
        }""",
        cap,
    )


def test_zero_operation_page_has_empty_undo_stack(workbook, api):
    """🔴 第二个缺陷的回归：刚进页面（用户零操作）撤销栈必须是空的。

    改造前实测是 20 条（applyReadOnlyHints 用命令画了 20 条只读底纹），
    这正是用户"点撤销有反馈但没效果"的来源。
    """
    assert preview(api)["coord_map"], "页面应已加载"
    assert undo_stack_depth(workbook) == 0, "静止状态下撤销栈必须为空（撤销键应为灰）"
```

- [ ] **Step 2: 跑用例确认失败**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 600 python3 -m pytest -q test_local_undo.py`
Expected: FAIL —— `assert 20 == 0`

- [ ] **Step 3: 建 `undo.js`**

Create `quota/frontend/src/lib/univer/undo.js`：

```js
/**
 * 撤销栈封装 —— 全项目**唯一**碰 `IUndoRedoService` 的地方。
 *
 * 为什么需要它（实测，见计划 2 的 T0 结论）：
 *   1. 只读底纹是用 facade 命令画的 ⇒ 每次实例创建都往撤销栈塞 20 条装饰记录
 *      （`STACK_CAPACITY = 20`，core/lib/es/index.js:18407），撤销键因此常亮、
 *      点了只撤掉底纹 —— 用户看到的是"撤销没效果"。
 *   2. 本地行操作要多条命令合成一条撤销记录，用 `__tempBatchingUndoRedo`。
 *
 * ⚠️ 两条 API 都是 `@ignore` 的内部面（`Univer.__getInjector` 与
 * `IUndoRedoService.__tempBatchingUndoRedo`），升级 Univer 前必须回归
 * `e2e/test_local_undo.py` 与 `e2e/test_local_undo_move.py`。故这里全部
 * try/catch + 返回布尔，取不到服务时**退化为无操作**，不抛错（撤销键变灰
 * 是体验优化，不能因为拿不到内部面就让整页渲染失败）。
 */
import { IUndoRedoService } from '@univerjs/core';

const serviceOf = (univer) => {
  const injector = univer?.__getInjector?.();
  return injector?.get?.(IUndoRedoService) || null;
};

/** 当前工作簿的 unitId（撤销栈按 unitId 分栈） */
const unitIdOf = (univerAPI) => univerAPI?.getActiveWorkbook?.()?.getId?.() || null;

/**
 * 清空当前工作簿的撤销/重做栈。
 * 用途：实例创建后（首次加载 / 保存成功重建 / 放弃修改重建）画完只读底纹再调用，
 * 使静止状态下栈为空、撤销键为灰。
 * @returns {boolean} 是否真的清到了（false = 取不到服务或没有 unitId）
 */
export const clearUndoRedo = (univer, univerAPI) => {
  try {
    const unitId = unitIdOf(univerAPI);
    const svc = serviceOf(univer);
    if (!unitId || !svc?.clearUndoRedo) return false;
    svc.clearUndoRedo(unitId);
    return true;
  } catch (e) {
    console.warn('[undo] clearUndoRedo 失败（撤销栈未清）：', e);
    return false;
  }
};

/**
 * 把 `fn` 里的所有命令合成**一条**撤销记录（一次 Ctrl+Z 全部还原）。
 *
 * 用途：调序要写两行（每行一段连续列）⇒ 不批处理就是 2 条撤销记录，
 * 用户按一次 Ctrl+Z 只还原一半（实测：批处理后栈深 1、一次撤销全还原）。
 * 取不到服务时直接执行 `fn`（退化为多条撤销记录，功能仍正确）。
 */
export const withBatchedUndo = (univer, univerAPI, fn) => {
  let disposable = null;
  try {
    const unitId = unitIdOf(univerAPI);
    const svc = serviceOf(univer);
    if (unitId && svc?.__tempBatchingUndoRedo) {
      disposable = svc.__tempBatchingUndoRedo(unitId);
    }
  } catch (e) {
    console.warn('[undo] 批处理不可用，退化为逐条撤销记录：', e);
  }
  try {
    return fn();
  } finally {
    try { disposable?.dispose?.(); } catch (e) { console.warn('[undo] dispose 失败：', e); }
  }
};
```

- [ ] **Step 4: 接线（重建后清栈）**

Modify `quota/frontend/src/components/BudgetWorkbook.jsx`：

1. import：`import { clearUndoRedo } from '../lib/univer/undo';`
2. 在实例创建 effect 里，`applyReadOnlyHints(...)`（`:431`）**之后**、注册监听之前，插入：

```js
      // 只读底纹是命令画的、会进撤销栈（实测每次重建 20 条）⇒ 画完清栈，
      // 让静止状态下撤销键是灰的。必须在画完底纹之后、用户操作之前。
      clearUndoRedo(univer, univerAPI);
```

- [ ] **Step 5: 跑用例确认通过**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 600 python3 -m pytest -q test_local_undo.py`
Expected: PASS（1 passed）

- [ ] **Step 6: 反证测试（本项目约定）**

把 `clearUndoRedo(univer, univerAPI);` 注释掉 → 用例必须 FAILED（`assert 20 == 0`）→ 还原 → `git diff --stat` 对 `undo.js` 为空。

- [ ] **Step 7: lint + 提交**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/univer/undo.js src/components/BudgetWorkbook.jsx
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/lib/univer/undo.js quota/frontend/src/components/BudgetWorkbook.jsx quota/e2e/test_local_undo.py
git commit -m "feat(preview): 预览页实例创建后清空撤销栈（静止状态撤销键变灰）"
```

---

## Task 2: 本地行序模型（纯逻辑）

**Files:**
- Create: `quota/frontend/src/lib/preview/localRows.js`
- Test: 裸 node 断言（本项目前端无测试框架，见 `rowOps.js` 顶部约定）

- [ ] **Step 1: 写失败断言（裸 node）**

Run: `cd /home/clawhelper/telechat-latest/quota/frontend && node --input-type=module -e "await import('./src/lib/preview/localRows.js')"`
Expected: FAIL —— `Cannot find module .../src/lib/preview/localRows.js`

- [ ] **Step 2: 建 `localRows.js`**

Create `quota/frontend/src/lib/preview/localRows.js`（**零 import 是不变量**，理由与 `rowOps.js` 相同：这是本项目在无测试框架下唯一能跑断言的地方）：

```js
/**
 * 预览页「本地行序模型」（纯逻辑，零 import）。
 *
 * 为什么需要它：改造后行操作只改本地网格，保存时要把"最终行序 + 每行改过的字段"
 * 提交给服务端。而 `editable` / `coord_map` 都是**加载那一刻**按行号索引的，
 * 本地插行会让行号整体漂移 ⇒ 一切按"行身份 key"记账，不再按行号。
 *
 * key 三种前缀：
 *   d:<record_id>  既有行（DB 里有记录）
 *   p:<原始行号>   细表的预填显示行（DB 无记录，只在网格里显示）
 *   n:<序号>       本地新插入的行
 *
 * 🔴 本文件不得 import 任何东西（含 antd 的 message）—— 一旦 import，
 *    下面那套裸 node 断言就静默失效。需要弹提示的调用方在组件层调 message。
 */
/* eslint no-restricted-imports: ["error", { "patterns": ["react", "antd", "axios", "@univerjs/*"] }] */

/** 新行 key 的序号（同一会话内递增；跨会话不必唯一，因为只在本地用） */
let newRowSeq = 0;

/** 重置新行序号（E2E 里重建页面后取可预测的 key 时需要） */
export const resetNewRowSeq = () => { newRowSeq = 0; };

/** 生成一个新的本地行 key */
export const nextNewRowKey = () => `n:${(newRowSeq += 1)}`;

/** 行 key 前缀判定 */
export const isNewRowKey = (key) => typeof key === 'string' && key.startsWith('n:');
export const isPrefillKey = (key) => typeof key === 'string' && key.startsWith('p:');

/**
 * 从 `coord_map` 读出某表**基线行序**：`[{key, recordId, row}]`（row 为加载时的 1 基行号）。
 * 行号升序；`record_id` 为 null 的是预填显示行（key 用 `p:<行号>`）。
 */
export const baselineRows = (coordMap, sheetName) => {
  const band = coordMap?.[sheetName] || {};
  return Object.keys(band)
    .map(Number)
    .filter(Number.isInteger)
    .sort((a, b) => a - b)
    .map((row) => {
      const recordId = band[String(row)]?.record_id ?? null;
      return {
        row,
        recordId: Number.isInteger(recordId) ? recordId : null,
        key: Number.isInteger(recordId) ? `d:${recordId}` : `p:${row}`,
      };
    });
};

/**
 * 每行的可编辑列（按行身份）。
 *
 * `editable[表名][行号]` 的行号是**加载时**的行号，本地插行后会错位 ⇒ 必须在这里
 * 一次性翻译成"按 key 查"，之后一律按 key 查（本地新行用该表白名单列的并集——
 * 新行在服务端还不存在，没有自己的白名单条目）。
 *
 * @returns {{colsByKey: Map<string, string[]>, colsForNewRow: string[], allCols: string[]}}
 */
export const buildEditableLookup = (editable, coordMap, sheetName) => {
  const rows = baselineRows(coordMap, sheetName);
  const band = editable?.[sheetName] || {};
  const colsByKey = new Map();
  const union = new Set();
  for (const { row, key } of rows) {
    const cols = band[String(row)];
    if (!Array.isArray(cols)) continue;
    colsByKey.set(key, cols);
    cols.forEach((c) => union.add(c));
  }
  const allCols = [...union].sort();
  return { colsByKey, colsForNewRow: allCols, allCols };
};

/** 某行某列是否可编辑（没有该 key 的条目时按"该表并集"判定 ⇒ 本地新行可写带出值） */
export const isEditableByKey = (lookup, key, colLetter) => {
  const cols = lookup?.colsByKey?.get(key) || lookup?.colsForNewRow;
  return Array.isArray(cols) && cols.includes(colLetter);
};

/**
 * 行序是否"等价"（用于 hasDirty 与"插一行再撤掉应回到不脏"）。
 * 判据是**数组内容相同**，不是"动过"。
 */
export const sameRowOrder = (keys, baselineKeys) => (
  Array.isArray(keys) && Array.isArray(baselineKeys)
  && keys.length === baselineKeys.length
  && keys.every((k, i) => k === baselineKeys[i])
);

/** 行操作的条数统计（用于按钮计数与成功提示） */
export const countRowOps = (keys, baselineKeys) => {
  const base = new Set(baselineKeys || []);
  const now = new Set(keys || []);
  let inserted = 0;
  let deleted = 0;
  for (const k of keys || []) if (!base.has(k)) inserted += 1;
  for (const k of baselineKeys || []) if (!now.has(k)) deleted += 1;
  // 位移：在"都还在"的行里，相对顺序发生变化的行数（成对交换算 2）
  const kept = (baselineKeys || []).filter((k) => now.has(k));
  const keptNow = (keys || []).filter((k) => base.has(k));
  let moved = 0;
  for (let i = 0; i < kept.length; i += 1) if (kept[i] !== keptNow[i]) moved += 1;
  return { inserted, deleted, moved };
};

/**
 * 细表预填显示行是否要**整批物化**（服务端语义：没碰就不落库；碰了整批物化）。
 *
 * "碰过"的两种情形：① 预填行被编辑过（有脏格）；② 行序被动过（挪过位）。
 * 顺序判据复用 `countRowOps` 的 `moved`（只比较"两边都在"的行之间的相对顺序）。
 */
export const prefillMaterialize = (baselineKeys, keys, dirtyByKey) => {
  const prefill = (baselineKeys || []).filter(isPrefillKey);
  if (!prefill.length) return false;
  if (countRowOps(keys, baselineKeys).moved > 0) return true;
  return prefill.some((k) => Object.keys(dirtyByKey?.get?.(k) || {}).length > 0);
};

/**
 * 组装 `POST /preview/save` 的请求体（单表）。
 *
 * 三类行各有归宿：
 *   - `d:<id>`  既有行 → `{record_id, cells}`（`cells` 只装改过的列）
 *   - `n:<seq>` 本地新行 → `{record_id: null, <解析键>, cells}`
 *   - `p:<row>` 预填显示行 → **没碰过就整个不进载荷**；碰过（见 `prefillMaterialize`）
 *     时整批以 `{record_id: null, cells}` 提交（服务端物化它们）
 *
 * @param {object} p
 * @param {string} p.sheetName
 * @param {string[]} p.baselineKeys  基线行 key
 * @param {string[]} p.keys          当前本地行序（网格顺序）
 * @param {Map<string, object>} p.dirtyByKey  key → {[列字母]: 值}
 * @param {object} p.parseKeysByKey  key → 新行解析键（表三甲/三丙 `{quota_no}`；细表 `{work_item, attr}`）
 * @returns {{baseline: number[], rows: object[]}}
 */
export const buildSheetPayload = ({ sheetName, baselineKeys, keys, dirtyByKey, parseKeysByKey }) => {
  const idOf = (key) => (key.startsWith('d:') ? Number(key.slice(2)) : null);
  const baseline = (baselineKeys || []).map(idOf).filter(Number.isInteger);
  const materializePrefill = prefillMaterialize(baselineKeys, keys, dirtyByKey);
  const rows = [];
  for (const key of keys || []) {
    const cells = dirtyByKey?.get?.(key) || {};
    const recordId = idOf(key);
    if (recordId !== null) {
      rows.push({ record_id: recordId, cells });
      continue;
    }
    if (isPrefillKey(key)) {
      // 预填行：没碰过就跳过（服务端 DB 里本就没有它）
      const touched = Object.keys(cells).length > 0;
      if (!materializePrefill && !touched) continue;
      rows.push({ record_id: null, cells });
      continue;
    }
    rows.push({ record_id: null, ...(parseKeysByKey?.[key] || {}), cells });
  }
  return { baseline, rows };
};

/** 只有"真的改过什么"的表才进载荷（没动的表整个不出现） */
export const sheetNeedsSubmit = ({ baselineKeys, keys, dirtyByKey }) => {
  if (!sameRowOrder(keys, baselineKeys)) return true;
  for (const key of keys || []) {
    const cells = dirtyByKey?.get?.(key);
    if (cells && Object.keys(cells).length) return true;
  }
  return false;
};

/** 表四主材：供货类型 → 段号（甲供段 = 0，其余 = 1；自购归首段，与服务端 `preview_commit` 一致） */
export const supplySegment = (supplyType) => (
  supplyType === '甲供材料' || supplyType === '自购' ? 0 : 1
);

/** 表四设备：A 列（分类编号，形如 `2.3.5`）→ 大类号（首段，如 `2`） */
export const categoryOf = (serial) => (
  typeof serial === 'string' && serial.includes('.') ? serial.split('.')[0] : String(serial ?? '')
);

/** 保存失败的中文文案（错误码表见计划 1 交接清单；未收录的 code 退回服务端 detail） */
export const SAVE_ERR_TEXT = {
  malformed_payload: '提交格式不正确（请刷新页面后重试）',
  unknown_sheet: '这张表暂不支持保存',
  stale_snapshot: '数据已变化，请刷新后重试（刷新会丢弃当前未保存的改动）',
  unknown_record: '该行已不存在（表格数据可能已被改动），请刷新后重试',
  duplicate_record: '同一行被提交了两次（内部错误，请刷新后重试）',
  formula_column: '公式列不可修改',
  not_editable: '该列不可修改',
  invalid_value: '取值不合法',
  text_too_long: '文本过长',
  missing_quota_no: '新增行缺少定额编号',
  quota_not_found: '该定额在参照库里不存在',
  missing_work_item: '新增行缺少集成内容',
  workload_unresolved: '解析不出该集成内容的单位工日',
  missing_supply_type: '新增行缺少供货类型',
  unknown_category: '设备大类无法确定',
};

/**
 * 解析保存失败响应 → 可直接展示的中文串。
 * 两种形态都要兼容（沿用 `rowOps.parseRowOpError` 的血泪教训）：
 * HTTPException(400, detail={rejected:[…]}) 与 JSONResponse(400, {rejected:[…], detail:"…"})。
 */
export const parseSaveError = (error) => {
  const data = error?.response?.data;
  const rejected = Array.isArray(data?.rejected)
    ? data.rejected
    : Array.isArray(data?.detail?.rejected)
      ? data.detail.rejected
      : [];
  const summary = typeof data?.detail === 'string' ? data.detail : '';
  if (!rejected.length) return summary || error?.message || '保存失败';
  const text = rejected
    .slice(0, 3)
    .map((r) => {
      const where = r?.sheet
        ? `${r.sheet}${r?.record_id ? ` 行 ${r.record_id}` : ''}${r?.col ? ` ${r.col} 列` : ''}`
        : '';
      const why = SAVE_ERR_TEXT[r?.reason] || r?.detail || r?.reason || '';
      return `${where}：${why}`;
    })
    .filter(Boolean)
    .join('；');
  return `${rejected.length} 处被拒绝 —— ${text}`;
};
```

- [ ] **Step 3: 跑裸 node 断言（这是本 Task 的"测试"）**

Run:

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && node --input-type=module -e "
const m = await import('./src/lib/preview/localRows.js');
const assert = (c, msg) => { if (!c) throw new Error('FAIL: ' + msg); };
// 基线行序：行 9/10 是既有行，行 11 是预填行
const coord = { 表三甲: { '9': {record_id: 96}, '10': {record_id: 97}, '11': {record_id: null} } };
const base = m.baselineRows(coord, '表三甲');
assert(base.map(r => r.key).join() === 'd:96,d:97,p:11', 'baselineRows key 序列');
assert(base[0].row === 9, 'baselineRows 保留原始行号');
// 白名单翻译：既有行按 key、新行用并集
const lookup = m.buildEditableLookup({ 表三甲: { '9': ['B','C'], '10': ['B','C','E'] } }, coord, '表三甲');
assert(m.isEditableByKey(lookup, 'd:96', 'B') && !m.isEditableByKey(lookup, 'd:96', 'E'), '按 key 判定既有行');
assert(m.isEditableByKey(lookup, 'n:1', 'E'), '本地新行用并集判定');
assert(!m.isEditableByKey(lookup, 'n:1', 'H'), '并集之外仍不可写');
// 脏判据是"内容相同"，不是"动过"
assert(m.sameRowOrder(['d:96','d:97'], ['d:96','d:97']), '同序');
assert(!m.sameRowOrder(['d:97','d:96'], ['d:96','d:97']), '换序算脏');
// 行操作计数
assert(JSON.stringify(m.countRowOps(['d:96','n:1','d:97'], ['d:96','d:97'])) === '{\"inserted\":1,\"deleted\":0,\"moved\":0}', '插入计数');
assert(JSON.stringify(m.countRowOps(['d:97','d:96'], ['d:96','d:97'])).includes('\"moved\":2'), '换序计数');
// 载荷：既有行只带改过的列，新行带解析键
const dirty = new Map([['d:96', {E: 12}]]);
const p = m.buildSheetPayload({ sheetName: '表三甲', baselineKeys: ['d:96','d:97'],
  keys: ['d:96','n:1','d:97'], dirtyByKey: dirty, parseKeysByKey: { 'n:1': {quota_no: 'TXL7-029'} } });
assert(JSON.stringify(p.baseline) === '[96,97]', 'baseline 只含 record_id');
assert(JSON.stringify(p.rows) === '[{\"record_id\":96,\"cells\":{\"E\":12}},{\"record_id\":null,\"quota_no\":\"TXL7-029\",\"cells\":{}},{\"record_id\":97,\"cells\":{}}]', '行清单形状');
// 删除 = 行不在清单里
const p2 = m.buildSheetPayload({ sheetName: '表三甲', baselineKeys: ['d:96','d:97'], keys: ['d:96'], dirtyByKey: new Map(), parseKeysByKey: {} });
assert(p2.rows.length === 1, '删除表达为行缺失');
// 预填显示行：没碰过 ⇒ 不进载荷；碰过（编辑或挪位）⇒ 整批物化
const pl = m.buildSheetPayload({ sheetName: '集成工作量细表', baselineKeys: ['p:11','p:12'],
  keys: ['p:11','p:12'], dirtyByKey: new Map(), parseKeysByKey: {} });
assert(pl.rows.length === 0, '没碰过的预填行不得进载荷（否则会被物化落库）');
const pl2 = m.buildSheetPayload({ sheetName: '集成工作量细表', baselineKeys: ['p:11','p:12'],
  keys: ['p:11','p:12'], dirtyByKey: new Map([['p:11', {G: 5}]]), parseKeysByKey: {} });
assert(pl2.rows.length === 2 && pl2.rows[0].record_id === null && pl2.rows[1].record_id === null,
  '碰过的预填行整批物化');
const pl3 = m.buildSheetPayload({ sheetName: '集成工作量细表', baselineKeys: ['p:11','p:12'],
  keys: ['p:12','p:11'], dirtyByKey: new Map(), parseKeysByKey: {} });
assert(pl3.rows.length === 2, '预填行挪过位 ⇒ 也要整批物化');
assert(m.prefillMaterialize(['d:96'], ['d:96'], new Map()) === false, '没有预填行的表不进物化分支');
// 段与分类
assert(m.supplySegment('甲供材料') === 0 && m.supplySegment('乙供材料') === 1 && m.supplySegment('自购') === 0, '供货段');
assert(m.categoryOf('2.3.5') === '2' && m.categoryOf('1.1') === '1', '大类前缀');
// 错误解析（合并型 detail）
const e1 = { response: { data: { rejected: [{ sheet: '表三甲', record_id: 96, col: 'E', reason: 'invalid_value' }], detail: '1 处改动被拒绝' } } };
assert(m.parseSaveError(e1).includes('取值不合法'), '错误码翻译');
const e2 = { response: { data: { detail: { rejected: [{ reason: 'stale_snapshot' }] } } }, message: 'x' };
assert(m.parseSaveError(e2).includes('请刷新后重试'), 'HTTPException 形态 + 陈旧快照');
console.log('localRows.js 断言全部通过');
"
```

Expected: `localRows.js 断言全部通过`

- [ ] **Step 4: lint + 提交**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/preview/localRows.js
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/lib/preview/localRows.js
git commit -m "feat(preview): 本地行序模型（行身份/脏判据/按行载荷/错误文案）"
```

---

## Task 3: 本地行操作的执行与对账（Univer 层）

**Files:**
- Create: `quota/frontend/src/lib/univer/rowCommands.js`
- Test: 临时探针（本 Task 结束时删）+ `quota/e2e/test_local_undo.py` 追加用例

**设计要点（三个坑，都来自 T0 实测）**：
1. 写值命令**只覆盖白名单列** —— 一条命令里有一格越权，整条被前端拦截 cancel。
2. `getCellDatas()` 是活对象 ⇒ 调序前必须**深拷贝值**。
3. 调序用 `withBatchedUndo` 包住两次写入 ⇒ 一次 Ctrl+Z 全还原。

- [ ] **Step 1: 写探针，先量出"行 mutation 的真实 params 形状"**

Create `quota/e2e/test_probe_row_mutation.py`（**临时**）：

```python
"""临时探针：打印本地行操作在 CommandExecuted 事件里的真实 mutation params。

用途：对账逻辑要按这些字段把"哪一行被插/删/移"翻译成行 key 的增删，
而 mutation 的参数形状只有实测可信（`IInsertRowMutationParams` 等在
`basics/interfaces/mutation-interface` 里，字段名与运行时不保证一致）。
"""
import json

import pytest

from helpers import open_workbook, preview, rows_sorted

SHEET = "表三甲"

@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def test_probe_row_mutation_params(workbook, api):
    page = workbook
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    k = rows[1] - 1
    page.evaluate("""() => {
      window.__probe = [];
      const api = window.__univerAPI;
      api.addEvent(api.Event.CommandExecuted, (e) => {
        if (e?.id && String(e.id).includes('row')) {
          window.__probe.push({ id: e.id, params: JSON.parse(JSON.stringify(e.params || {})) });
        }
      });
    }""")
    page.evaluate("([sheet,r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet).insertRowAfter(r)",
                  [SHEET, k])
    page.wait_for_timeout(800)
    page.evaluate("async () => await window.__univerAPI.undo()")
    page.wait_for_timeout(800)
    page.evaluate("([sheet,r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet).deleteRow(r)",
                  [SHEET, k])
    page.wait_for_timeout(800)
    page.evaluate("async () => await window.__univerAPI.undo()")
    page.wait_for_timeout(800)
    print("\n[行 mutation 事件序列] " + json.dumps(page.evaluate("() => window.__probe"),
                                                   ensure_ascii=False, indent=1))
    assert not page.page_errors
```

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 600 python3 -m pytest -q -s test_probe_row_mutation.py`
Expected: 打印 4 条左右事件（insert → remove → remove → insert），每条含 `range`（或 `sourceRange`）。

**把打印结果原样抄进 Step 2 的实现注释里**（形状以实测为准），然后删掉本探针文件。

- [ ] **Step 2: 建 `rowCommands.js`**

Create `quota/frontend/src/lib/univer/rowCommands.js`（`ROW_MUTATION_IDS` 的事件形状按 Step 1 实测填写）：

```js
/**
 * 本地行操作的执行（Univer 命令）与对账（行 mutation 监听）。
 *
 * 设计（为什么这样切）：
 *   - **执行**与**对账**分开：执行只负责发命令；对账只负责把"网格里行被插/删/移"
 *     翻译成行 key 的增删。用户按 Ctrl+Z 时 Univer 直接派发逆 mutation、**不派发
 *     CommandExecuted 命令事件**（既有实现在 BudgetWorkbook.jsx:519-527 有记录），
 *     所以"状态只由对账更新"这一条同时覆盖用户操作与撤销/重做，不需要两套代码。
 *   - 对账需要 `pendingOp` 标记：我们自己发的操作必须显式声明（尤其"删掉的是哪个 key"），
 *     否则撤销一次删除会认不出该行原来的身份（把既有行当成新增行 ⇒ 保存时重复落库）。
 *
 * 🔴 只读拦截是**命令级**的：一条写命令里有一格越权，整条会被
 *    BudgetWorkbook 的 BeforeCommandExecute 拦掉 ⇒ 所有写入都按 key 过滤白名单列。
 */
import { withBatchedUndo } from './undo';

/** 行 mutation 的三个 id（@univerjs/sheets，实测见本 Task Step 1 的探针输出） */
export const ROW_MUTATION_IDS = {
  INSERT: 'sheet.mutation.insert-row',
  REMOVE: 'sheet.mutation.remove-rows',
  MOVE: 'sheet.mutation.move-rows',
};

const sheetOf = (univerAPI, sheetName) => (
  univerAPI?.getActiveWorkbook?.()?.getSheetByName?.(sheetName) || null
);

/**
 * 本地插入一行（发命令；**不**更新 React 状态 —— 状态由对账更新）。
 *
 * @param {object} p
 * @param {object} p.univerAPI
 * @param {string} p.sheetName
 * @param {number} p.afterRow0       锚点行的 0 基行号（插入到它之后）
 * @param {object} p.valuesByCol     列字母 → 值（定额带出值；只写白名单列）
 * @param {string[]} p.editableCols  该行允许写的列
 * @param {(info: object) => void} p.onPending 执行前登记 pendingOp（见模块头）
 * @param {string} p.newKey
 * @returns {boolean} 命令是否发出（对账是否真的生效由调用方的 E2E 断言守）
 */
export const insertLocalRow = ({
  univerAPI, sheetName, afterRow0, valuesByCol, editableCols, onPending, newKey,
}) => {
  const ws = sheetOf(univerAPI, sheetName);
  if (!ws) return false;
  onPending?.({ kind: 'insert', sheetName, index: afterRow0 + 1, newKey });
  ws.insertRowAfter(afterRow0);
  const cols = Object.keys(valuesByCol || {}).filter((c) => editableCols.includes(c)).sort();
  if (cols.length) {
    const range = `${cols[0]}${afterRow0 + 2}:${cols[cols.length - 1]}${afterRow0 + 2}`;
    // 连续列才用一段写；列不连续时逐列写（列数极少，可接受；都只在白名单内）
    if (cols.length === 1 || cols[cols.length - 1].charCodeAt(0) - cols[0].charCodeAt(0) === cols.length - 1) {
      ws.getRange(range).setValues([cols.map((c) => valuesByCol[c])]);
    } else {
      cols.forEach((c) => ws.getRange(`${c}${afterRow0 + 2}`).setValue(valuesByCol[c]));
    }
  }
  return true;
};

/** 本地删除一行（发命令；状态由对账更新） */
export const deleteLocalRow = ({ univerAPI, sheetName, row0, key, onPending }) => {
  const ws = sheetOf(univerAPI, sheetName);
  if (!ws) return false;
  onPending?.({ kind: 'remove', sheetName, index: row0, key });
  ws.deleteRow(row0);
  return true;
};

/**
 * 本地交换相邻两行（上移/下移）。
 *
 * 实现：**只交换可编辑列的值**，公式列（H/I 等）留在本行按新输入重算，序号列（A）
 * 不动 —— 实测数据行里"只读且非公式"的列只有 A（序号/分类号）与空列，A 本就不该随行移动。
 *
 * 🔴 必须**先深拷贝值再写**：`getCellDatas()` 返回的是活对象，第一次写入会就地
 *    改写第二次要读的数据（实测：不拷贝时两行被写成同一份数据）。
 * 🔴 两次写入用 `withBatchedUndo` 合成**一条**撤销记录（否则 Ctrl+Z 只还原一半）。
 */
export const swapLocalRows = ({ univer, univerAPI, sheetName, row0, editableCols }) => {
  const ws = sheetOf(univerAPI, sheetName);
  if (!ws) return false;
  const cols = [...editableCols].sort();
  const idx = cols.map((c) => c.charCodeAt(0) - 65);
  if (!cols.length) return false;
  // 逐格读（**不要**读 `getRange(row, 0, 1, 26)`：表只有 13 列，越界会直接抛
  // "Range is out of bounds"，实测过）。`getCellData()` 单个格返回 ICellData|null。
  const valueAt = (row, col0) => {
    const cell = ws.getRange(row, col0, 1, 1).getCellData();
    return cell && cell.v !== undefined ? cell.v : '';
  };
  const valuesA = idx.map((i) => valueAt(row0, i));
  const valuesB = idx.map((i) => valueAt(row0 + 1, i));
  return withBatchedUndo(univer, univerAPI, () => {
    for (const [row, values] of [[row0, valuesB], [row0 + 1, valuesA]]) {
      const contiguous = cols.length === 1
        || cols[cols.length - 1].charCodeAt(0) - cols[0].charCodeAt(0) === cols.length - 1;
      if (contiguous) {
        ws.getRange(`${cols[0]}${row + 1}:${cols[cols.length - 1]}${row + 1}`).setValues([values]);
      } else {
        cols.forEach((c, i) => ws.getRange(`${c}${row + 1}`).setValue(values[i]));
      }
    }
    return true;
  });
};

/** 从行 mutation 事件里取 {startRow, endRow}（0 基）；取不到返回 null（调用方不动状态） */
export const rowRangeOf = (params) => {
  const r = params?.range || params?.sourceRange || null;
  const start = r?.startRow;
  const end = r?.endRow ?? start;
  if (!Number.isInteger(start) || !Number.isInteger(end)) return null;
  return { startRow: start, endRow: end };
};

/**
 * 对账：把一条行 mutation 翻译成"行 key 数组该怎么改"。
 *
 * @param {object} p
 * @param {string} p.mutationId
 * @param {object} p.params
 * @param {Array<string|null>} p.keys      当前行 key 数组（下标 = 0 基网格行号）
 * @param {object|null} p.pendingOp        我们刚发起的操作（见模块头），无则 null
 * @param {() => string} p.makeNewKey      生成新 key
 * @returns {{keys: Array<string|null>}|null} 新数组（未识别时返回 null = 不改）
 */
export const reconcileRowMutation = ({ mutationId, params, keys, pendingOp, makeNewKey }) => {
  const range = rowRangeOf(params);
  if (!range) return null;
  const next = keys.slice();
  if (mutationId === ROW_MUTATION_IDS.INSERT) {
    const count = range.endRow - range.startRow + 1;
    // 撤销一次"删除"时，pendingOp 为空；若删除时登记过删除栈，由调用方在
    // pendingOp 之外另行传入 `restoredKeys`（见 BudgetWorkbook 的接法）——
    // 这里只负责"没有已知身份就按新行处理"。
    const injected = (pendingOp?.kind === 'insert' && pendingOp.index === range.startRow)
      ? [pendingOp.newKey]
      : null;
    const fill = injected || Array.from({ length: count }, makeNewKey);
    next.splice(range.startRow, 0, ...fill);
    return { keys: next };
  }
  if (mutationId === ROW_MUTATION_IDS.REMOVE) {
    const count = range.endRow - range.startRow + 1;
    next.splice(range.startRow, count);
    return { keys: next };
  }
  if (mutationId === ROW_MUTATION_IDS.MOVE) {
    const src = rowRangeOf({ range: params?.sourceRange });
    const dst = rowRangeOf({ range: params?.targetRange });
    if (!src || !dst) return null;
    const count = src.endRow - src.startRow + 1;
    const moved = next.splice(src.startRow, count);
    const at = dst.startRow > src.startRow ? dst.startRow - count : dst.startRow;
    next.splice(at, 0, ...moved);
    return { keys: next };
  }
  return null;
};
```

- [ ] **Step 3: 追加插行→撤销的 E2E 用例**

在 `quota/e2e/test_local_undo.py` 追加以下内容（**注意**：本 Task 时 `BudgetWorkbook` 尚未接线，所以这条用例先只断言"Univer 层能力"——真正走 UI 的验收在 Task 4 / Task 7）：

```python
def test_local_insert_row_is_undone_by_one_undo(workbook, api):
    """Univer 层能力：本地插行占且仅占一条撤销记录，一次撤销行就消失。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    k = rows[1] - 1
    workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".insertRowAfter(r)", [SHEET, k])
    workbook.wait_for_timeout(800)
    after_insert = workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(r, 0, 4, 13).getValues().map((x) => x[1])", [SHEET, k])
    assert after_insert[1] is None, "新行应为空行（B 列为空）"
    workbook.evaluate("async () => await window.__univerAPI.undo()")
    workbook.wait_for_timeout(800)
    after_undo = workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(r, 0, 4, 13).getValues().map((x) => x[1])", [SHEET, k])
    assert after_undo == after_insert[0:1] + after_undo[0:3][1:], "撤销后行序应回到插行前"
    assert after_undo[1] == after_insert[2], "锚点下一行应恢复成原来的第二行"
```

- [ ] **Step 4: 跑 Task 1 + 本 Task 用例**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 900 python3 -m pytest -q test_local_undo.py`
Expected: 2 passed

- [ ] **Step 5: 删探针 + lint + 提交**

```bash
rm /home/clawhelper/telechat-latest/quota/e2e/test_probe_row_mutation.py
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/univer/rowCommands.js
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/lib/univer/rowCommands.js quota/e2e/test_local_undo.py
git commit -m "feat(preview): 本地行操作执行与行 mutation 对账（插/删/调序，可撤销）"
```

---

## Task 4: BudgetWorkbook 接线（状态 / 对账 / 撤销语义 / 离开拦截）

**Files:**
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`
- Modify: `quota/frontend/src/components/PreviewRowToolbar.jsx`（只改**入参**：由"行号"改为"行 key + 本地行序"）
- Test: `quota/e2e/test_local_undo.py`（追加走 UI 的报障验收）

- [ ] **Step 1: 写报障验收用例（走 UI）**

在 `quota/e2e/test_local_undo.py` 追加（`_insert_via_ui` 抄自 `test_row_ops.py:34-41`，但**不再等"已插入"提示**——本地插入没有网络往返）：

```python
import re

SEARCH_BTN = re.compile(r"搜\s*索")


def test_reported_bug_insert_then_undo_removes_row(workbook, api):
    """🔴 用户报障的验收：UI 添加定额 → 行出现 → 按工具栏撤销 → 行消失。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    k = 1
    anchor_row = rows[k]
    before = workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(r, 0, 6, 13).getValues().map((x) => x[1])", [SHEET, anchor_row - 1])
    workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(`A${r}`).activate()", [SHEET, anchor_row])

    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill("TSY3-031")
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text("TSY3-031", exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.wait_for_timeout(1000)

    inserted = workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(r, 0, 6, 13).getValues().map((x) => x[1])", [SHEET, anchor_row - 1])
    assert inserted[1] == "TSY3-031", "本地插行应立即出现在锚点之后（不等待网络）"

    workbook.locator('[data-u-command="univer.command.undo"]').click()
    workbook.wait_for_timeout(800)
    undone = workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(r, 0, 6, 13).getValues().map((x) => x[1])", [SHEET, anchor_row - 1])
    assert undone == before, "撤销后网格行序必须回到插行前（这就是报障的 bug）"
    assert preview(api)["coord_map"][SHEET] == data["coord_map"][SHEET], "全程不得写库"
```

- [ ] **Step 2: 跑用例确认失败**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 900 python3 -m pytest -q test_local_undo.py::test_reported_bug_insert_then_undo_removes_row`
Expected: FAIL —— 行操作仍走服务端（`assert inserted[1] == 'TSY3-031'` 失败或 404）

- [ ] **Step 3: 接线（BudgetWorkbook）**

按下列清单修改 `quota/frontend/src/components/BudgetWorkbook.jsx`（**逐项**都要做）：

1. import 追加：

```js
import {
  baselineRows, buildEditableLookup, isEditableByKey, sameRowOrder, nextNewRowKey,
  buildSheetPayload, sheetNeedsSubmit, countRowOps,
} from '../lib/preview/localRows';
import {
  insertLocalRow, deleteLocalRow, swapLocalRows, reconcileRowMutation, rowRangeOf,
  ROW_MUTATION_IDS,
} from '../lib/univer/rowCommands';
import { clearUndoRedo } from '../lib/univer/undo';
```

2. 新状态（`coordMap` 之后）：

```js
  /** 本地行序：表名 → 数组（下标 = 0 基网格行号，值 = 行 key 或 null） */
  const [lineKeys, setLineKeys] = useState(() => ({}));
  /** 每表可编辑列的按 key 查表（`editable` 的行号是加载时的行号，插行后会错位） */
  const [editableLookup, setEditableLookup] = useState(() => ({}));
  /** 删除栈：撤销"删除行"时要还原原身份（key），否则会被当成新增行重复落库 */
  const removedRef = useRef(new Map());
```

3. 加载与重建快照时初始化（`setCoordMap(data.coord_map || {})` 一处、`applyServerSnapshot` 一处，**共用一个函数**）：

```js
  /** 由 coord_map + editable 重建本地行序与按 key 的可编辑列表 */
  const rebuildLocalModel = (nextCoord, nextEditable) => {
    const keys = {};
    const lookups = {};
    for (const sheetName of Object.keys(nextCoord || {})) {
      const base = baselineRows(nextCoord, sheetName);
      const arr = [];
      for (const { row, key } of base) arr[row - 1] = key;
      keys[sheetName] = arr;
      lookups[sheetName] = buildEditableLookup(nextEditable, nextCoord, sheetName);
    }
    setLineKeys(keys);
    setEditableLookup(lookups);
    removedRef.current = new Map();
  };
```

（`GET /preview` 的 `.then` 里把 `setCoordMap(...)` 换成 `setCoordMap(data.coord_map || {}); rebuildLocalModel(data.coord_map || {}, data.editable || {});`；`applyServerSnapshot` 里同理。）

4. 行 mutation 对账（实例创建 effect 里，加进 `disposables`）：

先加两个 ref（与既有 `activeSheetIdRef` 同样的用法：镜像 state，避免 effect 依赖漂移）：

```js
  /** 镜像 lineKeys（事件监听里要读最新值，不能进 effect 依赖，否则每次插行都重建实例） */
  const lineKeysRef = useRef({});
  /** 我们刚发起的行操作（对账时用来认身份：尤其"删掉的是哪个 key"） */
  const pendingRef = useRef(null);
  /** 镜像 editableLookup（事件监听里按 key 判可编辑列） */
  const editableLookupRef = useRef({});
```

同步：`useEffect(() => { lineKeysRef.current = lineKeys; }, [lineKeys]);`、`editableLookupRef.current = editableLookup;`（后者可在 render 期直接赋值，无需 effect）。

在实例创建 effect 里、`disposables` 数组中追加：

```js
        // 行对账：用户操作、Ctrl+Z/Ctrl+Y、程序化操作都走这一条路径更新本地行序。
        // ⚠️ 撤销/重做不派发 CommandExecuted 的**命令**事件，但逆 mutation 会以
        //    mutation id 出现在同一事件流里（既有实现的注释里已记录这一事实）。
        univerAPI.addEvent(univerAPI.Event.CommandExecuted, (event) => {
          const id = event?.id;
          if (id !== ROW_MUTATION_IDS.INSERT && id !== ROW_MUTATION_IDS.REMOVE
            && id !== ROW_MUTATION_IDS.MOVE) return;
          const sheetName = sheetNameOf(event.params, univerAPI, editable, sheetIdToName);
          if (!sheetName) return;

          const range = rowRangeOf(event.params);
          const pending = pendingRef.current;
          const arr = reconcileRowMutation({
            mutationId: id,
            params: event.params,
            keys: (lineKeysRef.current[sheetName] || []),
            pendingOp: pending,
            makeNewKey: nextNewRowKey,
          });
          pendingRef.current = null;
          if (!arr) return;
          let keys = arr.keys;

          // ① 我们要表达"删除行"：把被删掉的 key 压进删除栈，供撤销时还原身份
          if (id === ROW_MUTATION_IDS.REMOVE && pending?.kind === 'remove'
            && pending.sheetName === sheetName && pending.index === range?.startRow) {
            const stack = removedRef.current.get(sheetName) || [];
            stack.push({ index: pending.index, key: pending.key });
            removedRef.current.set(sheetName, stack);
          }

          // ② 撤销一次"删除行"时 Univer 会插回一行空行：把原 key 还原回该位置
          //    （否则这一行会被当成新增行，保存时重复落库 —— 数据完整性问题）
          if (id === ROW_MUTATION_IDS.INSERT && pending?.kind !== 'insert') {
            const stack = removedRef.current.get(sheetName) || [];
            const hit = stack.find((x) => x.index === range?.startRow);
            if (hit) {
              stack.splice(stack.indexOf(hit), 1);
              keys = keys.slice();
              keys[hit.index] = hit.key;
            }
          }

          lineKeysRef.current = { ...lineKeysRef.current, [sheetName]: keys };
          setLineKeys((prev) => ({ ...prev, [sheetName]: keys }));
        }),
```
（`rowRangeOf` 从 `rowCommands` import；`reconcileRowMutation` 在 INSERT 分支里已用 `pendingOp` 注入我们自己的新 key。）

5. 行操作改为本地（替换 `handleRowOp` / `handleAdd` / `handlePickQuota`）：

```js
  /** 当前选中行在本地行序里的下标与 key（拿不到返回 null） */
  const selectedRowRef = () => {
    const sheetName = selection.sheetName;
    if (!sheetName || !Number.isInteger(selection.row)) return null;
    const arr = lineKeys[sheetName] || [];
    const row0 = selection.row - 1;
    return arr[row0] ? { sheetName, row0, key: arr[row0] } : null;
  };

  /** 本地删除行 */
  const handleDeleteRow = () => {
    const hit = selectedRowRef();
    if (!hit || savingRef.current) return;
    const stack = removedRef.current.get(hit.sheetName) || [];
    stack.push({ index: hit.row0, key: hit.key });
    removedRef.current.set(hit.sheetName, stack);
    deleteLocalRow({
      univerAPI: /* 见下方 univerAPIRef */, sheetName: hit.sheetName, row0: hit.row0,
      key: hit.key, onPending: (info) => { pendingRef.current = info; },
    });
    setSelection({ sheetName: null, row: null });
  };

  /** 本地上移/下移（交换相邻两行） */
  const handleMoveRow = (direction) => {
    const hit = selectedRowRef();
    if (!hit || savingRef.current) return;
    const arr = lineKeys[hit.sheetName] || [];
    const target = direction === 'up' ? hit.row0 - 1 : hit.row0 + 1;
    if (!arr[target]) return;                       // 越界/空槽：按钮本该是灰的
    swapLocalRows({
      univer: univerRef.current, univerAPI: univerAPIRef.current,
      sheetName: hit.sheetName, row0: direction === 'up' ? target : hit.row0,
      editableCols: (editableLookup[hit.sheetName]?.colsByKey.get(hit.key)
        || editableLookup[hit.sheetName]?.colsForNewRow || []),
    });
    const lo = direction === 'up' ? target : hit.row0;   // 被交换的两行 = lo / lo+1
    setLineKeys((prev) => {
      const a = (prev[hit.sheetName] || []).slice();
      [a[lo], a[lo + 1]] = [a[lo + 1], a[lo]];
      return { ...prev, [hit.sheetName]: a };
    });
    // 选中行跟着"被移动的那一行"走：下移后它在 lo+1，上移后它在 lo
    const movedTo = hit.row0 === lo ? lo + 1 : lo;
    setSelection({ sheetName: hit.sheetName, row: movedTo + 1 });
  };
```

> ⚠️ 调序**不用**行 mutation 对账（它是写值命令，行数不变、行身份不动），所以这里直接改 `lineKeys`；
> `swapLocalRows` 的两次写入用同一批 `editableCols`，不会越权。

6. `handleAdd` / `handlePickQuota` 改为本地插入（不再有 `submitting` 网络态）：

```js
  const handlePickQuota = (extra) => {
    const hit = selectedRowRef();
    if (!hit) return;
    const lookup = editableLookup[hit.sheetName] || { colsForNewRow: [] };
    const sheet = hit.sheetName;
    const valuesByCol = QUOTA_SHEETS.includes(sheet)
      ? { B: extra.quota_no, C: extra.quota_name || '', D: extra.unit || '',
        E: extra.quantity ?? 1, F: extra.skilled_days ?? 0, G: extra.unskilled_days ?? 0 }
      : (sheet === '集成工作量细表'
        ? { C: '', D: extra.work_item, E: extra.attr || '', F: extra.unit || '',
          G: extra.quantity ?? 1, H: extra.unit_days ?? 0 }
        : { J: extra.supply_type || '' });
    insertLocalRow({
      univerAPI: univerAPIRef.current, sheetName: sheet, afterRow0: hit.row0,
      valuesByCol, editableCols: lookup.colsForNewRow, newKey: nextNewRowKey(),
      onPending: (info) => { pendingRef.current = info; },
    });
    setPickerOpen(false);
  };
  ```

> 新增行身份来自**对账**（`pendingOp.newKey` 在 mutation 到达时注入），不要在 React 里另加一次，
> 否则会出现"对账又插一个 key"的双计。

7. `univerAPIRef`：实例创建 effect 里 `univerAPIRef.current = univerAPI;`（新增 ref），卸载时置 null。

8. 脏数据判据与计数：

```js
  const rowOpCount = { inserted: 0, deleted: 0, moved: 0 };
  for (const [sheetName, arr] of Object.entries(lineKeys)) {
    const base = (coordMap?.[sheetName] ? baselineRows(coordMap, sheetName).map((r) => r.key) : []);
    const keys = arr.filter(Boolean);
    const c = countRowOps(keys, base);
    rowOpCount.inserted += c.inserted; rowOpCount.deleted += c.deleted; rowOpCount.moved += c.moved;
  }
  const rowDirty = rowOpCount.inserted + rowOpCount.deleted + rowOpCount.moved > 0;
  const hasDirty = dirty.size > 0 || rowDirty;
  const dirtyCount = dirty.size + rowOpCount.inserted + rowOpCount.deleted + rowOpCount.moved;
```

9. 取消 D8 拦截：`handleRowOp` 里"有未保存的修改，请先保存或放弃"的两处（旧 `:677-681` 与 `:716-719`）**删除**；工具条的 `canInsert/rowOpReason` 里 `dirty` 判据删除（Task 6）。

10. `handleDiscard` 追加行序重置：

```js
  const handleDiscard = () => {
    setDirty(new Map());
    rebuildLocalModel(coordMap || {}, editable || {});
    setRenderKey((k) => k + 1);
  };
```

- [ ] **Step 4: 跑用例确认通过**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 900 python3 -m pytest -q test_local_undo.py`
Expected: 3 passed（含报障验收）

- [ ] **Step 5: 反证测试**

把 `reconcileRowMutation` 的 `pendingOp` 判断改成永真（永远用 `makeNewKey`）→ 报障用例应仍过、但后续"删行后撤销"的用例（Task 7）必须 FAILED（身份丢失 ⇒ baseline 对不上）→ 还原。

- [ ] **Step 6: lint + 提交**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/components/BudgetWorkbook.jsx src/components/PreviewRowToolbar.jsx
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/components/BudgetWorkbook.jsx quota/frontend/src/components/PreviewRowToolbar.jsx
git commit -m "feat(preview): 行操作本地化（插/删/调序进撤销栈，不再即时写库）"
```

---

## Task 5: 保存对接（按行载荷 / baseline / 失败保留）

**Files:**
- Modify: `quota/frontend/src/lib/api/preview.js`
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`（`handleSave`）
- Test: `quota/e2e/test_save_local.py`

- [ ] **Step 1: 写用例**

Create `quota/e2e/test_save_local.py`：

```python
"""保存对接 E2E：按行提交（行序 + 字段补丁）、baseline 保护、失败保留本地改动。"""
import re

import pytest

from helpers import cell_value, grid_quota_nos, open_workbook, preview, rows_sorted

SHEET = "表三甲"
SEARCH_BTN = re.compile(r"搜\s*索")


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def _row_keys_of_local(workbook, sheet):
    """页面里的本地行序（走 DEV 钩子之外的公开路径：读网格 B 列业务键）。"""
    return workbook.evaluate(
        "([sheet]) => { const ws = window.__univerAPI.getActiveWorkbook().getSheetByName(sheet);"
        " const out = []; for (let r = 0; r < 200; r += 1) { const v = ws.getRange(r, 1).getValue();"
        " if (v) out.push({ r: r + 1, v: String(v) }); } return out; }", [sheet])


def test_local_insert_then_save_persists_row(workbook, api):
    """本地插行 → 保存 → DB 里真的多一行，且行序与网格一致。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    anchor_row = rows[k]
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])

    workbook.evaluate("([sheet, r]) => window.__univerAPI.getActiveWorkbook()"
                      ".getSheetByName(sheet).getRange(`A${r}`).activate()", [SHEET, anchor_row])
    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill("TSY3-031")
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text("TSY3-031", exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.wait_for_timeout(800)

    assert "2" in workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）")).inner_text(), \
        "行操作必须计入保存计数"
    workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）")).click()
    workbook.wait_for_timeout(8000)

    after = preview(api)
    assert grid_quota_nos(workbook, SHEET, after["coord_map"]) == \
        seq_before[:k + 1] + ["TSY3-031"] + seq_before[k + 1:], "保存后行序与网格一致"
    assert len(rows_sorted(after["coord_map"], SHEET)) == len(rows) + 1, "DB 里多了一行"


def test_rejected_save_keeps_local_changes(workbook, api):
    """被拒的保存不改网格、不清撤销栈：用户可以直接改完重试。"""
    rows = rows_sorted(preview(api)["coord_map"], SHEET)
    anchor_row = rows[1]
    workbook.evaluate("([sheet, r]) => window.__univerAPI.getActiveWorkbook()"
                      ".getSheetByName(sheet).getRange(`A${r}`).activate()", [SHEET, anchor_row])
    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill("TSY3-031")
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text("TSY3-031", exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.wait_for_timeout(800)

    # 服务端侧制造陈旧：删掉刚插的那行 → 换一次 API 插入，使页面 baseline 过期
    # （用 API 直接改库会立刻让 baseline 对不上）
    api.post(f"/api/agent/sessions/{13}/preview/save", data={"sheets": {SHEET: {"baseline": [r["record_id"] for r in
             [preview(api)["coord_map"][SHEET][str(x)] for x in rows_sorted(preview(api)["coord_map"], SHEET)]],
             "rows": [{"record_id": preview(api)["coord_map"][SHEET][str(x)]["record_id"], "cells": {}}
                      for x in rows_sorted(preview(api)["coord_map"], SHEET) if x != anchor_row]}}}, timeout=120_000)

    workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）")).click()
    workbook.wait_for_timeout(8000)
    # 陈旧快照 → 明确提示"请刷新后重试"，且本地那一行还在
    assert workbook.get_by_text(re.compile("刷新")).count() > 0, "陈旧快照必须提示刷新"
    assert _row_keys_of_local(workbook, SHEET)[k_index(rows, anchor_row)]["v"] == "TSY3-031", \
        "被拒后本地插入的行必须保留"


def test_prefill_rows_are_materialized_only_when_touched(workbook, api):
    """细表预填显示行：没碰 → DB 仍 0 行；改一格再保存 → 整批物化落库。"""
    WORKLOAD = "集成工作量细表"
    band = {k: v for k, v in (preview(api)["coord_map"].get(WORKLOAD) or {}).items()}
    if not band or all(v.get("record_id") is not None for v in band.values()):
        pytest.skip("该 session 细表没有预填显示行（record_id 全为 null 的才是）")
    assert all(v["record_id"] is None for v in band.values()), "预期细表 DB 里 0 行"

    # ① 不动它，插一格编辑后**撤回**：保存后 DB 仍应 0 行（没碰过就不物化）
    workbook.evaluate("([sheet, r]) => window.__univerAPI.getActiveWorkbook()"
                      ".getSheetByName(sheet).getRange(`G${r}`).activate()", [WORKLOAD, int(min(band, key=int))])
    workbook.keyboard.type("7")
    workbook.keyboard.press("Enter")
    workbook.wait_for_timeout(500)
    workbook.evaluate("async () => await window.__univerAPI.undo()")
    workbook.wait_for_timeout(500)
    save_btn = workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）"))
    if "（0）" not in save_btn.inner_text().replace(" ", ""):
        save_btn.click()
        workbook.wait_for_timeout(8000)
    assert _db_row_count(api, WORKLOAD) == 0, "没碰过的预填行不得落库"

    # ② 改一格并保存 ⇒ 整批物化
    workbook.evaluate("([sheet, r]) => window.__univerAPI.getActiveWorkbook()"
                      ".getSheetByName(sheet).getRange(`G${r}`).activate()", [WORKLOAD, int(min(band, key=int))])
    workbook.keyboard.type("7")
    workbook.keyboard.press("Enter")
    workbook.wait_for_timeout(500)
    workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）")).click()
    workbook.wait_for_timeout(8000)
    assert _db_row_count(api, WORKLOAD) == len(band), "碰过之后应整批物化"


def _db_row_count(api, sheet_name):
    """该表在 DB 里的行数（经 coord_map：落库的行 record_id 是整数）。"""
    band = preview(api)["coord_map"].get(sheet_name) or {}
    return sum(1 for v in band.values() if v.get("record_id") is not None)
```

> 实施提示：`test_rejected_save_keeps_local_changes` 里"制造陈旧"的那段 API 调用**必须**先把该表 `baseline` 取成删掉一行之前的集合，再提交缺一行的 `rows`（这就是服务端的删除语义）；若嫌绕，可改用"提交前用 API 往该表插一行"让 DB 多出记录（同样触发 `stale_snapshot`，且更短）。**选更短的那种，并在用例 docstring 里写清用的是哪种。**

- [ ] **Step 2: 跑用例确认失败**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 900 python3 -m pytest -q test_save_local.py`
Expected: FAIL（前端仍发旧 `{changes}` 载荷 → 400 `malformed_payload`）

- [ ] **Step 3: 改 API 层与 `handleSave`**

`quota/frontend/src/lib/api/preview.js`：`savePreview` 换成新载荷形状，并删掉 `rowOp`：

```js
/** 按行提交保存（计划 2）：载荷 = 每张表的「最终行序 + 每行改过的字段」 */
export const savePreview = async (sessionId, sheets) => {
  const r = await api.post(`/agent/sessions/${sessionId}/preview/save`, { sheets }, { timeout: 120000 });
  return r.data;
};
```

`BudgetWorkbook.handleSave`：

```js
  const handleSave = async () => {
    if (!hasDirty || savingRef.current) return;
    const sheets = {};
    for (const sheetName of Object.keys(lineKeys)) {
      const base = coordMap?.[sheetName] ? baselineRows(coordMap, sheetName).map((r) => r.key) : [];
      const keys = (lineKeys[sheetName] || []).filter(Boolean);
      const dirtyByKey = new Map();
      for (const [mapKey, change] of dirty) {
        if (change.sheet !== sheetName) continue;
        if (!change.key) continue;
        const bucket = dirtyByKey.get(change.key) || {};
        bucket[change.col] = change.value;
        dirtyByKey.set(change.key, bucket);
      }
      if (!sheetNeedsSubmit({ baselineKeys: base, keys, dirtyByKey })) continue;
      sheets[sheetName] = buildSheetPayload({
        sheetName, baselineKeys: base, keys, dirtyByKey,
        parseKeysByKey: parseKeysOf(sheetName, keys),   // 见下
      });
    }
    if (!Object.keys(sheets).length) return;
    savingRef.current = true;
    setSaving(true);
    try {
      const data = await savePreview(sessionId, sheets);
      applyServerSnapshot(data);
      const applied = Number.isInteger(data.applied) ? data.applied : 0;
      message.success(`已保存：新增 ${rowOpCount.inserted} 行、删除 ${rowOpCount.deleted} 行、修改 ${dirty.size} 处`);
      void applied;
    } catch (e) {
      // 🔴 失败时**不动**本地状态：脏数据、行序、撤销栈一律保留（用户可直接改完重试）
      message.error(parseSaveError(e));
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };
```

`parseKeysOf`（同文件内）：

```js
  /**
   * 新行的解析键 —— **保存那一刻从网格读**，而不是插入时记下来：
   * 用户在插入后可能改过定额编号 / 集成内容，记的那份会过期。
   * 列位约定（与生成器一致）：表三甲/三丙 定额编号 = B；细表 工作内容 = D、属性 = E。
   */
  const parseKeysOf = (sheetName, keys) => {
    const ws = univerAPIRef.current?.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
    const out = {};
    if (!ws) return out;
    keys.forEach((key) => {
      if (!key.startsWith('n:')) return;
      const arr = lineKeys[sheetName] || [];
      const row0 = arr.indexOf(key);
      if (row0 < 0) return;
      const read = (col) => ws.getRange(row0, col, 1, 1).getValue();
      if (QUOTA_SHEETS.includes(sheetName)) out[key] = { quota_no: String(read(1) ?? '') };
      else if (sheetName === '集成工作量细表') {
        out[key] = { work_item: String(read(3) ?? ''), attr: String(read(4) ?? '') };
      }
    });
    return out;
  };
```

- [ ] **Step 4: 脏数据要带行 key**

`handler` 里记录脏数据处（旧 `:513-517`）把 key 从"行号"改成"行 key"：

```js
          entries.push([
            `${sheetName}!${lineKeysRef.current[sheetName]?.[c.row] ?? `r:${c.row}`}:${c.col}`,
            {
              sheet: sheetName,
              key: lineKeysRef.current[sheetName]?.[c.row] ?? null,
              col: colLetter(c.col),
              value,
            },
          ]);
```

并把 `isEditable(editable, sheetName, c.row, c.col)` 的两处判据换成按 key：

```js
          const rowKey = lineKeysRef.current[sheetName]?.[c.row] ?? null;
          const ok = rowKey ? isEditableByKey(editableLookupRef.current[sheetName], rowKey, colLetter(c.col))
            : isEditable(editable, sheetName, c.row, c.col);
```

（`isEditable` 的旧实现保留为"没有 key 时的回退"，例如尚未初始化行序的极早期命令。）

- [ ] **Step 5: 跑用例**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 900 python3 -m pytest -q test_save_local.py`
Expected: 2 passed

- [ ] **Step 6: 后端全量回归（确认只动前端）**

Run: `cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q`
Expected: 283 passed（计划 1 收尾时的数字）

- [ ] **Step 7: lint + 提交**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/api/preview.js src/components/BudgetWorkbook.jsx
cd /home/clawhelper/telechat-latest
git add quota/frontend/src/lib/api/preview.js quota/frontend/src/components/BudgetWorkbook.jsx quota/e2e/test_save_local.py
git commit -m "feat(preview): 保存改为按行提交（baseline + 行序 + 字段补丁）"
```

---

## Task 6: 工具条规则与文案 + 旧路径退场

**Files:**
- Modify: `quota/frontend/src/components/PreviewRowToolbar.jsx`
- Modify: `quota/frontend/src/lib/preview/rowOps.js`
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`（传参）

- [ ] **Step 1: 工具条改为"按行 key"判据**

`PreviewRowToolbar.jsx` 的 `props` 换成：

```js
const PreviewRowToolbar = ({
  sheetName, selectedRow, selectedKey, lineKeys, colsByKeyForSheet, supplyType,
  onSupplyTypeChange, onDelete, onMove, onAdd, saving,
}) => {
```

判据（**删掉 dirty 相关**，D8 作废）：

```js
  const supported = ROW_OP_SHEETS.includes(sheetName);
  const arr = lineKeys?.[sheetName] || [];
  const row0 = Number.isInteger(selectedRow) ? selectedRow - 1 : null;
  const key = row0 === null ? null : arr[row0] || null;
  const hasRow = Boolean(key);
  const busy = saving;

  // 表四主材：选中行所在段 ≠ 所选供货类型 ⇒ 不许插（避免"本地插在这、保存后跳到段尾"）
  const supplyOfRow = () => {
    const ws = window.__univerAPI?.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
    if (!ws || row0 === null) return '';
    return String(ws.getRange(row0, 9, 1, 1).getValue() ?? '');   // J 列
  };
  const crossSegment = sheetName === '表四主材' && hasRow
    && supplySegment(supplyOfRow() || '甲供材料') !== supplySegment(supplyType);

  // 表四设备：相邻两行大类不同 ⇒ 不许互换（现状是"允许但重建时被排回去"，等于隐性 no-op）
  const categoryAt = (idx) => {
    const ws = window.__univerAPI?.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
    if (!ws || idx < 0 || idx >= arr.length || !arr[idx]) return null;
    return categoryOf(String(ws.getRange(idx, 0, 1, 1).getValue() ?? ''));   // A 列
  };
  const canMoveUp = hasRow && row0 > 0 && (sheetName !== '表四设备'
    || (categoryAt(row0) !== null && categoryAt(row0) === categoryAt(row0 - 1)));
  const canMoveDown = hasRow && Boolean(arr[row0 + 1]) && (sheetName !== '表四设备'
    || (categoryAt(row0) !== null && categoryAt(row0) === categoryAt(row0 + 1)));
```

原因文案（保持"常显次要文字"的既有形态与 `data-testid="row-op-reason"`）：

```js
  const baseReason = busy ? '正在处理，请稍候'
    : !sheetName ? '正在读取当前工作表…'
      : !supported ? '当前工作表不支持行操作（仅表三甲 / 表三丙 / 表四主材 / 表四设备 / 集成工作量细表）'
        : null;
  const reason = baseReason
    || (!hasRow ? '请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）' : null)
    || (sheetName === '表四主材' && crossSegment ? '请先选中同供货类型的行' : null)
    || (sheetName === '表四设备' && hasRow && (!canMoveUp && !canMoveDown)
      ? '跨设备大类的行不能互换顺序' : null);
```

按钮接线：`onClick={() => onDelete()}` / `onClick={() => onMove('up')}` / `onClick={() => onMove('down')}`；`disabled={!canMoveUp}` 等。**删掉** `dirtyCount` 与 `dirty` 判据。

- [ ] **Step 2: `rowOps.js` 退场（只留仍在用的）**

删除：`buildInsertPayload`、`rowEntryOf`、`hasAnyRecord`、`parseRowOpError` 与旧 `ERR_TEXT`（其替代在 `localRows.js`）。
保留并订正：`ROW_OP_SHEETS`、`QUOTA_SHEETS`、`ADD_LABELS`、`SUPPLY_TYPES`、`SHEETS_REQUIRING_ANCHOR`；`ROW_OP_SHEETS` 的注释改为：

```js
/** 支持行操作的五张表 —— 与后端 `preview_commit.SHEETS`（= `EDITABLE_COLS` 的键，五张表）一致 */
```

- [ ] **Step 3: 前端残留引用清空（grep 自证）**

Run:

```bash
cd /home/clawhelper/telechat-latest/quota && grep -rn "preview/rows\|rowOp(\|buildInsertPayload\|rowEntryOf\|hasAnyRecord\|parseRowOpError\|insert_row_via_api\|delete_row_via_api" frontend/src e2e --include=*.js --include=*.jsx --include=*.py
```
Expected: 只剩 `e2e/helpers.py` 里待删的两个函数（Task 7 处理）+ 本 Task 未删的其他 0 处。若还有 frontend 命中，逐条清掉。

- [ ] **Step 4: lint + 手工冒烟 + 提交**

Run: `cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src`
Expected: 0 error

```bash
cd /home/clawhelper/telechat-latest
git add quota/frontend/src quota/e2e
git commit -m "feat(preview): 工具条按本地行序判据（跨段/跨大类置灰）+ 旧行操作 API 退场"
```

---

## Task 7: E2E 重写与全量验收

**Files:**
- Modify: `quota/e2e/helpers.py`
- Rewrite: `quota/e2e/test_row_ops.py`
- Create: `quota/e2e/test_local_undo_move.py`

- [ ] **Step 1: helpers 换工具**

删 `insert_row_via_api` / `delete_row_via_api`（它们打已删端点，会 404）。新增：

```python
def undo_stack_depth(page, cap=100):
    """撤销栈深度（销毁式；会把栈耗尽 —— 只在需要"清点"的用例里用）。"""
    return page.evaluate(
        """async (cap) => {
          let n = 0;
          while (n < cap) { if (!(await window.__univerAPI.undo())) break; n += 1; }
          return n;
        }""", cap)


def undo_once(page):
    return page.evaluate("async () => await window.__univerAPI.undo()")


def undo_enabled(page):
    """工具栏撤销键是否可点（禁用态看 `disabled` 属性）。"""
    return page.locator('[data-u-command="univer.command.undo"]').is_enabled()


def grid_col_values(page, sheet_name, col0, r0, rows):
    """读某表从 r0（0 基）起 rows 行的某列（0 基）。"""
    return page.evaluate(
        "([name, c, r, n]) => window.__univerAPI.getActiveWorkbook().getSheetByName(name)"
        ".getRange(r, c, n, 1).getValues().map((x) => x[0])", [sheet_name, col0, r0, rows])
```

- [ ] **Step 2: 重写 `test_row_ops.py`**

去掉所有"即时落库 + 重建 + 选区清空"的断言，改为**本地生效 + 不写库**：

```python
"""行操作 E2E（本地先行）：插 / 删 / 调序都只改网格，保存前不写库、且可撤销。"""
import re

import pytest

from helpers import (activate_row, grid_col_values, open_workbook, preview, reason_text,
                     rows_sorted, undo_once)

SHEET = "表三甲"
SEARCH_BTN = re.compile(r"搜\s*索")


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def test_insert_is_local_and_not_persisted(workbook, api):
    """走完整 UI 插一行：行立刻出现、服务端零变化、撤销键可用。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    anchor = rows[k]
    seq_before = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))

    activate_row(workbook, SHEET, anchor)
    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill("TSY3-031")
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text("TSY3-031", exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.wait_for_timeout(1000)

    seq_after = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows) + 1)
    assert seq_after == seq_before[:k + 1] + ["TSY3-031"] + seq_before[k + 1:]
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "本地插入不得写库"

    undo_once(workbook)
    workbook.wait_for_timeout(800)
    assert grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows)) == seq_before, "撤销后回到原序"


def test_delete_is_local_and_undo_restores_same_row(workbook, api):
    """删一行不写库；撤销回来时必须是**同一行身份**（不是新行）。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    target = rows[1]
    record_id = before["coord_map"][SHEET][str(target)]["record_id"]
    activate_row(workbook, SHEET, target)
    assert reason_text(workbook) == ""
    seq_before = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))
    workbook.get_by_role("button", name="删除行").click()
    workbook.wait_for_timeout(800)
    seq_after = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows) - 1)
    assert seq_after == seq_before[:target - rows[0]] + seq_before[target - rows[0] + 1:], \
        "只有目标行消失，其余行原位"
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "本地删除不得写库"

    undo_once(workbook)
    workbook.wait_for_timeout(800)
    assert grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows)) == seq_before, \
        "撤销后整表行序还原"

    # 身份还原的**最终证据**：保存后这一行的 record_id 不变
    workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）")).click()
    workbook.wait_for_timeout(8000)
    after = preview(api)
    assert after["coord_map"][SHEET][str(target)]["record_id"] == record_id, \
        "撤销删行后保存，不能把它变成新增行（record_id 必须不变）"


def test_move_swaps_two_rows_locally(workbook, api):
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    seq_before = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))
    activate_row(workbook, SHEET, rows[k + 1])
    workbook.get_by_role("button", name="上移").click()
    workbook.wait_for_timeout(800)
    seq_after = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))
    assert seq_after == seq_before[:k] + [seq_before[k + 1], seq_before[k]] + seq_before[k + 2:]
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "本地调序不得写库"
    undo_once(workbook)          # 一次撤销必须**整对**还原（批处理生效）
    workbook.wait_for_timeout(800)
    assert grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows)) == seq_before
```

- [ ] **Step 3: 新建 `test_local_undo_move.py`（跨段/跨大类置灰 + 计数文案）**

```python
"""置灰规则与计数文案 E2E。"""
import pytest

from helpers import activate_row, open_workbook, preview, reason_text, rows_sorted


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def test_material_cross_segment_insert_is_disabled(workbook, api):
    """表四主材：选中甲供行 + 供货类型切乙供 ⇒ 添加置灰并说明原因。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], "表四主材")
    if not rows:
        pytest.skip("session 表四主材无数据行")
    activate_row(workbook, "表四主材", rows[0])
    workbook.get_by_text("供货类型").wait_for(timeout=10_000)
    workbook.locator(".ant-select-selector").click()
    workbook.get_by_title("乙供材料").click()
    workbook.wait_for_timeout(500)
    assert "同供货类型" in reason_text(workbook), "跨段插入必须置灰并说明原因"
    assert not workbook.get_by_role("button", name="添加主材").is_enabled()


def test_equipment_cross_category_move_is_disabled(workbook, api):
    """表四设备：相邻行大类不同 ⇒ 上移/下移置灰并说明原因。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], "表四设备")
    if len(rows) < 2:
        pytest.skip("表四设备行数不足")
    # 找一个"下一行大类不同"的行
    vals = workbook.evaluate(
        "([sheet, r0, n]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(r0, 0, n, 1).getValues().map((x) => x[0])",
        ["表四设备", rows[0] - 1, len(rows)])
    idx = None
    for i in range(len(vals) - 1):
        a = str(vals[i] or "").split(".")[0]
        b = str(vals[i + 1] or "").split(".")[0]
        if a and b and a != b:
            idx = i
            break
    if idx is None:
        pytest.skip("该 session 表四设备无跨大类相邻行")
    activate_row(workbook, "表四设备", rows[idx])
    assert "跨设备大类" in reason_text(workbook), "跨大类移动必须置灰并说明原因"
    assert not workbook.get_by_role("button", name="下移").is_enabled()


def test_save_button_counts_row_ops(workbook, api):
    """行操作计入「保存修改（N）」：插一行后计数 +1。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], "表三甲")
    activate_row(workbook, "表三甲", rows[1])
    workbook.get_by_role("button", name="删除行").click()
    workbook.wait_for_timeout(800)
    txt = workbook.get_by_role("button", name=re.compile(r"保存修改（\d+）")).inner_text()
    assert "（1）" in txt.replace(" ", ""), f"删一行后计数应为 1，实际 {txt}"
```

- [ ] **Step 4: 跑全部 E2E**

Run: `cd /home/clawhelper/telechat-latest/quota/e2e && timeout 1800 python3 -m pytest -q`
Expected: 全绿（Task 1/3/4/5 的用例 + 本 Task 的用例；`test_row_ops.py` 已重写、无 404）

- [ ] **Step 5: 反证测试（撤销栈那条）**

把 `BudgetWorkbook` 里的 `clearUndoRedo(univer, univerAPI);` 注释掉 → `test_local_undo.py::test_zero_operation_page_has_empty_undo_stack` 与 Task 3 的撤销用例必须 FAILED → 还原 → `git diff --stat` 对 `BudgetWorkbook.jsx` 为空。

- [ ] **Step 6: 提交 + 计划文档落地记录**

```bash
cd /home/clawhelper/telechat-latest
git add quota/e2e quota/docs/superpowers/plans/2026-10-13-preview-local-first-editing-frontend.md
git commit -m "test(preview): E2E 重写为本地先行语义 + 落地记录"
```

在本文档末尾的「落地记录」按计划 1 的做法**只写跑出来的数字**。

---

## 落地记录（实施时填写，只写实测）

> 本节数字全部是**实测**。Task 7 只重跑了"最终 tip 的全量 E2E"，故「各 tip commit」一栏记的是**最终 tip** 的数字（前序 Task 各自的数字见它们各自的提交）。

| 项 | 实测 |
|---|---|
| 全量 E2E（最终 tip：`cd quota/e2e && timeout 3600 python3 -m pytest -q`） | **31 passed, 2 skipped**，330s |
| Task 1–7 各文件 passed/skip | `test_edit_guards.py` 5 passed；`test_local_undo.py` 3 passed；`test_local_undo_move.py` 3 passed + 1 skipped；`test_row_ops.py` 3 passed；`test_save_local.py` 4 passed + 1 skipped；`test_settings_page.py` 13 passed |
| 本轮改动文件单独跑（`test_row_ops.py test_local_undo_move.py`） | 6 passed, 1 skipped，114s |
| 后端全量回归（`cd quota/backend && ./.venv/bin/python -m pytest tests/ -q`） | **285 passed**（计划 Task 5 Step 6 写的 283 是旧数字，以实测 285 为准） |
| 反证测试（Task 7） | 注释掉 `BudgetWorkbook.jsx` 的 `clearUndoRedo(univer, univerAPI);` ⇒ `test_local_undo.py` **2 failed**：`test_zero_operation_page_has_empty_undo_stack`（`assert 20 == 0`）、`test_reported_bug_insert_then_undo_removes_row`（栈里 20 条只读底纹在前，一次撤销撤不掉新行）⇒ 还原后 `git diff -- quota/frontend/src/components/BudgetWorkbook.jsx` 为空 |
| 与计划的偏差 | ① `test_row_ops.py::test_delete_is_local_and_undo_restores_same_row`：计划在撤销后直接点「保存修改」，但撤销把删行抵消后 `dirtyCount==0`、保存键**禁用**，Playwright 点禁用键会超时（不是断言失败）⇒ 改为"断言计数为 0（= 行身份已还原）+ 再删另一行真正保存一次 + 断言被撤销回来的行 `record_id` 不变"。<br>② `test_local_undo_move.py` **新增**一条计划未要求的置灰规则"跨供货段的行不能互换顺序"（表四主材；是"只换值"调序语义与跨段插入判据的对称补全）。<br>③ 该用例（`test_material_cross_segment_move_is_disabled`）在 session 13 **未 skip**：主材 35 行 J 列全是甲供段、无天然跨段相邻行，用例在网格里把第二行的 J 列本地改成乙供材料来制造条件 ⇒ **真点到**了置灰的下移键，而不是只读代码判断。<br>④ `test_equipment_cross_category_move_is_disabled` 计划期望能找到"相邻行大类不同"的位置；实测 session 13 找不到 ⇒ skip（理由见未验证项 ①）。<br>⑤ 计划 Task 7 Step 1 还要求给 `helpers.py` 加 `undo_enabled`；实际已有 `undo_button`（返回 locator，自带 `:visible`）且无调用点需要它 ⇒ 未补（YAGNI）。 |
| 未验证项 | ① **表四设备"跨设备大类移动置灰"在 session 13 恒 skip**（`test_local_undo_move.py:113`）：模板把每个大类排成连续块，**物理相邻**的数据行恒同大类（数据行 44/49/54-57 大类=`2`、130-133 大类=`3`），且 A 列不可编辑、无法就地制造 ⇒ 该规则**只有代码级**保证（它随 `8c73b36` 落地；其对称的表四主材规则已被实点验证）。<br>② **细表预填行用例在 session 13 恒 skip**（`test_save_local.py:190`）：细表 DB 已有 10 行、没有"预填显示行"（`record_id` 全为 null 的行）⇒ "没碰不物化 / 碰了整批物化"的端到端语义仍未被 E2E 覆盖。<br>③ 调序时 A 列（序号 / 分类号）不随行移动、保存后服务端按位置重排（计划「已知取舍」1；E2E 未断言 A 列）。<br>④ 本地新行的只读底纹在"锚点行本身是预填行"时可能与正式行不一致（计划「已知取舍」2；E2E 未断言）。<br>⑤ 表四主材"是否存在天然跨段相邻行"取决于数据（session 13 没有）—— 本用例靠就地制造条件覆盖，换到已有天然跨段相邻行的 session 时用例仍成立。 |

---

## 未决 / 已知取舍（实施时若与实测冲突，以实测为准并记入「与计划的偏差」）

1. **序号列与分类号列在本地调序时不动**（A 列）：这是设计选择（序号是位置属性），但保存后服务端按位置重排 → 保存后序号会顺次重排，视觉上"A 列没变、B 列换了位"。若 owner 认为不妥，需要服务端在返回快照里给出"序号随行"的方案（**不在本计划范围**）。
2. **本地新行的只读底纹**：Univer 插行自动继承锚点行样式（T0-1 实测），所以新行的只读列**有**灰底；但若某表的锚点行本身是预填行（样式不同），新行的底纹可能与正式行不一致 —— 保存后由服务端重建恢复。E2E 不对此断言。
3. **`p:` 预填行的保存语义**：保持"没碰不进载荷；碰了就整批物化"（服务端分支计划 1 已实现）。前端规则落在 `buildSheetPayload` 里（Task 2 已写全：未碰过的 `p:` 行直接跳过；`prefillMaterialize` 为真时整批以 `record_id: null` 提交），Task 2 的 node 断言覆盖三条（没碰 / 编辑 / 挪位）。**仍需一条后端联调用例**（Task 5 的 `test_save_local.py` 里补：细表不动 → DB 仍 0 行；改一格再保存 → DB 出现 10 行）。
