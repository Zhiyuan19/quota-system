# TeleChat 前端模块实现计划

> 基于 UI 设计图和 API 文档制定的开发顺序

## 当前项目状态

### 已完成的基础设施
- [x] axios client 封装（Token 拦截器）
- [x] Auth API 对接（login/register/refresh/me）
- [x] auth-store (Zustand)
- [x] useAuth hook
- [x] shadcn/ui 基础组件
- [x] React Query 配置

### 待实现目录结构
```
src/
├── app/
│   ├── (auth)/           # 认证页面组
│   │   ├── login/
│   │   └── register/
│   ├── (main)/           # 主应用页面组
│   │   ├── chat/[id]/    # 会话详情
│   │   ├── experts/      # 专家列表
│   │   └── settings/     # 用户设置
│   └── layout.tsx
├── components/
│   ├── chat/             # 聊天相关
│   ├── layout/           # 布局组件
│   └── experts/          # 专家相关
```

---

## Phase 1：基础布局与认证

**目标**：完成用户入口和应用骨架

### 已有基础设施 ✅
- `lib/api/client.ts` - axios 实例 + Token 拦截器 + 自动刷新
- `lib/api/auth.ts` - login/register/refresh/me API
- `stores/auth-store.ts` - Zustand 状态管理
- `hooks/use-auth.ts` - 认证 hook（login/register/logout mutations）
- `lib/validations/auth.ts` - zod schemas
- `types/auth.ts` - TypeScript 类型
- UI 组件：Button, Input, Label, Card, Avatar, DropdownMenu, Dialog

---

### 1.1 登录页面

**文件**: `app/(auth)/login/page.tsx`

**依赖**: `useAuth`, `loginSchema`, shadcn/ui 组件

**实现要点**:
```
┌─────────────────────────────────────┐
│           TeleChat Logo             │
│                                     │
│  ┌─────────────────────────────┐   │
│  │  用户名                      │   │
│  └─────────────────────────────┘   │
│  ┌─────────────────────────────┐   │
│  │  密码                        │   │
│  └─────────────────────────────┘   │
│                                     │
│  [        登 录        ]           │
│                                     │
│  没有账号？去注册                   │
└─────────────────────────────────────┘
```

**代码结构**:
```typescript
// 使用 react-hook-form + zod
const form = useForm<LoginFormData>({
  resolver: zodResolver(loginSchema),
});

// 调用 useAuth hook
const { login, isLoggingIn, loginError } = useAuth();

// 提交处理
const onSubmit = (data: LoginFormData) => login(data);
```

**待办**:
- [ ] 创建 `app/(auth)/layout.tsx` - 认证页面公共布局（居中卡片）
- [ ] 创建登录页面组件
- [ ] 错误提示 toast
- [ ] 已登录用户重定向到首页

---

### 1.2 注册页面

**文件**: `app/(auth)/register/page.tsx`

**实现要点**:
```
┌─────────────────────────────────────┐
│           TeleChat Logo             │
│                                     │
│  ┌─────────────────────────────┐   │
│  │  用户名 (≥3字符)             │   │
│  └─────────────────────────────┘   │
│  ┌─────────────────────────────┐   │
│  │  昵称 (≥2字符)               │   │
│  └─────────────────────────────┘   │
│  ┌─────────────────────────────┐   │
│  │  密码 (≥6字符)               │   │
│  └─────────────────────────────┘   │
│                                     │
│  [        注 册        ]           │
│                                     │
│  已有账号？去登录                   │
└─────────────────────────────────────┘
```

**待办**:
- [ ] 创建注册页面组件
- [ ] 注册成功后自动登录并跳转（useAuth 已实现）

---

### 1.3 AppLayout 主布局

**文件**: `components/layout/app-layout.tsx`

**布局结构** (参考 UI 图):
```
┌──────────────────────────────────────────────────────────┐
│ ┌──────────┐ ┌─────────────────────────────────────────┐ │
│ │          │ │                                         │ │
│ │ Sidebar  │ │              Main Content               │ │
│ │ (固定宽度)│ │              (flex-1)                   │ │
│ │  ~220px  │ │                                         │ │
│ │          │ │                                         │ │
│ └──────────┘ └─────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
```

**代码结构**:
```typescript
interface AppLayoutProps {
  children: React.ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  return (
    <div className="flex h-screen bg-background">
      <Sidebar />
      <main className="flex-1 overflow-hidden">
        {children}
      </main>
    </div>
  );
}
```

**待办**:
- [ ] 创建 AppLayout 组件
- [ ] 创建 `app/(main)/layout.tsx` 使用 AppLayout
- [ ] 认证守卫：未登录重定向到 /login

---

### 1.4 Sidebar 侧边栏

**文件**: `components/layout/sidebar.tsx`

**布局结构** (参考 UI 图):
```
┌─────────────────────┐
│ [Logo]        [折叠] │  <- Header
├─────────────────────┤
│ + 新建任务           │  <- 主要操作
│ 🔍 搜索              │
│ 🎨 画廊              │
├─────────────────────┤
│ 专家                 │  <- Section Title
│   🔮 探索专家 [New]  │
├─────────────────────┤
│ 任务记录             │  <- Section Title
│   ├ zsh: command... │  <- ConversationList
│   ├ RBAC权限与...   │     (Phase 2 实现)
│   └ ...             │
├─────────────────────┤
│ ┌─────────────────┐ │
│ │ 👤 Oorpow       │ │  <- UserMenu
│ │    免费         │ │
│ └─────────────────┘ │
└─────────────────────┘
```

**组件拆分**:
- `sidebar.tsx` - 主容器
- `sidebar-header.tsx` - Logo + 折叠按钮
- `sidebar-nav.tsx` - 新建任务/搜索/画廊
- `sidebar-section.tsx` - 通用 section（标题 + 内容）
- `user-menu.tsx` - 用户信息 + 下拉菜单

**待办**:
- [ ] 创建 Sidebar 主组件
- [ ] 创建 SidebarHeader
- [ ] 创建 SidebarNav（新建任务/搜索/画廊）
- [ ] 创建 SidebarSection（可复用）
- [ ] 预留会话列表插槽（Phase 2 填充）

---

### 1.5 UserMenu 用户菜单

**文件**: `components/layout/user-menu.tsx`

**功能**:
- 显示用户头像 + 昵称
- 下拉菜单：个人设置、退出登录

**代码结构**:
```typescript
export function UserMenu() {
  const { user, logout } = useAuth();
  
  return (
    <DropdownMenu>
      <DropdownMenuTrigger>
        <Avatar />
        <span>{user?.nickname}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem>个人设置</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={logout}>退出登录</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
```

**待办**:
- [ ] 创建 UserMenu 组件
- [ ] 默认头像处理（无 avatar 时显示昵称首字母）

---

### 1.6 首页（空状态）

**文件**: `app/(main)/page.tsx`

**布局** (参考 UI 图):
```
┌─────────────────────────────────────────────────────────┐
│                                                         │
│            上午好，有什么可以帮忙的？                    │
│                                                         │
│  ┌───────────────────────────────────────────────────┐ │
│  │  请输入任务，然后交给 TeleChat Agent              │ │
│  │                                                   │ │
│  │  [附件] [设置]                    [⚡][🤖][✕][↑] │ │
│  └───────────────────────────────────────────────────┘ │
│                                                         │
│  [定时任务] [制作网页] [调研报告] [视频生成] [更多]     │
│                                                         │
│                     TeleChat 专家                       │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐      │
│  │ 专家1   │ │ 专家2   │ │ 专家3   │ │ 专家4   │      │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘      │
└─────────────────────────────────────────────────────────┘
```

**待办**:
- [ ] 创建首页布局
- [ ] 问候语组件（根据时间显示）
- [ ] 输入框占位（Phase 2 实现完整功能）
- [ ] 快捷操作按钮（占位）
- [ ] 专家卡片区域（占位，Phase 3 实现）

---

### Phase 1 文件清单

```
src/
├── app/
│   ├── (auth)/
│   │   ├── layout.tsx          # 认证页面布局
│   │   ├── login/
│   │   │   └── page.tsx        # 登录页
│   │   └── register/
│   │       └── page.tsx        # 注册页
│   └── (main)/
│       ├── layout.tsx          # 主应用布局（含 AppLayout）
│       └── page.tsx            # 首页
├── components/
│   └── layout/
│       ├── app-layout.tsx      # 主布局容器
│       ├── sidebar.tsx         # 侧边栏主组件
│       ├── sidebar-header.tsx  # Logo + 折叠
│       ├── sidebar-nav.tsx     # 导航菜单
│       ├── sidebar-section.tsx # 通用 section
│       └── user-menu.tsx       # 用户菜单
└── components/
    └── home/
        └── greeting.tsx        # 问候语组件
```

---

### Phase 1 实现顺序

```
Step 1: 认证页面
  └── (auth)/layout.tsx → login/page.tsx → register/page.tsx

Step 2: 主布局骨架
  └── app-layout.tsx → sidebar.tsx → (main)/layout.tsx

Step 3: Sidebar 细化
  └── sidebar-header.tsx → sidebar-nav.tsx → sidebar-section.tsx

Step 4: 用户菜单
  └── user-menu.tsx

Step 5: 首页
  └── (main)/page.tsx → greeting.tsx
```

---

## Phase 2：会话核心功能

**目标**：实现聊天主流程

| 序号 | 模块 | 涉及 API | 说明 |
|------|------|----------|------|
| 2.1 | 会话列表 | `GET /api/conversations` | 左侧"任务记录"区域 |
| 2.2 | 新建会话 | `POST /api/conversations` | 点击"新建任务"触发 |
| 2.3 | 会话详情页 | `GET /api/conversations/:id` | 聊天主界面路由 |
| 2.4 | 消息列表 | `GET /api/conversations/:id/messages` | 历史消息展示 |
| 2.5 | 聊天输入框 | `POST /api/chat` (SSE) | 流式响应，使用 AI SDK |
| 2.6 | 消息气泡 | - | user/assistant 不同样式 |
| 2.7 | 删除会话 | `DELETE /api/conversations/:id` | 会话列表项操作 |

### 组件清单
- `components/chat/conversation-list.tsx`
- `components/chat/conversation-item.tsx`
- `components/chat/chat-input.tsx`
- `components/chat/message-list.tsx`
- `components/chat/message-bubble.tsx`
- `app/(main)/chat/[id]/page.tsx`
- `hooks/use-conversations.ts`
- `hooks/use-chat.ts`
- `lib/api/conversations.ts`
- `lib/api/chat.ts`
- `stores/conversation-store.ts`

---

## Phase 3：专家模块

**目标**：实现专家浏览与选择

| 序号 | 模块 | 涉及 API | 说明 |
|------|------|----------|------|
| 3.1 | 专家列表页 | `GET /api/experts` | "探索专家"入口 |
| 3.2 | 专家卡片 | - | 首页底部展示区 |
| 3.3 | 专家详情弹窗 | `GET /api/experts/:id` | 查看专家详情 |
| 3.4 | 使用专家对话 | `POST /api/conversations` | 指定 expertId 创建会话 |

### 组件清单
- `components/experts/expert-card.tsx`
- `components/experts/expert-grid.tsx`
- `components/experts/expert-detail-dialog.tsx`
- `app/(main)/experts/page.tsx`
- `hooks/use-experts.ts`
- `lib/api/experts.ts`

---

## Phase 4：增强功能

**目标**：完善用户体验

| 序号 | 模块 | 涉及 API | 说明 |
|------|------|----------|------|
| 4.1 | 全局搜索 | - | 搜索会话/专家 |
| 4.2 | 个人设置页 | `GET/PATCH /api/users/profile` | 修改昵称、头像 |
| 4.3 | 修改密码 | `PATCH /api/users/password` | 安全设置 |
| 4.4 | 快捷操作栏 | - | "定时任务"、"制作网页"等按钮 |
| 4.5 | 会话重命名 | `PATCH /api/conversations/:id` | 编辑会话标题 |

### 组件清单
- `components/layout/search-dialog.tsx`
- `app/(main)/settings/page.tsx`
- `app/(main)/settings/password/page.tsx`

---

## Phase 5：管理后台（可选）

**目标**：RBAC 权限管理

| 序号 | 模块 | 涉及 API | 权限要求 |
|------|------|----------|----------|
| 5.1 | 角色列表 | `GET /api/roles` | `role:read` |
| 5.2 | 角色管理 | `POST/PATCH/DELETE /api/roles` | `role:create/update/delete` |
| 5.3 | 权限分配 | `PUT /api/roles/:id/permissions` | `role:update` |
| 5.4 | 用户角色分配 | `PUT /api/users/:id/roles` | `user:update` |

---

## 开发优先级建议

```
Week 1: Phase 1 (布局 + 认证)
Week 2: Phase 2.1 - 2.4 (会话列表 + 历史消息)
Week 3: Phase 2.5 - 2.7 (聊天核心 + 流式响应)
Week 4: Phase 3 (专家模块)
Week 5: Phase 4 (增强功能)
Week 6+: Phase 5 (按需)
```

---

## API 客户端待补充

```typescript
// lib/api/conversations.ts
// lib/api/chat.ts
// lib/api/experts.ts
// lib/api/users.ts
// lib/api/roles.ts (Phase 5)
// lib/api/permissions.ts (Phase 5)
```
