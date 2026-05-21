import { Test, TestingModule } from '@nestjs/testing';
import { ConfigService } from '@nestjs/config';
import { JwtService } from '@nestjs/jwt';
import { TokenService } from './token.service';
import { RedisService } from '../redis/redis.service';

describe('TokenService', () => {
  let service: TokenService;
  let redisService: RedisService;
  let jwtService: JwtService;

  const mockRedisService = {
    get: jest.fn(),
    set: jest.fn(),
    del: jest.fn(),
    exists: jest.fn(),
    sadd: jest.fn(),
    smembers: jest.fn(),
    srem: jest.fn(),
  };

  const mockJwtService = {
    sign: jest.fn(),
  };

  const mockConfigService = {
    get: jest.fn((key: string) => {
      const config: Record<string, string> = {
        'jwt.refreshSecret': 'refresh-secret',
        'jwt.refreshExpiresIn': '7d',
      };
      return config[key];
    }),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        TokenService,
        { provide: RedisService, useValue: mockRedisService },
        { provide: JwtService, useValue: mockJwtService },
        { provide: ConfigService, useValue: mockConfigService },
      ],
    }).compile();

    service = module.get<TokenService>(TokenService);
    redisService = module.get<RedisService>(RedisService);
    jwtService = module.get<JwtService>(JwtService);

    jest.clearAllMocks();
  });

  describe('generateTokens', () => {
    it('should generate tokens with jti and deviceId', () => {
      mockJwtService.sign
        .mockReturnValueOnce('access-token')
        .mockReturnValueOnce('refresh-token');

      const result = service.generateTokens(
        'user-id',
        'testuser',
        ['user:read'],
        'mobile',
      );

      expect(result.accessToken).toBe('access-token');
      expect(result.refreshToken).toBe('refresh-token');
      expect(result.deviceId).toBe('mobile');
      expect(result.jti).toEqual(expect.any(String));
      expect(result.jti.length).toBeGreaterThan(0);

      expect(jwtService.sign).toHaveBeenCalledWith({
        sub: 'user-id',
        username: 'testuser',
        permissions: ['user:read'],
        jti: result.jti,
        deviceId: 'mobile',
      });
    });

    it('should use default deviceId when not provided', () => {
      mockJwtService.sign.mockReturnValue('token');

      const result = service.generateTokens('user-id', 'testuser', []);

      expect(result.deviceId).toBe('default');
    });
  });

  describe('storeRefreshToken', () => {
    it('should store refresh token in Redis with TTL', async () => {
      await service.storeRefreshToken('user-id', 'mobile', 'refresh-token');

      expect(redisService.set).toHaveBeenCalledWith(
        'token:refresh:user-id:mobile',
        'refresh-token',
        7 * 24 * 60 * 60,
      );
      expect(redisService.sadd).toHaveBeenCalledWith(
        'token:sessions:user-id',
        'mobile',
      );
    });
  });

  describe('isAccessTokenBlacklisted', () => {
    it('should return true if token is blacklisted', async () => {
      mockRedisService.exists.mockResolvedValue(true);

      const result = await service.isAccessTokenBlacklisted('jti-123');

      expect(redisService.exists).toHaveBeenCalledWith(
        'token:blacklist:jti-123',
      );
      expect(result).toBe(true);
    });

    it('should return false if token is not blacklisted', async () => {
      mockRedisService.exists.mockResolvedValue(false);

      const result = await service.isAccessTokenBlacklisted('jti-123');

      expect(result).toBe(false);
    });

    it('should return false if jti is empty', async () => {
      const result = await service.isAccessTokenBlacklisted('');

      expect(redisService.exists).not.toHaveBeenCalled();
      expect(result).toBe(false);
    });
  });

  describe('blacklistAccessToken', () => {
    it('should add token to blacklist with correct TTL', async () => {
      const now = Math.floor(Date.now() / 1000);
      const exp = now + 600; // 10 minutes from now

      await service.blacklistAccessToken('jti-123', exp);

      expect(redisService.set).toHaveBeenCalledWith(
        'token:blacklist:jti-123',
        '1',
        expect.any(Number),
      );
    });

    it('should not blacklist if token already expired', async () => {
      const now = Math.floor(Date.now() / 1000);
      const exp = now - 100; // already expired

      await service.blacklistAccessToken('jti-123', exp);

      expect(redisService.set).not.toHaveBeenCalled();
    });

    it('should skip if jti is empty', async () => {
      await service.blacklistAccessToken('', Date.now() / 1000 + 600);

      expect(redisService.set).not.toHaveBeenCalled();
    });
  });

  describe('validateRefreshToken', () => {
    it('should return true if token matches stored value', async () => {
      mockRedisService.get.mockResolvedValue('refresh-token');

      const result = await service.validateRefreshToken(
        'user-id',
        'mobile',
        'refresh-token',
      );

      expect(redisService.get).toHaveBeenCalledWith(
        'token:refresh:user-id:mobile',
      );
      expect(result).toBe(true);
    });

    it('should return false if token does not match', async () => {
      mockRedisService.get.mockResolvedValue('different-token');

      const result = await service.validateRefreshToken(
        'user-id',
        'mobile',
        'refresh-token',
      );

      expect(result).toBe(false);
    });

    it('should return false if no token stored', async () => {
      mockRedisService.get.mockResolvedValue(null);

      const result = await service.validateRefreshToken(
        'user-id',
        'mobile',
        'refresh-token',
      );

      expect(result).toBe(false);
    });
  });

  describe('revokeDevice', () => {
    it('should delete refresh token and remove from sessions', async () => {
      await service.revokeDevice('user-id', 'mobile');

      expect(redisService.del).toHaveBeenCalledWith(
        'token:refresh:user-id:mobile',
      );
      expect(redisService.srem).toHaveBeenCalledWith(
        'token:sessions:user-id',
        'mobile',
      );
    });
  });

  describe('revokeAllDevices', () => {
    it('should delete all refresh tokens for user', async () => {
      mockRedisService.smembers.mockResolvedValue(['mobile', 'desktop', 'web']);

      await service.revokeAllDevices('user-id');

      expect(redisService.smembers).toHaveBeenCalledWith(
        'token:sessions:user-id',
      );
      expect(redisService.del).toHaveBeenCalledWith(
        'token:refresh:user-id:mobile',
      );
      expect(redisService.del).toHaveBeenCalledWith(
        'token:refresh:user-id:desktop',
      );
      expect(redisService.del).toHaveBeenCalledWith(
        'token:refresh:user-id:web',
      );
      expect(redisService.del).toHaveBeenCalledWith('token:sessions:user-id');
    });

    it('should handle user with no devices', async () => {
      mockRedisService.smembers.mockResolvedValue([]);

      await service.revokeAllDevices('user-id');

      expect(redisService.del).toHaveBeenCalledWith('token:sessions:user-id');
    });
  });
});
