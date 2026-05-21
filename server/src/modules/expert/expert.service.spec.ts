import { Test, TestingModule } from '@nestjs/testing';
import { ForbiddenException, NotFoundException } from '@nestjs/common';
import { ExpertService } from './expert.service';
import { PrismaService } from '../prisma/prisma.service';
import { QueryExpertDto } from './dto/expert.dto';

describe('ExpertService', () => {
  let service: ExpertService;

  const mockUserId = 'user-id-123';
  const mockOtherUserId = 'other-user-id';

  const mockPublicExpert = {
    id: 'public-expert-id',
    name: '通用助手',
    avatar: null,
    description: '一个有帮助的AI助手',
    systemPrompt: '你是一个有帮助的AI助手。',
    category: 'general',
    isPublic: true,
    viewCount: 100,
    creatorId: null,
    creator: null,
    createdAt: new Date('2025-01-01'),
    updatedAt: new Date('2025-01-01'),
  };

  const mockUserExpert = {
    id: 'user-expert-id',
    name: '我的专家',
    avatar: null,
    description: '自定义专家',
    systemPrompt: '你是我的专属助手。',
    category: 'custom',
    isPublic: false,
    viewCount: 10,
    creatorId: mockUserId,
    creator: { nickname: '测试用户' },
    createdAt: new Date('2025-01-01'),
    updatedAt: new Date('2025-01-01'),
  };

  const mockOtherUserPrivateExpert = {
    id: 'other-user-expert-id',
    name: '他人专家',
    avatar: null,
    description: '他人私有专家',
    systemPrompt: '你是他人的助手。',
    category: 'custom',
    isPublic: false,
    viewCount: 5,
    creatorId: mockOtherUserId,
    creator: { nickname: '其他用户' },
    createdAt: new Date('2025-01-01'),
    updatedAt: new Date('2025-01-01'),
  };

  const mockPrismaService = {
    expert: {
      findMany: jest.fn(),
      findUnique: jest.fn(),
      create: jest.fn(),
      update: jest.fn(),
      delete: jest.fn(),
      count: jest.fn(),
    },
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        ExpertService,
        { provide: PrismaService, useValue: mockPrismaService },
      ],
    }).compile();

    service = module.get<ExpertService>(ExpertService);
    jest.clearAllMocks();
  });

  describe('findAll', () => {
    it('should return public experts', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockPublicExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      const result = await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
      } as QueryExpertDto);

      expect(result.items).toHaveLength(1);
      expect(result.items[0].isPublic).toBe(true);
    });

    it('should return user private experts', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockUserExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      const result = await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
      } as QueryExpertDto);

      expect(result.items).toHaveLength(1);
      expect(result.items[0].creatorId).toBe(mockUserId);
    });

    it('should filter by category', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockPublicExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
        category: 'general',
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          where: expect.objectContaining({
            AND: expect.arrayContaining([{ category: 'general' }]),
          }),
        }),
      );
    });

    it('should search by keyword', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockPublicExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
        keyword: '助手',
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          where: expect.objectContaining({
            AND: expect.arrayContaining([
              {
                OR: [
                  { name: { contains: '助手' } },
                  { description: { contains: '助手' } },
                ],
              },
            ]),
          }),
        }),
      );
    });

    it('should paginate results', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([]);
      mockPrismaService.expert.count.mockResolvedValue(50);

      const result = await service.findAll(mockUserId, {
        page: 2,
        pageSize: 20,
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          skip: 20,
          take: 20,
        }),
      );
      expect(result.page).toBe(2);
      expect(result.totalPages).toBe(3);
    });

    it('should filter by scope=community (public only)', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockPublicExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
        scope: 'community',
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          where: expect.objectContaining({
            AND: expect.arrayContaining([{ isPublic: true }]),
          }),
        }),
      );
    });

    it('should filter by scope=mine (own only)', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockUserExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
        scope: 'mine',
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          where: expect.objectContaining({
            AND: expect.arrayContaining([{ creatorId: mockUserId }]),
          }),
        }),
      );
    });

    it('should sort by popular (viewCount desc)', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockPublicExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
        sortBy: 'popular',
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          orderBy: [{ viewCount: 'desc' }, { updatedAt: 'desc' }],
        }),
      );
    });

    it('should sort by latest (updatedAt desc) by default', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockPublicExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
      } as QueryExpertDto);

      expect(mockPrismaService.expert.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          orderBy: [{ updatedAt: 'desc' }],
        }),
      );
    });

    it('should include creatorName in response', async () => {
      mockPrismaService.expert.findMany.mockResolvedValue([mockUserExpert]);
      mockPrismaService.expert.count.mockResolvedValue(1);

      const result = await service.findAll(mockUserId, {
        page: 1,
        pageSize: 20,
      } as QueryExpertDto);

      expect(result.items[0].creatorName).toBe('测试用户');
      expect(result.items[0].viewCount).toBe(10);
    });
  });

  describe('findById', () => {
    it('should return public expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockPublicExpert);

      const result = await service.findById(mockPublicExpert.id, mockUserId);

      expect(result.id).toBe(mockPublicExpert.id);
      expect(result.isPublic).toBe(true);
    });

    it('should return own private expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockUserExpert);

      const result = await service.findById(mockUserExpert.id, mockUserId);

      expect(result.id).toBe(mockUserExpert.id);
      expect(result.creatorId).toBe(mockUserId);
    });

    it('should throw ForbiddenException for other user private expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(
        mockOtherUserPrivateExpert,
      );

      await expect(
        service.findById(mockOtherUserPrivateExpert.id, mockUserId),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(null);

      await expect(
        service.findById('non-existent', mockUserId),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('create', () => {
    it('should create expert with creatorId', async () => {
      const createDto = {
        name: '新专家',
        description: '新专家描述',
        systemPrompt: '你是新专家。',
        category: 'custom',
      };

      mockPrismaService.expert.create.mockResolvedValue({
        id: 'new-expert-id',
        ...createDto,
        avatar: null,
        isPublic: false,
        creatorId: mockUserId,
        createdAt: new Date(),
        updatedAt: new Date(),
      });

      const result = await service.create(mockUserId, createDto);

      expect(mockPrismaService.expert.create).toHaveBeenCalledWith({
        data: expect.objectContaining({
          creatorId: mockUserId,
        }),
      });
      expect(result.creatorId).toBe(mockUserId);
    });

    it('should default isPublic to false', async () => {
      const createDto = {
        name: '新专家',
        description: '新专家描述',
        systemPrompt: '你是新专家。',
        category: 'custom',
      };

      mockPrismaService.expert.create.mockResolvedValue({
        id: 'new-expert-id',
        ...createDto,
        avatar: null,
        isPublic: false,
        creatorId: mockUserId,
        createdAt: new Date(),
        updatedAt: new Date(),
      });

      const result = await service.create(mockUserId, createDto);

      expect(mockPrismaService.expert.create).toHaveBeenCalledWith({
        data: expect.objectContaining({
          isPublic: false,
        }),
      });
      expect(result.isPublic).toBe(false);
    });
  });

  describe('update', () => {
    it('should update own expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockUserExpert);
      mockPrismaService.expert.update.mockResolvedValue({
        ...mockUserExpert,
        name: '更新后的名称',
      });

      const result = await service.update(mockUserExpert.id, mockUserId, {
        name: '更新后的名称',
      });

      expect(result.name).toBe('更新后的名称');
    });

    it('should throw ForbiddenException for other user expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(
        mockOtherUserPrivateExpert,
      );

      await expect(
        service.update(mockOtherUserPrivateExpert.id, mockUserId, {
          name: '尝试修改',
        }),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw ForbiddenException for system expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockPublicExpert);

      await expect(
        service.update(mockPublicExpert.id, mockUserId, { name: '尝试修改' }),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(null);

      await expect(
        service.update('non-existent', mockUserId, { name: '尝试修改' }),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('delete', () => {
    it('should delete own expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockUserExpert);
      mockPrismaService.expert.delete.mockResolvedValue(mockUserExpert);

      await service.delete(mockUserExpert.id, mockUserId);

      expect(mockPrismaService.expert.delete).toHaveBeenCalledWith({
        where: { id: mockUserExpert.id },
      });
    });

    it('should throw ForbiddenException for other user expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(
        mockOtherUserPrivateExpert,
      );

      await expect(
        service.delete(mockOtherUserPrivateExpert.id, mockUserId),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw ForbiddenException for system expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockPublicExpert);

      await expect(
        service.delete(mockPublicExpert.id, mockUserId),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(null);

      await expect(service.delete('non-existent', mockUserId)).rejects.toThrow(
        NotFoundException,
      );
    });
  });

  describe('incrementView', () => {
    it('should increment viewCount for public expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockPublicExpert);
      mockPrismaService.expert.update.mockResolvedValue({
        viewCount: 101,
      });

      const result = await service.incrementView(
        mockPublicExpert.id,
        mockUserId,
      );

      expect(mockPrismaService.expert.update).toHaveBeenCalledWith({
        where: { id: mockPublicExpert.id },
        data: { viewCount: { increment: 1 } },
        select: { viewCount: true },
      });
      expect(result.viewCount).toBe(101);
    });

    it('should increment viewCount for own private expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(mockUserExpert);
      mockPrismaService.expert.update.mockResolvedValue({
        viewCount: 11,
      });

      const result = await service.incrementView(mockUserExpert.id, mockUserId);

      expect(result.viewCount).toBe(11);
    });

    it('should throw ForbiddenException for other private expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(
        mockOtherUserPrivateExpert,
      );

      await expect(
        service.incrementView(mockOtherUserPrivateExpert.id, mockUserId),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent expert', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(null);

      await expect(
        service.incrementView('non-existent', mockUserId),
      ).rejects.toThrow(NotFoundException);
    });
  });
});
