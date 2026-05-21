# RBAC 权限模块开发计划

## 目标

基于已有的 Role、Permission、UserRole、RolePermission 表，实现细粒度权限控制系统。

## 数据模型回顾

```
User 1──N UserRole N──1 Role 1──N RolePermission N──1 Permission
```

- **Role**: 角色 (admin, editor, viewer)
- **Permission**: 权限码 (user:create, expert:delete)
- **UserRole**: 用户-角色关联
- **RolePermission**: 角色-权限关联

## API 端点

### 角色管理

| 方法 | 路径 | 说明 | 权限 |
|------|------|------|------|
| GET | /api/roles | 获取角色列表 | role:read |
| POST | /api/roles | 创建角色 | role:create |
| PATCH | /api/roles/:id | 更新角色 | role:update |
| DELETE | /api/roles/:id | 删除角色 | role:delete |
| GET | /api/roles/:id/permissions | 获取角色权限 | role:read |
| PUT | /api/roles/:id/permissions | 设置角色权限 | role:update |

### 权限管理

| 方法 | 路径 | 说明 | 权限 |
|------|------|------|------|
| GET | /api/permissions | 获取权限列表 | permission:read |
| GET | /api/permissions/groups | 按分组获取权限 | permission:read |

### 用户角色管理

| 方法 | 路径 | 说明 | 权限 |
|------|------|------|------|
| GET | /api/users/:id/roles | 获取用户角色 | user:read |
| PUT | /api/users/:id/roles | 设置用户角色 | user:update |

## 实现思路

### 1. JWT Payload 扩展

当前 JWT Payload:
```typescript
{ sub: string; username: string }
```

扩展后:
```typescript
{
  sub: string;
  username: string;
  permissions: string[];  // ['user:create', 'expert:delete']
}
```

> **设计决策**: 将权限码直接嵌入 JWT，避免每次请求查库。权限变更后需重新登录生效。

### 2. 登录流程变更

```
原流程:
1. 校验密码 → 2. 生成 tokens → 3. 返回

新流程:
1. 校验密码
2. 查询用户角色 (UserRole)
3. 查询角色权限 (RolePermission + Permission)
4. 合并去重得到权限码列表
5. 生成 tokens (含 permissions)
6. 返回 tokens + 用户信息 + 角色 + 权限
```

### 3. 权限守卫实现

```typescript
// 装饰器: 标记接口所需权限
@RequirePermissions('user:create', 'user:update')

// Guard: 校验当前用户是否拥有所需权限
PermissionsGuard implements CanActivate {
  canActivate(context) {
    const required = Reflector.get('permissions', handler);
    const user = context.getRequest().user;
    return required.every(p => user.permissions.includes(p));
  }
}
```

### 4. 权限码规范

格式: `{resource}:{action}`

| 分组 | 权限码 | 说明 |
|------|--------|------|
| user | user:create | 创建用户 |
| user | user:read | 查看用户 |
| user | user:update | 更新用户 |
| user | user:delete | 删除用户 |
| role | role:create | 创建角色 |
| role | role:read | 查看角色 |
| role | role:update | 更新角色 (含分配权限) |
| role | role:delete | 删除角色 |
| permission | permission:read | 查看权限列表 |
| expert | expert:create | 创建专家 |
| expert | expert:update | 更新专家 |
| expert | expert:delete | 删除专家 |
| conversation | conversation:delete | 删除会话 |

### 5. 预置数据

系统初始化时需 seed 以下数据:

**角色:**
| name | description |
|------|-------------|
| admin | 系统管理员，拥有全部权限 |
| user | 普通用户，基础权限 |

**admin 角色默认拥有所有权限，user 角色权限按需配置。**

## 文件清单

| 文件 | 说明 |
|------|------|
| **role 模块** | |
| role.controller.ts | 角色 CRUD 端点 |
| role.service.ts | 角色业务逻辑 |
| role.module.ts | 模块配置 |
| dto/role.dto.ts | 请求/响应 DTO |
| **permission 模块** | |
| permission.controller.ts | 权限查询端点 |
| permission.service.ts | 权限业务逻辑 |
| permission.module.ts | 模块配置 |
| **common 守卫/装饰器** | |
| decorators/permissions.decorator.ts | @RequirePermissions 装饰器 |
| guards/permissions.guard.ts | 权限校验 Guard |
| **数据库** | |
| prisma/seed.ts | 初始化角色/权限数据 |

## 实现步骤

### 阶段一: 基础设施

1. [x] 创建 `@RequirePermissions()` 装饰器
2. [x] 创建 `PermissionsGuard`
3. [x] 扩展 `JwtPayload` 类型定义

### 阶段二: Permission 模块

4. [x] 创建 PermissionService (findAll, findByGroup)
5. [x] 创建 PermissionController
6. [x] 创建 PermissionModule

### 阶段三: Role 模块

7. [x] 创建 RoleService (CRUD + 权限分配)
8. [x] 创建 RoleController
9. [x] 创建 RoleModule
10. [x] 创建 DTO (CreateRoleDto, UpdateRoleDto, SetPermissionsDto)

### 阶段四: Auth 模块改造

11. [x] AuthService: 登录时查询用户权限
12. [x] AuthService: generateTokens 增加 permissions 参数
13. [x] JwtStrategy: validate 返回含 permissions 的 payload
14. [x] 登录/注册响应增加 roles 和 permissions 字段

### 阶段五: User 模块扩展

15. [x] UserService: 添加 getUserRoles, setUserRoles 方法
16. [x] UserController: 添加角色管理端点

### 阶段六: Seed 数据

17. [x] 创建 prisma/seed.ts
18. [x] 初始化权限表数据
19. [x] 初始化默认角色
20. [x] 配置 package.json prisma seed 命令

## 单元测试

### permissions.guard.spec.ts

```typescript
describe('PermissionsGuard', () => {
  describe('canActivate', () => {
    it('should return true when user has all required permissions');
    it('should return false when user missing any required permission');
    it('should return true when no permissions required');
    it('should return false when user has no permissions');
  });
});
```

### role.service.spec.ts

```typescript
describe('RoleService', () => {
  describe('findAll', () => {
    it('should return all roles');
  });

  describe('create', () => {
    it('should create role successfully');
    it('should throw ConflictException if name exists');
  });

  describe('update', () => {
    it('should update role successfully');
    it('should throw NotFoundException if role not found');
  });

  describe('delete', () => {
    it('should delete role and related UserRole records');
    it('should throw NotFoundException if role not found');
  });

  describe('setPermissions', () => {
    it('should replace role permissions');
    it('should validate permission ids exist');
  });

  describe('getPermissions', () => {
    it('should return permissions for role');
  });
});
```

### permission.service.spec.ts

```typescript
describe('PermissionService', () => {
  describe('findAll', () => {
    it('should return all permissions');
  });

  describe('findByGroup', () => {
    it('should return permissions grouped by group field');
  });
});
```

### auth.service.spec.ts (扩展)

```typescript
describe('AuthService', () => {
  // ... existing tests ...

  describe('getUserPermissions', () => {
    it('should return merged permissions from all user roles');
    it('should return empty array if user has no roles');
    it('should dedupe permissions from multiple roles');
  });

  describe('login (updated)', () => {
    it('should include permissions in JWT payload');
    it('should return roles and permissions in response');
  });
});
```

### 测试 Mock

```typescript
const mockPrismaService = {
  role: {
    findMany: jest.fn(),
    findUnique: jest.fn(),
    create: jest.fn(),
    update: jest.fn(),
    delete: jest.fn(),
  },
  permission: {
    findMany: jest.fn(),
  },
  userRole: {
    findMany: jest.fn(),
    deleteMany: jest.fn(),
    createMany: jest.fn(),
  },
  rolePermission: {
    findMany: jest.fn(),
    deleteMany: jest.fn(),
    createMany: jest.fn(),
  },
};
```

## 验收标准

### 功能验收

- [ ] 角色 CRUD 正常工作
- [ ] 可为角色分配/移除权限
- [ ] 可为用户分配/移除角色
- [ ] 登录后 JWT 包含权限信息
- [ ] `@RequirePermissions` 装饰器正确拦截无权限请求
- [ ] 无权限访问返回 403 Forbidden
- [ ] Seed 数据正确初始化

### 测试验收

- [ ] PermissionsGuard 单元测试通过
- [ ] RoleService 单元测试通过
- [ ] PermissionService 单元测试通过
- [ ] AuthService 扩展测试通过
- [ ] 单元测试覆盖率 > 80%

### 安全验收

- [ ] 权限管理接口本身需要权限保护
- [ ] 不能删除正在使用的角色 (或级联清理)
- [ ] admin 角色不可删除
