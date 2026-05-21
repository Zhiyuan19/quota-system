# Doubao（豆包/火山引擎）模型集成方案

## 概述

集成火山引擎方舟大模型服务（Doubao），使用 **Responses API** 以支持多模态（文本+图片）输入。

## 技术要点

- **Base URL**: `https://ark.cn-beijing.volces.com/api/v3`
- **端点**: `/responses`（非 `/chat/completions`）
- **鉴权方式**: API Key，Header 格式 `Authorization: Bearer <ARK_API_KEY>`
- **多模态支持**: `doubao-seed-1-8-251228` 支持图片理解

## API 格式对比

| 对比项 | OpenAI Chat API | Doubao Responses API |
|--------|-----------------|---------------------|
| 端点 | `/chat/completions` | `/responses` |
| 消息字段 | `messages` | `input` |
| 角色 | `role: "user"` | `role: "user"` |
| 文本 | `{type: "text", text: "..."}` | `{type: "input_text", text: "..."}` |
| 图片 | `{type: "image_url", image_url: {url: "..."}}` | `{type: "input_image", image_url: "..."}` |
| 流式事件 | `choices[0].delta.content` | `response.output_text.delta` → `delta` |

## 实现计划

### 1. 新建 DoubaoProvider

**文件**: `src/modules/chat/llm/doubao.provider.ts`

实现 `LLMProvider` 接口，核心逻辑：

```typescript
export class DoubaoProvider implements LLMProvider {
  // 1. 转换消息格式：messages → input
  private formatInput(messages: ChatMessage[]) {
    return messages.map(msg => ({
      role: msg.role,
      content: this.formatContent(msg)
    }));
  }
  
  // 2. 转换内容格式
  private formatContent(msg: ChatMessage) {
    if (!msg.images?.length) return msg.content; // 纯文本
    return [
      { type: 'input_text', text: msg.content },
      ...msg.images.map(url => ({ type: 'input_image', image_url: url }))
    ];
  }
  
  // 3. 解析流式响应（SSE 事件类型不同）
  // - response.output_text.delta → yield delta
  // - response.completed → 结束
}
```

### 2. 更新 LLMFactory

**文件**: `src/modules/chat/llm/llm-factory.service.ts`

```typescript
case 'doubao':
  return new DoubaoProvider(config);
```

### 3. 流式响应解析

Responses API 的 SSE 事件格式：
```
event: response.output_text.delta
data: {"type":"response.output_text.delta","delta":"你好","output_index":0,...}

event: response.completed
data: {"type":"response.completed","response":{...}}
```

需要监听 `response.output_text.delta` 事件，提取 `delta` 字段。

## 变更清单

| 文件 | 操作 | 说明 |
|------|------|------|
| `src/modules/chat/llm/doubao.provider.ts` | 新建 | Doubao Responses API 适配器 |
| `src/modules/chat/llm/llm-factory.service.ts` | 修改 | 路由 doubao 到 DoubaoProvider |

## 测试要点

1. 纯文本对话：验证流式输出正常
2. 多模态对话：发送图片 URL，验证模型能理解图片内容
3. 错误处理：验证 API 错误能正确捕获和返回
