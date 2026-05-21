# Ant Design X 重构计划

> 使用 `@ant-design/x` 组件库重构聊天模块

## 一、可行性评估

| 维度 | 现状 | 评估 |
|------|------|------|
| **UI 体系** | shadcn/ui + Tailwind | ⚠️ antd-x 使用 antd token 系统，需配置 `ConfigProvider` 融合 |
| **聊天组件** | 自研 (Bubble/Input/List) | ✅ 完全可被 antd-x 替代 |
| **流式处理** | 自定义 buffer + interval flush | ✅ antd-x 原生支持流式渲染 |
| **状态管理** | Zustand + React Query | ✅ 可保留，antd-x 组件为受控/非受控模式 |
| **思考过程** | ThinkingProcess 组件 | ⚠️ antd-x 的 `ThoughtChain` 可替代，但需适配 |

**结论：可行，建议渐进式重构。**

---

## 二、组件映射

| 现有组件 | Ant Design X 替代 | 备注 |
|----------|------------------|------|
| `MessageBubble` | `Bubble` | 支持 avatar、loading、流式 |
| `MessageList` | `Bubble.List` | 内置虚拟滚动 |
| `ChatInput` | `Sender` | 支持附件、语音、自定义 actions |
| `ConversationList` | `Conversations` | 会话管理、分组、菜单 |
| `ThinkingProcess` | `ThoughtChain` | 展示推理过程 |
| 图片附件预览 | `Attachments` | 文件上传/预览 |

---

## 三、重构阶段

### Phase 1: 基础设施 (1-2天)

**目标**：搭建 antd-x 运行环境，确保与现有样式体系共存

1. **安装依赖**
   ```bash
   pnpm add @ant-design/x antd
   ```

2. **配置 antd 主题与 Tailwind 共存**
   - 在 `src/components/providers.tsx` 添加 `ConfigProvider`
   - 配置 CSS 变量映射，使 antd 颜色与 Tailwind 主题一致
   - 示例配置：
     ```tsx
     import { ConfigProvider } from 'antd';
     
     <ConfigProvider
       theme={{
         token: {
           colorPrimary: 'hsl(var(--primary))',
           colorBgContainer: 'hsl(var(--card))',
           colorText: 'hsl(var(--foreground))',
           colorBorder: 'hsl(var(--border))',
         },
       }}
     >
       {children}
     </ConfigProvider>
     ```

3. **创建适配层目录**
   ```
   src/components/chat-x/
   ├── index.ts
   ├── chat-bubble.tsx
   ├── chat-sender.tsx
   ├── chat-conversations.tsx
   └── thinking-chain.tsx
   ```

### Phase 2: 核心聊天 UI (2-3天)

**目标**：替换消息气泡和输入框

#### 2.1 重构 MessageBubble → Bubble

- 映射 `role` → `placement` (`user` → `end`, `assistant` → `start`)
- 适配 `avatar`、`loading`、`typing` 状态
- 保留自定义 Markdown 渲染

```tsx
// src/components/chat-x/chat-bubble.tsx
import { Bubble } from '@ant-design/x';
import type { BubbleProps } from '@ant-design/x';

const roles: BubbleProps['roles'] = {
  user: {
    placement: 'end',
    avatar: { icon: <User className="h-4 w-4" /> },
    className: 'bg-primary text-primary-foreground',
  },
  assistant: {
    placement: 'start',
    avatar: { icon: <Bot className="h-4 w-4" /> },
    className: 'bg-card border border-border',
  },
};

interface ChatBubbleListProps {
  messages: Message[];
  streamingContent?: string;
  isStreaming?: boolean;
}

export function ChatBubbleList({ messages, streamingContent, isStreaming }: ChatBubbleListProps) {
  const items = messages.map((m) => ({
    key: m.id,
    role: m.role,
    content: m.content,
  }));

  if (isStreaming && streamingContent) {
    items.push({
      key: 'streaming',
      role: 'assistant',
      content: streamingContent,
      typing: true,
    });
  }

  return <Bubble.List items={items} roles={roles} />;
}
```

#### 2.2 重构 MessageList → Bubble.List

- 接入现有 `useMessages` hook
- 配置 `roles` 定义用户/AI 样式
- 处理无限滚动加载历史消息

#### 2.3 重构 ChatInput → Sender

- 映射 `onSend`、`loading`、`onCancel`
- 配置 `actions` 添加附件按钮
- 迁移 `useImageAttachments` 逻辑

```tsx
// src/components/chat-x/chat-sender.tsx
import { Sender, Attachments } from '@ant-design/x';

interface ChatSenderProps {
  onSend: (content: string, images?: string[]) => void;
  onStop?: () => void;
  isStreaming?: boolean;
  disabled?: boolean;
}

export function ChatSender({ onSend, onStop, isStreaming, disabled }: ChatSenderProps) {
  const [value, setValue] = useState('');
  const [attachments, setAttachments] = useState<string[]>([]);

  return (
    <Sender
      value={value}
      onChange={setValue}
      loading={isStreaming}
      disabled={disabled}
      onSubmit={() => {
        onSend(value, attachments.length > 0 ? attachments : undefined);
        setValue('');
        setAttachments([]);
      }}
      onCancel={onStop}
      actions={(_, info) => (
        <>
          <Attachments
            beforeUpload={(file) => {
              // 处理图片上传
              return false;
            }}
          />
          {info.defaultNode}
        </>
      )}
    />
  );
}
```

### Phase 3: 会话管理 (1-2天)

**目标**：替换会话列表组件

1. **重构 ConversationList → Conversations**
   - 适配无限滚动加载
   - 配置 `menu` 支持重命名/删除

```tsx
// src/components/chat-x/chat-conversations.tsx
import { Conversations } from '@ant-design/x';

interface ChatConversationsProps {
  items: Conversation[];
  activeKey?: string;
  onActiveChange: (key: string) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

export function ChatConversations({
  items,
  activeKey,
  onActiveChange,
  onRename,
  onDelete,
}: ChatConversationsProps) {
  return (
    <Conversations
      items={items.map((c) => ({
        key: c.id,
        label: c.title,
      }))}
      activeKey={activeKey}
      onActiveChange={onActiveChange}
      menu={(conversation) => ({
        items: [
          { key: 'rename', label: '重命名' },
          { key: 'delete', label: '删除', danger: true },
        ],
        onClick: ({ key }) => {
          if (key === 'delete') onDelete(conversation.key);
          // rename 需要弹窗处理
        },
      })}
    />
  );
}
```

### Phase 4: 高级功能 (1-2天)

**目标**：适配思考过程、快捷提示词等高级功能

1. **适配 ThinkingProcess → ThoughtChain**
   ```tsx
   import { ThoughtChain } from '@ant-design/x';
   
   <ThoughtChain
     items={[
       { title: '思考过程', content: thinkingContent, status: isStreaming ? 'pending' : 'success' },
     ]}
   />
   ```

2. **接入 Prompts 组件**（快捷提示词）
   ```tsx
   import { Prompts } from '@ant-design/x';
   
   <Prompts
     items={[
       { key: '1', label: '帮我写一封邮件' },
       { key: '2', label: '总结这篇文章' },
     ]}
     onItemClick={(item) => handlePromptSelect(item.label)}
   />
   ```

3. **优化 Attachments 集成**
   - 支持拖拽上传
   - 图片预览

---

## 四、文件变更清单

### 新增文件

```
src/components/chat-x/
├── index.ts                 # 导出入口
├── chat-bubble.tsx          # 消息气泡封装
├── chat-sender.tsx          # 输入框封装
├── chat-conversations.tsx   # 会话列表封装
├── thinking-chain.tsx       # 思考过程封装
└── prompts-panel.tsx        # 快捷提示词封装
```

### 修改文件

| 文件 | 变更内容 |
|------|----------|
| `src/components/providers.tsx` | 添加 antd `ConfigProvider` |
| `src/app/(main)/chat/[id]/page.tsx` | 替换为 chat-x 组件 |
| `src/app/(main)/page.tsx` | 替换为 chat-x 组件 |
| `package.json` | 添加 `@ant-design/x` 和 `antd` 依赖 |
| `tailwind.config.ts` | 可能需要调整样式冲突 |

### 保留文件（重构完成后可删除）

```
src/components/chat/
├── chat-input.tsx
├── conversation-item.tsx
├── conversation-list.tsx
├── message-bubble.tsx
├── message-list.tsx
└── thinking-process.tsx
```

---

## 五、风险与缓解

| 风险 | 影响 | 缓解措施 |
|------|------|----------|
| 样式冲突 | 高 | 使用 `prefixCls` 隔离 antd 样式，保留 Tailwind 全局样式 |
| 包体积增加 | 中 | 按需引入 antd 组件，配合 tree-shaking |
| 流式兼容性 | 中 | 复用现有 `useChat` 逻辑，仅替换 UI 层 |
| 主题不一致 | 中 | 映射 Tailwind CSS 变量到 antd token |
| 暗色模式 | 低 | 配置 antd 暗色算法，与 next-themes 联动 |

---

## 六、验收标准

- [ ] Phase 1: antd-x 组件可正常渲染，样式与现有主题一致
- [ ] Phase 2: 消息发送、流式响应、停止生成功能正常
- [ ] Phase 3: 会话列表增删改查功能正常
- [ ] Phase 4: 思考过程展示正常，附件上传功能正常
- [ ] 包体积增加不超过 100KB (gzipped)
- [ ] 暗色模式切换正常

---

## 七、时间估算

| 阶段 | 工时 | 备注 |
|------|------|------|
| Phase 1 | 1-2 天 | 基础设施搭建 |
| Phase 2 | 2-3 天 | 核心聊天 UI |
| Phase 3 | 1-2 天 | 会话管理 |
| Phase 4 | 1-2 天 | 高级功能 |
| 测试与调优 | 1-2 天 | 兼容性、性能 |
| **总计** | **6-11 天** | |

---

## 八、后续建议

1. **先做 PoC**：单独创建 `/chat-x/[id]` 路由验证，不影响现有功能
2. **保留现有实现**：重构期间两套并行，便于回退
3. **优先级**：`Bubble` → `Sender` → `Conversations`（按用户可见影响排序）
4. **文档同步**：更新 `TECH_STACK.md` 记录新增依赖
