# Expert 模块开发计划

## 目标

管理专家模板 (预设 System Prompt)，支持系统预置和用户自建。

## API 端点

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| GET | /api/experts | 获取专家列表 | 是 |
| GET | /api/experts/:id | 获取专家详情 | 是 |
| POST | /api/experts | 创建自定义专家 | 是 |
| PATCH | /api/experts/:id | 更新专家 | 是 |
| DELETE | /api/experts/:id | 删除专家 | 是 |
| POST | /api/experts/:id/view | 增加浏览计数 | 是 |

---

## Phase 2: 功能增强 (基于 UI 需求)

### 新增功能概览

| 功能 | 说明 | 影响范围 |
|------|------|----------|
| Tab筛选 | 专家社区 / 我的专家 | QueryDto, Service |
| 浏览量 | 展示热度，支持排序 | Schema, Dto, Service |
| 作者信息 | 显示创建者昵称 | Schema, Dto, Service |
| 排序方式 | 流行(浏览量) / 最新 | QueryDto, Service |

### Schema 变更

```prisma
model Expert {
  id           String   @id @default(uuid())
  name         String
  avatar       String?
  description  String
  systemPrompt String   @db.Text
  category     String
  isPublic     Boolean  @default(false)
  viewCount    Int      @default(0)        // 新增: 浏览计数
  creatorId    String?
  creator      User?    @relation(fields: [creatorId], references: [id]) // 新增: 关联用户
  createdAt    DateTime @default(now())
  updatedAt    DateTime @updatedAt

  @@index([isPublic, category])
  @@index([creatorId])
  @@map("experts")
}

model User {
  // ... existing fields
  experts      Expert[]  // 新增: 反向关联
}
```

### QueryExpertDto 变更

```typescript
export class QueryExpertDto extends PaginationDto {
  @IsOptional()
  @IsString()
  category?: string;

  @IsOptional()
  @IsString()
  keyword?: string;

  @IsOptional()
  @IsEnum(['community', 'mine'])
  scope?: 'community' | 'mine';  // 新增: Tab筛选

  @IsOptional()
  @IsEnum(['popular', 'latest'])
  sortBy?: 'popular' | 'latest'; // 新增: 排序方式
}
```

### ExpertListItemDto 变更

```typescript
export class ExpertListItemDto {
  id: string;
  name: string;
  avatar: string | null;
  description: string;
  category: string;
  isPublic: boolean;
  viewCount: number;        // 新增
  creatorId: string | null;
  creatorName: string | null; // 新增: 作者昵称
}
```

### Service 逻辑变更

#### findAll 查询逻辑

```
scope 参数处理:
- community: isPublic = true (仅公开专家)
- mine: creatorId = currentUserId (仅自己的)
- 不传: isPublic = true OR creatorId = currentUserId (原逻辑)

sortBy 参数处理:
- popular: orderBy viewCount DESC
- latest: orderBy createdAt DESC (默认)
```

#### incrementView 新增方法

```
1. 验证专家存在且用户有访问权限
2. viewCount 原子 +1
3. 返回更新后的 viewCount
```

### 实现步骤 (Phase 2)

1. [x] 数据库迁移: 添加 viewCount 字段
2. [x] 数据库迁移: Expert 关联 User 表
3. [x] 更新 QueryExpertDto: 添加 scope, sortBy
4. [x] 更新 ExpertListItemDto: 添加 viewCount, creatorName
5. [x] 更新 findAll: 支持 scope 筛选
6. [x] 更新 findAll: 支持 sortBy 排序
7. [x] 更新 findAll: 查询时 include creator.nickname
8. [x] 新增 incrementView 方法
9. [x] 新增 POST /experts/:id/view 端点
10. [x] 补充单元测试

---

## 实现思路

### 数据分类

| 类型 | creatorId | isPublic | 可见范围 |
|------|-----------|----------|----------|
| 系统预置 | null | true | 所有人 |
| 用户公开 | userId | true | 所有人 |
| 用户私有 | userId | false | 仅创建者 |

### 获取专家列表

```
1. 查询条件:
   - isPublic = true (公开专家)
   - OR creatorId = currentUserId (自己创建的)
2. 支持按 category 筛选
3. 支持关键词搜索 (name, description)
4. 分页返回
```

### 创建专家

```
1. 验证 DTO (name, description, systemPrompt, category)
2. creatorId = currentUserId
3. isPublic 默认 false
4. 保存并返回
```

### 更新/删除权限

- 只能操作 creatorId = currentUserId 的专家
- 系统预置专家 (creatorId = null) 不可修改

## 预置专家示例

| 名称 | 分类 | System Prompt |
|------|------|---------------|
| 通用助手 | general | 你是一个有帮助的AI助手。 |
| 代码专家 | coding | 你是一个资深程序员，擅长... |
| 翻译官 | writing | 你是一个专业翻译... |
| 文案写手 | writing | 你是一个创意文案... |

## 依赖

- PrismaService

## 文件清单

| 文件 | 说明 |
|------|------|
| expert.controller.ts | 端点定义 |
| expert.service.ts | 核心逻辑 |
| expert.module.ts | 模块配置 |
| dto/expert.dto.ts | 请求/响应 DTO |

## 实现步骤

1. [x] 定义 CreateExpertDto、UpdateExpertDto、QueryExpertDto
2. [x] ExpertService 实现 findAll (含筛选逻辑)
3. [x] ExpertService 实现 findById
4. [x] ExpertService 实现 create
5. [x] ExpertService 实现 update (含权限校验)
6. [x] ExpertService 实现 delete (含权限校验)
7. [x] ExpertController 实现各端点
8. [x] 创建种子数据 (预置专家)
9. [x] 编写单元测试

## 单元测试

### expert.service.spec.ts

```typescript
describe('ExpertService', () => {
  describe('findAll', () => {
    it('should return public experts');
    it('should return user private experts');
    it('should filter by category');
    it('should search by keyword');
    it('should paginate results');
    // Phase 2
    it('should filter by scope=community (public only)');
    it('should filter by scope=mine (own only)');
    it('should sort by popular (viewCount desc)');
    it('should sort by latest (createdAt desc)');
    it('should include creatorName in response');
  });

  describe('findById', () => {
    it('should return public expert');
    it('should return own private expert');
    it('should throw for other user private expert');
    it('should throw NotFoundException for non-existent');
  });

  describe('create', () => {
    it('should create expert with creatorId');
    it('should default isPublic to false');
  });

  describe('update', () => {
    it('should update own expert');
    it('should throw ForbiddenException for other expert');
    it('should throw for system expert');
  });

  describe('delete', () => {
    it('should delete own expert');
    it('should throw ForbiddenException for other expert');
    it('should throw for system expert');
  });

  // Phase 2
  describe('incrementView', () => {
    it('should increment viewCount for public expert');
    it('should increment viewCount for own private expert');
    it('should throw ForbiddenException for other private expert');
    it('should throw NotFoundException for non-existent');
  });
});
```

## 验收标准

### Phase 1 (已完成)

- [x] 能获取公开专家列表
- [x] 能获取自己创建的专家
- [x] 能创建私有专家
- [x] 能更新/删除自己的专家
- [x] 无法操作他人专家
- [x] 无法修改系统预置专家
- [x] 单元测试覆盖率 > 80%

### Phase 2 (已完成)

- [x] 支持 scope 筛选 (community/mine)
- [x] 支持 sortBy 排序 (popular/latest)
- [x] 列表返回 viewCount 和 creatorName
- [x] 浏览计数接口正常工作
- [x] 补充 Phase 2 单元测试 (28 个测试全部通过)
