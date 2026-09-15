/**
 * 预览页行级操作的纯逻辑层（不发请求、不碰 React）。
 *
 * 单独成文件的两个理由：
 *   1. 这些映射/判据都踩过坑（错误体两种形态、0 基 vs 1 基、null 锚点），集中一处才好核对；
 *   2. 它不 import React/antd/axios ⇒ 可以被 `node --input-type=module` 直接加载做断言，
 *      在没有任何前端测试框架的前提下给这几条逻辑留下可执行证据。
 *
 * 🔴 **本文件的"零 import"是不变量，不是现状描述**：前端没有测试框架，这些断言的唯一
 * 执行手段就是裸 node；一旦这里 import 了任何东西（哪怕只是 antd 的 message），
 * 那套断言就静默失效且没人会发现。下面那条 eslint 指令把这个约定变成"lint 会拦"。
 * 需要弹提示的调用方请在组件层调 `message.*`；本文件只返回 `{codes, text}`。
 */
/* eslint no-restricted-imports: ["error", { "patterns": ["react", "antd", "axios", "@univerjs/*"] }] */

/** 支持行操作的五张表 —— 必须与后端 `_preview_rows_by_sheet` 的键逐字一致（agent.py:731-737） */
export const ROW_OP_SHEETS = ['表三甲', '表三丙', '表四主材', '表四设备', '集成工作量细表'];

/** 有"关键词检索 + 自动带出"的表（其余表插空行后手填） */
export const QUOTA_SHEETS = ['表三甲', '表三丙'];

/** 插入按钮文案（随活动表变化） */
export const ADD_LABELS = {
  表三甲: '添加定额',
  表三丙: '添加定额',
  表四主材: '添加主材',
  表四设备: '添加设备',
  集成工作量细表: '添加集成内容',
};

/**
 * 表四主材的供货类型。
 *
 * ⚠️ **刻意**与 `components/EditableMaterialTable.jsx:8` 逐字重复，不是疏漏：
 * 结构化编辑器按 spec §12 D12 最终要退场，让本文件去 import 它会制造一个注定要拆的
 * 反向依赖。两处的真值源是后端的分段语义（`preview_rows.py` 的 `SEGMENT_FIELD_BY_SHEET`），
 * 改这里时请一并核对那边的取值。
 */
export const SUPPLY_TYPES = ['甲供材料', '乙供材料', '自购'];

/** 表四设备的插入是"继承锚点行大类"，锚点行必须有大类 ⇒ 没有数据行时不可插入 */
export const SHEETS_REQUIRING_ANCHOR = ['表四设备'];

/** 后端 `rejected[].code` → 中文提示。未收录的 code 退回后端 detail。 */
export const ERR_TEXT = {
  unknown_sheet: '这张表暂不支持行操作',
  missing_record_id: '请先在表格里选中一行',
  unknown_record: '该行已不存在（表格数据可能已被改动），请刷新后重试',
  missing_segment: '缺少供货类型，无法定位插入位置',
  bad_direction: '方向只能是上移或下移',
  bad_op: '未知的行操作',
  missing_quota_no: '请先选择一条定额',
  quota_not_found: '该定额在参照库里不存在',
  missing_supply_type: '请先选择供货类型',
  unknown_category: '锚点行没有设备大类，无法继承（表四设备只能挂在已有大类的行下面）',
  missing_work_item: '请先选择集成内容',
  workload_unresolved: '解析不出该集成内容的单位工日',
  insert_not_supported_yet: '该表的插入尚未支持',
};

/**
 * 选中行 → 该表的坐标台账条目 `{record_id, cols}`；不是数据行则 null。
 *
 * `row0based` 是 Univer 的 0 基行号（T0 实测 `A20` → 19），
 * 而 coord_map 的键是 openpyxl 的 1 基行号字符串 ⇒ 这里 +1 是**唯一**一处换算。
 *
 * ⚠️ `record_id` 为 `null` 的预填显示行会返回 `{record_id: null, cols}`，调用方用
 * `?? null` / `Number.isInteger` 判"不是可操作行"（判据见 `hasAnyRecord`）。
 */
export const rowEntryOf = (coordMap, sheetName, row0based) => {
  if (!sheetName || !Number.isInteger(row0based)) return null;
  // JS 的成员访问本身就会把下标强制转成属性键字符串，故 `{20: …}` 与 `{'20': …}` 等价，
  // 不需要 String()。用 ?? 而非 ||：条目即使是 falsy（0 / ''）也不该被换成 null。
  return coordMap?.[sheetName]?.[row0based + 1] ?? null;
};

/**
 * 该表有没有**真正的 DB 记录**（即存在 `record_id` 为整数的条目）。
 *
 * ⚠️ 不要用"`coord_map` 有没有键"当判据：`coord_map` 里会有 **`record_id: null` 的
 * 预填显示行** —— session 13 的集成工作量细表在 DB 里是 0 行，但它的 `coord_map`
 * 有 10 行且 `record_id` 全为 `null`（生成器派生的展示行，见 budget_workbook.py
 * 的预填登记）。用"有键"当判据会让细表的插入**被永久禁用**。
 *
 * 用途：决定"无锚点插入"是否可用（本计划 §0.5 决策 A）——
 * 该表没有真记录时允许 `after_record_id: null`（插到最前 / 该段段首）。
 */
export const hasAnyRecord = (coordMap, sheetName) => (
  Object.values(coordMap?.[sheetName] || {}).some((entry) => Number.isInteger(entry?.record_id))
);

/**
 * 构造 insert 请求体。
 *
 * `anchorId` 为 null 表示"没有锚点"：非分段表 = 插到最前；分段表（表四主材）
 * 后端的语义是"追加到该段末尾"（preview_rows.py:36-46）。表四设备不接受 null，
 * 调用方必须先禁用按钮（否则后端返回 unknown_category）。
 *
 * ⚠️ `extra` 缺所需字段时，对应键的值为 `undefined` ⇒ 被 JSON 丢弃 ⇒ 服务端返回
 * 对应的 `missing_*` 400（都有中文提示）。这是**安全失败**（一次往返，不会写错数据），
 * 调用方保证 `extra` 齐备即可。
 */
export const buildInsertPayload = (sheet, anchorId, extra = {}) => {
  const base = { op: 'insert', sheet, after_record_id: anchorId ?? null };
  if (QUOTA_SHEETS.includes(sheet)) return { ...base, quota_no: extra.quota_no };
  if (sheet === '表四主材') return { ...base, supply_type: extra.supply_type };
  if (sheet === '集成工作量细表') {
    return { ...base, work_item: extra.work_item, attr: extra.attr || '' };
  }
  if (sheet === '表四设备') return base; // 无额外字段：新行继承锚点行大类
  // 尾行同时兜住"未知 sheet"：payload 看起来合法，由服务端 unknown_sheet 拒掉。
  // 刻意不 throw —— 保持本文件"无异常路径"，调用方只应传 ROW_OP_SHEETS 里的表名。
  return base;
};

/**
 * 解析行操作失败的响应。
 *
 * ⚠️ 必须同时兼容两种形态（这是真实的契约不一致，不是防御性编程）：
 *   - `/preview/rows` → HTTPException(400, detail={"rejected": [...]}) ⇒ data.detail.rejected
 *   - `/preview/save` → JSONResponse(400, {"rejected": [...], "detail": "…句话…"})
 * 只认其中一种时，另一种会退化成把整个对象塞进提示（界面上出现 `[object Object]`）。
 *
 * 返回 `{codes, text}`：`text` 是可直接展示的中文串（多条用「；」连接）。
 * ⚠️ `codes` **只覆盖 `/preview/rows` 的 code 词汇表**：`/preview/save` 的条目用
 * `reason` 而非 `code`，故该路径下 `codes` 恒为空 —— 调用方不要用 `codes` 判断 save 的结果。
 */
export const parseRowOpError = (error) => {
  const data = error?.response?.data;
  const rejected = Array.isArray(data?.rejected)
    ? data.rejected
    : Array.isArray(data?.detail?.rejected)
      ? data.detail.rejected
      : [];

  // 后端在 rejected 之外还会附一句**字符串** detail（`/preview/save` 的
  // "N 处改动被拒绝（…），数据库未做任何修改"）。它是比单条更具信息量的一句话，
  // 必须在"条目里认不出任何可用信息"时兜底 —— 否则界面只剩「未知错误」。
  // 对 `/preview/rows` 无影响：那里的 detail 是对象，summary 恒为空串。
  const summary = typeof data?.detail === 'string' ? data.detail : '';

  if (!rejected.length) {
    return { codes: [], text: summary || error?.message || '行操作失败' };
  }

  const codes = [...new Set(rejected.map((r) => r?.code).filter(Boolean))];
  const text = rejected
    .map((r) => {
      // `workload_unresolved` 的成因在 `rejected[].detail` 里（后端刻意透传
      // `hit.message`，用来区分「无匹配」与「多命中需消歧」）—— 固定文案会把用户
      // 引向错误方向（看起来像参照库缺数据），故这条 code 让 detail 优先。
      if (r?.code === 'workload_unresolved' && r?.detail) return r.detail;
      return ERR_TEXT[r?.code] || r?.detail || r?.code || '';
    })
    .filter(Boolean)
    .join('；');
  return { codes, text: text || summary || error?.message || '行操作失败' };
};
