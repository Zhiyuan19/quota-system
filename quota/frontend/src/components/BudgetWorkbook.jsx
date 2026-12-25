/**
 * 预算表在线预览容器。
 *
 * P0: 只读，snapshot 由 GET /agent/sessions/{id}/preview 提供。
 * P1: 按响应里的 editable 白名单解锁数据区；改动先攒成脏数据，点「保存修改」时
 *     POST /preview/save 回写 DB，并用响应里的新快照整体替换重新渲染。
 * P2: 行操作（插 / 删 / 调序）也是**本地先行**的：直接发 Univer 命令、进撤销栈，
 *     由行 mutation 对账更新本地行序（行身份的唯一台账，见 lib/preview/localRows.js
 *     与 lib/univer/rowCommands.js），保存时按行提交，不再即时写库。
 *
 * 编辑拦截跑在 Univer facade 事件上（@univerjs/core/lib/types/facade/f-event.d.ts）：
 *   - BeforeCommandExecute（:216-227）→ 置 event.cancel = true（:221）即可取消命令
 *   - CommandExecuted（:202-210）→ 命令已生效，此时收集改动
 *   - 事件里的 id / params 见 ICommandEvent（:69-78）
 *   - cancel 生效点在 @univerjs/core/lib/es/facade.js:1258-1268（cancel → throw CanceledError）
 * 命令 ID 取证（@univerjs/sheets@0.25.1 lib/es/index.js）：
 *   - sheet.command.set-range-values        :5308   用户输入 / 编辑落值
 *   - sheet.command.clear-selection-content :12274  Delete 键清除内容
 *   - sheet.mutation.set-range-values       :2364   值变更 mutation（公式重算也走它）
 *     → 只监听不拦截（拦了会冻住公式列），坐标与值直接来自 cellValue 矩阵
 *   - sheet.operation.set-selections        :5053   设置选区（含程序化 activate；onSelectionChange 不响应它）
 * 取坐标 / 取值用到的 facade 方法（@univerjs/sheets/lib/types/facade）：
 *   f-workbook.d.ts getSheetByName :207 / getSheetBySheetId :194 / getActiveRange :395
 *   f-worksheet.d.ts getRange :229-258
 *   f-range.d.ts getValue :309 / getSheetName :74 / getSheetId :87 / getRow :115 /
 *     getLastRow :128 / getColumn :141 / getLastColumn :154 / setBackgroundColor :770
 *
 * 重建实例后切回原活动表用到的方法 / 事件：
 *   f-workbook.d.ts getActiveSheet :129 / getSheetBySheetId :194
 *     （没有 getSheetById，按 id 取表只有 getSheetBySheetId 这一个入口）
 *   f-worksheet.d.ts getSheetId :100 / activate :1300
 *   f-event.d.ts Event.ActiveSheetChanged :90 / IActiveSheetChangedEventParams :439
 *     （:441 activeSheet: FWorksheet）
 */
import { useEffect, useRef, useState } from 'react';
import { Spin, Alert, Button, Space, Typography, message } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { createUniverInstance, disposeUniver } from '../lib/univer/setup';
import { clearUndoRedo, withSingleUndoStep } from '../lib/univer/undo';
import { getPreview, savePreview } from '../lib/api/preview';
import api from '../api';
import PreviewRowToolbar from './PreviewRowToolbar';
import QuotaPickerModal from './QuotaPickerModal';
import WorkItemPickerModal from './WorkItemPickerModal';
import { QUOTA_SHEETS } from '../lib/preview/rowOps';
import {
  baselineRows, buildEditableLookup, isEditableByKey, nextNewRowKey, countRowOps,
  buildSheetPayload, sheetNeedsSubmit, parseSaveError, isNewRowKey, isPrefillKey,
  prefillMaterialize, DISPLAY_ONLY_COLS, sameCellValue,
} from '../lib/preview/localRows';
import {
  insertLocalRow, deleteLocalRow, swapLocalRows, reconcileRowMutation, rowRangeOf,
  ROW_MUTATION_IDS,
} from '../lib/univer/rowCommands';

const { Text } = Typography;

const CMD_SET_RANGE_VALUES = 'sheet.command.set-range-values';
const CMD_CLEAR_CONTENT = 'sheet.command.clear-selection-content';
const MUT_SET_RANGE_VALUES = 'sheet.mutation.set-range-values';
const CMD_SET_SELECTIONS = 'sheet.operation.set-selections';

/** 只读区底纹色（矩阵外） */
const READONLY_BG = '#f2f2f2';

/** 0 基列号 → 列字母（A/B/…/AA） */
const colLetter = (col) => {
  let s = '';
  let n = col;
  while (n >= 0) {
    s = String.fromCharCode(65 + (n % 26)) + s;
    n = Math.floor(n / 26) - 1;
  }
  return s;
};

/** 列字母 → 0 基列号（colLetter 的逆；只处理脏数据 key 里的列名，A-ZZ 足够） */
const colIndexOf = (letters) => {
  let n = 0;
  for (const ch of letters) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n - 1;
};

/** 展开 IRange 为 0 基 (row, col) 列表 */
const expandRange = (range) => {
  if (!range) return [];
  const r0 = range.startRow ?? range.row;
  const r1 = range.endRow ?? r0;
  const c0 = range.startColumn ?? range.col;
  const c1 = range.endColumn ?? c0;
  if (![r0, r1, c0, c1].every((n) => Number.isInteger(n))) return [];
  const cells = [];
  for (let r = r0; r <= r1; r += 1) {
    for (let c = c0; c <= c1; c += 1) cells.push({ row: r, col: c });
  }
  return cells;
};

/**
 * 从「行列矩阵」形态的参数里取坐标与值，形如
 * IObjectMatrixPrimitiveType<ICellData> = { [row]: { [col]: ICellData } }。
 *
 * 命令参数（set-range-values.command.d.ts:20-30）与 mutation 参数
 * （set-range-values.mutation.d.ts:22-35 的 cellValue）都是这个形态；
 * 取不到或形状不符时返回空数组，由调用方回退，绝不猜。
 */
const matrixCells = (matrix) => {
  if (!matrix || typeof matrix !== 'object' || Array.isArray(matrix)) return [];
  const cells = [];
  for (const [rowKey, cols] of Object.entries(matrix)) {
    if (!cols || typeof cols !== 'object' || Array.isArray(cols)) return [];
    for (const [colKey, cell] of Object.entries(cols)) {
      const row = Number(rowKey);
      const col = Number(colKey);
      if (!Number.isInteger(row) || !Number.isInteger(col)) return [];
      cells.push({ row, col, hasValue: true, value: cell?.v ?? null });
    }
  }
  return cells;
};

/** 从命令参数里取受影响坐标（不含值） */
const cellsOfCommand = (params) => {
  if (!params) return [];
  if (Array.isArray(params.ranges) && params.ranges.length) {
    return params.ranges.flatMap(expandRange);
  }
  if (params.range) {
    const cells = expandRange(params.range);
    if (cells.length) return cells;
  }
  return matrixCells(params.value).map(({ row, col }) => ({ row, col }));
};

/** 当前选区（用户正在编辑的格）作为坐标回退 */
const activeRange = (univerAPI) => univerAPI?.getActiveWorkbook?.()?.getActiveRange?.() || null;

const activeCells = (range) => {
  if (!range || typeof range.getRow !== 'function') return [];
  return expandRange({
    startRow: range.getRow(),
    endRow: range.getLastRow(),
    startColumn: range.getColumn(),
    endColumn: range.getLastColumn(),
  });
};

/** 命令作用于哪张表：快照 id→name → facade 查 id → 当前选区所在表 */
const sheetNameOf = (params, univerAPI, editable, sheetIdToName) => {
  const subUnitId = params?.subUnitId;
  if (subUnitId) {
    if (editable?.[subUnitId]) return subUnitId;
    const bySnapshot = sheetIdToName?.get(subUnitId);
    if (bySnapshot) return bySnapshot;
    const byFacade = univerAPI?.getActiveWorkbook?.()?.getSheetBySheetId?.(subUnitId)?.getSheetName?.();
    if (byFacade) return byFacade;
  }
  return activeRange(univerAPI)?.getSheetName?.() || null;
};

/** 白名单判定：editable[sheet][行号(1 基, 字符串)] = 可编辑列字母数组 */
const isEditable = (editable, sheetName, row, col) => {
  const cols = editable?.[sheetName]?.[String(row + 1)];
  return Array.isArray(cols) && cols.includes(colLetter(col));
};

/**
 * 矩阵外的只读底纹。
 *
 * 只涂「数据行带 × 非白名单列」：不碰表头/模板区/合并/列宽/行高/字体/公式，
 * 也不覆盖已有底色的格（避免盖掉模板填充）。Univer OSS 的范围保护
 * （f-range.d.ts:1700 getRangePermission）挂在 authz/协作权限链上，这里没有可靠的
 * 强制力，故按 plan D5 用视觉提示 + 服务端校验兜底。
 */
const applyReadOnlyHints = (univerAPI, snapshot, editable, coordMap) => {
  const wb = univerAPI?.getActiveWorkbook?.();
  if (!wb || !editable) return;
  const sheetList = Object.values(snapshot?.sheets || {});
  // 快照里单元格的 s 是样式表 id（如 's261'），底色要去 snapshot.styles 里查；也兼容内联样式
  const styles = snapshot?.styles || {};
  const bgOf = (cell) => (typeof cell?.s === 'string' ? styles[cell.s]?.bg : cell?.s?.bg);

  for (const [sheetName, whitelist] of Object.entries(editable)) {
    const sheet = sheetList.find((s) => s?.name === sheetName);
    const fSheet = wb.getSheetByName?.(sheetName);
    if (!sheet || !fSheet) continue;

    const rowsFromEditable = Object.keys(whitelist || {}).map(Number).filter(Number.isInteger);
    const rowsFromCoord = Object.keys(coordMap?.[sheetName] || {}).map(Number).filter(Number.isInteger);
    const bandRows = rowsFromCoord.length ? rowsFromCoord : rowsFromEditable;
    if (!bandRows.length) continue;

    const r0 = Math.min(...bandRows) - 1;
    const r1 = Math.max(...bandRows) - 1;
    const cellData = sheet.cellData || {};
    const inBand = Object.entries(cellData).filter(([rowKey]) => {
      const r = Number(rowKey);
      return Number.isInteger(r) && r >= r0 && r <= r1;
    });
    const usedCols = new Set();
    for (const [, cols] of inBand) {
      for (const colKey of Object.keys(cols || {})) {
        const c = Number(colKey);
        if (Number.isInteger(c)) usedCols.add(c);
      }
    }

    for (const col of [...usedCols].sort((a, b) => a - b)) {
      if (bandRows.some((row) => isEditable(editable, sheetName, row - 1, col))) continue;
      const hasBg = inBand.some(([, cols]) => Boolean(bgOf(cols?.[col])));
      if (hasBg) continue;
      fSheet.getRange?.(r0, col, r1 - r0 + 1, 1)?.setBackgroundColor?.(READONLY_BG);
    }
  }
};

const BudgetWorkbook = ({ sessionId, reloadToken = 0, onDirtyChange }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);
  const savingRef = useRef(false);
  /**
   * 用户当前所在的表 id（由 ActiveSheetChanged 持续跟踪）。
   * 保存成功与放弃修改都会按快照重建工作簿，而新建实例的活动表是快照里的默认表，
   * 故重建后用它切回原来的表。
   */
  const activeSheetIdRef = useRef(null);
  /**
   * 当前 Univer facade（实例创建 effect 里挂上、卸载时置 null）。
   *
   * 行操作函数（本组件后半段）与对账监听都在 effect 外，只能经 ref 拿 facade；
   * 不能读 `window.__univerAPI`（那是 DEV-only 的测试钩子，生产构建里不存在）。
   */
  const univerAPIRef = useRef(null);
  /**
   * 镜像 `lineKeys`：行 mutation 监听里要读**最新**行序，而它不能进实例创建 effect
   * 的依赖（进去就变成"每次插行都重建 Univer 实例"）。同步见下方那个小 effect。
   */
  const lineKeysRef = useRef({});
  /** 镜像 `editableLookup`（监听里按行 key 判某格是否可写） */
  const editableLookupRef = useRef({});
  /**
   * 刚发起、等待对账的行操作（`rowCommands` 的 pendingOp）：对账时靠它认身份 ——
   * 尤其"删掉的是哪个 key""插进去的新行用哪个 key"。无则 null。
   */
  const pendingRef = useRef(null);
  /** 删除栈：表名 → `[{index, key}]`，撤销"删除行"时按 index 还原该行原身份（key） */
  const removedRef = useRef(new Map());
  /**
   * 调序"补丁组"：每次上移/下移写入的 12 个脏数据 map 键归为一组，
   * 只用于**计数**（一次调序显示成 1 处，而不是 12 处字段改动）。
   * 用 state 而不是 ref：计数发生在渲染期，读 ref 会被 `react-hooks/refs` 拦下。
   * 换快照/放弃修改时清空；组里格子被撤销清掉后自然不再计数（见 `dirtyCount`）。
   */
  const [swapGroups, setSwapGroups] = useState([]);
  /**
   * 本地新行的"带出值"（行 key → {列字母: 值}）—— 插行时由 `insertAfterSelected` 登记，
   * 换快照时清空。
   *
   * 用途：这些格是**显示用**的（保存时服务端按解析键重新带出），既不该计入
   * 「保存修改（N）」，也不该进载荷（范围由 `DISPLAY_ONLY_COLS` 限定）。用户**改动过**
   * 的格照常计入与提交 —— 判据是"当前值是否仍等于带出值"（见 `liveDirty`）。
   */
  /**
   * "内部写入"窗口：为 true 时只读拦截放行（只用于本地插行给新行预填序号与合计公式，
   * 见 `insertAfterSelected`）。只读拦截是**命令级**的（一格越权整条被 cancel），
   * 所以预填必须在这个窗口里做，否则整条写命令会被自己拦掉。
   */
  const internalWriteRef = useRef(false);
  const [autoFilled, setAutoFilled] = useState(() => new Map());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [snapshot, setSnapshot] = useState(null);
  const [editable, setEditable] = useState(null);
  const [coordMap, setCoordMap] = useState(null);
  /** 本地行序：表名 → 数组（下标 = 0 基网格行号，值 = 行 key 或 null） */
  const [lineKeys, setLineKeys] = useState(() => ({}));
  /**
   * 每表「按行 key 查可编辑列」的台账。
   * `editable[表名][行号]` 的行号是**加载那一刻**的行号，本地插行后会错位 ⇒ 加载 / 重建
   * 快照时一次性翻译成"按 key 查"（翻译在 `localRows.buildEditableLookup`）。
   */
  const [editableLookup, setEditableLookup] = useState(() => ({}));
  /** 脏数据：key = `sheet!0基行:0基列` → { sheet, row(1 基), col(列字母), value(单元格值) } */
  const [dirty, setDirty] = useState(() => new Map());
  const [saving, setSaving] = useState(false);
  /** 递增即重建 Univer 实例（放弃修改时用它把画面还原回当前快照） */
  const [renderKey, setRenderKey] = useState(0);
  /**
   * 当前活动表名 + 选中行（**1 基**，与 coord_map 的键一致；null = 没读到选区）。
   *
   * ⚠️ 行号必须在这里用 facade **现读**，不能取 `onSelectionChange` 的回调参数：
   * 那个回调给的是裸 `IRange[]`（元素是 `constructor.name === 'Object'` 的普通对象、
   * **没有 `getRow()`**），元素的 `sheetId`/`unitId` 依路径而异（鼠标点击带、方向键不带；
   * 且它是 id 不是表名，而 `coord_map` 按表名索引 ⇒ 必须用 `getActiveSheet().getSheetName()` 现读）。
   * 回调只当"选区可能变了"的信号。
   *
   * 值由行操作条（PreviewRowToolbar）与行操作函数消费：它们据此在**本地行序**里取
   * 操作行的行 key（`lineKeys[表名][行号 - 1]`）—— 本地插行后"行号 ↔ record_id"的
   * 对应关系会漂移，而"行号 ↔ 行 key"在网格里恒成立。
   */
  const [selection, setSelection] = useState({ sheetName: null, row: null });
  /** 表四主材的插入供货类型（默认甲供，spec §7.1） */
  const [supplyType, setSupplyType] = useState('甲供材料');
  /** 「添加」对话框是否打开（表三甲/三丙的定额检索；Task 6 会复用给集成细表） */
  const [pickerOpen, setPickerOpen] = useState(false);

  // 事件监听（行 mutation 对账）读的是 ref：不能等下一次渲染，也不能进实例创建
  // effect 的依赖（进去就变成"每次行操作都重建 Univer 实例"）。
  useEffect(() => { lineKeysRef.current = lineKeys; }, [lineKeys]);
  useEffect(() => { editableLookupRef.current = editableLookup; }, [editableLookup]);

  /**
   * 由 `coord_map` + `editable` 重建本地行序与「按行 key 判可编辑列」的台账。
   *
   * 三条路径共用：首次加载 / 服务端返回新快照（保存成功）/ 放弃修改。三者都是"换一份
   * 快照"，而 `lineKeys` 记的是行身份、`editable` 与 `coord_map` 是**加载那一刻**的行号
   * 索引 ⇒ 每次都要整份重建，不做增量合并（增量必然错位）。
   */
  const rebuildLocalModel = (nextCoord, nextEditable) => {
    setSwapGroups([]);            // 换快照 ⇒ 旧的调序补丁组全部失效
    setAutoFilled(new Map());     // 带出值台账同样作废（行 key 全换了）
    const keys = {};
    const lookups = {};
    for (const sheetName of Object.keys(nextCoord || {})) {
      const arr = [];
      for (const { row, key } of baselineRows(nextCoord, sheetName)) arr[row - 1] = key;
      keys[sheetName] = arr;
      lookups[sheetName] = buildEditableLookup(nextEditable, nextCoord, sheetName);
    }
    setLineKeys(keys);
    setEditableLookup(lookups);
    // 顺手同步 ref：同一 tick 内紧接着到达的行 mutation 也要读到新行序（不等渲染）
    lineKeysRef.current = keys;
    editableLookupRef.current = lookups;
    removedRef.current = new Map();
  };

  useEffect(() => {
    let cancelled = false;
    // 依赖（sessionId）变更时同步重置加载/错误态，是刻意的重置行为
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    setError('');
    getPreview(sessionId)
      .then((data) => {
        if (cancelled) return;
        setSnapshot(data.snapshot);
        setEditable(data.editable || {});
        setCoordMap(data.coord_map || {});
        rebuildLocalModel(data.coord_map || {}, data.editable || {});
        setDirty(new Map());
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e?.response?.data?.detail || e.message || '预览加载失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
    // reloadToken 变化 = 外部要求重新拉一次预览（例如右侧对话改了预算）
  }, [sessionId, reloadToken]);

  /**
   * 行操作计数：把每张表的**当前本地行序**与该表基线行序比对得出（插入 / 删除 / 位移）。
   *
   * 位移按"两边都在的行之间的相对顺序变了几个"算（成对交换 = 2），而不是"插过又撤掉"
   * 这类历史动作 —— 只有**最终状态**与基线不同才算脏（"插一行再撤销"因此回到不脏）。
   */
  const rowOpCount = { inserted: 0, deleted: 0, moved: 0 };
  for (const [sheetName, arr] of Object.entries(lineKeys)) {
    const base = coordMap?.[sheetName] ? baselineRows(coordMap, sheetName).map((r) => r.key) : [];
    const c = countRowOps(arr.filter(Boolean), base);
    rowOpCount.inserted += c.inserted;
    rowOpCount.deleted += c.deleted;
    rowOpCount.moved += c.moved;
  }
  const rowDirty = rowOpCount.inserted + rowOpCount.deleted + rowOpCount.moved > 0;

  /**
   * 行身份还活着的脏数据（**孤儿的过滤点**）。
   *
   * 为什么要过滤：本地"插行 → 撤销"只撤掉插行那一步（`undo.js::withSingleUndoStep`
   * 把新行的格改动并进插行那一条撤销记录里），于是 `dirty` 里会留下一笔
   * **key 已不在任何表行序里**的格改动（实测插一行会留 6 笔：新行 B..G 的抹白/写值）。
   * 不过滤的后果正是用户报的那句"保存键常亮却点不动"：按钮数着这些孤儿条目常亮，
   * 而组载荷时它们既不属于任何表、也凑不出 `sheetNeedsSubmit` ⇒ 点下去什么都不发生。
   *
   * `key` 为空的条目（极早期命令、或选中表头/合计行时按行号回退记录的改动）不作剔除
   * —— 没有身份可判，宁可留着（它们是"行序还没初始化"时的唯一线索）。
   */
  const liveKeys = new Set();
  for (const arr of Object.values(lineKeys)) {
    for (const k of arr) if (k) liveKeys.add(k);
  }
  const liveDirty = new Map();
  for (const [mapKey, change] of dirty) {
    if (change.key && !liveKeys.has(change.key)) continue;      // 孤儿条目（行已撤销掉）
    // 本地新行的**带出值**不算改动：它在网格里只是"显示"，真值由服务端按解析键重新带出；
    // 让它进计数/载荷就会白跳 6 笔"修改"，还可能覆盖服务端结果。用户改过就不相等 ⇒ 照常算。
    const auto = change.key ? autoFilled.get(change.key) : null;
    const displayOnly = auto && DISPLAY_ONLY_COLS[change.sheet]?.includes(change.col);
    if (displayOnly && sameCellValue(auto[change.col], change.value)) continue;
    liveDirty.set(mapKey, change);
  }

  /** 有没有未保存的改动（格编辑或行操作）—— 离开拦截只关心这一位，不关心条数 */
  const hasDirty = liveDirty.size > 0 || rowDirty;

  // 有脏数据时的离开确认。本应用用的是 <BrowserRouter>（src/App.jsx:29），不是 data router，
  // useBlocker 在非 data router 下会抛错，故用 beforeunload + history.pushState + popstate 拦截等价实现。
  //
  // 浏览器后退键走 popstate，前两条都拦不到：popstate 不经过 pushState，而 SPA 内导航
  // 不触发 beforeunload。光加一个 popstate 监听也没用 —— popstate 触发时历史已经移动，
  // 且 BrowserRouter 自己也在监听 popstate 并按上一个路由渲染，事件里「取消」不掉既成事实。
  // 所以用哨兵条目：dirty 变非空时立刻在当前位置之上压一个「同 URL」条目，用户按后退
  // 先落回这条同 URL 条目（React Router 渲染同一路由 ⇒ 组件不卸载、脏数据还在），
  // 拦截才有得谈。
  //
  // ⚠️ 压哨兵必须用下面保存的 originalPush：pushState 在本 effect 里已被覆写成带 confirm 的
  // 版本，用被覆写的那个会把「压哨兵」变成又一次「有未保存的修改」拦截，取消后又要压哨兵，
  // 形成「取消 → 弹窗 → 取消 → 弹窗」的死循环。历史遍历（back / go）走的是 History 的
  // traverse，不经过 pushState，故确认离开时可以放心用 history.go(-1) 跨过哨兵条目。
  //
  // ⚠️ 哨兵不能无条件压，但去重的判据必须是「**当前条目**是不是哨兵」，**不是「当前 URL 上
  // 有没有过哨兵」**（缺陷 C1，见下）。哨兵在 history.state 里打 __wbSentinel 标记，
  // onSentinel() 读的就是当前位置那条条目的 state；打标记时用展开保留 usr / key / idx / masked。
  // 为什么不能用对象 identity 判：pushState 的 state 走结构化克隆，identity 不可靠，只能比 flag。
  // 为什么多一个键对 React Router 不可见：RR 7.15 只从 history.state 读 masked / usr / key、
  // location 本身实时取 window.location（node_modules/react-router/dist/development/
  // chunk-5KNZJZUH.mjs:129-143）。实测：压哨兵前后 state.usr / state.key / state.idx 不变、
  // Univer 实例未重建（无重渲染、无卸载）。
  //
  // 🔴 C1（哨兵去重错位 → 脏数据静默丢失）：曾经写成「已就位的哨兵 URL === 当前 URL 就不再压」，
  // 把「某处有哨兵」当成了「当前条目就是哨兵」。实测复现（临时 session，只走「放弃修改」、
  // 无写库）：
  //   ① 进入 workbook：len=4，无哨兵
  //   ② 编辑 → dirty：压哨兵，len=5，当前条目就是哨兵
  //   ③ 「放弃修改」：dirty=0，len=5（History API 删不掉哨兵），监听被摘
  //   ④ 干净时按一次后退：无弹窗、URL 不变 —— 但**当前位置退到了哨兵下面那条同 URL 的真实条目**
  //   ⑤ 再次编辑：dirty 非空、effect 确实重跑，可「哨兵 URL === 当前 URL」仍成立 ⇒ 不压新哨兵
  //   ⑥ 后退 + 取消：React Router 在同一次 popstate 派发内就完成卸载（我们的监听器在派发中被
  //      removeEventListener，按 DOM 规范不再被调用）⇒ **连确认弹窗都不弹**，URL 直接变成
  //      /agent/13/budget，编辑中的脏数据静默丢失
  // ⇒「哨兵必须始终紧邻当前条目」是正确性不变量，不是优化项：每轮 dirty 都要重新确认
  // **当前条目**是不是哨兵，而不是「这个 URL 上是否压过哨兵」。
  //
  // ⚠️ 历史里已经有同 URL 哨兵时也不能再压一条：保存 / 放弃修改会把 dirty 清零，清理函数只移除
  // 监听、还原 pushState，**删不掉已经压进历史的那条同 URL 条目**（History API 无删除条目的
  // 能力）。用户再编辑时若又压一条，历史里就有两条连续的同 URL 条目：此时按后退 + 确认，
  // history.go(-1) 只会从最上面那条走到下面那条同 URL 条目（仍是本页），用户确认了却没离开、
  // 也没有任何提示。onSentinel() 恰好也覆盖这一条：当前条目就是上次那条哨兵时不再压 ——
  // 拦截所需的「后退先落回本页」已经满足。只有 cancel 分支要重新压：那条路径是后退截断前向
  // 条目后再压，本身不堆叠。
  //
  // ⚠️ **已知未覆盖**：window.history.replaceState 与 RR 的 navigate(x, { replace: true })
  // 不弹确认（本 effect 只覆写 pushState、只监听 popstate）。当前唯一实例是 App.jsx:22 的
  // <Navigate to="/login" replace />（token 失效，本来也要卸载），今天没有丢数据路径 ——
  // 但这是**已知未覆盖**，不要误以为三条路径全覆盖。
  //
  // 副作用（History API 无删除条目的能力）：dirty 归零后这条同 URL 哨兵条目仍留在会话历史里，
  // 用户下次按后退会先落回本页（URL 不变、看不出反应），要多按一次后退才真正离开。
  // 这里选择保留而不在清理时导航 —— 清理时要判断「当前条目是否就是哨兵」，一旦前一条历史
  // 恰好也是本页就会把用户刚确认的离开又拉回来，风险大于收益。
  useEffect(() => {
    if (!hasDirty) return undefined;
    const MESSAGE = '有未保存的修改，确定离开吗？';
    const originalPush = window.history.pushState;
    /** 本 effect 守卫的 URL；确认离开后靠它判断「是否真的走到了别的页」 */
    const guardedHref = window.location.href;
    /** 哨兵条目的 state 标记 */
    const SENTINEL = '__wbSentinel';
    /** 当前条目是不是哨兵（读当前位置那条条目的 state，不是「这个 URL 上压过哨兵」） */
    const onSentinel = () => window.history.state?.[SENTINEL] === true;
    const pushSentinel = () => {
      // 展开当前 state，保留 usr / key / idx / masked：RR 只读这几个键，丢了它会认为 location 变了
      // （chunk-5KNZJZUH.mjs:130-137）；多出来的 SENTINEL 对 RR 不可见。
      originalPush.call(window.history,
        { ...(window.history.state || {}), [SENTINEL]: true }, '', window.location.href);
    };

    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);

    window.history.pushState = function guarded(...args) {
      if (window.confirm(MESSAGE)) return originalPush.apply(this, args);
      return undefined;
    };

    if (!onSentinel()) pushSentinel();

    // leaving = 0 表示没在离开流程，> 0 表示已确认离开、正在跨过哨兵条目（值是已后退的步数）。
    // 确认后 history.go(-1) 会再触发一次 popstate：落回的仍是本页 URL ⇒ 跨过的是又一条同 URL
    // 哨兵（历史里残留的），继续后退，直到 URL 变化才算真离开。
    // 终止性：每次继续后退都让 leaving 自增并消费一条历史条目，历史条目有限，且这里还有
    // MAX_STEPS 上限兜底 —— 绝不写无界循环。
    const MAX_STEPS = 5;
    let leaving = 0;
    const onPopState = () => {
      if (leaving) {
        if (window.location.href === guardedHref && leaving < MAX_STEPS) {
          leaving += 1;
          window.history.go(-1);
          return;
        }
        leaving = 0;
        // 已跨过哨兵（URL 变了）或到达 MAX_STEPS，离开流程结束。
        // 不再需要维护「哨兵就位」状态：下一轮是否压哨兵由 onSentinel() 读当前条目决定。
        return;
      }
      if (window.confirm(MESSAGE)) {
        leaving = 1;
        window.history.go(-1);
      } else {
        pushSentinel();
      }
    };
    window.addEventListener('popstate', onPopState);

    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload);
      window.removeEventListener('popstate', onPopState);
      window.history.pushState = originalPush;
    };
  }, [hasDirty]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !snapshot) return undefined;

    let cancelled = false;
    let disposables = [];
    try {
      /**
       * 必须传深拷贝：Univer 只做浅合并、且直接持有传入的 cellData 引用
       * （@univerjs/core Workbook 构造器 `commonExtend` → `_parseWorksheetSnapshots`
       * 把 `sheets[id]` 原对象交给 Worksheet → `new ObjectMatrix(cellData)`，
       * 而 `ObjectMatrix._setOriginValue` 是 `this._matrix = matrix`），
       * 用户编辑会就地改写这个对象。若直接把 React state 里的 snapshot 交出去，
       * state 会被污染，「放弃修改」按 renderKey 重建时又拿到编辑值（网格不还原）。
       * 传拷贝后 state 恒为服务端原值，保存 / 放弃 / 换 session 三条路径都走这里。
       *
       * structuredClone 不可用时（老内核 webview / iframe，Chrome < 98）退回 JSON 往返：
       * Vite 的 target 只降级语法、不注入运行时 API 的 polyfill，仓库里也没有 browserslist /
       * @vitejs/plugin-legacy，故不能假设 structuredClone 一定存在。前提是快照就是
       * GET /preview 的纯 JSON（无 Date / Map / 循环引用），JSON 往返逐字段等价。
       */
      const clone = typeof structuredClone === 'function'
        ? structuredClone
        : (o) => JSON.parse(JSON.stringify(o));
      const { univer, univerAPI } = createUniverInstance(el, clone(snapshot));
      if (cancelled) {
        disposeUniver(univer);
        return undefined;
      }
      univerRef.current = univer;
      univerAPIRef.current = univerAPI;

      // 切回重建前用户所在的表（快照里没有该表 id 时保持默认，不报错）。
      // 首次挂载时 ref 为空，此时把快照的默认活动表记下来。
      const keepSheet = activeSheetIdRef.current
        ? univerAPI.getActiveWorkbook?.()?.getSheetBySheetId?.(activeSheetIdRef.current)
        : null;
      if (keepSheet?.activate) {
        keepSheet.activate();
      } else {
        activeSheetIdRef.current =
          univerAPI.getActiveWorkbook?.()?.getActiveSheet?.()?.getSheetId?.() || null;
      }

      applyReadOnlyHints(univerAPI, snapshot, editable, coordMap);

      // 只读底纹是命令画的、会进撤销栈（实测每次重建 20 条）⇒ 画完清栈，
      // 让静止状态下撤销键是灰的。必须在画完底纹之后、用户操作之前。
      clearUndoRedo(univer, univerAPI);

      const sheetIdToName = new Map(
        Object.entries(snapshot.sheets || {}).map(([id, s]) => [id, s?.name])
      );

      /** 现读当前选区（活动表名 + 主格行号，1 基）。读不到就给 null，绝不猜行号。 */
      const readSelection = () => {
        const wb = univerAPI.getActiveWorkbook?.();
        const ws = wb?.getActiveSheet?.();
        const sheetName = ws?.getSheetName?.() || null;
        const cell = ws?.getSelection?.()?.getCurrentCell?.() || null;
        const row = Number.isInteger(cell?.actualRow) ? cell.actualRow + 1 : null;
        // 选区移动非常频繁：值没变就返回原对象，React 会跳过这次重渲染
        setSelection((prev) => (
          prev.sheetName === sheetName && prev.row === row ? prev : { sheetName, row }
        ));
      };

      /**
       * 延后一拍再读选区。
       *
       * 为什么需要它：切表与首次挂载这两处，**同步**读会拿到 null —— 实测
       * `ActiveSheetChanged` 派发期间 `getSelection().getCurrentCell()` 与
       * `getActiveRange()` 都是 null（用 `params.activeSheet` 直读也一样），
       * 下一拍才恢复成新表的选区（默认 A1）。不延后就会表现为"切表后选中行未知"。
       *
       * 卸载守卫复用 effect 作用域里已有的 `cancelled`，不新增状态。
       */
      const readSelectionDeferred = () => {
        setTimeout(() => { if (!cancelled) readSelection(); }, 0);
      };

      /**
       * 某格在服务端快照里的原值（cellData 没有 v 键视为空）。
       */
      const originalValueOf = (sheetName, row0, col0) => {
        const sheetCfg = Object.values(snapshot.sheets || {})
          .find((s) => s?.name === sheetName);
        const cell = sheetCfg?.cellData?.[row0]?.[col0];
        return cell && 'v' in cell ? cell.v : undefined;
      };

      const handler = (record) => (event) => {
        const isMutation = event.id === MUT_SET_RANGE_VALUES;
        if (!record) {
          if (event.id !== CMD_SET_RANGE_VALUES && event.id !== CMD_CLEAR_CONTENT) return;
        } else if (!isMutation && event.id !== CMD_SET_RANGE_VALUES && event.id !== CMD_CLEAR_CONTENT) {
          return;
        }

        const sheetName = sheetNameOf(event.params, univerAPI, editable, sheetIdToName);
        // mutation 的 cellValue 直接带坐标与值；命令参数可能只有 range，再退到当前选区
        let cells = matrixCells(event.params?.cellValue);
        if (!cells.length) cells = cellsOfCommand(event.params);
        if (!cells.length) cells = activeCells(activeRange(univerAPI));
        if (!sheetName || !cells.length) return;

        if (!record) {
          // 保存期间禁用编辑
          if (savingRef.current) {
            event.cancel = true;
            return;
          }
          // 内部写入窗口（`insertAfterSelected` 开的）：本地插行要在只读列上预填
          // 序号与合计公式 —— 那**不是**用户编辑，放行。窗口只在这一次同步命令链里开。
          if (internalWriteRef.current) return;
          // 判据优先按**行 key**（行号在本地插行后会整体漂移，白名单是按加载时的行号索引的）；
          // 还没有行 key（极早期命令 / 行序尚未初始化）时回退到按行号判。
          const bad = cells.find((c) => {
            const rowKey = lineKeysRef.current[sheetName]?.[c.row] ?? null;
            return rowKey
              ? !isEditableByKey(editableLookupRef.current[sheetName], rowKey, colLetter(c.col))
              : !isEditable(editable, sheetName, c.row, c.col);
          });
          if (!bad) return;
          event.cancel = true;
          message.warning(`「${sheetName}」第 ${bad.row + 1} 行 ${colLetter(bad.col)} 列是只读区域，不可编辑`);
          return;
        }

        // 只记白名单内的格；值取单元格的值（mutation 的 v / getValue），不是显示串
        const fSheet = univerAPI.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
        const entries = [];
        for (const c of cells) {
          const rowKey = lineKeysRef.current[sheetName]?.[c.row] ?? null;
          const writable = rowKey
            ? isEditableByKey(editableLookupRef.current[sheetName], rowKey, colLetter(c.col))
            : isEditable(editable, sheetName, c.row, c.col);
          if (!writable) continue;
          let value = c.value;
          if (!c.hasValue) {
            const cellRange = fSheet?.getRange?.(c.row, c.col);
            if (!cellRange || typeof cellRange.getValue !== 'function') continue;
            value = cellRange.getValue();
          }
          // 记账键按**行身份**（key）：行号在本地插行后会整体漂移，按行号记账会让
          // "同一行同一列"在插行前后变成两笔改动（旧那笔永远删不掉）。`row` 仍然留着
          // —— 它与服务端快照的原值比对（见下面 setDirty）按的是加载那一刻的网格坐标。
          entries.push([
            `${sheetName}!${rowKey ?? `r:${c.row}`}:${c.col}`,
            { sheet: sheetName, key: rowKey, row: c.row + 1, col: colLetter(c.col), value },
          ]);
        }
        if (!entries.length) return;
        /**
         * 落值时与**服务端快照的原值**比对：等于原值就从 dirty 剔除，否则记录。
         *
         * 不能只无脑 set：工具栏撤销/重做（univer.command.undo/redo，@univerjs/core
         * index.js:18414-18415）**不派发 CommandExecuted**（实测事件序列里只有它的
         * 逆写入 mutation），所以撤销会把"原值"当新改动记进 dirty——值已还原但脏
         * 计数不减、还多存一笔待保存的原值，用户看就是"撤销没效果"。按原值比对后，
         * 撤销（写回原值→剔除）、重做（写回新值→记录）、手改回原值三条路径自然正确。
         */
        setDirty((prev) => {
          const next = new Map(prev);
          for (const [key, change] of entries) {
            /**
             * 本地新行在服务端**没有**对应记录 ⇒ 它的"原值"只能是空，**不能**拿
             * 加载那一刻的网格坐标去快照里查（那是被插行挤下去的另一行的值）。
             *
             * 实测（本 Task 的 e2e 探针）：插行时 Univer 会把新行整段抹白
             * （A..K 一条 `set-range-values`，值全 null），落在白名单列 B..G 上的
             * 6 格会被记成脏数据：新行本身一个值都没填，却凭空多出 6 笔改动。更要命
             * 的是数值列（E 数量 / F 熟练工日 / G 非熟练工日）拿到 null 会被服务端判
             * `invalid_value` ⇒ **插一行就保存必然 400**（实测：3 处 invalid_value）。
             */
            const orig = isNewRowKey(change.key)
              ? undefined
              : originalValueOf(change.sheet, change.row - 1, colIndexOf(change.col));
            const same = change.value === orig
              || (change.value == null && orig == null);
            if (same) next.delete(key);
            else next.set(key, change);
          }
          return next;
        });
      };

      // 这里有两类选区信号（手势类 / 命令类），任一条失效都不会让另一些路径跟着失效。
      disposables = [
        univerAPI.addEvent(univerAPI.Event.BeforeCommandExecute, handler(false)),
        univerAPI.addEvent(univerAPI.Event.CommandExecuted, handler(true)),
        univerAPI.addEvent(univerAPI.Event.ActiveSheetChanged, (params) => {
          const id = params?.activeSheet?.getSheetId?.();
          if (typeof id === 'string') activeSheetIdRef.current = id;
          // 切表**不**触发 onSelectionChange（T0 实测），这里补一次，
          // 否则操作条会一直停留在上一张表的选中行上。
          //（延后一拍的原因见 readSelectionDeferred）
          readSelectionDeferred();
        }),
        // 选区变化订阅挂在 FWorkbook 上（不是 FWorksheet），实际是 selectionMoveEnd$。
        // 用可选链保护：拿不到就不订阅，操作条退化为"选中行未知"（按钮禁用），不报错。
        univerAPI.getActiveWorkbook?.()?.onSelectionChange?.(() => readSelection()),
        // 追加的选区刷新信号：命令 `sheet.operation.set-selections` 在**程序化**
        // `FRange.activate()` 与真实鼠标点击时都会派发，而 `onSelectionChange`（底层
        // selectionMoveEnd$）只响应带 `type=2 (MOVE_END)` 的 `setSelections`（用户手势
        // 走这条）；程序化 `FWorkbook.setActiveRange` 调 `syncExecuteCommand` 时不传
        // `type` ⇒ 落 `ONLY_SET`(3)，只推 `_selectionSet$`、不推 `moveEnd`，故不刷新
        // （Task 3 的对照实验也证伪了 T0 的"程序化 activate 会触发"）。
        // 没有它时，E2E 用 facade 设选区后操作条不会刷新。
        // 仍延后一拍：与切表 / 首帧路径同构（实测此处同步读已能拿到新选区）。
        univerAPI.addEvent(univerAPI.Event.CommandExecuted, (event) => {
          if (event?.id === CMD_SET_SELECTIONS) readSelectionDeferred();
        }),
        /**
         * 行 mutation 对账：**唯一**更新本地行序的地方。用户点按钮、Ctrl+Z/Ctrl+Y、
         * 以及"保存后服务端重建"以外的所有行增删都走这一条路径。
         *
         * 为什么监听 mutation 而不是命令：撤销/重做**不派发** CommandExecuted 的**命令**
         * 事件（上面 handler 的注释里有记录），但逆 mutation 会以 mutation id 出现在同一
         * 事件流里 ⇒ 一条对账逻辑同时覆盖用户操作与撤销/重做，不需要两套代码。
         *
         * 撤销判据（源码 + 实测双证）：mutation 参数里的 `trigger` 是**发起它的命令 id**
         * （`@univerjs/core` 的 `CommandService.syncExecuteCommand` 给 MUTATION 型命令注入
         * `params.trigger = 执行栈上最近的那条 COMMAND`，core/lib/es/index.js:3755-3762）。
         * 实测（Task 4 临时探针：删一行再撤销）事件序列：
         *   {id: sheet.mutation.remove-rows, trigger: 'sheet.command.remove-row-by-range'} ← 我们发的删除
         *   {id: sheet.mutation.insert-row,  trigger: 'univer.command.undo'}               ← 撤销插回这一行
         * （同序列里 `sheet.command.*` 那类 COMMAND 事件的 trigger 是 null —— 注入只作用于
         * MUTATION 型命令，所以只按行 mutation 的 id 过滤即可。）
         * 取不到 trigger 时（更老的 Univer / 未覆盖路径）回落到"这条插入不是我们请求的"
         * —— 只有撤销"删除"才会插入一条非请求行。
         */
        univerAPI.addEvent(univerAPI.Event.CommandExecuted, (event) => {
          const id = event?.id;
          if (id !== ROW_MUTATION_IDS.INSERT && id !== ROW_MUTATION_IDS.REMOVE
            && id !== ROW_MUTATION_IDS.MOVE) return;
          const sheetName = sheetNameOf(event.params, univerAPI, editable, sheetIdToName);
          if (!sheetName) return;

          const range = rowRangeOf(event.params);
          const pending = pendingRef.current;
          const trigger = event.params?.trigger;
          const undoDriven = trigger === 'univer.command.undo'
            || (trigger === undefined && pending?.kind !== 'insert');
          const arr = reconcileRowMutation({
            mutationId: id,
            params: event.params,
            keys: lineKeysRef.current[sheetName] || [],
            pendingOp: pending,
            makeNewKey: nextNewRowKey,
          });
          pendingRef.current = null; // pendingOp 只对账一次，避免污染后续变更
          if (!arr) return;
          let keys = arr.keys;

          if (id === ROW_MUTATION_IDS.INSERT && undoDriven) {
            // 撤销一次"删除行"时 Univer 插回的是一行**空行**：把原行身份（key）还原回
            // 该位置，否则这一行会被当成新增行（保存时它不在 baseline 里 ⇒ 服务端按
            // "删除 + 新增"处理 ⇒ 数据完整性问题）。
            // 同 index 有多条记录时取**最后**一条（删除栈按 LIFO 消费）；条目**不弹出**，
            // 这样"删 → 撤销 → 重做 → 再撤销"仍是同一身份（重做会重新派发 remove）。
            const stack = removedRef.current.get(sheetName) || [];
            const hit = [...stack].reverse().find((x) => x.index === range?.startRow);
            if (hit) {
              keys = keys.slice();
              keys[hit.index] = hit.key;
            }
          }

          lineKeysRef.current = { ...lineKeysRef.current, [sheetName]: keys };
          setLineKeys((prev) => ({ ...prev, [sheetName]: keys }));
        }),
      ].filter(Boolean);

      // 初始状态也要有值，否则用户不改选区就点按钮时，操作条会以为自己没有选中行。
      //（延后一拍的原因见 readSelectionDeferred）
      // 注：无需 eslint-disable react-hooks/set-state-in-effect（经函数间接调用 setState 不报该规则；加了反被报 Unused eslint-disable directive）。
      readSelectionDeferred();
    } catch (e) {
      console.error('[BudgetWorkbook] Univer 初始化失败:', e);
      // createUniverInstance 同步抛错，需同步把失败反映到 UI
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setError(`渲染失败: ${e.message}`);
    }

    return () => {
      cancelled = true;
      for (const d of disposables) d?.dispose?.();
      disposeUniver(univerRef.current);
      univerRef.current = null;
      univerAPIRef.current = null;
    };
  }, [snapshot, editable, coordMap, renderKey]);

  /**
   * 保存按钮上的计数：格改动 + 行操作（插 / 删 / 位移），见上面 rowOpCount。
   * 格改动只数**还活着的**（孤儿条目不算，理由见 `liveDirty`）。
   *
   * ⚠️ 调序留下的那 12 格里，**仍活着**的那些按"1 处调序"计（`swapGroupsRef`）：它们
   * 是同一动作的实现细节，逐格计数会让"改一格 + 挪一行"显示成（13）。载荷不受影响 ——
   * 这些格该发还是要发（见 `handleMoveRow` 的说明）。
   * 一次调序被撤销后，它的格子会被采集器按"写回原值"清掉 ⇒ 这一组自然不再计数。
   */
  const swapAliveKeys = new Set();
  let swapOpCount = 0;
  for (const g of swapGroups) {
    const alive = g.keys.filter((k) => liveDirty.has(k));
    if (!alive.length) continue;
    swapOpCount += 1;
    alive.forEach((k) => swapAliveKeys.add(k));
  }
  const cellChangeCount = liveDirty.size - swapAliveKeys.size;
  const dirtyCount = cellChangeCount + swapOpCount
    + rowOpCount.inserted + rowOpCount.deleted + rowOpCount.moved;

  /**
   * 把「有没有未保存的编辑」告诉外层。
   *
   * 右侧对话改了预算时，外层据此决定：没在编辑 → 直接自动刷新；
   * 正在填格子 → 只亮「预算有更新」标签，等用户自己点，避免把没保存的改动冲掉。
   */
  useEffect(() => {
    onDirtyChange?.(dirtyCount > 0);
  }, [dirtyCount, onDirtyChange]);

  /**
   * 把服务端返回的新快照整体替换到本地状态（保存成功后）。
   *
   * ⚠️ 刻意**不含** `setSelection`：保存不会移动行 ⇒ "行号 ↔ 行 key"映射不变，
   * 清空选区只会带来一帧无谓的禁用闪烁。
   */
  const applyServerSnapshot = (data) => {
    setDirty(new Map());
    if (data.snapshot) setSnapshot(data.snapshot);
    setEditable(data.editable || {});
    setCoordMap(data.coord_map || {});
    // 行序也要跟着换一份：服务端重建后的行号与 record_id 关系可能已变（行操作落库后），
    // 旧的行序台账（含本地新行的 n: key）在这里全部作废。
    rebuildLocalModel(data.coord_map || {}, data.editable || {});
  };

  /**
   * 新行 / 预填行的解析键 —— **保存那一刻从网格现读**，而不是插入时记下来：
   * 用户在插入之后可能改过定额编号 / 集成内容，记的那份会过期。
   * 列位约定（与生成器一致）：表三甲/表三丙 定额编号 = B 列；细表 工作内容 = D、属性 = E。
   *
   * 本地新行（`n:`）恒要解析键；**预填显示行（`p:`）只在整批物化时**才要 ——
   * 服务端对细表提交的新行强制要 `work_item`（否则 400 `missing_work_item`），
   * 而 `buildSheetPayload` 会把物化批次里的 `p:` 行一并当作新行提交，所以这里必须
   * 同样补上它们的解析键，否则"碰一下整批物化"走不通。
   *
   * 🔴 网格里 D 列为空（没选集成内容）的预填行**照发**：不在这里静默丢行 ——
   * 服务端会用 `missing_work_item` 明确拒掉，用户在网格里补上就能重存。
   * 主材 / 设备没有解析键（服务端对这两张表的新行不做解析）。
   *
   * @param {string} sheetName
   * @param {string[]} keys 该表当前行序（已滤掉空槽）
   * @param {boolean} materializePrefill 该表预填行是否整批物化（`prefillMaterialize` 的结果）
   * @returns {object} 行 key → 服务端要的解析键（表三甲/三丙 `{quota_no}`；细表 `{work_item, attr}`）
   */
  const parseKeysOf = (sheetName, keys, materializePrefill) => {
    const ws = univerAPIRef.current?.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
    const out = {};
    if (!ws) return out;
    const arr = lineKeys[sheetName] || [];
    keys.forEach((key) => {
      const wantsKey = isNewRowKey(key) || (materializePrefill && isPrefillKey(key));
      if (!wantsKey) return;
      const row0 = arr.indexOf(key);
      if (row0 < 0) return;
      // getRange(row, col, numRows, numCols) 的多参签名是"数量"语义（helpers.activate_row 的注释里有 T0 实测）
      const read = (col) => ws.getRange(row0, col, 1, 1).getValue();
      if (QUOTA_SHEETS.includes(sheetName)) out[key] = { quota_no: String(read(1) ?? '') };
      else if (sheetName === '集成工作量细表') {
        out[key] = { work_item: String(read(3) ?? ''), attr: String(read(4) ?? '') };
      }
    });
    return out;
  };

  /**
   * 保存：把每张**动过的**表的「最终行序 + 每行改过的字段」按行提交（新契约见
   * `lib/api/preview.js` 的 `savePreview`）。
   *
   * 两条硬约束：
   *   - 未动的表整个不进载荷（`sheetNeedsSubmit`）—— 服务端是"提交的行清单即最终行序"，
   *     把没动过的表也塞进去 = 让服务端白重建一遍。
   *   - 失败时**不动任何本地状态**：脏数据、行序、撤销栈全部保留，用户可以直接改完重试
   *     （唯一的例外是 `savingRef` 的解除，见 finally）。
   */
  const handleSave = async () => {
    if (!hasDirty || savingRef.current) return;
    const sheets = {};
    for (const sheetName of Object.keys(lineKeys)) {
      const base = coordMap?.[sheetName] ? baselineRows(coordMap, sheetName).map((r) => r.key) : [];
      const keys = (lineKeys[sheetName] || []).filter(Boolean);
      const dirtyByKey = new Map();
      for (const change of liveDirty.values()) {
        if (change.sheet !== sheetName) continue;
        if (!change.key) continue;
        const bucket = dirtyByKey.get(change.key) || {};
        bucket[change.col] = change.value;
        dirtyByKey.set(change.key, bucket);
      }
      if (!sheetNeedsSubmit({ baselineKeys: base, keys, dirtyByKey })) continue;
      sheets[sheetName] = buildSheetPayload({
        sheetName,
        baselineKeys: base,
        keys,
        dirtyByKey,
        // 预填行整批物化时也要给它们解析键（见 parseKeysOf 的 docstring）
        parseKeysByKey: parseKeysOf(sheetName, keys, prefillMaterialize(base, keys, dirtyByKey)),
      });
    }
    if (!Object.keys(sheets).length) return;
    savingRef.current = true;
    setSaving(true);
    try {
      const data = await savePreview(sessionId, sheets);
      // 用响应里的新快照整体替换（不做局部合并，避免与重建结果不一致）
      applyServerSnapshot(data);
      message.success(
        `已保存：新增 ${rowOpCount.inserted} 行、删除 ${rowOpCount.deleted} 行、修改 ${liveDirty.size} 处`);
    } catch (e) {
      // 🔴 失败时不动本地状态：脏数据 / 行序 / 撤销栈一律保留
      message.error(parseSaveError(e));
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };

  /**
   * 下载预算表 xlsx（GET /agent/sessions/{id}/download，服务端从 DB 实时生成）。
   *
   * 这就是"另存为"的正确实现：Univer OSS 版没有导出能力（pro 的 exchange-client
   * 需要商业 license，setup.js 刻意没注册），SheetJS 前端导出会丢公式/样式。
   * ⚠️ 服务端只认 **已保存** 的数据 —— 有脏数据时必须先拦截（与行操作同一判据），
   * 否则用户会把"不含自己未保存编辑"的文件当成最新版带走。
   */
  const handleDownload = async () => {
    if (savingRef.current) return;
    if (hasDirty) {
      message.warning('有未保存的修改，请先保存或放弃后再下载');
      return;
    }
    try {
      const res = await api.get(`/agent/sessions/${sessionId}/download`, {
        responseType: 'blob',
        timeout: 120000,
      });
      // Content-Disposition: attachment; filename*=UTF-8''预算表.xlsx
      const cd = res.headers?.['content-disposition'] || '';
      const m = cd.match(/filename\*=UTF-8''([^;]+)/);
      const name = m ? decodeURIComponent(m[1]) : '预算表.xlsx';
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      message.error(e?.response?.status === 404 ? '预算文件未找到，请先生成' : '下载失败，请稍后重试');
    }
  };

  /**
   * 当前选中行在本地行序里的 0 基下标 + 行 key；拿不到（没选 / 选中表头 / 合计行 /
   * 空白行）返回 null。
   *
   * 这是行操作唯一的"选中行"判据 —— **不再**查 `coord_map`：本地插行后行号会漂移，
   * 按行号查 record_id 会取到相邻行（数据丢失级）。
   */
  const selectedRowRef = () => {
    const sheetName = selection.sheetName;
    if (!sheetName || !Number.isInteger(selection.row)) return null;
    const row0 = selection.row - 1;
    const key = (lineKeys[sheetName] || [])[row0] || null;
    return key ? { sheetName, row0, key } : null;
  };

  /** 当前选中行的行 key（工具栏与行操作函数共用同一判据；null = 不是可操作行） */
  const selectedKey = selectedRowRef()?.key || null;

  /**
   * 在**当前选中行之后**本地插一行（只发 Univer 命令，不写库、不发请求）。
   *
   * 行身份（key）不在这里登记进状态：`insertLocalRow` 把 `newKey` 作为 pendingOp 交给
   * 对账，对账在 mutation 到达时注入 ⇒ 这里再登记一次就是双计（会多出空槽位）。
   *
   * 撤销语义：一次插入是「插空行」+「往新行写带出值」两条命令，必须收敛成**一条**撤销
   * 记录（用户按一次 Ctrl+Z 就要整行消失）；收敛方式见 `withSingleUndoStep` 的 docstring
   * （**不是** `withBatchedUndo`：批处理的追加顺序会把锚点下一行的内容写空）。
   */
  const insertAfterSelected = (valuesByCol) => {
    const hit = selectedRowRef();
    if (!hit || savingRef.current) return false;
    const lookup = editableLookup[hit.sheetName] || { colsForNewRow: [] };
    const newKey = nextNewRowKey();
    // 内部写入窗口：新行要在**只读列**（合计公式列、序号列）上预填，而只读拦截是
    // 命令级的（一格越权整条命令被 cancel）⇒ 这里临时放行我们自己的写入，写完即关。
    internalWriteRef.current = true;
    // 记下"这一行是我们带出来的值"（key → {列: 值}）：计数与载荷都要把它当**显示用**，
    // 不算用户改动（见 liveDirty）—— 否则插一行会白跳出 6 笔"修改"，而且这些列的真值
    // 本来就在服务端（保存时按解析键重新带出）。
    setAutoFilled((prev) => new Map(prev).set(newKey, { ...valuesByCol }));
    try {
      withSingleUndoStep(univerRef.current, univerAPIRef.current, () => insertLocalRow({
        univerAPI: univerAPIRef.current,
        sheetName: hit.sheetName,
        afterRow0: hit.row0,
        valuesByCol,
        editableCols: lookup.colsForNewRow || [],
        newKey,
        onPending: (info) => { pendingRef.current = info; },
      }));
    } finally {
      internalWriteRef.current = false;
    }
    return true;
  };

  /**
   * 本地删除选中行。
   *
   * 删除栈在**这里**登记（而不是等对账到达）：撤销一次删除时 Univer 插回的是一行**空行**，
   * 只有知道"这个位置原来是谁"，对账才能把原行身份还原回去 —— 否则这一行会被当成新增行，
   * 保存时变成"新增 + 删除"（数据完整性问题）。
   */
  const handleDeleteRow = () => {
    const hit = selectedRowRef();
    if (!hit || savingRef.current) return;
    const stack = removedRef.current.get(hit.sheetName) || [];
    stack.push({ index: hit.row0, key: hit.key });
    removedRef.current.set(hit.sheetName, stack);
    deleteLocalRow({
      univerAPI: univerAPIRef.current,
      sheetName: hit.sheetName,
      row0: hit.row0,
      key: hit.key,
      onPending: (info) => { pendingRef.current = info; },
    });
    // 行被删掉后整表上移一格，"行号 ↔ 行 key"立刻失效 ⇒ 清空选区
    //（否则下一次操作会按旧行号取到相邻行的 key）。下一次 set-selections 会重新读出。
    setSelection({ sheetName: null, row: null });
  };

  /**
   * 本地上移 / 下移（交换相邻两行）。
   *
   * ⚠️ 这条路径**不经过**行 mutation 对账：交换的是**可编辑列的值**，行数不变、
   * 行身份不动（实测 `moveRows` 是 no-op，见 rowCommands 的 T0-5 记录），所以
   * `lineKeys` 直接在这里交换；两次写入由 `swapLocalRows` 内部合成一条撤销记录。
   */
  const handleMoveRow = (direction) => {
    const hit = selectedRowRef();
    if (!hit || savingRef.current) return;
    const arr = lineKeys[hit.sheetName] || [];
    const target = direction === 'up' ? hit.row0 - 1 : hit.row0 + 1;
    if (!arr[target]) return;   // 越界 / 相邻行不存在：按钮本该是灰的
    const lookup = editableLookup[hit.sheetName] || {};
    const lo = direction === 'up' ? target : hit.row0;   // 参与交换的两行 = lo / lo+1
    const cols = lookup.colsByKey?.get(hit.key) || lookup.colsForNewRow || [];

    /**
     * 调序**只表达一次**：交换两行的可编辑列值，**不动行序**（`lineKeys` 不变）。
     *
     * 为什么不动行序（曾经动过、是错的）：行序变更与服务端按提交顺序重排 record 是同一件事；
     * 若既换值又换序，Ctrl+Z 只会回滚"换值"这一半（值写入有逆命令，行序变更没有逆 mutation），
     * 于是撤销后行号与身份错位 —— 脏数据会按**位置**把用户的编辑记到**相邻行**的头上，
     * 保存时写错行（实测到过：改一格 + 下移 + 撤销 ⇒ 计数回到 12 且归属错乱）。
     * 只换值则与网格所见完全一致（序号列 A 本就不该动），撤销/重做天然自洽。
     *
     * 代价：一次交换会写入 12 格（2 行 × 6 个可编辑列），脏数据采集器如实记 12 笔 ——
     * 计数上把它们归成"1 处调序"（见 `swapGroupsRef` 的用法），但**载荷里照发这 12 格**：
     * 它们就是"这次调序"在保存契约里的真实表达。
     */
    swapLocalRows({
      univer: univerRef.current,
      univerAPI: univerAPIRef.current,
      sheetName: hit.sheetName,
      row0: lo,
      editableCols: cols,
    });

    // 记下这次交换写入的 12 个 map 键（`sheet!行key:列`）—— 计数时把它们算作"1 处调序"，
    // 而不是 12 处字段改动；载荷不受影响（这些条目该发还是要发）。
    const colsIdx = cols.map((c) => colIndexOf(c));
    const group = [];
    for (const row of [lo, lo + 1]) {
      const rowKey = arr[row];
      if (!rowKey) continue;
      for (const col of colsIdx) group.push(`${hit.sheetName}!${rowKey}:${col}`);
    }
    setSwapGroups((prev) => [...prev, { sheetName: hit.sheetName, keys: group }]);

    // 选中行跟着"被移动的那一行"走（下移后它在 lo+1，上移后它在 lo）
    const movedTo = hit.row0 === lo ? lo + 1 : lo;
    setSelection({ sheetName: hit.sheetName, row: movedTo + 1 });
  };

  /**
   * 「添加」入口：按活动表分流。
   *   表三甲 / 表三丙        → 定额检索对话框
   *   集成工作量细表          → 集成内容 + 属性对话框
   *   表四主材 / 表四设备     → 直接本地插行（主材带上当前供货类型；设备大类由服务端推断）
   */
  const handleAdd = () => {
    const sheet = selection.sheetName;
    if (QUOTA_SHEETS.includes(sheet) || sheet === '集成工作量细表') {
      setPickerOpen(true);
      return;
    }
    if (sheet === '表四主材') insertAfterSelected({ J: supplyType });
    else if (sheet === '表四设备') insertAfterSelected({});
  };

  /**
   * 对话框里选定后本地插一行（插在**打开对话框时**选中的那一行之后）。
   *
   * 写两类列：
   *   ① **解析键 / 用户输入**：定额编号 B（表三甲/三丙）、工作内容 D + 属性 E（细表）
   *      —— 保存时必须提交，服务端按它们解析；
   *   ② **带出值**：名称 C、单位 D/F、工日 F/G、单位工日 H —— 让用户**当场看到完整一行**
   *      （否则只有一行编号，像空壳）。它们由挑选器把服务端给的字段带回来，前端**不自己算**。
   *
   * ⚠️ ② 类不能进载荷：保存契约里 `cells` 的优先级**高于**服务端解析值
   *（`preview_helpers.build_sheet_rows`："解析结果先写、cells 后覆盖"）⇒ 前端那份会盖掉真值。
   * 由 `DISPLAY_ONLY_COLS` + `autoFilledRef` 挡掉：只要用户**没改动**这格，就不计入脏数据
   *（既不算「保存修改（N）」，也不进载荷）；改了则照常提交。
   *
   * 依赖 Modal 的遮罩与焦点圈禁：对话框打开期间用户改不了网格选区，
   * 故"确定那一刻"的 selection 与"打开那一刻"必然一致。
   */
  const handlePickQuota = (extra) => {
    const sheet = selection.sheetName;
    // 列位与 writer 的常量一致（表三甲 TABLE_3A_COLS / 表三丙 TABLE_3C_COLS /
    // 细表 WORKLOAD_COLS）；带出的值只用于**当场显示**，保存时服务端按解析键重新带出。
    if (sheet === '表三甲') {
      insertAfterSelected({
        B: extra.quota_no,
        C: extra.quota_name || '',
        D: extra.unit || '',
        E: 0,
        F: extra.skilled_days ?? 0,
        G: extra.unskilled_days ?? 0,
      });
    } else if (sheet === '表三丙') {
      // 表三丙的可编辑列里没有工日：工日在 F/G/H 三列是**仪表明细**
      // （machine_name / machine_qty_per_unit / machine_unit_price），由用户或编辑器维护
      insertAfterSelected({ B: extra.quota_no, C: extra.quota_name || '', D: extra.unit || '', E: 0 });
    } else if (sheet === '集成工作量细表') {
      insertAfterSelected({
        D: extra.work_item,
        E: extra.attr || '',
        F: extra.unit || '',
        G: 0,
        H: extra.unit_days ?? 0,
      });
    }
    setPickerOpen(false);
  };

  const handleDiscard = () => {
    setDirty(new Map());
    // 行序也要回到当前快照的基线（本地新行 / 删行 / 调序全部作废）
    rebuildLocalModel(coordMap || {}, editable || {});
    setRenderKey((k) => k + 1);
  };

  if (error) {
    return <Alert type="error" showIcon message={error} />;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', width: '100%', height: '100%' }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingBottom: 8 }}>
        <Space size={12} wrap>
          <Button
            type="primary"
            size="small"
            loading={saving}
            disabled={saving || dirtyCount === 0}
            onClick={handleSave}
          >
            保存修改（{dirtyCount}）
          </Button>
          <Button size="small" disabled={saving || dirtyCount === 0} onClick={handleDiscard}>
            放弃修改
          </Button>
          <Button size="small" icon={<DownloadOutlined />} disabled={saving} onClick={handleDownload}>
            下载 xlsx
          </Button>
          <Text type="secondary" style={{ fontSize: 12 }}>
            灰色底纹为只读区域（公式列 / 序号列等），不可编辑
          </Text>
        </Space>
        <PreviewRowToolbar
          sheetName={selection.sheetName}
          selectedRow={selection.row}
          selectedKey={selectedKey}
          lineKeys={lineKeys}
          saving={saving}
          supplyType={supplyType}
          onSupplyTypeChange={setSupplyType}
          onDelete={handleDeleteRow}
          onMove={handleMoveRow}
          onAdd={handleAdd}
        />
        {QUOTA_SHEETS.includes(selection.sheetName) && (
          <QuotaPickerModal
            open={pickerOpen}
            budgetType={selection.sheetName === '表三丙' ? 'instrument' : 'construction'}
            submitting={saving}
            onCancel={() => setPickerOpen(false)}
            onPick={handlePickQuota}
          />
        )}
        {selection.sheetName === '集成工作量细表' && (
          <WorkItemPickerModal
            open={pickerOpen}
            submitting={saving}
            onCancel={() => setPickerOpen(false)}
            onPick={handlePickQuota}
          />
        )}
      </div>
      <div style={{ position: 'relative', flex: 1, minHeight: 400 }}>
        {loading && (
          <div style={{
            position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column',
            alignItems: 'center', justifyContent: 'center', zIndex: 10, background: 'rgba(255,255,255,.7)',
          }}>
            <Spin size="large" />
            <div style={{ marginTop: 12, color: '#666' }}>正在生成预算表快照...</div>
          </div>
        )}
        <div
          ref={containerRef}
          style={{ width: '100%', height: '100%', minHeight: 400, background: '#fff' }}
        />
      </div>
    </div>
  );
};

export default BudgetWorkbook;
