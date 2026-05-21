# Redis Token 管理计划

## 目标

使用 Redis 实现 JWT Token 的主动失效管理，支持用户退出登录、Token 黑名单、单设备登录等场景。

## 设计方案

### 方案选择：Token 黑名单 + Refresh Token 白名单

| 策略 | 说明 | 优缺点 |
|------|------|--------|
| **Access Token 黑名单** | 退出时将 Access Token 加入黑名单 | 存储量小（仅存失效的），查询每次请求 |
| **Refresh Token 白名单** | 登录时存储 Refresh Token，刷新/退出时删除 | 可实现单设备登录、强制下线 |

采用**混合方案**：Access Token 黑名单 + Refresh Token 白名单。

### Redis Key 设计

```
# Access Token 黑名单（存 jti，TTL = token剩余有效期）
token:blacklist:{jti}  ->  "1"

# Refresh Token 白名单（存用户维度，支持多设备）
token:refresh:{userId}:{deviceId}  ->  {refreshToken}

# 可选：用户所有会话（用于"退出所有设备"）
token:sessions:{userId}  ->  Set<deviceId>
```

### Token Payload 扩展

```typescript
interface JwtPayload {
  sub: string;        // userId
  username: string;
  permissions: string[];
  jti: string;        // 新增：唯一标识，用于黑名单
  deviceId?: string;  // 可选：设备标识
}
```

## API 变更

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| POST | /api/auth/logout | 退出当前设备 | 是 |
| POST | /api/auth/logout-all | 退出所有设备 | 是 |

## 实现步骤

### 1. 扩展 RedisService

```typescript
// src/modules/redis/redis.service.ts

// 新增方法
async exists(key: string): Promise<boolean> {
  return (await this.client.exists(key)) === 1;
}

async sadd(key: string, ...members: string[]): Promise<number> {
  return this.client.sadd(key, ...members);
}

async smembers(key: string): Promise<string[]> {
  return this.client.smembers(key);
}

async srem(key: string, ...members: string[]): Promise<number> {
  return this.client.srem(key, ...members);
}
```

### 2. 创建 TokenService

```typescript
// src/modules/auth/token.service.ts

@Injectable()
export class TokenService {
  private readonly ACCESS_BLACKLIST_PREFIX = 'token:blacklist:';
  private readonly REFRESH_PREFIX = 'token:refresh:';
  private readonly SESSIONS_PREFIX = 'token:sessions:';

  constructor(
    private redisService: RedisService,
    private jwtService: JwtService,
    private configService: ConfigService,
  ) {}

  // 生成带 jti 的 Token
  generateTokens(userId: string, username: string, permissions: string[], deviceId?: string) {
    const jti = uuidv4();
    const payload = { sub: userId, username, permissions, jti, deviceId };

    const accessToken = this.jwtService.sign(payload);
    const refreshToken = this.jwtService.sign(payload, {
      secret: this.configService.get<string>('jwt.refreshSecret'),
      expiresIn: this.configService.get<string>('jwt.refreshExpiresIn') || '7d',
    });

    return { accessToken, refreshToken, jti };
  }

  // 存储 Refresh Token（登录时调用）
  async storeRefreshToken(userId: string, deviceId: string, refreshToken: string): Promise<void> {
    const key = `${this.REFRESH_PREFIX}${userId}:${deviceId}`;
    const ttl = 7 * 24 * 60 * 60; // 7d
    await this.redisService.set(key, refreshToken, ttl);
    await this.redisService.sadd(`${this.SESSIONS_PREFIX}${userId}`, deviceId);
  }

  // 检查 Access Token 是否在黑名单
  async isAccessTokenBlacklisted(jti: string): Promise<boolean> {
    return this.redisService.exists(`${this.ACCESS_BLACKLIST_PREFIX}${jti}`);
  }

  // 将 Access Token 加入黑名单
  async blacklistAccessToken(jti: string, exp: number): Promise<void> {
    const ttl = exp - Math.floor(Date.now() / 1000);
    if (ttl > 0) {
      await this.redisService.set(`${this.ACCESS_BLACKLIST_PREFIX}${jti}`, '1', ttl);
    }
  }

  // 验证 Refresh Token
  async validateRefreshToken(userId: string, deviceId: string, token: string): Promise<boolean> {
    const key = `${this.REFRESH_PREFIX}${userId}:${deviceId}`;
    const stored = await this.redisService.get(key);
    return stored === token;
  }

  // 删除单设备 Token（退出登录）
  async revokeDevice(userId: string, deviceId: string): Promise<void> {
    await this.redisService.del(`${this.REFRESH_PREFIX}${userId}:${deviceId}`);
    await this.redisService.srem(`${this.SESSIONS_PREFIX}${userId}`, deviceId);
  }

  // 删除所有设备 Token（退出所有设备）
  async revokeAllDevices(userId: string): Promise<void> {
    const devices = await this.redisService.smembers(`${this.SESSIONS_PREFIX}${userId}`);
    for (const deviceId of devices) {
      await this.redisService.del(`${this.REFRESH_PREFIX}${userId}:${deviceId}`);
    }
    await this.redisService.del(`${this.SESSIONS_PREFIX}${userId}`);
  }
}
```

### 3. 修改 JwtStrategy

```typescript
// src/modules/auth/jwt.strategy.ts

@Injectable()
export class JwtStrategy extends PassportStrategy(Strategy) {
  constructor(
    configService: ConfigService,
    private tokenService: TokenService,
  ) {
    super({
      jwtFromRequest: ExtractJwt.fromAuthHeaderAsBearerToken(),
      ignoreExpiration: false,
      secretOrKey: configService.get<string>('jwt.secret'),
      passReqToCallback: true,
    });
  }

  async validate(req: Request, payload: JwtPayload): Promise<JwtPayload> {
    // 检查黑名单
    if (payload.jti && await this.tokenService.isAccessTokenBlacklisted(payload.jti)) {
      throw new UnauthorizedException('Token has been revoked');
    }

    return {
      sub: payload.sub,
      username: payload.username,
      permissions: payload.permissions || [],
      jti: payload.jti,
      deviceId: payload.deviceId,
    };
  }
}
```

### 4. AuthService 改造

```typescript
// src/modules/auth/auth.service.ts

async login(dto: LoginDto, deviceId: string = 'default') {
  // ... 验证逻辑不变 ...

  const permissions = await this.getUserPermissions(user.id);
  const tokens = this.tokenService.generateTokens(user.id, user.username, permissions, deviceId);
  
  // 存储 Refresh Token
  await this.tokenService.storeRefreshToken(user.id, deviceId, tokens.refreshToken);
  
  return { accessToken: tokens.accessToken, refreshToken: tokens.refreshToken };
}

async logout(userId: string, jti: string, exp: number, deviceId: string): Promise<void> {
  // Access Token 加入黑名单
  await this.tokenService.blacklistAccessToken(jti, exp);
  // 删除 Refresh Token
  await this.tokenService.revokeDevice(userId, deviceId);
}

async logoutAll(userId: string, jti: string, exp: number): Promise<void> {
  await this.tokenService.blacklistAccessToken(jti, exp);
  await this.tokenService.revokeAllDevices(userId);
}

async refreshTokens(refreshToken: string, deviceId: string = 'default') {
  try {
    const payload = this.jwtService.verify(refreshToken, {
      secret: this.configService.get<string>('jwt.refreshSecret'),
    });

    // 验证 Refresh Token 是否有效
    const isValid = await this.tokenService.validateRefreshToken(payload.sub, deviceId, refreshToken);
    if (!isValid) {
      throw new UnauthorizedException('Refresh token has been revoked');
    }

    const permissions = await this.getUserPermissions(payload.sub);
    const tokens = this.tokenService.generateTokens(payload.sub, payload.username, permissions, deviceId);
    
    // 更新存储的 Refresh Token
    await this.tokenService.storeRefreshToken(payload.sub, deviceId, tokens.refreshToken);
    
    return { accessToken: tokens.accessToken, refreshToken: tokens.refreshToken };
  } catch {
    throw new UnauthorizedException('Invalid refresh token');
  }
}
```

### 5. AuthController 新增端点

```typescript
// src/modules/auth/auth.controller.ts

@UseGuards(JwtAuthGuard)
@Post('logout')
async logout(@CurrentUser() user: JwtPayload) {
  await this.authService.logout(user.sub, user.jti, user.exp, user.deviceId || 'default');
  return { success: true };
}

@UseGuards(JwtAuthGuard)
@Post('logout-all')
async logoutAll(@CurrentUser() user: JwtPayload) {
  await this.authService.logoutAll(user.sub, user.jti, user.exp);
  return { success: true };
}
```

## 文件清单

| 文件 | 操作 | 说明 |
|------|------|------|
| src/modules/redis/redis.service.ts | 修改 | 新增 exists/sadd/smembers/srem 方法 |
| src/modules/auth/token.service.ts | 新建 | Token 管理核心逻辑 |
| src/modules/auth/jwt.strategy.ts | 修改 | 增加黑名单检查 |
| src/modules/auth/auth.service.ts | 修改 | 集成 TokenService |
| src/modules/auth/auth.controller.ts | 修改 | 新增 logout/logout-all 端点 |
| src/modules/auth/auth.module.ts | 修改 | 注入 TokenService 和 RedisModule |
| src/common/decorators/current-user.decorator.ts | 修改 | JwtPayload 增加 jti/exp/deviceId |

## 实现顺序

1. [x] 扩展 RedisService 方法
2. [x] 扩展 JwtPayload 类型定义
3. [x] 创建 TokenService
4. [x] 修改 AuthService 集成 TokenService
5. [x] 修改 JwtStrategy 增加黑名单校验
6. [x] AuthController 新增 logout 端点
7. [ ] 编写单元测试
8. [ ] 编写集成测试

## 验收标准

- [ ] 登录后 Refresh Token 存入 Redis
- [ ] 退出登录后 Access Token 失效（黑名单）
- [ ] 退出登录后 Refresh Token 失效（无法刷新）
- [ ] 退出所有设备后所有 Token 失效
- [ ] Token 过期后 Redis 自动清理（TTL）
- [ ] 单元测试覆盖率 > 80%

## 安全考虑

- Access Token 黑名单 TTL 与 Token 剩余有效期一致，避免无限增长
- Refresh Token 采用白名单机制，未存储即无效
- 支持设备维度管理，可扩展为"踢出指定设备"
- jti 使用 UUIDv4，防止碰撞
