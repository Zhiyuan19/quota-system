import { Test, TestingModule } from '@nestjs/testing';
import { PermissionService } from './permission.service';
import { PrismaService } from '../prisma/prisma.service';

describe('PermissionService', () => {
  let service: PermissionService;

  const mockPermissions = [
    {
      id: 'perm-1',
      code: 'user:read',
      name: 'Read User',
      group: 'user',
      createdAt: new Date(),
    },
    {
      id: 'perm-2',
      code: 'user:create',
      name: 'Create User',
      group: 'user',
      createdAt: new Date(),
    },
    {
      id: 'perm-3',
      code: 'role:read',
      name: 'Read Role',
      group: 'role',
      createdAt: new Date(),
    },
  ];

  const mockPrismaService = {
    permission: {
      findMany: jest.fn(),
    },
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        PermissionService,
        { provide: PrismaService, useValue: mockPrismaService },
      ],
    }).compile();

    service = module.get<PermissionService>(PermissionService);
    jest.clearAllMocks();
  });

  describe('findAll', () => {
    it('should return all permissions ordered by group and code', async () => {
      mockPrismaService.permission.findMany.mockResolvedValue(mockPermissions);

      const result = await service.findAll();

      expect(result).toEqual(mockPermissions);
      expect(mockPrismaService.permission.findMany).toHaveBeenCalledWith({
        orderBy: [{ group: 'asc' }, { code: 'asc' }],
      });
    });
  });

  describe('findByGroup', () => {
    it('should return permissions grouped by group field', async () => {
      mockPrismaService.permission.findMany.mockResolvedValue(mockPermissions);

      const result = await service.findByGroup();

      expect(result).toHaveLength(2);
      expect(result).toContainEqual({
        group: 'user',
        permissions: [mockPermissions[0], mockPermissions[1]],
      });
      expect(result).toContainEqual({
        group: 'role',
        permissions: [mockPermissions[2]],
      });
    });
  });

  describe('findByIds', () => {
    it('should return permissions by ids', async () => {
      mockPrismaService.permission.findMany.mockResolvedValue([
        mockPermissions[0],
      ]);

      const result = await service.findByIds(['perm-1']);

      expect(result).toEqual([mockPermissions[0]]);
      expect(mockPrismaService.permission.findMany).toHaveBeenCalledWith({
        where: { id: { in: ['perm-1'] } },
      });
    });
  });
});
