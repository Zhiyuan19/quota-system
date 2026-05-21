# Conversation 模块开发计划

## 目标

管理用户的对话会话，支持创建、查询、重命名、删除。

## API 端点

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| GET | /api/conversations | 获取会话列表 | 是 |
| POST | /api/conversations | 创建新会话 | 是 |
| GET | /api/conversations/:id | 获取会话详情 | 是 |
| PATCH | /api/conversations/:id | 更新会话 (重命名) | 是 |
| DELETE | /api/conversations/:id | 删除会话 | 是 |
| GET | /api/conversations/:id/messages | 获取消息列表 | 是 |
| GET | /api/conversations/search | 搜索会话 | 是 |

## 实现思路

### 获取会话列表

```
1. 根据 userId 查询 conversations
2. 按 updatedAt 降序排列
3. 支持分页 (page, pageSize)
4. 返回 id, title, expertId, updatedAt
```

### 创建会话

```
1. 验证 expertId (如有) 是否存在
2. 创建 conversation 记录
3. 默认 title = "新对话" 或由首次消息自动生成
4. 返回新会话信息
```

### 获取会话详情

```
1. 根据 id 查询 conversation
2. 校验 userId 所有权
3. 关联查询 expert 信息 (如有)
4. 返回完整会话信息
```

### 获取消息列表

```
1. 校验会话所有权
2. 查询 messages，按 createdAt 升序
3. 支持分页或游标加载
```

### 删除会话

```
1. 校验会话所有权
2. 级联删除关联 messages
3. 删除 conversation
```

### 搜索会话

```
1. 接收 keyword 参数
2. 按 title 模糊匹配 (contains, insensitive)
3. 仅搜索当前用户的会话
4. 按 updatedAt 降序排列
5. 支持分页 (page, pageSize)
6. 返回匹配的会话列表 (id, title, expertId, updatedAt)
```

## 数据权限

所有操作需校验 `conversation.userId === currentUser.id`，防止越权访问。

## 依赖

- PrismaService
- ExpertService (可选，校验 expertId)

## 文件清单

| 文件 | 说明 |
|------|------|
| conversation.controller.ts | 端点定义 |
| conversation.service.ts | 核心逻辑 |
| conversation.module.ts | 模块配置 |
| dto/conversation.dto.ts | 请求/响应 DTO |

## 实现步骤

1. [x] 定义 CreateConversationDto、UpdateConversationDto
2. [x] ConversationService 实现 findAllByUser
3. [x] ConversationService 实现 create
4. [x] ConversationService 实现 findById (含权限校验)
5. [x] ConversationService 实现 update
6. [x] ConversationService 实现 delete
7. [x] ConversationService 实现 getMessages
8. [x] ConversationController 实现各端点
9. [x] 编写单元测试
10. [x] 定义 SearchConversationsDto
11. [x] ConversationService 实现 search
12. [x] ConversationController 实现搜索端点
13. [x] 编写搜索功能单元测试

## 单元测试

### conversation.service.spec.ts

```typescript
describe('ConversationService', () => {
  describe('findAllByUser', () => {
    it('should return paginated conversations');
    it('should order by updatedAt desc');
    it('should return empty array for user with no conversations');
  });

  describe('create', () => {
    it('should create conversation with default title');
    it('should create conversation with expertId');
    it('should throw if expertId invalid');
  });

  describe('findById', () => {
    it('should return conversation with expert');
    it('should throw NotFoundException for non-existent id');
    it('should throw ForbiddenException for other user');
  });

  describe('update', () => {
    it('should update title');
    it('should throw for unauthorized user');
  });

  describe('delete', () => {
    it('should delete conversation and messages');
    it('should throw for unauthorized user');
  });

  describe('getMessages', () => {
    it('should return messages in order');
    it('should support pagination');
  });

  describe('search', () => {
    it('should return conversations matching keyword');
    it('should return empty array for no matches');
    it('should only search current user conversations');
    it('should support pagination');
  });
});
```

## 验收标准

- [x] 能创建新会话
- [x] 能获取当前用户的会话列表
- [x] 能重命名会话
- [x] 能删除会话 (级联删除消息)
- [x] 无法访问其他用户的会话
- [x] 单元测试覆盖率 > 80%
- [x] 能按关键词搜索会话
