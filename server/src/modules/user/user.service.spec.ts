import { Test, TestingModule } from '@nestjs/testing';
import { NotFoundException, UnauthorizedException } from '@nestjs/common';
import * as bcrypt from 'bcrypt';
import { UserService } from './user.service';
import { PrismaService } from '../prisma/prisma.service';

jest.mock('bcrypt');

describe('UserService', () => {
  let service: UserService;
  let prisma: PrismaService;

  const mockUser = {
    id: 'user-id-123',
    username: 'testuser',
    passwordHash: 'hashed-password',
    nickname: 'Test User',
    avatar: null,
    createdAt: new Date(),
    updatedAt: new Date(),
  };

  const mockRole = {
    id: 'role-id-1',
    name: 'user',
    description: '普通用户',
    createdAt: new Date(),
    updatedAt: new Date(),
  };

  const mockPrismaService = {
    user: {
      findUnique: jest.fn(),
      create: jest.fn(),
      update: jest.fn(),
    },
    userRole: {
      findMany: jest.fn(),
      deleteMany: jest.fn(),
      createMany: jest.fn(),
    },
    role: {
      findMany: jest.fn(),
    },
    $transaction: jest.fn(),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        UserService,
        { provide: PrismaService, useValue: mockPrismaService },
      ],
    }).compile();

    service = module.get<UserService>(UserService);
    prisma = module.get<PrismaService>(PrismaService);

    jest.clearAllMocks();
  });

  describe('findById', () => {
    it('should return user without passwordHash', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);

      const result = await service.findById('user-id-123');

      expect(prisma.user.findUnique).toHaveBeenCalledWith({
        where: { id: 'user-id-123' },
      });
      expect(result).not.toHaveProperty('passwordHash');
      expect(result).toEqual({
        id: mockUser.id,
        username: mockUser.username,
        nickname: mockUser.nickname,
        avatar: mockUser.avatar,
        createdAt: mockUser.createdAt,
        updatedAt: mockUser.updatedAt,
      });
    });

    it('should return null for non-existent user', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(null);

      const result = await service.findById('non-existent-id');

      expect(result).toBeNull();
    });
  });

  describe('findByUsername', () => {
    it('should return user with passwordHash', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);

      const result = await service.findByUsername('testuser');

      expect(prisma.user.findUnique).toHaveBeenCalledWith({
        where: { username: 'testuser' },
      });
      expect(result).toEqual(mockUser);
      expect(result).toHaveProperty('passwordHash');
    });

    it('should return null for non-existent username', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(null);

      const result = await service.findByUsername('non-existent');

      expect(result).toBeNull();
    });
  });

  describe('create', () => {
    it('should create and return new user without passwordHash', async () => {
      mockPrismaService.user.create.mockResolvedValue(mockUser);

      const createData = {
        username: 'testuser',
        passwordHash: 'hashed-password',
        nickname: 'Test User',
      };

      const result = await service.create(createData);

      expect(prisma.user.create).toHaveBeenCalledWith({ data: createData });
      expect(result).not.toHaveProperty('passwordHash');
      expect(result.username).toBe('testuser');
      expect(result.nickname).toBe('Test User');
    });
  });

  describe('getUserRoles', () => {
    it('should return roles for user', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      mockPrismaService.userRole.findMany.mockResolvedValue([
        { userId: mockUser.id, roleId: mockRole.id },
      ]);
      mockPrismaService.role.findMany.mockResolvedValue([mockRole]);

      const result = await service.getUserRoles(mockUser.id);

      expect(result).toEqual([mockRole]);
    });

    it('should return empty array if user has no roles', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      mockPrismaService.userRole.findMany.mockResolvedValue([]);

      const result = await service.getUserRoles(mockUser.id);

      expect(result).toEqual([]);
    });

    it('should throw NotFoundException for non-existent user', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(null);

      await expect(service.getUserRoles('non-existent')).rejects.toThrow(
        NotFoundException,
      );
    });
  });

  describe('setUserRoles', () => {
    it('should set user roles', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      mockPrismaService.role.findMany.mockResolvedValue([mockRole]);
      mockPrismaService.$transaction.mockResolvedValue(undefined);

      await service.setUserRoles(mockUser.id, [mockRole.id]);

      expect(mockPrismaService.$transaction).toHaveBeenCalled();
    });

    it('should throw NotFoundException for non-existent user', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(null);

      await expect(
        service.setUserRoles('non-existent', ['role-1']),
      ).rejects.toThrow(NotFoundException);
    });

    it('should throw NotFoundException for invalid role ids', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      mockPrismaService.role.findMany.mockResolvedValue([]);

      await expect(
        service.setUserRoles(mockUser.id, ['invalid-role']),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('update', () => {
    it('should update nickname', async () => {
      const updated = { ...mockUser, nickname: 'New Nickname' };
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      mockPrismaService.user.update.mockResolvedValue(updated);

      const result = await service.update(mockUser.id, {
        nickname: 'New Nickname',
      });

      expect(result.nickname).toBe('New Nickname');
      expect(result).not.toHaveProperty('passwordHash');
    });

    it('should update avatar', async () => {
      const updated = { ...mockUser, avatar: 'https://example.com/avatar.png' };
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      mockPrismaService.user.update.mockResolvedValue(updated);

      const result = await service.update(mockUser.id, {
        avatar: 'https://example.com/avatar.png',
      });

      expect(result.avatar).toBe('https://example.com/avatar.png');
    });

    it('should throw NotFoundException for non-existent user', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(null);

      await expect(
        service.update('non-existent', { nickname: 'Test' }),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('updatePassword', () => {
    it('should update password hash', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      (bcrypt.compare as jest.Mock).mockResolvedValue(true);
      (bcrypt.hash as jest.Mock).mockResolvedValue('new-hashed-password');
      mockPrismaService.user.update.mockResolvedValue(mockUser);

      await service.updatePassword(mockUser.id, 'oldPassword', 'newPassword');

      expect(bcrypt.compare).toHaveBeenCalledWith(
        'oldPassword',
        mockUser.passwordHash,
      );
      expect(bcrypt.hash).toHaveBeenCalledWith('newPassword', 10);
      expect(mockPrismaService.user.update).toHaveBeenCalledWith({
        where: { id: mockUser.id },
        data: { passwordHash: 'new-hashed-password' },
      });
    });

    it('should throw UnauthorizedException if old password incorrect', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(mockUser);
      (bcrypt.compare as jest.Mock).mockResolvedValue(false);

      await expect(
        service.updatePassword(mockUser.id, 'wrongPassword', 'newPassword'),
      ).rejects.toThrow(UnauthorizedException);
    });

    it('should throw NotFoundException for non-existent user', async () => {
      mockPrismaService.user.findUnique.mockResolvedValue(null);

      await expect(
        service.updatePassword('non-existent', 'old', 'new'),
      ).rejects.toThrow(NotFoundException);
    });
  });
});
