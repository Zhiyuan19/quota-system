# 数据库设计计划

## 目标

定义 Prisma schema，建立核心数据模型和关系。

## 数据模型

### User (用户)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| username | String | 唯一，登录凭证 |
| passwordHash | String | bcrypt 加密 |
| nickname | String | 昵称 |
| avatar | String? | 头像 URL |
| createdAt | DateTime | 创建时间 |
| updatedAt | DateTime | 更新时间 |

### Conversation (会话)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| userId | String | 外键 → User |
| expertId | String? | 外键 → Expert (可选) |
| title | String | 会话标题 |
| createdAt | DateTime | 创建时间 |
| updatedAt | DateTime | 最后活跃时间 |

### Message (消息)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| conversationId | String | 外键 → Conversation |
| role | Enum | user / assistant / system |
| content | Text | 消息内容 |
| attachments | Json? | 附件信息 `[{key, url, type}]` |
| createdAt | DateTime | 创建时间 |

### Expert (专家模板)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| name | String | 专家名称 |
| avatar | String? | 头像 |
| description | String | 描述 |
| systemPrompt | Text | System Prompt |
| category | String | 分类 |
| isPublic | Boolean | 是否公开 |
| creatorId | String? | 创建者 (null=系统预置) |
| createdAt | DateTime | 创建时间 |
| updatedAt | DateTime | 更新时间 |

### Role (角色)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| name | String | 唯一，角色标识 (admin/editor/viewer) |
| description | String? | 角色描述 |
| createdAt | DateTime | 创建时间 |
| updatedAt | DateTime | 更新时间 |

### Permission (权限)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| code | String | 唯一，权限码 (user:create) |
| name | String | 权限名称 (创建用户) |
| group | String | 权限分组 (user/expert/conversation) |
| createdAt | DateTime | 创建时间 |

**权限码示例：**

| group | code | name |
|-------|------|------|
| user | user:create | 创建用户 |
| user | user:delete | 删除用户 |
| expert | expert:manage | 管理专家 |
| conversation | conversation:delete | 删除会话 |

### UserRole (用户-角色关联)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| userId | String | 逻辑外键 → User |
| roleId | String | 逻辑外键 → Role |
| createdAt | DateTime | 创建时间 |

> 唯一约束: (userId, roleId)

### RolePermission (角色-权限关联)

| 字段 | 类型 | 说明 |
|------|------|------|
| id | String (UUID) | 主键 |
| roleId | String | 逻辑外键 → Role |
| permissionId | String | 逻辑外键 → Permission |
| createdAt | DateTime | 创建时间 |

> 唯一约束: (roleId, permissionId)

## ER 关系图 (逻辑关系)

```
User 1──N Conversation 1──N Message
              │
              └── Expert (optional)
              
User 1──N Expert (用户自建)

User 1──N UserRole N──1 Role 1──N RolePermission N──1 Permission
```

> **设计规范**: 所有关联仅为逻辑关系，**不使用物理外键**。
> - 不使用 Prisma `@relation` 装饰器
> - 不创建数据库层面的 FOREIGN KEY 约束
> - 关联字段仅存储 ID，应用层负责数据一致性
> - 删除操作由应用代码处理级联逻辑

## Prisma Schema 示例

```prisma
// ❌ 错误 - 使用了 @relation 物理外键
model Conversation {
  id     String @id
  userId String
  user   User   @relation(fields: [userId], references: [id])
}

// ✅ 正确 - 仅保留逻辑关联字段
model Conversation {
  id     String @id
  userId String // 逻辑关联，不加 @relation
}
```

## 索引设计

| 表 | 索引 | 用途 |
|----|------|------|
| User | username (unique) | 登录查询 |
| Conversation | userId + updatedAt | 用户会话列表 |
| Message | conversationId + createdAt | 消息时间序 |
| Expert | isPublic + category | 公开专家筛选 |
| Expert | creatorId | 用户自建专家 |
| Role | name (unique) | 角色名查询 |
| Permission | code (unique) | 权限码查询 |
| Permission | group | 权限分组筛选 |
| UserRole | (userId, roleId) unique | 用户角色唯一 |
| UserRole | roleId | 角色反查用户 |
| RolePermission | (roleId, permissionId) unique | 角色权限唯一 |
| RolePermission | permissionId | 权限反查角色 |

## 实现步骤

1. [x] 创建 `prisma/schema.prisma`
2. [x] 定义 User model
3. [x] 定义 Conversation model
4. [x] 定义 Message model + MessageRole enum
5. [x] 定义 Expert model
6. [ ] 定义 Role model
7. [ ] 定义 Permission model
8. [ ] 定义 UserRole model
9. [ ] 定义 RolePermission model
10. [x] 添加索引
11. [x] 创建 PrismaModule 全局服务
12. [ ] 生成 Prisma Client

## 测试

数据库层不需要单元测试，通过各模块集成测试覆盖。
