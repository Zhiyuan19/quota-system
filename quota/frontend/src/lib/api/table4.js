/**
 * 表四主材 / 表四设备 / 附加费配置 API 封装
 */
import api from "../../api";

const M = (sessionId) => `/agent/budget-materials/by-session/${sessionId}`;
const E = (sessionId) => `/agent/budget-equipment/by-session/${sessionId}`;
const C = (sessionId) => `/agent/sessions/${sessionId}/equipment-budget-config`;

// ── 主材 ──
export const getMaterials = async (sessionId) => {
  const r = await api.get(M(sessionId));
  return r.data || [];
};

export const saveMaterials = async (sessionId, entries) => {
  const r = await api.post(`${M(sessionId)}/bulk-upsert`, { entries });
  return r.data;
};

export const patchMaterial = async (id, patch) => {
  const r = await api.patch(`/agent/budget-materials/${id}`, patch);
  return r.data;
};

export const deleteMaterial = async (id) => {
  const r = await api.delete(`/agent/budget-materials/${id}`);
  return r.data;
};

// ── 设备 ──
export const getEquipment = async (sessionId) => {
  const r = await api.get(E(sessionId));
  return r.data || [];
};

export const saveEquipment = async (sessionId, entries) => {
  const r = await api.post(`${E(sessionId)}/bulk-upsert`, { entries });
  return r.data;
};

export const patchEquipment = async (id, patch) => {
  const r = await api.patch(`/agent/budget-equipment/${id}`, patch);
  return r.data;
};

export const deleteEquipment = async (id) => {
  const r = await api.delete(`/agent/budget-equipment/${id}`);
  return r.data;
};

// ── 附加费配置 ──
export const getEquipmentBudgetConfig = async (sessionId) => {
  const r = await api.get(C(sessionId));
  return r.data;
};

export const setEquipmentBudgetConfig = async (sessionId, config) => {
  const r = await api.post(C(sessionId), config);
  return r.data;
};
