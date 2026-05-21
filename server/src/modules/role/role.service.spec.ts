import { Test, TestingModule } from '@nestjs/testing';
import {
  BadRequestException,
  ConflictException,
  NotFoundException,
} from '@nestjs/common';
import { RoleService } from './role.service';
import { PrismaService } from '../prisma/prisma.service';
import { PermissionService } from '../permission/permission.service';

describe('RoleService', () => {
  let service: RoleService;

  const mockRole = {
    id: 'role-id-123',
    name: 'admin',
    description: 'Administrator',
    createdAt: new Date(),
    updatedAt: new Date(),
  };

  const mockPermission = {
    id: 'perm-id-123',
    code: 'user:read',
    name: 'Read User',
    group: 'user',
    createdAt: new Date(),
  };

  const mockPrismaService = {
    role: {
      findMany: jest.fn(),
      findUnique: jest.fn(),
      create: jest.fn(),
      update: jest.fn(),
      delete: jest.fn(),
    },
    rolePermission: {
      findMany: jest.fn(),
      deleteMany: jest.fn(),
      createMany: jest.fn(),
    },
    userRole: {
      deleteMany: jest.fn(),
    },
    $transaction: jest.fn((operations) => Promise.all(operations)),
  };

  const mockPermissionService = {
    findByIds: jest.fn(),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        RoleService,
        { provide: PrismaService, useValue: mockPrismaService },
        { provide: PermissionService, useValue: mockPermissionService },
      ],
    }).compile();

    service = module.get<RoleService>(RoleService);
    jest.clearAllMocks();
  });

  describe('findAll', () => {
    it('should return all roles', async () => {
      mockPrismaService.role.findMany.mockResolvedValue([mockRole]);

      const result = await service.findAll();

      expect(result).toEqual([mockRole]);
      expect(mockPrismaService.role.findMany).toHaveBeenCalledWith({
        orderBy: { createdAt: 'asc' },
      });
    });
  });

  describe('create', () => {
    it('should create role successfully', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(null);
      mockPrismaService.role.create.mockResolvedValue(mockRole);

      const result = await service.create({
        name: 'admin',
        description: 'Administrator',
      });

      expect(result).toEqual(mockRole);
    });

    it('should throw ConflictException if name exists', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(mockRole);

      await expect(
        service.create({ name: 'admin', description: 'Test' }),
      ).rejects.toThrow(ConflictException);
    });
  });

  describe('update', () => {
    it('should update role successfully', async () => {
      mockPrismaService.role.findUnique
        .mockResolvedValueOnce(mockRole)
        .mockResolvedValueOnce(null);
      mockPrismaService.role.update.mockResolvedValue({
        ...mockRole,
        name: 'updated',
      });

      const result = await service.update('role-id-123', { name: 'updated' });

      expect(result.name).toBe('updated');
    });

    it('should throw NotFoundException if role not found', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(null);

      await expect(
        service.update('non-existent', { name: 'test' }),
      ).rejects.toThrow(NotFoundException);
    });

    it('should throw ConflictException if new name already exists', async () => {
      mockPrismaService.role.findUnique
        .mockResolvedValueOnce(mockRole)
        .mockResolvedValueOnce({ ...mockRole, id: 'other-id' });

      await expect(
        service.update('role-id-123', { name: 'existing-name' }),
      ).rejects.toThrow(ConflictException);
    });
  });

  describe('delete', () => {
    it('should delete role and related records', async () => {
      const userRole = { ...mockRole, name: 'editor' };
      mockPrismaService.role.findUnique.mockResolvedValue(userRole);

      await service.delete('role-id-123');

      expect(mockPrismaService.$transaction).toHaveBeenCalled();
    });

    it('should throw NotFoundException if role not found', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(null);

      await expect(service.delete('non-existent')).rejects.toThrow(
        NotFoundException,
      );
    });

    it('should throw BadRequestException when deleting admin role', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(mockRole);

      await expect(service.delete('role-id-123')).rejects.toThrow(
        BadRequestException,
      );
    });
  });

  describe('getPermissions', () => {
    it('should return permissions for role', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(mockRole);
      mockPrismaService.rolePermission.findMany.mockResolvedValue([
        { roleId: 'role-id-123', permissionId: 'perm-id-123' },
      ]);
      mockPermissionService.findByIds.mockResolvedValue([mockPermission]);

      const result = await service.getPermissions('role-id-123');

      expect(result).toEqual([mockPermission]);
    });

    it('should throw NotFoundException if role not found', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(null);

      await expect(service.getPermissions('non-existent')).rejects.toThrow(
        NotFoundException,
      );
    });
  });

  describe('setPermissions', () => {
    it('should replace role permissions', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(mockRole);
      mockPermissionService.findByIds.mockResolvedValue([mockPermission]);

      await service.setPermissions('role-id-123', ['perm-id-123']);

      expect(mockPrismaService.$transaction).toHaveBeenCalled();
    });

    it('should throw NotFoundException if role not found', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(null);

      await expect(
        service.setPermissions('non-existent', ['perm-id']),
      ).rejects.toThrow(NotFoundException);
    });

    it('should throw BadRequestException if permission ids invalid', async () => {
      mockPrismaService.role.findUnique.mockResolvedValue(mockRole);
      mockPermissionService.findByIds.mockResolvedValue([]);

      await expect(
        service.setPermissions('role-id-123', ['invalid-perm-id']),
      ).rejects.toThrow(BadRequestException);
    });
  });
});
