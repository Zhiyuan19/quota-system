# User 模块开发计划

## 目标

提供用户信息查询和更新功能，作为 Auth 模块的支撑。

## API 端点

### 用户资料 (当前用户操作自己的信息，无需特殊权限)

| 方法 | 路径 | 说明 | 认证 | 权限 |
|------|------|------|------|------|
| GET | /api/users/profile | 获取当前用户详情 | 是 | - |
| PATCH | /api/users/profile | 更新用户资料 | 是 | - |
| PATCH | /api/users/password | 修改密码 | 是 | - |

### 用户角色管理 (管理员操作，需 RBAC 权限)

| 方法 | 路径 | 说明 | 认证 | 权限 |
|------|------|------|------|------|
| GET | /api/users/:id/roles | 获取用户角色 | 是 | user:read |
| PUT | /api/users/:id/roles | 设置用户角色 | 是 | user:update |

## 实现思路

### 获取用户详情

```
1. 从 JWT payload 获取 userId
2. 查询数据库返回用户信息
3. 排除敏感字段 (passwordHash)
```

### 更新资料

```
1. 验证 DTO (nickname、avatar)
2. 更新数据库记录
3. 返回更新后的用户信息
```

### 修改密码

```
1. 验证旧密码
2. 校验新密码格式
3. bcrypt 加密新密码
4. 更新数据库
```

## 依赖

- PrismaService
- AuthService (密码加密/校验)

## 文件清单

| 文件 | 说明 |
|------|------|
| user.controller.ts | 端点定义 |
| user.service.ts | 核心逻辑 |
| user.module.ts | 模块配置 |
| dto/user.dto.ts | 请求/响应 DTO |

## 实现步骤

1. [x] 定义 SetUserRolesDto (RBAC 阶段完成)
2. [x] UserService 实现 findById
3. [x] UserService 实现 findByUsername
4. [x] UserService 实现 create
5. [x] UserService 实现 getUserRoles (RBAC 阶段完成)
6. [x] UserService 实现 setUserRoles (RBAC 阶段完成)
7. [x] UserController 实现角色管理端点 (RBAC 阶段完成)
8. [x] 定义 UpdateProfileDto、UpdatePasswordDto
9. [x] UserService 实现 update (更新昵称/头像)
10. [x] UserService 实现 updatePassword
11. [x] UserController 实现 profile 相关端点
12. [x] 编写/补充单元测试 (17 tests passed)

## 单元测试

### user.service.spec.ts

```typescript
describe('UserService', () => {
  describe('findById', () => {
    it('should return user without passwordHash'); // ✅ 已实现
    it('should return null for non-existent user'); // ✅ 已实现
  });

  describe('findByUsername', () => {
    it('should return user with passwordHash'); // ✅ 已实现
    it('should return null for non-existent username'); // ✅ 已实现
  });

  describe('create', () => {
    it('should create and return new user without passwordHash'); // ✅ 已实现
  });

  describe('getUserRoles', () => {
    it('should return roles for user');
    it('should return empty array if user has no roles');
    it('should throw NotFoundException for non-existent user');
  });

  describe('setUserRoles', () => {
    it('should set user roles');
    it('should throw NotFoundException for non-existent user');
    it('should throw NotFoundException for invalid role ids');
  });

  describe('update', () => {
    it('should update nickname');
    it('should update avatar');
    it('should return updated user without passwordHash');
  });

  describe('updatePassword', () => {
    it('should update password hash');
    it('should throw UnauthorizedException if old password incorrect');
  });
});
```

## 验收标准

- [x] 能获取当前用户完整信息
- [x] 能更新昵称和头像
- [x] 能修改密码
- [x] 敏感字段 (passwordHash) 不暴露给前端
- [x] 单元测试覆盖率 > 80%
