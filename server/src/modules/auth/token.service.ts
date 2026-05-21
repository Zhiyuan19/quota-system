import { randomBytes, randomUUID } from 'crypto';
import { Injectable } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { JwtService } from '@nestjs/jwt';
import { RedisService } from '../redis/redis.service';

function createId(): string {
  // Node.js >= 14.17 支持 randomUUID，这里保留一个安全兜底
  if (typeof randomUUID === 'function') {
    return randomUUID();
  }
  return randomBytes(16).toString('hex');
}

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

  generateTokens(
    userId: string,
    username: string,
    permissions: string[],
    deviceId: string = 'default',
  ) {
    const jti = createId();
    const payload = { sub: userId, username, permissions, jti, deviceId };

    const accessToken = this.jwtService.sign(payload);
    const refreshToken = this.jwtService.sign(payload, {
      secret: this.configService.get<string>('jwt.refreshSecret'),
      expiresIn: this.configService.get<string>('jwt.refreshExpiresIn') || '7d',
    } as any);

    return { accessToken, refreshToken, jti, deviceId };
  }

  async storeRefreshToken(
    userId: string,
    deviceId: string,
    refreshToken: string,
  ): Promise<void> {
    const key = `${this.REFRESH_PREFIX}${userId}:${deviceId}`;
    const ttl = 7 * 24 * 60 * 60; // 7 days
    await this.redisService.set(key, refreshToken, ttl);
    await this.redisService.sadd(`${this.SESSIONS_PREFIX}${userId}`, deviceId);
  }

  async isAccessTokenBlacklisted(jti: string): Promise<boolean> {
    if (!jti) return false;
    return this.redisService.exists(`${this.ACCESS_BLACKLIST_PREFIX}${jti}`);
  }

  async blacklistAccessToken(jti: string, exp: number): Promise<void> {
    if (!jti) return;
    const ttl = exp - Math.floor(Date.now() / 1000);
    if (ttl > 0) {
      await this.redisService.set(
        `${this.ACCESS_BLACKLIST_PREFIX}${jti}`,
        '1',
        ttl,
      );
    }
  }

  async validateRefreshToken(
    userId: string,
    deviceId: string,
    token: string,
  ): Promise<boolean> {
    const key = `${this.REFRESH_PREFIX}${userId}:${deviceId}`;
    const stored = await this.redisService.get(key);
    return stored === token;
  }

  async revokeDevice(userId: string, deviceId: string): Promise<void> {
    await this.redisService.del(`${this.REFRESH_PREFIX}${userId}:${deviceId}`);
    await this.redisService.srem(`${this.SESSIONS_PREFIX}${userId}`, deviceId);
  }

  async revokeAllDevices(userId: string): Promise<void> {
    const devices = await this.redisService.smembers(
      `${this.SESSIONS_PREFIX}${userId}`,
    );
    for (const deviceId of devices) {
      await this.redisService.del(`${this.REFRESH_PREFIX}${userId}:${deviceId}`);
    }
    await this.redisService.del(`${this.SESSIONS_PREFIX}${userId}`);
  }
}
