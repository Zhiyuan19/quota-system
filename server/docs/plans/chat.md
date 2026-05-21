# Chat 模块开发计划

## 目标

实现对话核心功能：发送消息、调用 LLM、流式返回、保存历史。

## API 端点

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| POST | /api/chat/send | 发送消息 (SSE 流式响应) | 是 |
| POST | /api/chat/regenerate | 重新生成最后回复 | 是 |

## 实现思路

### 发送消息流程

```
┌──────────────────────────────────────────────────────────────┐
│  1. 接收请求 (content, conversationId?, expertId?, images?)  │
└──────────────────────────────────────────────────────────────┘
                              ↓
┌──────────────────────────────────────────────────────────────┐
│  2. 获取或创建 Conversation                                   │
│     - 无 conversationId: 创建新会话                           │
│     - 有 conversationId: 校验权限并获取                       │
└──────────────────────────────────────────────────────────────┘
                              ↓
┌──────────────────────────────────────────────────────────────┐
│  3. 构建上下文                                                │
│     - 获取 Expert 的 systemPrompt (如有)                      │
│     - 获取历史消息 (最近 N 条或按 token 截断)                  │
│     - 追加当前用户消息                                        │
└──────────────────────────────────────────────────────────────┘
                              ↓
┌──────────────────────────────────────────────────────────────┐
│  4. 保存用户消息到数据库                                      │
└──────────────────────────────────────────────────────────────┘
                              ↓
┌──────────────────────────────────────────────────────────────┐
│  5. 调用 LLM Provider (流式)                                  │
│     - 逐 token 通过 SSE 推送给前端                            │
│     - 累积完整响应                                            │
└──────────────────────────────────────────────────────────────┘
                              ↓
┌──────────────────────────────────────────────────────────────┐
│  6. 保存 AI 响应到数据库                                      │
└──────────────────────────────────────────────────────────────┘
                              ↓
┌──────────────────────────────────────────────────────────────┐
│  7. 首次对话: 用 LLM 生成会话标题                             │
└──────────────────────────────────────────────────────────────┘
```

### SSE 响应格式

```
data: {"content": "Hello"}

data: {"content": " World"}

data: {"content": "!"}

data: {"conversationId": "xxx", "messageId": "yyy"}

data: [DONE]
```

### 上下文管理策略

| 策略 | 说明 |
|------|------|
| 消息数限制 | 取最近 20 条消息 |
| Token 限制 | 预留 4K 给回复，其余给上下文 |
| System Prompt | 始终在最前 |

### 自动生成标题

首次对话完成后，用 LLM 生成 ≤10 字的标题：

```
Prompt: 请用10个字以内总结以下对话的主题，直接返回标题，不要加引号：
用户: {user_message}
助手: {assistant_message}
```

## 依赖

- ConversationService (会话管理)
- ExpertService (获取 system prompt)
- LLMProvider (调用大模型)
- PrismaService (消息存储)

## 文件清单

| 文件 | 说明 |
|------|------|
| chat.controller.ts | SSE 端点 |
| chat.service.ts | 核心逻辑 |
| chat.module.ts | 模块配置 |
| dto/chat.dto.ts | 请求 DTO |
| llm/llm.interface.ts | Provider 接口 |
| llm/llm.module.ts | Provider 模块 |
| llm/openai.provider.ts | OpenAI 兼容实现 |
| llm/telechat.provider.ts | TeleChat 实现 |

## TeleChat 适配说明

TeleChat API 与 OpenAI 格式基本兼容，但有以下差异需处理：

| 差异项 | OpenAI | TeleChat |
|--------|--------|----------|
| 认证 Header | `Authorization: Bearer {key}` | `X-APP-ID` + `Authorization` + `Order-Num` |
| Token 限制参数 | `max_tokens` | `max_completion_tokens` |
| 流式选项 | 无 | `stream_options: { include_usage: true }` |
| SSL 验证 | 启用 | 需禁用 (`rejectUnauthorized: false`) |

### 环境变量

```env
# TeleChat 配置
TELECHAT_API_URL=https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35
TELECHAT_APP_ID=xxx
TELECHAT_AUTHORIZATION=teleai-cloud-auth-v1/...
TELECHAT_ORDER_NUM=APP-xxx
TELECHAT_MODEL=telechat-35b
```

## 实现步骤

1. [x] SendMessageDto 完善 (已有基础)
2. [x] TeleChatProvider 实现 (参考 telechat-stream-example.js)
3. [x] ChatService 实现获取/创建会话逻辑
4. [x] ChatService 实现上下文构建
5. [x] ChatService 实现消息保存
6. [x] ChatService 实现自动标题生成
7. [x] ChatController 完善 SSE 响应
8. [x] 实现 regenerate 端点
9. [x] 编写单元测试

## 单元测试

### chat.service.spec.ts

```typescript
describe('ChatService', () => {
  describe('sendMessage', () => {
    it('should create new conversation if no conversationId');
    it('should use existing conversation if conversationId provided');
    it('should throw ForbiddenException for unauthorized conversation');
    it('should include expert systemPrompt in context');
    it('should save user message before calling LLM');
    it('should save assistant message after LLM response');
    it('should yield chunks from LLM');
  });

  describe('buildContext', () => {
    it('should include system prompt first');
    it('should include recent messages');
    it('should respect message limit');
    it('should handle images in messages');
  });

  describe('generateTitle', () => {
    it('should generate short title');
    it('should update conversation title');
  });

  describe('regenerate', () => {
    it('should delete last assistant message');
    it('should regenerate response');
  });
});
```

### llm/openai.provider.spec.ts

```typescript
describe('OpenAIProvider', () => {
  describe('chat', () => {
    it('should yield chunks for streaming response');
    it('should handle multimodal messages with images');
    it('should throw on API error');
  });

  describe('chatSync', () => {
    it('should return complete response');
  });
});
```

### llm/telechat.provider.spec.ts

```typescript
describe('TeleChatProvider', () => {
  describe('chat', () => {
    it('should send correct auth headers (X-APP-ID, Authorization, Order-Num)');
    it('should use max_completion_tokens instead of max_tokens');
    it('should parse SSE with double newline separators');
    it('should yield chunks for streaming response');
    it('should throw on API error');
  });

  describe('chatSync', () => {
    it('should return complete response');
  });
});
```

## 验收标准

- [ ] 发送消息返回 SSE 流式响应
- [ ] 新会话自动创建
- [ ] 历史上下文正确传递
- [ ] Expert system prompt 正确注入
- [ ] 消息正确保存到数据库
- [ ] 首次对话自动生成标题
- [ ] 单元测试覆盖率 > 80%
