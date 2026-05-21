# 模块开发计划

本目录包含各核心模块的详细开发计划。

## 模块列表

| 模块 | 优先级 | 状态 | 文档 |
|------|--------|------|------|
| 数据库 Schema | P0 | 待开发 | [database.md](./database.md) |
| 用户认证 (Auth) | P0 | 待开发 | [auth.md](./auth.md) |
| 用户管理 (User) | P1 | 待开发 | [user.md](./user.md) |
| 会话管理 (Conversation) | P0 | 待开发 | [conversation.md](./conversation.md) |
| 对话系统 (Chat) | P0 | 待开发 | [chat.md](./chat.md) |
| 专家模板 (Expert) | P2 | 待开发 | [expert.md](./expert.md) |
| 文件上传 (Upload) | P2 | 待开发 | [upload.md](./upload.md) |

## 开发顺序

```
1. Database Schema (Prisma)
       ↓
2. Auth Module (注册/登录)
       ↓
3. User Module (用户信息)
       ↓
4. Conversation Module (会话 CRUD)
       ↓
5. Chat Module (对话核心)
       ↓
6. Expert Module (专家模板)
       ↓
7. Upload Module (文件上传)
```

## 测试策略

- **单元测试**: 每个 Service 方法独立测试，mock 外部依赖
- **集成测试**: Controller 端点测试，使用测试数据库
- **覆盖率目标**: 核心业务逻辑 > 80%
