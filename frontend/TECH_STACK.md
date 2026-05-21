# TeleChat Web 技术栈

## 核心框架

| 技术 | 版本 | 用途 |
|------|------|------|
| Next.js | 14.x | React 全栈框架，支持 App Router、SSR、API Routes |
| React | 18.x | UI 库 |
| TypeScript | 5.x | 类型安全 |

## UI 与样式

| 技术 | 用途 |
|------|------|
| Tailwind CSS | 原子化 CSS，快速构建 UI |
| shadcn/ui | 高质量组件库，基于 Radix UI |
| Lucide React | 图标库，与 shadcn/ui 风格统一 |
| Framer Motion | 页面/组件动画 |

## 状态管理与数据请求

| 技术 | 用途 |
|------|------|
| Zustand | 轻量状态管理，适合管理对话、用户状态 |
| @tanstack/react-query | 数据请求、缓存、分页、mutation 管理 |

## 表单与验证

| 技术 | 用途 |
|------|------|
| react-hook-form | 高性能表单管理 |
| zod | Schema 验证，与后端校验规则对齐 |

## 认证与网络

| 技术 | 用途 |
|------|------|
| axios | HTTP 客户端，便于封装拦截器 |
| js-cookie | JWT Token 存储（配合 httpOnly 策略可选） |

## AI 聊天核心

| 技术 | 用途 |
|------|------|
| Vercel AI SDK | 流式响应处理（SSE），开箱即用的聊天 hooks |

## 开发工具

| 技术 | 用途 |
|------|------|
| ESLint | 代码规范检查 |
| Prettier | 代码格式化 |
| pnpm | 包管理器 |

## 目录结构（建议）

```
frontend/
├── app/                    # Next.js App Router
│   ├── (chat)/            # 聊天相关页面
│   ├── api/               # API Routes
│   └── layout.tsx         # 根布局
├── components/
│   ├── ui/                # shadcn/ui 组件
│   ├── chat/              # 聊天相关组件
│   └── layout/            # 布局组件（Sidebar、Header）
├── hooks/                 # 自定义 hooks
├── lib/                   # 工具函数
├── stores/                # Zustand stores
├── styles/                # 全局样式
├── types/                 # TypeScript 类型定义
└── public/                # 静态资源
```

## 关键特性实现思路

### 1. 流式聊天响应
使用 Vercel AI SDK 的 `useChat` hook，自动处理 SSE 流式响应。

### 2. 暗色主题
Tailwind CSS 的 `dark:` 变体 + CSS 变量，支持主题切换。

### 3. 对话历史
Zustand 管理本地状态，配合后端 API 持久化。

### 4. 左侧会话列表
独立组件，支持新建、切换、删除会话。

### 5. 认证与 Token 刷新
封装 axios 实例，拦截器处理：
- 请求拦截：自动附加 `Authorization: Bearer <token>`
- 响应拦截：401 时尝试 refresh token，成功后重试原请求

### 6. 权限控制
- `useAuth` hook：管理登录状态、用户信息
- `usePermissions` hook：基于 `/api/auth/me` 返回的角色/权限控制 UI 展示
