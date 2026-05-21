// Provider 元数据
export interface ProviderExtraField {
  key: string;
  label: string;
  required: boolean;
  type: "string" | "password";
}

export interface ProviderInfo {
  id: string;
  name: string;
  requiresApiKey: boolean;
  requiresBaseUrl: boolean;
  defaultBaseUrl?: string;
  extraFields: ProviderExtraField[];
  popularModels: string[];
}

// 模型配置
export interface ModelConfig {
  id: string;
  name: string;
  provider: string;
  model: string;
  baseUrl: string | null;
  apiKey: string | null; // 脱敏显示
  extra: Record<string, unknown> | null;
  isDefault: boolean;
  createdAt: string;
  updatedAt: string;
}

// 创建/更新 DTO
export interface CreateModelConfigRequest {
  name: string;
  provider: string;
  model?: string;
  baseUrl?: string;
  apiKey?: string;
  extra?: Record<string, unknown>;
  isDefault?: boolean;
}

export type UpdateModelConfigRequest = Partial<CreateModelConfigRequest>;

// 测试连通性响应
export interface TestConnectionResponse {
  success: boolean;
  message?: string;
  error?: string;
}
