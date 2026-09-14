/**
 * 预算表在线预览 API 封装。
 */
import api from '../../api';

/** 拉取某 session 的预算表 Univer snapshot（只读） */
export const getPreview = async (sessionId) => {
  const r = await api.get(`/agent/sessions/${sessionId}/preview`, { timeout: 120000 });
  return r.data;
};

/** 保存预览页的单元格改动 */
export const savePreview = async (sessionId, changes) => {
  const r = await api.post(`/agent/sessions/${sessionId}/preview/save`, { changes });
  return r.data;
};
