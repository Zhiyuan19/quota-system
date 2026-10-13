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
import { colLetterOf, nextSerialValue, shiftFormulaRows } from '../preview/localRows';

/**
 * 行 mutation 的三个 id（@univerjs/sheets，实测见本 Task Step 1 的探针输出）。
 *
 * 实测（探针 `insertRowAfter(9)` → undo → `deleteRow(9)` → undo）事件里的
 * mutation id **就是** `sheet.mutation.insert-row` / `sheet.mutation.remove-rows`，
 * 且携带的字段名是 `range`（不是 `sourceRange`）：
 *   - insert：`{ unitId, subUnitId, range: {startRow:10,endRow:10,...}, rowInfo:{}, trigger }`
 *             其中 `insertRowAfter(afterRow0)` 的 `range.startRow === afterRow0 + 1`
 *   - remove：`{ unitId, subUnitId, range: {startRow:9,endRow:9,...}, trigger }`
 *             其中 `deleteRow(row0)` 的 `range.startRow === row0`
 * MOVE 未在本次探针覆盖（文档给的 id 先按此保留；Task 4 的调序不走本对账路径）。
 */
export const ROW_MUTATION_IDS = {
  INSERT: 'sheet.mutation.insert-row',
  REMOVE: 'sheet.mutation.remove-rows',
  MOVE: 'sheet.mutation.move-rows',
};

const sheetOf = (univerAPI, sheetName) => (
  univerAPI?.getActiveWorkbook?.()?.getSheetByName?.(sheetName) || null
);

/**
 * 把锚点行的「只读但需要预填」的内容复刻到新行 —— 公式列与序号列。
 *
 * 为什么需要它（实测）：`insertRowAfter` **只继承样式，不复制公式**（T0-1 实测：插行后
 * 全表公式条数不变）⇒ 新行的合计列（表三甲 `=F9*E9` / `=G9*E9`，表四主材 `=E10*F10` …）
 * 是空的，用户看到"别的行都有 0.00，就这一行没有"；序号列（A）同样是空的。
 *
 * 复刻规则（**不猜**）：
 *   - 锚点行该列有**公式** → 复制并把相对行引用平移到新行（`=F9*E9` → `=F10*E10`）；
 *     `=ROW()` 系（细表序号 `="2."&ROW()-10`）原样复刻即自适应。
 *   - 锚点行该列是**数字/点分编号**（序号、表四设备的 `2.3.5`）→ 取"下一个值"。
 *   - 其它非空值（文本等）→ **不复制**（避免把上一行的数据抄成重复值）。
 *   - `skipCols`（本次已显式写入的带出值列）不参与，免得被覆盖。
 *
 * ⚠️ 这些列在网格里是**只读**（灰底），正常用户写不进去；本次写入靠调用方在
 * `BudgetWorkbook` 里开的"内部写入"窗口放行（见那边的 `internalWriteRef`）。
 */
export const fillNewRowFromAnchor = ({
  univerAPI, sheetName, afterRow0, skipCols = [],
}) => {
  const ws = sheetOf(univerAPI, sheetName);
  if (!ws) return { formulas: 0, serials: 0 };
  const maxCols = ws.getMaxColumns?.() ?? 0;
  const skip = new Set(skipCols);
  // 先读锚点行（只取 v/f 基本值，别留活对象）
  const anchor = [];
  for (let c = 0; c < maxCols; c += 1) {
    const cell = ws.getRange(afterRow0, c, 1, 1).getCellData() || {};
    anchor.push({ v: cell.v, f: cell.f });
  }
  const newRow = afterRow0 + 2;   // 1 基：afterRow0（0 基）之下
  let formulas = 0;
  let serials = 0;
  anchor.forEach((cell, c) => {
    const letter = colLetterOf(c);
    if (skip.has(letter)) return;
    if (cell.f) {
      ws.getRange(`${letter}${newRow}`).setFormula(shiftFormulaRows(cell.f, 1));
      formulas += 1;
      return;
    }
    if (cell.v === undefined || cell.v === null || cell.v === '') return;
    const next = nextSerialValue(cell.v);
    if (next === null) return;      // 文本类只读值不复制（不猜）
    ws.getRange(`${letter}${newRow}`).setValue(next);
    serials += 1;
  });
  return { formulas, serials };
};

/**
 * 本地插入一行（发命令；**不**更新 React 状态 —— 状态由对账更新）。
 *
 * @param {object} p
 * @param {object} p.univerAPI
 * @param {string} p.sheetName
 * @param {number} p.afterRow0       锚点行的 0 基行号（插入到它之后）
 * @param {object} p.valuesByCol     列字母 → 值（定额带出值；只写白名单列）
 * @param {string[]} p.editableCols  该行允许写的列（同时决定复刻时要跳过的列）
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
  // 再复刻"只读但要预填"的列（合计公式 + 序号）。
  // 🔴 可编辑列一律跳过：它们是**用户输入**列，抄上一行的值等于凭空造数据
  //    （表四主材的数量/单价就是这类列）。
  fillNewRowFromAnchor({
    univerAPI, sheetName, afterRow0,
    skipCols: [...cols, ...(editableCols || [])],
  });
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
