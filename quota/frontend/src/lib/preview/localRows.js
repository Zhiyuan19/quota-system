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
 *     时整批以 `{record_id: null, <解析键>, cells}` 提交（服务端物化它们）——
 *     解析键与本地新行同规矩：细表要 `work_item` / `attr`，否则服务端 400 `missing_work_item`。
 *     `p:` 行的解析键由调用方按 `prefillMaterialize` 的结果一并交给 `parseKeysByKey`
 *     （本函数只负责"物化批次里的 `p:` 行也要 spread 解析键"，不自己读网格）。
 *
 * @param {object} p
 * @param {string} p.sheetName
 * @param {string[]} p.baselineKeys  基线行 key
 * @param {string[]} p.keys          当前本地行序（网格顺序）
 * @param {Map<string, object>} p.dirtyByKey  key → {[列字母]: 值}
 * @param {object} p.parseKeysByKey  key → 解析键（表三甲/三丙 `{quota_no}`；细表 `{work_item, attr}`）。
 *   本地新行（`n:`）与**物化批次里的预填行（`p:`）**都从这里取；没给的 `p:` 行只提交 cells。
 * @returns {{baseline: number[], rows: object[]}}
 */
export const buildSheetPayload = ({ baselineKeys, keys, dirtyByKey, parseKeysByKey }) => {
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
      // 物化批次里的预填行与新行同形：带上解析键（细表没解析键会被服务端
      // `missing_work_item` 拒掉）。没给解析键时不静默丢行，照发 cells。
      rows.push({ record_id: null, ...(parseKeysByKey?.[key] || {}), cells });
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

/**
 * 「服务端保存时**会重新解析**」的列 —— 本地插入时会把值写进网格供用户看到，
 * 但它们**不该进载荷**（真值在服务端：`cells` 的优先级高于解析结果，
 * 前端写一份就可能把服务端带出的真值盖掉）。
 *
 * 只列这类列；其余列（定额编号 B、数量 E、供货类型 J、细表的工作内容 D / 属性 E）
 * 要么是解析键、要么服务端不解析 ⇒ 该发就得发。
 * 表四主材的 J（供货类型）**必须**发：服务端主材新行的 `supply_type` 正是从它取的。
 */
export const DISPLAY_ONLY_COLS = {
  表三甲: ['C', 'D', 'E', 'F', 'G'],
  表三丙: ['C', 'D', 'E'],
  // 细表的 D（工作内容）/ E（属性）是**解析键**，必须进载荷 ⇒ 不在这里
  集成工作量细表: ['F', 'G', 'H'],
};

/**
 * 公式里的**相对行引用**整体平移（Excel「复制到下一行」的语义）。
 *
 * 用途：本地插行时把锚点行公式列（如合计 `=F9*E9`）复刻到新行 —— Univer 的
 * `insertRowAfter` **只继承样式、不复制公式**（T0-1 实测：插行后全表公式条数不变），
 * 所以新行的合计列是空的，用户看到"别的行都有 0.00，就它没有"。
 *
 * 规则：只平移「列字母 + 行号」形态的**相对**引用；`$` 锁定的行、双引号内的文本、
 * 以及 `ROW()-10` 这类裸数字一律不动（后者没有列字母前缀，天然跳过）。
 * `=ROW()` 系（细表序号列 `="2."&ROW()-10`）靠自身语义自适应 ⇒ 原样复刻即正确。
 */
export const shiftFormulaRows = (formula, delta) => {
  if (typeof formula !== 'string' || !formula.startsWith('=') || !delta) return formula;
  let out = '';
  let inStr = false;
  for (let i = 0; i < formula.length; i += 1) {
    const ch = formula[i];
    if (ch === '"') { inStr = !inStr; out += ch; continue; }
    if (inStr) { out += ch; continue; }
    const rest = formula.slice(i);
    const m = /^([A-Za-z]{1,3})(\$?)(\d+)/.exec(rest);
    const prev = i > 0 ? formula[i - 1] : '';
    if (m && !/[A-Za-z0-9_$.]/.test(prev)) {
      const [, col, dollar, rowStr] = m;
      out += dollar ? col + dollar + rowStr : col + String(Number(rowStr) + delta);
      i += m[0].length - 1;
      continue;
    }
    out += ch;
  }
  return out;
};

/**
 * 序号列的"下一个值"：纯数字 → +1；点分编号（表四设备的 `2.3.5`）→ 末段 +1；
 * 其它（文本等）→ `null` 表示**不猜、不写**。
 *
 * ⚠️ 这只是**本地显示**用的近似：服务端保存后按位置/大类重新编号（那是唯一真值）。
 * 插在中间时，本行取"锚点 +1"、它下面那些行的序号暂时重复，保存后会被服务端改正。
 */
export const nextSerialValue = (prev) => {
  if (typeof prev === 'number' && Number.isFinite(prev)) return prev + 1;
  const s = String(prev ?? '').trim();
  if (!s) return null;
  if (/^\d+$/.test(s)) return Number(s) + 1;
  const dotted = /^(.*\.)(\d+)$/.exec(s);
  if (dotted) return `${dotted[1]}${Number(dotted[2]) + 1}`;
  return null;
};

/** 列号（0 基）→ 列字母（A/B/…/AA）：与服务端/`BudgetWorkbook` 同一套写法 */
export const colLetterOf = (col) => {
  let s = '';
  let n = col;
  while (n >= 0) {
    s = String.fromCharCode(65 + (n % 26)) + s;
    n = Math.floor(n / 26) - 1;
  }
  return s;
};

/** 带出值是否**未被用户改动**（数值容差比较：网格里的值可能是格式化串） */
export const sameCellValue = (a, b) => {
  if (a === b) return true;
  const na = Number(a);
  const nb = Number(b);
  if (Number.isFinite(na) && Number.isFinite(nb) && String(a).trim() !== '' && String(b).trim() !== '') {
    return Math.abs(na - nb) < 1e-9;
  }
  return String(a ?? '') === String(b ?? '');
};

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
 * 两种形态都要兼容（血泪教训：只认其中一种时，另一种会退化成 `[object Object]` 提示）：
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
