"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { modelConfigsApi } from "@/lib/api/model-configs";
import type {
  CreateModelConfigRequest,
  UpdateModelConfigRequest,
} from "@/types/model-config";

const QUERY_KEYS = {
  configs: ["model-configs"] as const,
  config: (id: string) => ["model-configs", id] as const,
  providers: ["model-configs", "providers"] as const,
};

// 获取 Provider 列表
export function useProviders() {
  return useQuery({
    queryKey: QUERY_KEYS.providers,
    queryFn: modelConfigsApi.getProviders,
    staleTime: 1000 * 60 * 60, // 1 hour
  });
}

// 获取模型配置列表
export function useModelConfigs() {
  return useQuery({
    queryKey: QUERY_KEYS.configs,
    queryFn: modelConfigsApi.list,
    staleTime: 1000 * 30, // 30s 后视为过期，回首页时自动刷新
    gcTime: 1000 * 60 * 30, // 30 分钟内不回收缓存，避免页面切换后数据丢失
  });
}

// 获取单个配置
export function useModelConfig(id: string) {
  return useQuery({
    queryKey: QUERY_KEYS.config(id),
    queryFn: () => modelConfigsApi.get(id),
    enabled: !!id,
  });
}

// 创建配置
export function useCreateModelConfig() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: CreateModelConfigRequest) =>
      modelConfigsApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.configs });
    },
  });
}

// 更新配置
export function useUpdateModelConfig() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateModelConfigRequest }) =>
      modelConfigsApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.configs });
    },
  });
}

// 删除配置
export function useDeleteModelConfig() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => modelConfigsApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.configs });
    },
  });
}

// 设为默认
export function useSetDefaultModelConfig() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => modelConfigsApi.setDefault(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.configs });
    },
  });
}

// 测试连通性
export function useTestModelConfig() {
  return useMutation({
    mutationFn: (id: string) => modelConfigsApi.test(id),
  });
}
