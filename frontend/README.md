# TeleChat Web（前端）

TeleChat Web 是基于 Next.js App Router 的多模型 AI 聊天前端，覆盖认证、聊天、专家与模型配置等模块，并通过后端 API 完成 JWT 认证与 SSE 流式响应。

## 功能概览
- 认证：登录/注册、Token 刷新、受保护页面
- 聊天：会话列表、消息历史、SSE 流式响应
- 附件：拖拽/粘贴图片（单次最多 4 张）
- 专家：浏览/创建/编辑专家卡片
- 模型配置：管理不同 LLM Provider 与默认模型
- 设置：个人资料更新

## 技术栈
- Next.js 14 + React 18 + TypeScript
- Tailwind CSS + shadcn/ui + Radix UI
- Ant Design X（聊天输入）、Lucide 图标
- React Query + Zustand
- Vercel AI SDK

## 快速开始
1. 安装依赖：
   ```bash
   pnpm install
   ```
2. 配置环境变量：
   - `NEXT_PUBLIC_API_URL`（参考 `.env.example` / `.env.development`）
3. 启动开发环境：
   ```bash
   pnpm dev
   ```

## 常用脚本
- `pnpm dev` - 启动开发服务
- `pnpm build` - 生产构建
- `pnpm start` - 启动生产服务
- `pnpm lint` - 代码检查

## 目录结构
- `src/app` - Next.js App Router 页面
- `src/components` - UI/聊天/专家/设置组件
- `src/hooks` - React Hooks
- `src/lib` - API 客户端与工具/校验
- `src/stores` - Zustand 状态
- `src/types` - 公共类型

## 相关文档
- `TECH_STACK.md`
- `docs/API.md`
- `docs/IMPLEMENTATION_PLAN.md`

## Docker 构建

```bash
docker build -f Dockerfile -t 172.16.52.17:8088/gpdi/telechat-frontend:v1.0.1 .
```

### 运行

```bash
docker run -d \
  --name telechat-frontend \
  -p 3000:3000 \
  --env-file .env.production \
  172.16.52.17:8088/gpdi/telechat-frontend:v1.0.1
```

### 构建时环境变量

`NEXT_PUBLIC_*` 变量在构建时从 `.env.production` 读取，构建前请先编辑该文件：

| 变量 | 说明 |
|------|------|
| `NEXT_PUBLIC_API_URL` | telechat-server API 地址 |
| `NEXT_PUBLIC_CONSULT_API_URL` | 咨询辅助平台 API 地址 |
| `NEXT_PUBLIC_SEARCH_ENGINE_URL` | 搜索引擎地址 |
| `NEXT_PUBLIC_LLM_URL` | 大模型 API 地址 |

参考 `.env.example`。
