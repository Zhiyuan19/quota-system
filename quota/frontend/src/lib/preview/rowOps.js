/**
 * 预览页行级操作的共享常量（不发请求、不碰 React、不做坐标计算）。
 *
 * 本地先行改造之后，行操作的实际逻辑都搬到了：
 *   - `lib/preview/localRows.js`（行身份 / 脏判据 / 按行载荷 / 保存错误文案）
 *   - `lib/univer/rowCommands.js`（本地插 / 删 / 调序的执行与对账）
 * 本文件只剩"多处以同一份常量"的部分（表清单、按钮文案、供货类型），集中一处才好核对。
 *
 * 🔴 **本文件的"零 import"是不变量，不是现状描述**：前端没有测试框架，`localRows.js`
 * 的裸 node 断言的执行手段就在于此；本文件也保持零 import，别把 antd 的 message 之类
 * 拉进来。下面那条 eslint 指令把这个约定变成"lint 会拦"。
 */
/* eslint no-restricted-imports: ["error", { "patterns": ["react", "antd", "axios", "@univerjs/*"] }] */

/** 支持行操作的五张表 —— 与后端 `preview_commit.SHEETS`（= `EDITABLE_COLS` 的键，五张表）一致 */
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
 * 反向依赖。两处的真值源是后端的分段语义（`preview_commit.SUPPLY_TYPES` /
 * `preview_rows.py` 的 `SEGMENT_FIELD_BY_SHEET`），改这里时请一并核对那边的取值。
 */
export const SUPPLY_TYPES = ['甲供材料', '乙供材料', '自购'];

/** 表四设备的插入是"继承锚点行大类"，锚点行必须有大类 ⇒ 没有数据行时不可插入 */
export const SHEETS_REQUIRING_ANCHOR = ['表四设备'];
