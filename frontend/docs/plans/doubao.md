# Doubao（豆包/火山引擎）模型集成方案

## 概述

集成火山引擎方舟大模型服务（Doubao），利用其与 OpenAI API 的兼容性，直接复用现有 `OpenAIProvider` 实现流式输出。

## 技术要点

- **Base URL**: `https://ark.cn-beijing.volces.com/api/v3`
- **鉴权方式**: API Key，Header 格式 `Authorization: Bearer <ARK_API_KEY>`
- **API 兼容性**: 完全兼容 OpenAI `/chat/completions` 接口，支持流式输出（SSE）
- **Model 字段**: 使用火山方舟的 Model ID 或 Endpoint ID

## 实现计划

### 1. 添加 Provider 配置

**文件**: `src/modules/model-config/providers.config.ts`

在 `PROVIDERS` 数组中新增 `doubao` 配置：

```typescript
{
  id: 'doubao',
  name: '豆包 (火山引擎)',
  requiresApiKey: true,
  requiresBaseUrl: false,
  defaultBaseUrl: 'https://ark.cn-beijing.volces.com/api/v3',
  extraFields: [],
  popularModels: ['doubao-seed-1-8-251228', 'doubao-seed-1-6-251015'],
}
```

### 2. 更新 LLMFactory

**文件**: `src/modules/chat/llm/llm-factory.service.ts`

在 switch 语句中添加 `doubao` case，路由到 `OpenAIProvider`：

```typescript
case 'doubao':
case 'ollama':
case 'openai':
case 'deepseek':
case 'custom':
default:
  return new OpenAIProvider(config);
```

### 3. 无需新建 Provider

由于火山引擎完全兼容 OpenAI API 协议，`OpenAIProvider` 的实现已支持：
- 流式输出（SSE 解析）
- Bearer Token 鉴权
- 标准 Chat Completions 请求格式

## 用户使用流程

1. 在火山引擎控制台获取 API Key
2. 在模型配置页面创建配置：
   - Provider: 豆包 (火山引擎)
   - Model: 填写 Model ID（如 `doubao-1-5-pro-32k`）或 Endpoint ID
   - API Key: 填写火山方舟 API Key
3. 在聊天时选择该配置即可使用

## 变更清单

| 文件 | 操作 | 说明 |
|------|------|------|
| `src/modules/model-config/providers.config.ts` | 修改 | 添加 doubao provider 配置 |
| `src/modules/chat/llm/llm-factory.service.ts` | 修改 | 添加 doubao case（复用 OpenAIProvider） |

## 测试要点

1. 创建 doubao 配置，验证表单校验（apiKey 必填）
2. 测试连通性接口 `POST /model-configs/:id/test`
3. 发起聊天请求，验证流式输出正常
