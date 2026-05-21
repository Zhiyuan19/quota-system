# Auth 模块开发计划

## 目标

实现用户注册、登录、Token 刷新、获取当前用户信息。

## API 端点

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| POST | /api/auth/register | 用户注册 | 否 |
| POST | /api/auth/login | 用户登录 | 否 |
| POST | /api/auth/refresh | 刷新 Token | 否 |
| GET | /api/auth/me | 获取当前用户 | 是 |
| POST | /api/auth/logout | 退出当前设备 | 是 |
| POST | /api/auth/logout-all | 退出所有设备 | 是 |

## 实现思路

### 注册流程

```
1. 验证 DTO (username格式、密码长度、昵称)
2. 检查 username 是否已存在
3. bcrypt 加密密码
4. 创建用户记录
5. 生成 JWT tokens
6. 返回 tokens + 用户信息
```

### 登录流程

```
1. 验证 DTO
2. 根据 username 查找用户
3. 校验密码
4. 生成 JWT tokens
5. 返回 tokens + 用户信息
```

### Token 机制

- **Access Token**: 短期有效 (15 分钟)，用于 API 认证
- **Refresh Token**: 长期有效 (7 天)，用于刷新 Access Token
- 两者使用不同的 secret
- Token 包含 `jti` (唯一标识) 和 `deviceId` (设备标识)

### Redis Token 管理

- **Access Token 黑名单**：退出时将 jti 加入黑名单，TTL = 剩余有效期
- **Refresh Token 白名单**：登录时存储，退出时删除
- **多设备支持**：通过 `x-device-id` header 区分设备

```
# Redis Key 结构
token:blacklist:{jti}              -> "1"           # Access Token 黑名单
token:refresh:{userId}:{deviceId}  -> refreshToken  # Refresh Token 白名单
token:sessions:{userId}            -> Set<deviceId> # 用户所有会话
```

### 安全考虑

- 密码 bcrypt 加盐哈希 (rounds=10)
- 登录失败不透露具体原因 (统一返回"用户名或密码错误")
- Refresh Token 存 Redis 实现主动失效（已实现）
- 退出登录后 Token 立即失效

## 依赖

- UserService (查询/创建用户)
- PrismaService (数据库操作)

## 文件清单

| 文件 | 说明 |
|------|------|
| auth.controller.ts | 端点定义 |
| auth.service.ts | 核心逻辑 |
| auth.module.ts | 模块配置 |
| jwt.strategy.ts | Passport JWT 策略（含黑名单校验） |
| token.service.ts | Token 管理（Redis 黑名单/白名单） |
| dto/auth.dto.ts | 请求/响应 DTO |

## 实现步骤

1. [ ] UserService 添加 findByUsername、create 方法
2. [ ] AuthService 实现 register 方法
3. [ ] AuthService 实现 login 方法
4. [ ] AuthController 实现 register 端点
5. [ ] AuthController 实现 login 端点
6. [ ] AuthController 实现 me 端点 (关联用户详情)
7. [ ] 编写单元测试
8. [ ] 编写集成测试

## 单元测试

### auth.service.spec.ts

```typescript
describe('AuthService', () => {
  describe('hashPassword', () => {
    it('should return hashed password');
    it('should generate different hash for same password');
  });

  describe('validatePassword', () => {
    it('should return true for correct password');
    it('should return false for incorrect password');
  });

  describe('generateTokens', () => {
    it('should return accessToken and refreshToken');
    it('should include user id in payload');
  });

  describe('register', () => {
    it('should create user and return tokens');
    it('should throw if email exists');
  });

  describe('login', () => {
    it('should return tokens for valid credentials');
    it('should throw UnauthorizedException for invalid username');
    it('should throw UnauthorizedException for invalid password');
  });

  describe('refreshTokens', () => {
    it('should return new tokens for valid refresh token');
    it('should throw for invalid refresh token');
    it('should throw for expired refresh token');
  });
});
```

### 测试依赖 Mock

```typescript
const mockUserService = {
  findByUsername: jest.fn(),
  create: jest.fn(),
  findById: jest.fn(),
};

const mockJwtService = {
  sign: jest.fn(),
  verify: jest.fn(),
};
```

## 验收标准

- [x] 注册成功返回 tokens 和用户信息
- [x] 重复用户名注册返回 409 Conflict
- [x] 登录成功返回 tokens
- [x] 错误密码返回 401 Unauthorized
- [x] Access Token 过期后可用 Refresh Token 刷新
- [x] 退出登录后 Access Token 失效（黑名单）
- [x] 退出登录后 Refresh Token 失效（无法刷新）
- [x] 退出所有设备后所有 Token 失效
- [ ] 单元测试覆盖率 > 80%
