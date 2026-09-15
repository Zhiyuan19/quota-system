/**
 * 预览页行级操作的纯逻辑层（不发请求、不碰 React）。
 *
 * 单独成文件的两个理由：
 *   1. 这些映射/判据都踩过坑（错误体两种形态、0 基 vs 1 基、null 锚点），集中一处才好核对；
 *   2. 它不 import React/antd/axios ⇒ 可以被 `node --input-type=module` 直接加载做断言，
 *      在没有任何前端测试框架的前提下给这几条逻辑留下可执行证据。
 */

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

/** 表四主材的供货类型（取值与编辑器 EditableMaterialTable.jsx:8 一致） */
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
 */
export const rowEntryOf = (coordMap, sheetName, row0based) => {
  if (!sheetName || !Number.isInteger(row0based)) return null;
  return coordMap?.[sheetName]?.[String(row0based + 1)] || null;
};

/**
 * 该表在当前快照里有没有数据行。
 *
 * 用途很关键：`coord_map` 只登记**有数据行**的表（budget_workbook.py:280 会把空表
 * 整键删掉），所以「拿不到 coord_map[sheet]」= 这张表一行都没有。
 * 此时必须允许"无锚点插入"，否则集成工作量细表（session 13 里正是 0 行）
 * 永远插不进第一行 —— 详见本计划 §0.5 决策 A。
 */
export const hasAnyRow = (coordMap, sheetName) => (
  Object.keys(coordMap?.[sheetName] || {}).length > 0
);

/**
 * 构造 insert 请求体。
 *
 * `anchorId` 为 null 表示"没有锚点"：非分段表 = 插到最前；分段表（表四主材）
 * 后端的语义是"追加到该段末尾"（preview_rows.py:36-46）。表四设备不接受 null，
 * 调用方必须先禁用按钮（否则后端返回 unknown_category）。
 */
export const buildInsertPayload = (sheet, anchorId, extra = {}) => {
  const base = { op: 'insert', sheet, after_record_id: anchorId ?? null };
  if (QUOTA_SHEETS.includes(sheet)) return { ...base, quota_no: extra.quota_no };
  if (sheet === '表四主材') return { ...base, supply_type: extra.supply_type };
  if (sheet === '集成工作量细表') {
    return { ...base, work_item: extra.work_item, attr: extra.attr || '' };
  }
  return base; // 表四设备：无额外字段，新行继承锚点行大类
};

/**
 * 解析行操作失败的响应。
 *
 * ⚠️ 必须同时兼容两种形态（这是真实的契约不一致，不是防御性编程）：
 *   - `/preview/rows` → HTTPException(400, detail={"rejected": [...]}) ⇒ data.detail.rejected
 *   - `/preview/save` → JSONResponse(400, {"rejected": [...]})         ⇒ data.rejected
 * 只认其中一种时，另一种会退化成把整个对象塞进提示（界面上出现 `[object Object]`）。
 *
 * 返回 `{ codes, text }`：`codes` 去重后的 code 列表（供调用方分支），
 * `text` 是可直接展示的中文串（多条用「；」连接）。
 */
export const parseRowOpError = (error) => {
  const data = error?.response?.data;
  const rejected = Array.isArray(data?.rejected)
    ? data.rejected
    : Array.isArray(data?.detail?.rejected)
      ? data.detail.rejected
      : [];

  if (!rejected.length) {
    const detail = typeof data?.detail === 'string' ? data.detail : '';
    return { codes: [], text: detail || error?.message || '行操作失败' };
  }

  const codes = [...new Set(rejected.map((r) => r?.code).filter(Boolean))];
  const text = rejected
    .map((r) => ERR_TEXT[r?.code] || r?.detail || r?.code || '未知错误')
    .join('；');
  return { codes, text };
};
