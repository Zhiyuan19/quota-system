# TeleChat API 接口文档

> **基础路径**: `/api`  
> **认证方式**: JWT Bearer Token（除特别标注 `@Public` 的接口外，均需认证）

---

## 目录

1. [认证模块 (Auth)](#1-认证模块-auth)
2. [用户模块 (Users)](#2-用户模块-users)
3. [会话模块 (Conversations)](#3-会话模块-conversations)
4. [聊天模块 (Chat)](#4-聊天模块-chat)
5. [专家模块 (Experts)](#5-专家模块-experts)
6. [角色模块 (Roles)](#6-角色模块-roles)
7. [权限模块 (Permissions)](#7-权限模块-permissions)
8. [模型配置模块 (Model Configs)](#8-模型配置模块-model-configs)
9. [上传模块 (Upload)](#9-上传模块-upload)

---

## 1. 认证模块 (Auth)

### 1.1 用户注册

```
POST /api/auth/register
```

**认证**: 不需要 (`@Public`)

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| username | string | ✅ | 最少3个字符 | 用户名 |
| password | string | ✅ | 最少6个字符 | 密码 |
| nickname | string | ✅ | 最少2个字符 | 昵称 |

**响应体**:
```json
{
  "success": true
}
```

---

### 1.2 用户登录

```
POST /api/auth/login
```

**认证**: 不需要 (`@Public`)

**请求头** (可选):
| 字段 | 类型 | 说明 |
|------|------|------|
| x-device-id | string | 设备标识，用于多设备管理，默认 `default` |

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| username | string | ✅ | 用户名 |
| password | string | ✅ | 密码 |

**响应体**:
```json
{
  "accessToken": "string",
  "refreshToken": "string"
}
```

---

### 1.3 刷新Token

```
POST /api/auth/refresh
```

**认证**: 不需要 (`@Public`)

**请求头** (可选):
| 字段 | 类型 | 说明 |
|------|------|------|
| x-device-id | string | 设备标识，需与登录时一致 |

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| refreshToken | string | ✅ | 刷新令牌 |

**响应体**:
```json
{
  "accessToken": "string",
  "refreshToken": "string"
}
```

---

### 1.4 获取当前用户信息

```
GET /api/auth/me
```

**认证**: 需要 JWT Token

**响应体**:
```json
{
  "user": {
    "id": "uuid",
    "username": "string",
    "nickname": "string",
    "avatar": "string | null",
    "createdAt": "datetime",
    "updatedAt": "datetime"
  },
  "roles": [
    {
      "id": "uuid",
      "name": "string",
      "description": "string | null"
    }
  ],
  "permissions": ["user:read", "user:create"]
}
```

---

### 1.5 退出登录（当前设备）

```
POST /api/auth/logout
```

**认证**: 需要 JWT Token

**说明**: 退出当前设备登录，将当前 Access Token 加入黑名单，删除当前设备的 Refresh Token。

**响应体**:
```json
{
  "success": true
}
```

---

### 1.6 退出登录（所有设备）

```
POST /api/auth/logout-all
```

**认证**: 需要 JWT Token

**说明**: 退出所有设备登录，将当前 Access Token 加入黑名单，删除用户所有设备的 Refresh Token。适用于修改密码后强制下线或账号安全场景。

**响应体**:
```json
{
  "success": true
}
```

---

## 2. 用户模块 (Users)

> 所有接口都需要 JWT 认证

### 2.1 获取个人资料

```
GET /api/users/profile
```

**响应体**:
```json
{
  "id": "uuid",
  "username": "string",
  "nickname": "string",
  "avatar": "string | null",
  "createdAt": "datetime",
  "updatedAt": "datetime"
}
```

---

### 2.2 更新个人资料

```
PATCH /api/users/profile
```

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| nickname | string | ❌ | 最少1个字符 | 昵称 |
| avatar | string | ❌ | 有效URL | 头像地址 |

**响应体**: 更新后的用户对象

---

### 2.3 修改密码

```
PATCH /api/users/password
```

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| oldPassword | string | ✅ | 最少1个字符 | 旧密码 |
| newPassword | string | ✅ | 最少6个字符 | 新密码 |

**响应体**:
```json
{ "success": true }
```

---

### 2.4 获取用户角色

```
GET /api/users/:id/roles
```

**权限**: `user:read`

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 用户ID |

**响应体**: 角色列表

---

### 2.5 设置用户角色

```
PUT /api/users/:id/roles
```

**权限**: `user:update`

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 用户ID |

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| roleIds | string[] | ✅ | UUID v4 数组 | 角色ID列表 |

**响应体**:
```json
{ "success": true }
```

---

## 3. 会话模块 (Conversations)

> 所有接口都需要 JWT 认证

### 3.1 获取会话列表

```
GET /api/conversations
```

**查询参数**:
| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| page | number | ❌ | 1 | 页码 (≥1) |
| pageSize | number | ❌ | 20 | 每页条数 (1-100) |

**响应体**:
```json
{
  "data": [
    {
      "id": "uuid",
      "title": "string",
      "expertId": "uuid | null",
      "updatedAt": "datetime"
    }
  ],
  "total": 100,
  "page": 1,
  "pageSize": 20
}
```

---

### 3.2 创建会话

```
POST /api/conversations
```

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| title | string | ❌ | 1-100字符 | 会话标题 |
| expertId | string | ❌ | UUID | 关联专家ID |
| modelConfigId | string | ❌ | UUID | 模型配置ID（会话绑定的模型） |

**响应体**: 创建的会话对象

---

### 3.3 获取会话详情

```
GET /api/conversations/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 会话ID |

**响应体**:
```json
{
  "id": "uuid",
  "title": "string",
  "expertId": "uuid | null",
  "modelConfigId": "uuid | null",
  "updatedAt": "datetime",
  "createdAt": "datetime",
  "expert": {
    "id": "uuid",
    "name": "string",
    "avatar": "string | null",
    "description": "string"
  }
}
```

---

### 3.4 更新会话

```
PATCH /api/conversations/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 会话ID |

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| title | string | ✅ | 1-100字符 | 会话标题 |

**响应体**: 更新后的会话对象

---

### 3.5 删除会话

```
DELETE /api/conversations/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 会话ID |

**响应体**:
```json
{ "success": true }
```

---

### 3.6 获取会话消息

```
GET /api/conversations/:id/messages
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 会话ID |

**查询参数**:
| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| page | number | ❌ | 1 | 页码 |
| pageSize | number | ❌ | 20 | 每页条数 |

**响应体**:
```json
{
  "data": [
    {
      "id": "uuid",
      "role": "user | assistant | system",
      "content": "string",
      "reasoningContent": "string | null",
      "attachments": {},
      "createdAt": "datetime"
    }
  ],
  "total": 100,
  "page": 1,
  "pageSize": 20
}
```

---

### 3.7 搜索会话

```
GET /api/conversations/search
```

**查询参数**:
| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| keyword | string | ✅ | - | 搜索关键词 (1-100字符) |
| page | number | ❌ | 1 | 页码 (≥1) |
| pageSize | number | ❌ | 20 | 每页条数 (1-100) |

**响应体**:
```json
{
  "items": [
    {
      "id": "uuid",
      "title": "string",
      "expertId": "uuid | null",
      "updatedAt": "datetime"
    }
  ],
  "total": 10,
  "page": 1,
  "pageSize": 20,
  "totalPages": 1
}
```

**说明**: 按会话标题模糊搜索，仅搜索当前用户的会话，按更新时间降序排列。

---

## 4. 聊天模块 (Chat)

> 所有接口都需要 JWT 认证  
> 响应格式：**Server-Sent Events (SSE)**

### 4.1 发送消息

```
POST /api/chat/send
```

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| conversationId | string | ❌ | 会话ID（不传则创建新会话） |
| content | string | ✅ | 消息内容 |
| images | string[] | ❌ | 图片数组（支持 Base64 Data URL 或公网 URL） |
| expertId | string | ❌ | 专家ID |
| modelConfigId | string | ❌ | 模型配置ID（不传则使用用户默认配置） |

**images 格式说明**:
- Base64: `"data:image/png;base64,iVBORw0KGgo..."` （推荐，无需上传）
- 公网 URL: `"https://example.com/image.png"` （需大模型能访问）

**响应**: SSE 流
```
Content-Type: text/event-stream

data: {"type":"meta","conversationId":"uuid","messageId":"uuid"}

data: {"type":"reasoning","content":"思维链片段"}

data: {"type":"content","content":"部分"}

data: {"type":"content","content":"响应"}

data: [DONE]
```

**事件类型**:
| type | 说明 | 字段 |
|------|------|------|
| meta | 元数据 | conversationId, messageId |
| reasoning | 思维链片段 | content |
| content | 内容片段 | content |
| error | 错误 | error |
| done | 完成 | - |

**说明**：reasoning 仅在模型输出思维链时出现，可能与 content 交错。

---

### 4.2 重新生成

```
POST /api/chat/regenerate
```

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| conversationId | string | ✅ | 会话ID |

**响应**: SSE 流（格式同上）

**说明**：Dify provider 暂不支持重新生成。

---

## 5. 专家模块 (Experts)

> 所有接口都需要 JWT 认证

### 5.1 获取专家列表

```
GET /api/experts
```

**查询参数**:
| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| page | number | ❌ | 1 | 页码 |
| pageSize | number | ❌ | 20 | 每页条数 |
| category | string | ❌ | - | 分类筛选 |
| keyword | string | ❌ | - | 关键词搜索 |
| scope | string | ❌ | - | 筛选范围：`community`(公开) / `mine`(我的) |
| sortBy | string | ❌ | latest | 排序方式：`popular`(浏览量) / `latest`(最新) |

**响应体**:
```json
{
  "items": [
    {
      "id": "uuid",
      "name": "string",
      "avatar": "string | null",
      "description": "string",
      "category": "string",
      "isPublic": true,
      "viewCount": 100,
      "creatorId": "uuid | null",
      "creatorName": "string | null"
    }
  ],
  "total": 100,
  "page": 1,
  "pageSize": 20,
  "totalPages": 5
}
```

---

### 5.2 获取专家详情

```
GET /api/experts/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 专家ID |

**响应体**:
```json
{
  "id": "uuid",
  "name": "string",
  "avatar": "string | null",
  "description": "string",
  "systemPrompt": "string",
  "category": "string",
  "isPublic": true,
  "creatorId": "uuid | null",
  "createdAt": "datetime",
  "updatedAt": "datetime"
}
```

---

### 5.3 创建专家

```
POST /api/experts
```

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| name | string | ✅ | 1-50字符 | 名称 |
| avatar | string | ❌ | ≤255字符 | 头像URL |
| description | string | ✅ | 1-200字符 | 描述 |
| systemPrompt | string | ✅ | 1-10000字符 | 系统提示词 |
| category | string | ✅ | 1-50字符 | 分类 |
| isPublic | boolean | ❌ | - | 是否公开 |

**响应体**: 创建的专家对象

---

### 5.4 更新专家

```
PATCH /api/experts/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 专家ID |

**请求体**: 同创建，所有字段可选

**响应体**: 更新后的专家对象

---

### 5.5 删除专家

```
DELETE /api/experts/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 专家ID |

**响应体**:
```json
{ "success": true }
```

---

### 5.6 增加浏览计数

```
POST /api/experts/:id/view
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 专家ID |

**说明**: 用户查看专家详情时调用，浏览计数 +1。仅能对公开专家或自己创建的私有专家进行操作。

**响应体**:
```json
{
  "viewCount": 101
}
```

---

## 6. 角色模块 (Roles)

> 所有接口都需要 JWT 认证及相应权限

### 6.1 获取角色列表

```
GET /api/roles
```

**权限**: `role:read`

**响应体**: 角色数组

---

### 6.2 创建角色

```
POST /api/roles
```

**权限**: `role:create`

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| name | string | ✅ | ≤50字符 | 角色名称 |
| description | string | ❌ | ≤200字符 | 描述 |

**响应体**: 创建的角色对象

---

### 6.3 更新角色

```
PATCH /api/roles/:id
```

**权限**: `role:update`

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 角色ID |

**请求体**: 同创建，所有字段可选

**响应体**: 更新后的角色对象

---

### 6.4 删除角色

```
DELETE /api/roles/:id
```

**权限**: `role:delete`

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 角色ID |

**响应体**:
```json
{ "success": true }
```

---

### 6.5 获取角色权限

```
GET /api/roles/:id/permissions
```

**权限**: `role:read`

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 角色ID |

**响应体**: 权限列表

---

### 6.6 设置角色权限

```
PUT /api/roles/:id/permissions
```

**权限**: `role:update`

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 角色ID |

**请求体**:
| 字段 | 类型 | 必填 | 校验规则 | 说明 |
|------|------|------|----------|------|
| permissionIds | string[] | ✅ | UUID v4 数组 | 权限ID列表 |

**响应体**:
```json
{ "success": true }
```

---

## 7. 权限模块 (Permissions)

> 所有接口都需要 JWT 认证及 `permission:read` 权限

### 7.1 获取权限列表

```
GET /api/permissions
```

**权限**: `permission:read`

**响应体**: 权限数组
```json
[
  {
    "id": "uuid",
    "code": "user:read",
    "name": "查看用户",
    "group": "用户管理",
    "createdAt": "datetime"
  }
]
```

---

### 7.2 按分组获取权限

```
GET /api/permissions/groups
```

**权限**: `permission:read`

**响应体**: 按 group 分组的权限对象

---

## 8. 模型配置模块 (Model Configs)

> 所有接口都需要 JWT 认证  
> 用户可配置多种 LLM 模型，在聊天时选择使用哪个配置

### 8.1 获取支持的 Provider 列表

```
GET /api/model-configs/providers
```

**响应体**:
```json
[
  {
    "id": "openai",
    "name": "OpenAI",
    "requiresApiKey": true,
    "requiresBaseUrl": false,
    "defaultBaseUrl": "https://api.openai.com/v1",
    "extraFields": [],
    "popularModels": ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo"]
  },
  {
    "id": "dify",
    "name": "Dify",
    "requiresApiKey": true,
    "requiresBaseUrl": true,
    "extraFields": [],
    "popularModels": []
  },
  {
    "id": "doubao",
    "name": "豆包 (火山引擎)",
    "requiresApiKey": true,
    "requiresBaseUrl": false,
    "defaultBaseUrl": "https://ark.cn-beijing.volces.com/api/v3",
    "extraFields": [],
    "popularModels": ["doubao-seed-1-8-251228", "doubao-seed-1-6-251015"]
  },
  {
    "id": "glm",
    "name": "GLM (智谱AI)",
    "requiresApiKey": true,
    "requiresBaseUrl": false,
    "defaultBaseUrl": "https://open.bigmodel.cn/api/paas/v4",
    "extraFields": [],
    "popularModels": ["glm-4-7-251222"]
  },
  {
    "id": "kimi",
    "name": "Kimi (月之暗面)",
    "requiresApiKey": true,
    "requiresBaseUrl": false,
    "defaultBaseUrl": "https://api.moonshot.cn/v1",
    "extraFields": [],
    "popularModels": ["kimi-k2-thinking-251104"]
  },
  {
    "id": "telechat",
    "name": "TeleChat (星辰)",
    "requiresApiKey": false,
    "requiresBaseUrl": true,
    "defaultBaseUrl": "https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35",
    "extraFields": [
      { "key": "appId", "label": "App ID", "required": true, "type": "string" },
      { "key": "appKey", "label": "App Key", "required": true, "type": "password" },
      { "key": "orderNum", "label": "Order Num", "required": true, "type": "string" }
    ],
    "popularModels": ["telechat-35b"]
  },
  {
    "id": "custom",
    "name": "自定义 (OpenAI 兼容)",
    "requiresApiKey": false,
    "requiresBaseUrl": true,
    "extraFields": [],
    "popularModels": []
  }
]
```

---

### 8.2 获取我的模型配置列表

```
GET /api/model-configs
```

**响应体**:
```json
[
  {
    "id": "uuid",
    "name": "我的GPT-4",
    "provider": "openai",
    "model": "gpt-4o",
    "baseUrl": "https://api.openai.com/v1",
    "apiKey": "****1234",
    "extra": null,
    "isDefault": true,
    "createdAt": "datetime",
    "updatedAt": "datetime"
  }
]
```

**说明**: `apiKey` 和 `extra` 中的敏感字段会脱敏显示

---

### 8.3 获取配置详情

```
GET /api/model-configs/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 配置ID |

**响应体**: 模型配置对象（敏感字段脱敏）

---

### 8.4 创建模型配置

```
POST /api/model-configs
```

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| name | string | ✅ | 配置名称（用户自定义，如"我的GPT-4"） |
| provider | string | ✅ | Provider类型：openai/dify/doubao/glm/kimi/telechat/custom |
| model | string | 视provider | 具体模型名称（Dify 可不传，服务端默认 `dify-chat`） |
| baseUrl | string | 视provider | API端点（dify/telechat/custom必填） |
| apiKey | string | 视provider | API密钥（openai/dify/doubao/glm/kimi必填） |
| extra | object | 视provider | Provider特有参数（telechat必填appId/appKey/orderNum） |
| isDefault | boolean | ❌ | 是否设为默认配置 |

**响应体**: 创建的配置对象

---

### 8.5 更新模型配置

```
PATCH /api/model-configs/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 配置ID |

**请求体**: 同创建，所有字段可选

**响应体**: 更新后的配置对象

---

### 8.6 删除模型配置

```
DELETE /api/model-configs/:id
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 配置ID |

**响应体**:
```json
{ "success": true }
```

---

### 8.7 设为默认配置

```
POST /api/model-configs/:id/default
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 配置ID |

**说明**: 设置指定配置为默认，会自动取消原有默认配置

**响应体**: 更新后的配置对象

---

### 8.8 测试连通性

```
POST /api/model-configs/:id/test
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| id | string | 配置ID |

**说明**: 使用配置向 LLM 发送测试消息，验证连通性

**响应体**:
```json
{
  "success": true,
  "message": "连接成功"
}
```

**失败响应**:
```json
{
  "success": false,
  "error": "LLM API error: 401"
}
```

---

## 9. 上传模块 (Upload)

> 所有接口都需要 JWT 认证  
> 用于上传图片/文件到 MinIO 存储，获取可访问的 URL

### 9.1 上传图片

```
POST /api/upload/image
```

**Content-Type**: `multipart/form-data`

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| file | File | ✅ | 图片文件 |

**文件限制**:
- 允许格式: `jpg`, `png`, `gif`, `webp`
- 最大大小: `10MB`

**响应体**:
```json
{
  "key": "uuid.png",
  "url": "https://minio.../uuid.png?...",
  "filename": "原始文件名.png",
  "size": 102400,
  "mimeType": "image/png"
}
```

---

### 9.2 上传文件

```
POST /api/upload/file
```

**Content-Type**: `multipart/form-data`

**请求体**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| file | File | ✅ | 文件 |

**文件限制**:
- 允许格式: `pdf`, `doc`, `docx`, `txt`, `md`
- 最大大小: `20MB`

**响应体**: 同上传图片

---

### 9.3 获取文件访问 URL

```
GET /api/upload/:key
```

**路径参数**:
| 参数 | 类型 | 说明 |
|------|------|------|
| key | string | 文件 key（上传时返回） |

**说明**: 返回预签名 URL，有效期 1 小时

**响应体**:
```json
{
  "url": "https://minio.../uuid.png?X-Amz-..."
}
```

---

## 附录

### A. 通用分页响应格式

```json
{
  "data": [],
  "total": 100,
  "page": 1,
  "pageSize": 20
}
```

### B. 通用错误响应

```json
{
  "statusCode": 400,
  "message": "错误信息",
  "error": "Bad Request"
}
```

### C. 认证 Header

```
Authorization: Bearer <accessToken>
```

### D. 数据模型枚举

**MessageRole**:
- `user` - 用户消息
- `assistant` - 助手回复
- `system` - 系统消息
