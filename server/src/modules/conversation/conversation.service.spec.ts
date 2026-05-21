import { Test, TestingModule } from '@nestjs/testing';
import { ForbiddenException, NotFoundException } from '@nestjs/common';
import { ConversationService } from './conversation.service';
import { PrismaService } from '../prisma/prisma.service';

describe('ConversationService', () => {
  let service: ConversationService;

  const mockConversation = {
    id: 'conv-id-123',
    userId: 'user-id-123',
    expertId: null,
    title: '测试对话',
    createdAt: new Date('2025-01-01'),
    updatedAt: new Date('2025-01-01'),
  };

  const mockExpert = {
    id: 'expert-id-123',
    name: 'AI Assistant',
    avatar: null,
    description: 'A helpful assistant',
  };

  const mockMessage = {
    id: 'msg-id-123',
    conversationId: 'conv-id-123',
    role: 'user',
    content: 'Hello',
    reasoningContent: null,
    attachments: null,
    createdAt: new Date('2025-01-01'),
  };

  const mockPrismaService = {
    conversation: {
      findMany: jest.fn(),
      findUnique: jest.fn(),
      create: jest.fn(),
      update: jest.fn(),
      delete: jest.fn(),
      count: jest.fn(),
    },
    message: {
      findMany: jest.fn(),
      count: jest.fn(),
      deleteMany: jest.fn(),
    },
    expert: {
      findUnique: jest.fn(),
    },
    $transaction: jest.fn(),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        ConversationService,
        { provide: PrismaService, useValue: mockPrismaService },
      ],
    }).compile();

    service = module.get<ConversationService>(ConversationService);
    jest.clearAllMocks();
  });

  describe('findAllByUser', () => {
    it('should return paginated conversations', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([
        mockConversation,
      ]);
      mockPrismaService.conversation.count.mockResolvedValue(1);

      const result = await service.findAllByUser('user-id-123', 1, 20);

      expect(result.items).toHaveLength(1);
      expect(result.total).toBe(1);
      expect(result.page).toBe(1);
      expect(result.pageSize).toBe(20);
      expect(result.totalPages).toBe(1);
    });

    it('should order by updatedAt desc', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([]);
      mockPrismaService.conversation.count.mockResolvedValue(0);

      await service.findAllByUser('user-id-123', 1, 20);

      expect(mockPrismaService.conversation.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          orderBy: { updatedAt: 'desc' },
        }),
      );
    });

    it('should return empty array for user with no conversations', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([]);
      mockPrismaService.conversation.count.mockResolvedValue(0);

      const result = await service.findAllByUser('user-id-123', 1, 20);

      expect(result.items).toEqual([]);
      expect(result.total).toBe(0);
    });
  });

  describe('create', () => {
    it('should create conversation with default title', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);

      const result = await service.create('user-id-123', {});

      expect(mockPrismaService.conversation.create).toHaveBeenCalledWith({
        data: {
          userId: 'user-id-123',
          title: '新对话',
          expertId: null,
        },
      });
      expect(result.id).toBe(mockConversation.id);
    });

    it('should create conversation with expertId', async () => {
      const conversationWithExpert = {
        ...mockConversation,
        expertId: 'expert-id-123',
      };
      mockPrismaService.expert.findUnique.mockResolvedValue(mockExpert);
      mockPrismaService.conversation.create.mockResolvedValue(
        conversationWithExpert,
      );

      const result = await service.create('user-id-123', {
        expertId: 'expert-id-123',
      });

      expect(result.expertId).toBe('expert-id-123');
    });

    it('should throw NotFoundException if expertId invalid', async () => {
      mockPrismaService.expert.findUnique.mockResolvedValue(null);

      await expect(
        service.create('user-id-123', { expertId: 'invalid-id' }),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('findById', () => {
    it('should return conversation with expert', async () => {
      const conversationWithExpert = {
        ...mockConversation,
        expertId: 'expert-id-123',
      };
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        conversationWithExpert,
      );
      mockPrismaService.expert.findUnique.mockResolvedValue(mockExpert);

      const result = await service.findById('conv-id-123', 'user-id-123');

      expect(result.expert).toBeDefined();
      expect(result.expert?.name).toBe('AI Assistant');
    });

    it('should throw NotFoundException for non-existent id', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(null);

      await expect(
        service.findById('non-existent', 'user-id-123'),
      ).rejects.toThrow(NotFoundException);
    });

    it('should throw ForbiddenException for other user', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );

      await expect(
        service.findById('conv-id-123', 'other-user-id'),
      ).rejects.toThrow(ForbiddenException);
    });
  });

  describe('update', () => {
    it('should update title', async () => {
      const updatedConversation = { ...mockConversation, title: '新标题' };
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );
      mockPrismaService.conversation.update.mockResolvedValue(
        updatedConversation,
      );

      const result = await service.update('conv-id-123', 'user-id-123', {
        title: '新标题',
      });

      expect(result.title).toBe('新标题');
    });

    it('should throw ForbiddenException for unauthorized user', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );

      await expect(
        service.update('conv-id-123', 'other-user-id', { title: '新标题' }),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent conversation', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(null);

      await expect(
        service.update('non-existent', 'user-id-123', { title: '新标题' }),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('delete', () => {
    it('should delete conversation and messages', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );
      mockPrismaService.$transaction.mockResolvedValue(undefined);

      await service.delete('conv-id-123', 'user-id-123');

      expect(mockPrismaService.$transaction).toHaveBeenCalled();
    });

    it('should throw ForbiddenException for unauthorized user', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );

      await expect(
        service.delete('conv-id-123', 'other-user-id'),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent conversation', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(null);

      await expect(
        service.delete('non-existent', 'user-id-123'),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('getMessages', () => {
    it('should return messages in order', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );
      mockPrismaService.message.findMany.mockResolvedValue([mockMessage]);
      mockPrismaService.message.count.mockResolvedValue(1);

      const result = await service.getMessages(
        'conv-id-123',
        'user-id-123',
        1,
        20,
      );

      expect(mockPrismaService.message.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          orderBy: { createdAt: 'asc' },
        }),
      );
      expect(result.items).toHaveLength(1);
    });

    it('should support pagination', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.count.mockResolvedValue(50);

      const result = await service.getMessages(
        'conv-id-123',
        'user-id-123',
        2,
        20,
      );

      expect(mockPrismaService.message.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          skip: 20,
          take: 20,
        }),
      );
      expect(result.page).toBe(2);
      expect(result.totalPages).toBe(3);
    });

    it('should throw ForbiddenException for unauthorized user', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(
        mockConversation,
      );

      await expect(
        service.getMessages('conv-id-123', 'other-user-id', 1, 20),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent conversation', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(null);

      await expect(
        service.getMessages('non-existent', 'user-id-123', 1, 20),
      ).rejects.toThrow(NotFoundException);
    });
  });

  describe('search', () => {
    it('should return conversations matching keyword', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([
        mockConversation,
      ]);
      mockPrismaService.conversation.count.mockResolvedValue(1);

      const result = await service.search('user-id-123', '测试', 1, 20);

      expect(result.items).toHaveLength(1);
      expect(mockPrismaService.conversation.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          where: {
            userId: 'user-id-123',
            title: { contains: '测试', mode: 'insensitive' },
          },
        }),
      );
    });

    it('should return empty array for no matches', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([]);
      mockPrismaService.conversation.count.mockResolvedValue(0);

      const result = await service.search('user-id-123', 'nonexistent', 1, 20);

      expect(result.items).toEqual([]);
      expect(result.total).toBe(0);
    });

    it('should only search current user conversations', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([]);
      mockPrismaService.conversation.count.mockResolvedValue(0);

      await service.search('user-id-123', '测试', 1, 20);

      expect(mockPrismaService.conversation.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          where: expect.objectContaining({
            userId: 'user-id-123',
          }),
        }),
      );
    });

    it('should support pagination', async () => {
      mockPrismaService.conversation.findMany.mockResolvedValue([]);
      mockPrismaService.conversation.count.mockResolvedValue(50);

      const result = await service.search('user-id-123', '测试', 2, 20);

      expect(mockPrismaService.conversation.findMany).toHaveBeenCalledWith(
        expect.objectContaining({
          skip: 20,
          take: 20,
        }),
      );
      expect(result.page).toBe(2);
      expect(result.totalPages).toBe(3);
    });
  });
});
