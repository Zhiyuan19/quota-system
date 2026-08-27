/**
 * 集成工作量细表 API 封装
 */
import api from "../../api";

const W = (sessionId) => `/agent/integration-workload/by-session/${sessionId}`;

// 列出某 session 的集成工作量细表（后端无录入时会返回预填行）
export const getWorkload = async (sessionId) => {
  const r = await api.get(W(sessionId));
  return r.data || [];
};

// 整表覆盖保存
export const saveWorkload = async (sessionId, entries) => {
  const r = await api.post(`${W(sessionId)}/bulk-upsert`, { entries });
  return r.data;
};

// 下拉选项：按 category 分组的 work_items + attrs
export const getWorkloadOptions = async () => {
  const r = await api.get("/agent/integration-workload/options");
  return r.data || { categories: [], attrs: [] };
};

// 解析单位定额值：work_item + attr（+可选 item_name）-> {ok, base_days, coef, unit_days, message}
export const resolveWorkloadDays = async (workItem, attr, itemName) => {
  const r = await api.get("/agent/integration-workload/resolve", {
    params: { work_item: workItem, attr, item_name: itemName || undefined },
  });
  return r.data || {};
};
