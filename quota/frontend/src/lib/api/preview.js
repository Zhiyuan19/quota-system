/**
 * 预算表在线预览 API 封装。
 */
import api from '../../api';

/** 拉取某 session 的预算表 Univer snapshot（只读） */
export const getPreview = async (sessionId) => {
  const r = await api.get(`/agent/sessions/${sessionId}/preview`, { timeout: 120000 });
  return r.data;
};

/**
 * 保存预览页的本地改动（按行提交）。
 *
 * 载荷 = 每张表的「最终行序 + 每行改过的字段」（spec 2026-10-12 §5.1）：
 * `{sheets: {表名: {baseline: [record_id…], rows: [{record_id, cells, …}]}}}`
 * —— 行清单的顺序就是最终行序，"某行不在清单里"就是删除。
 *
 * 响应与 `getPreview` 同形，外加 `applied`；服务端每次都会**整体重建**工作簿，
 * 调用方拿到后用 `snapshot/editable/coord_map` 整体替换即可，不要做局部合并
 * （行插入会让后续行号整体漂移，局部合并必然错位）。
 *
 * 超时放宽到 120s：与 `getPreview` 同一量级 —— 服务端要重新走一遍
 * build_budget_workbook（含插行与公式区间重写）。
 */
export const savePreview = async (sessionId, sheets) => {
  const r = await api.post(`/agent/sessions/${sessionId}/preview/save`, { sheets }, { timeout: 120000 });
  return r.data;
};
