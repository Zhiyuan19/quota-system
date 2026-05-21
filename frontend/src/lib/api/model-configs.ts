import { apiClient } from "./client";
import type {
  ModelConfig,
  ProviderInfo,
  CreateModelConfigRequest,
  UpdateModelConfigRequest,
  TestConnectionResponse,
} from "@/types/model-config";

export const modelConfigsApi = {
  // 获取支持的 Provider 列表
  getProviders: () =>
    apiClient.get<ProviderInfo[]>("/model-configs/providers").then((res) => res.data),

  // 获取我的模型配置列表
  list: () =>
    apiClient.get<ModelConfig[]>("/model-configs").then((res) => res.data),

  // 获取配置详情
  get: (id: string) =>
    apiClient.get<ModelConfig>(`/model-configs/${id}`).then((res) => res.data),

  // 创建模型配置
  create: (data: CreateModelConfigRequest) =>
    apiClient.post<ModelConfig>("/model-configs", data).then((res) => res.data),

  // 更新模型配置
  update: (id: string, data: UpdateModelConfigRequest) =>
    apiClient
      .patch<ModelConfig>(`/model-configs/${id}`, data)
      .then((res) => res.data),

  // 删除模型配置
  delete: (id: string) =>
    apiClient
      .delete<{ success: boolean }>(`/model-configs/${id}`)
      .then((res) => res.data),

  // 设为默认配置
  setDefault: (id: string) =>
    apiClient
      .post<ModelConfig>(`/model-configs/${id}/default`)
      .then((res) => res.data),

  // 测试连通性
  test: (id: string) =>
    apiClient
      .post<TestConnectionResponse>(`/model-configs/${id}/test`)
      .then((res) => res.data),
};
