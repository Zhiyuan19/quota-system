import { Test, TestingModule } from '@nestjs/testing';
import { ConflictException, UnauthorizedException } from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { ConfigService } from '@nestjs/config';
import * as bcrypt from 'bcrypt';
import { AuthService } from './auth.service';
import { UserService } from '../user/user.service';
import { PrismaService } from '../prisma/prisma.service';
import { TokenService } from './token.service';

jest.mock('bcrypt');

describe('AuthService', () => {
  let service: AuthService;
  let userService: UserService;
  let jwtService: JwtService;

  const mockUser = {
    id: 'user-id-123',
    username: 'testuser',
    passwordHash: 'hashed-password',
    nickname: 'Test User',
    avatar: null,
    createdAt: new Date(),
    updatedAt: new Date(),
  };

  const mockUserWithoutPassword = {
    id: mockUser.id,
    username: mockUser.username,
    nickname: mockUser.nickname,
    avatar: mockUser.avatar,
    createdAt: mockUser.createdAt,
    updatedAt: mockUser.updatedAt,
  };

  const mockUserService = {
    findByUsername: jest.fn(),
    findById: jest.fn(),
    create: jest.fn(),
  };

  const mockJwtService = {
    sign: jest.fn(),
    verify: jest.fn(),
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

  const mockPrismaService = {
    userRole: {
      findMany: jest.fn().mockResolvedValue([]),
    },
    rolePermission: {
      findMany: jest.fn().mockResolvedValue([]),
    },
    permission: {
      findMany: jest.fn().mockResolvedValue([]),
    },
    role: {
      findMany: jest.fn().mockResolvedValue([]),
    },
  };

  const mockTokenService = {
    generateTokens: jest.fn(),
    storeRefreshToken: jest.fn(),
    validateRefreshToken: jest.fn(),
    blacklistAccessToken: jest.fn(),
    revokeDevice: jest.fn(),
    revokeAllDevices: jest.fn(),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        AuthService,
        { provide: UserService, useValue: mockUserService },
        { provide: JwtService, useValue: mockJwtService },
        { provide: ConfigService, useValue: mockConfigService },
        { provide: PrismaService, useValue: mockPrismaService },
        { provide: TokenService, useValue: mockTokenService },
      ],
    }).compile();

    service = module.get<AuthService>(AuthService);
    userService = module.get<UserService>(UserService);
    jwtService = module.get<JwtService>(JwtService);

    jest.clearAllMocks();
  });

  describe('hashPassword', () => {
    it('should return hashed password', async () => {
      (bcrypt.hash as jest.Mock).mockResolvedValue('hashed-password');

      const result = await service.hashPassword('plain-password');

      expect(bcrypt.hash).toHaveBeenCalledWith('plain-password', 10);
      expect(result).toBe('hashed-password');
    });

    it('should generate different hash for same password (salt)', async () => {
      (bcrypt.hash as jest.Mock)
        .mockResolvedValueOnce('hash-1')
        .mockResolvedValueOnce('hash-2');

      const hash1 = await service.hashPassword('same-password');
      const hash2 = await service.hashPassword('same-password');

      expect(hash1).not.toBe(hash2);
    });
  });

  describe('validatePassword', () => {
    it('should return true for correct password', async () => {
      (bcrypt.compare as jest.Mock).mockResolvedValue(true);

      const result = await service.validatePassword('password', 'hashed');

      expect(bcrypt.compare).toHaveBeenCalledWith('password', 'hashed');
      expect(result).toBe(true);
    });

    it('should return false for incorrect password', async () => {
      (bcrypt.compare as jest.Mock).mockResolvedValue(false);

      const result = await service.validatePassword('wrong', 'hashed');

      expect(result).toBe(false);
    });
  });

  describe('generateTokens', () => {
    it('should return accessToken and refreshToken', () => {
      mockJwtService.sign
        .mockReturnValueOnce('access-token')
        .mockReturnValueOnce('refresh-token');

      const result = service.generateTokens('user-id', 'testuser', [
        'user:read',
      ]);

      expect(result).toEqual({
        accessToken: 'access-token',
        refreshToken: 'refresh-token',
      });
    });

    it('should include user id, username and permissions in payload', () => {
      mockJwtService.sign.mockReturnValue('token');

      service.generateTokens('user-id-123', 'testuser', ['user:read']);

      expect(jwtService.sign).toHaveBeenCalledWith({
        sub: 'user-id-123',
        username: 'testuser',
        permissions: ['user:read'],
      });
    });

    it('should use refresh secret for refresh token', () => {
      mockJwtService.sign.mockReturnValue('token');

      service.generateTokens('user-id', 'testuser', []);

      expect(jwtService.sign).toHaveBeenCalledWith(
        { sub: 'user-id', username: 'testuser', permissions: [] },
        expect.objectContaining({
          secret: 'refresh-secret',
          expiresIn: '7d',
        }),
      );
    });
  });

  describe('register', () => {
    const registerDto = {
      username: 'newuser',
      password: 'password123',
      nickname: 'New User',
    };

    it('should create user and return success', async () => {
      mockUserService.findByUsername.mockResolvedValue(null);
      (bcrypt.hash as jest.Mock).mockResolvedValue('hashed-password');
      mockUserService.create.mockResolvedValue(mockUserWithoutPassword);

      const result = await service.register(registerDto);

      expect(userService.findByUsername).toHaveBeenCalledWith('newuser');
      expect(userService.create).toHaveBeenCalledWith({
        username: 'newuser',
        passwordHash: 'hashed-password',
        nickname: 'New User',
      });
      expect(result).toEqual({ success: true });
    });

    it('should throw ConflictException if username exists', async () => {
      mockUserService.findByUsername.mockResolvedValue(mockUser);

      await expect(service.register(registerDto)).rejects.toThrow(
        ConflictException,
      );
      expect(userService.create).not.toHaveBeenCalled();
    });
  });

  describe('login', () => {
    const loginDto = {
      username: 'testuser',
      password: 'correct-password',
    };

    it('should return tokens and store refresh token for valid credentials', async () => {
      mockUserService.findByUsername.mockResolvedValue(mockUser);
      (bcrypt.compare as jest.Mock).mockResolvedValue(true);
      mockTokenService.generateTokens.mockReturnValue({
        accessToken: 'access-token',
        refreshToken: 'refresh-token',
        jti: 'jti-123',
        deviceId: 'default',
      });

      const result = await service.login(loginDto);

      expect(result).toEqual({
        accessToken: 'access-token',
        refreshToken: 'refresh-token',
      });
      expect(mockTokenService.storeRefreshToken).toHaveBeenCalledWith(
        mockUser.id,
        'default',
        'refresh-token',
      );
    });

    it('should use provided deviceId', async () => {
      mockUserService.findByUsername.mockResolvedValue(mockUser);
      (bcrypt.compare as jest.Mock).mockResolvedValue(true);
      mockTokenService.generateTokens.mockReturnValue({
        accessToken: 'access-token',
        refreshToken: 'refresh-token',
        jti: 'jti-123',
        deviceId: 'mobile',
      });

      await service.login(loginDto, 'mobile');

      expect(mockTokenService.generateTokens).toHaveBeenCalledWith(
        mockUser.id,
        mockUser.username,
        [],
        'mobile',
      );
    });

    it('should throw BadRequestException for invalid username', async () => {
      mockUserService.findByUsername.mockResolvedValue(null);

      await expect(service.login(loginDto)).rejects.toThrow('用户名或密码错误');
    });

    it('should throw BadRequestException for invalid password', async () => {
      mockUserService.findByUsername.mockResolvedValue(mockUser);
      (bcrypt.compare as jest.Mock).mockResolvedValue(false);

      await expect(service.login(loginDto)).rejects.toThrow('用户名或密码错误');
    });
  });

  describe('getMe', () => {
    it('should return user with roles and permissions', async () => {
      const mockRoles = [{ id: 'role-1', name: 'admin', description: '管理员' }];
      const mockPermissions = ['user:read', 'user:create'];

      mockUserService.findById.mockResolvedValue(mockUserWithoutPassword);
      mockPrismaService.userRole.findMany.mockResolvedValue([
        { userId: mockUser.id, roleId: 'role-1' },
      ]);
      mockPrismaService.role.findMany.mockResolvedValue(mockRoles);
      mockPrismaService.rolePermission.findMany.mockResolvedValue([
        { roleId: 'role-1', permissionId: 'perm-1' },
        { roleId: 'role-1', permissionId: 'perm-2' },
      ]);
      mockPrismaService.permission.findMany.mockResolvedValue([
        { id: 'perm-1', code: 'user:read' },
        { id: 'perm-2', code: 'user:create' },
      ]);

      const result = await service.getMe(mockUser.id);

      expect(result).toHaveProperty('user');
      expect(result).toHaveProperty('roles');
      expect(result).toHaveProperty('permissions');
      expect(result.user).toEqual(mockUserWithoutPassword);
    });

    it('should throw BadRequestException if user not found', async () => {
      mockUserService.findById.mockResolvedValue(null);

      await expect(service.getMe('non-existent-id')).rejects.toThrow(
        '用户不存在',
      );
    });
  });

  describe('refreshTokens', () => {
    it('should return new tokens for valid refresh token', async () => {
      mockJwtService.verify.mockReturnValue({
        sub: 'user-id-123',
        username: 'testuser',
      });
      mockTokenService.validateRefreshToken.mockResolvedValue(true);
      mockTokenService.generateTokens.mockReturnValue({
        accessToken: 'new-access-token',
        refreshToken: 'new-refresh-token',
        jti: 'new-jti',
        deviceId: 'default',
      });

      const result = await service.refreshTokens('valid-refresh-token');

      expect(jwtService.verify).toHaveBeenCalledWith('valid-refresh-token', {
        secret: 'refresh-secret',
      });
      expect(mockTokenService.validateRefreshToken).toHaveBeenCalledWith(
        'user-id-123',
        'default',
        'valid-refresh-token',
      );
      expect(result).toEqual({
        accessToken: 'new-access-token',
        refreshToken: 'new-refresh-token',
      });
    });

    it('should throw UnauthorizedException if refresh token revoked', async () => {
      mockJwtService.verify.mockReturnValue({
        sub: 'user-id-123',
        username: 'testuser',
      });
      mockTokenService.validateRefreshToken.mockResolvedValue(false);

      await expect(service.refreshTokens('revoked-token')).rejects.toThrow(
        UnauthorizedException,
      );
    });

    it('should throw UnauthorizedException for invalid refresh token', async () => {
      mockJwtService.verify.mockImplementation(() => {
        throw new Error('invalid token');
      });

      await expect(service.refreshTokens('invalid-token')).rejects.toThrow(
        UnauthorizedException,
      );
    });

    it('should throw UnauthorizedException for expired refresh token', async () => {
      mockJwtService.verify.mockImplementation(() => {
        throw new Error('jwt expired');
      });

      await expect(service.refreshTokens('expired-token')).rejects.toThrow(
        UnauthorizedException,
      );
    });
  });

  describe('logout', () => {
    it('should blacklist access token and revoke device', async () => {
      await service.logout('user-id', 'jti-123', 1700000000, 'mobile');

      expect(mockTokenService.blacklistAccessToken).toHaveBeenCalledWith(
        'jti-123',
        1700000000,
      );
      expect(mockTokenService.revokeDevice).toHaveBeenCalledWith(
        'user-id',
        'mobile',
      );
    });

    it('should skip blacklist if jti is undefined', async () => {
      await service.logout('user-id', undefined, undefined, 'default');

      expect(mockTokenService.blacklistAccessToken).not.toHaveBeenCalled();
      expect(mockTokenService.revokeDevice).toHaveBeenCalledWith(
        'user-id',
        'default',
      );
    });
  });

  describe('logoutAll', () => {
    it('should blacklist access token and revoke all devices', async () => {
      await service.logoutAll('user-id', 'jti-123', 1700000000);

      expect(mockTokenService.blacklistAccessToken).toHaveBeenCalledWith(
        'jti-123',
        1700000000,
      );
      expect(mockTokenService.revokeAllDevices).toHaveBeenCalledWith('user-id');
    });

    it('should skip blacklist if jti is undefined', async () => {
      await service.logoutAll('user-id', undefined, undefined);

      expect(mockTokenService.blacklistAccessToken).not.toHaveBeenCalled();
      expect(mockTokenService.revokeAllDevices).toHaveBeenCalledWith('user-id');
    });
  });
});
