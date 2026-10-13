/**
 * 预算表在线预览容器。
 *
 * P0: 只读，snapshot 由 GET /agent/sessions/{id}/preview 提供。
 * P1: 按响应里的 editable 白名单解锁数据区；改动先攒成脏数据，点「保存修改」时
 *     POST /preview/save 回写 DB，并用响应里的新快照整体替换重新渲染。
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
import { clearUndoRedo } from '../lib/univer/undo';
import { getPreview, savePreview, rowOp } from '../lib/api/preview';
import api from '../api';
import PreviewRowToolbar from './PreviewRowToolbar';
import QuotaPickerModal from './QuotaPickerModal';
import WorkItemPickerModal from './WorkItemPickerModal';
import { parseRowOpError, buildInsertPayload, QUOTA_SHEETS, rowEntryOf } from '../lib/preview/rowOps';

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

const BudgetWorkbook = ({ sessionId }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);
  const savingRef = useRef(false);
  /**
   * 用户当前所在的表 id（由 ActiveSheetChanged 持续跟踪）。
   * 保存成功与放弃修改都会按快照重建工作簿，而新建实例的活动表是快照里的默认表，
   * 故重建后用它切回原来的表。
   */
  const activeSheetIdRef = useRef(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [snapshot, setSnapshot] = useState(null);
  const [editable, setEditable] = useState(null);
  const [coordMap, setCoordMap] = useState(null);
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
   * 值由行操作条（PreviewRowToolbar）消费：它据此解析出操作行的 record_id。
   */
  const [selection, setSelection] = useState({ sheetName: null, row: null });
  /** 表四主材的插入供货类型（默认甲供，spec §7.1） */
  const [supplyType, setSupplyType] = useState('甲供材料');
  /** 「添加」对话框是否打开（表三甲/三丙的定额检索；Task 6 会复用给集成细表） */
  const [pickerOpen, setPickerOpen] = useState(false);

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
  }, [sessionId]);

  /** 有没有脏数据（离开拦截只关心这一位，不关心条数） */
  const hasDirty = dirty.size > 0;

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
          const bad = cells.find((c) => !isEditable(editable, sheetName, c.row, c.col));
          if (!bad) return;
          event.cancel = true;
          message.warning(`「${sheetName}」第 ${bad.row + 1} 行 ${colLetter(bad.col)} 列是只读区域，不可编辑`);
          return;
        }

        // 只记白名单内的格；值取单元格的值（mutation 的 v / getValue），不是显示串
        const fSheet = univerAPI.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
        const entries = [];
        for (const c of cells) {
          if (!isEditable(editable, sheetName, c.row, c.col)) continue;
          let value = c.value;
          if (!c.hasValue) {
            const cellRange = fSheet?.getRange?.(c.row, c.col);
            if (!cellRange || typeof cellRange.getValue !== 'function') continue;
            value = cellRange.getValue();
          }
          entries.push([
            `${sheetName}!${c.row}:${c.col}`,
            { sheet: sheetName, row: c.row + 1, col: colLetter(c.col), value },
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
            const orig = originalValueOf(change.sheet, change.row - 1, colIndexOf(change.col));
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
    };
  }, [snapshot, editable, coordMap, renderKey]);

  const dirtyCount = dirty.size;

  /**
   * 把服务端返回的新快照整体替换到本地状态（保存 / 行操作共用）。
   *
   * ⚠️ 刻意**不含** `setSelection`：保存不会移动行 ⇒ "行号 ↔ record_id" 映射不变，
   * 清空选区只会带来一帧无谓的禁用闪烁。行操作则必须清（见 handleRowOp 里的说明）。
   */
  const applyServerSnapshot = (data) => {
    setDirty(new Map());
    if (data.snapshot) setSnapshot(data.snapshot);
    setEditable(data.editable || {});
    setCoordMap(data.coord_map || {});
  };

  const handleSave = async () => {
    if (!dirtyCount || savingRef.current) return;
    const changes = [...dirty.values()];
    savingRef.current = true;
    setSaving(true);
    try {
      const data = await savePreview(sessionId, changes);
      // 用响应里的新快照整体替换（不做局部合并，避免与重建结果不一致）
      applyServerSnapshot(data);
      const applied = Number.isInteger(data.applied) ? data.applied : changes.length;
      message.success(`已保存 ${applied} 处修改`);
    } catch (e) {
      const rejected = e?.response?.data?.rejected;
      if (Array.isArray(rejected) && rejected.length) {
        const first = rejected.slice(0, 3).map((r) => `${r.sheet} ${r.col}${r.row}：${r.reason}`).join('；');
        message.error(`保存被拒绝（${rejected.length} 处）：${first}`);
      } else {
        message.error(e?.response?.data?.detail || e.message || '保存失败');
      }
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
   * 执行行操作：服务端整体重建 + 客户端整体替换（spec §12 D2）。
   *
   * `sheet` 在这里统一补上：操作条只发 `{op, record_id, direction}`（它不该知道表名），
   * 而 `PreviewRowRequest.sheet` 是**必填**，漏了会直接 422；`payload` 自带 `sheet` 时不覆盖。
   *
   * 触发重建的是 snapshot/editable/coordMap 这三项的整体替换（setDirty/setSelection 不参与）：
   * snapshot 换新对象会让下面那个依赖 [snapshot, editable, coordMap, renderKey] 的 effect
   * 重新跑一遍，从而重建 Univer 实例 —— 与「放弃修改」走的是同一条重建路径，
   * 不需要额外递增 renderKey。
   *
   * @returns {Promise<boolean>} 是否真的执行成功（被拦截或失败都是 false）——对话框路径据此决定要不要关闭。
   */
  const handleRowOp = async (payload) => {
    if (savingRef.current) return false;
    if (hasDirty) {
      // spec §12 D8：脏数据时**前端拦截，不自动保存**
      message.warning('有未保存的修改，请先保存或放弃');
      return false;
    }
    const body = { ...payload, sheet: payload.sheet || selection.sheetName };
    savingRef.current = true;
    setSaving(true);
    try {
      const data = await rowOp(sessionId, body);
      applyServerSnapshot(data);
      // 行操作后工作簿整体重建 ⇒ 旧的"选中行 ↔ record_id"对应关系已失效。
      // 不置空的话，会出现"coordMap 已是新的、selection 还是旧的"的窗口 ——
      // 那期间点删除会按新坐标表取到**相邻行的 record_id**（数据丢失级）。
      setSelection({ sheetName: null, row: null });
      message.success({ delete: '已删除', move: '已调整顺序', insert: '已插入' }[body.op] || '已完成');
      return true;
    } catch (e) {
      console.error('[BudgetWorkbook] 行操作失败:', e);
      message.error(parseRowOpError(e).text);
      return false;
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };

  /** 当前选中行的 record_id（锚点）；没有选中数据行时为 null */
  const anchorIdOf = (sheetName, row) => (
    rowEntryOf(coordMap, sheetName, Number.isInteger(row) ? row - 1 : null)?.record_id ?? null
  );

  /**
   * 「添加」入口：按活动表分流。
   *   表三甲 / 表三丙        → 定额检索对话框（本 Task）
   *   集成工作量细表          → 集成内容 + 属性对话框（Task 6）
   *   表四主材 / 表四设备     → 直接提交（无检索；主材取供货类型，设备继承锚点大类）
   */
  const handleAdd = () => {
    if (hasDirty) {
      message.warning('有未保存的修改，请先保存或放弃');
      return;
    }
    const sheet = selection.sheetName;
    if (QUOTA_SHEETS.includes(sheet) || sheet === '集成工作量细表') {
      setPickerOpen(true);
      return;
    }
    const anchorId = anchorIdOf(sheet, selection.row);
    if (sheet === '表四主材') {
      handleRowOp(buildInsertPayload('表四主材', anchorId, { supply_type: supplyType }));
      return;
    }
    if (sheet === '表四设备') {
      handleRowOp(buildInsertPayload('表四设备', anchorId));
    }
  };

  /** 对话框里选定后的提交（新行插在**打开对话框时**选中的那一行之后）。
   *  ⚠️ 只有真的成功才关对话框 —— handleRowOp 返回 false（被拦截/失败）时保持打开，
   *  让用户看到错误提示并重试，而不是"弹窗关了、库里没变、像自己取消了"。
   *  依赖 Modal 的遮罩与焦点圈禁：对话框打开期间用户改不了网格选区，
   *  故"确定那一刻"的 selection 与"打开那一刻"必然一致。 */
  const handlePickQuota = async (extra) => {
    const sheet = selection.sheetName;
    const anchorId = anchorIdOf(sheet, selection.row);
    const ok = await handleRowOp(buildInsertPayload(sheet, anchorId, extra));
    if (ok) setPickerOpen(false);
  };

  const handleDiscard = () => {
    setDirty(new Map());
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
          coordMap={coordMap}
          dirtyCount={dirtyCount}
          saving={saving}
          supplyType={supplyType}
          onSupplyTypeChange={setSupplyType}
          onOp={handleRowOp}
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
