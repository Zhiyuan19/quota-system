import { Test, TestingModule } from '@nestjs/testing';
import {
  BadRequestException,
  ForbiddenException,
  NotFoundException,
} from '@nestjs/common';
import { ChatService } from './chat.service';
import { PrismaService } from '../prisma/prisma.service';
import { LLMFactory } from './llm/llm-factory.service';
import { ModelConfigService } from '../model-config/model-config.service';
import { LLMProvider } from './llm/llm.interface';

describe('ChatService', () => {
  let service: ChatService;

  const mockConversation = {
    id: 'conv-id-123',
    userId: 'user-id-123',
    expertId: null,
    difyConversationId: null,
    modelConfigId: null,
    title: '新对话',
    createdAt: new Date('2025-01-01'),
    updatedAt: new Date('2025-01-01'),
  };

  const mockExpert = {
    id: 'expert-id-123',
    name: 'AI Assistant',
    systemPrompt: '你是一个有帮助的助手',
  };

  const mockUserMessage = {
    id: 'msg-user-123',
    conversationId: 'conv-id-123',
    role: 'user',
    content: 'Hello',
    reasoningContent: null,
    attachments: null,
    createdAt: new Date('2025-01-01T00:00:00'),
  };

  const mockAssistantMessage = {
    id: 'msg-assistant-123',
    conversationId: 'conv-id-123',
    role: 'assistant',
    content: 'Hi there!',
    reasoningContent: null,
    attachments: null,
    createdAt: new Date('2025-01-01T00:00:01'),
  };
  const mockAssistantPlaceholder = {
    ...mockAssistantMessage,
    content: '',
  };

  const mockModelConfig = {
    provider: 'openai',
    baseUrl: 'https://api.openai.com/v1',
    apiKey: 'sk-test-key',
    model: 'gpt-4o',
    extra: null,
  };

  const mockPrismaService = {
    conversation: {
      findUnique: jest.fn(),
      create: jest.fn(),
      update: jest.fn(),
    },
    message: {
      findMany: jest.fn(),
      create: jest.fn(),
      delete: jest.fn(),
      update: jest.fn(),
    },
    expert: {
      findUnique: jest.fn(),
    },
  };

  const mockLLMProvider: jest.Mocked<LLMProvider> = {
    chat: jest.fn(),
    chatSync: jest.fn(),
  };

  const mockLLMFactory = {
    create: jest.fn().mockReturnValue(mockLLMProvider),
  };

  const mockModelConfigService = {
    findByIdWithDecrypted: jest.fn().mockResolvedValue(mockModelConfig),
    findDefaultWithDecrypted: jest.fn().mockResolvedValue(mockModelConfig),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        ChatService,
        { provide: PrismaService, useValue: mockPrismaService },
        { provide: LLMFactory, useValue: mockLLMFactory },
        { provide: ModelConfigService, useValue: mockModelConfigService },
      ],
    }).compile();

    service = module.get<ChatService>(ChatService);
    jest.clearAllMocks();
    mockLLMFactory.create.mockReturnValue(mockLLMProvider);
    mockModelConfigService.findDefaultWithDecrypted.mockResolvedValue(mockModelConfig);
  });

  async function collectStream<T>(iterable: AsyncIterable<T>): Promise<T[]> {
    const results: T[] = [];
    for await (const item of iterable) {
      results.push(item);
    }
    return results;
  }

  describe('sendMessage', () => {
    it('should create new conversation if no conversationId', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Hello' };
        yield { type: 'content', content: ' World' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '测试对话' });

      const events = await collectStream(
        service.sendMessage('user-id-123', { content: 'Hi' }),
      );

      expect(mockPrismaService.conversation.create).toHaveBeenCalled();
      const metaEvents = events.filter((e) => e.type === 'meta');
      const contentEvents = events.filter((e) => e.type === 'content');
      expect(metaEvents).toHaveLength(1);
      expect(metaEvents[0].messageId).toBe(mockAssistantPlaceholder.id);
      expect(events.indexOf(metaEvents[0])).toBeLessThan(events.indexOf(contentEvents[0]));
      expect(events.some((e) => e.type === 'done')).toBe(true);
    });

    it('should use specified modelConfigId', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Response' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '标题' });

      await collectStream(
        service.sendMessage('user-id-123', {
          content: 'Hi',
          modelConfigId: 'config-id-123',
        }),
      );

      expect(mockModelConfigService.findByIdWithDecrypted).toHaveBeenCalledWith(
        'user-id-123',
        'config-id-123',
      );
      expect(mockLLMFactory.create).toHaveBeenCalled();
    });

    it('should use default config if no modelConfigId', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Response' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '标题' });

      await collectStream(
        service.sendMessage('user-id-123', { content: 'Hi' }),
      );

      expect(mockModelConfigService.findDefaultWithDecrypted).toHaveBeenCalledWith(
        'user-id-123',
      );
    });

    it('should throw BadRequestException if no default config', async () => {
      mockModelConfigService.findDefaultWithDecrypted.mockResolvedValue(null);

      await expect(
        collectStream(service.sendMessage('user-id-123', { content: 'Hi' })),
      ).rejects.toThrow(BadRequestException);
    });

    it('should use existing conversation if conversationId provided', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([mockUserMessage]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Response' };
      });

      const events = await collectStream(
        service.sendMessage('user-id-123', {
          content: 'Hi',
          conversationId: 'conv-id-123',
        }),
      );

      expect(mockPrismaService.conversation.create).not.toHaveBeenCalled();
      expect(mockPrismaService.conversation.findUnique).toHaveBeenCalledWith({
        where: { id: 'conv-id-123' },
        select: {
          id: true,
          userId: true,
          expertId: true,
          modelConfigId: true,
          difyConversationId: true,
        },
      });
      expect(events.some((e) => e.type === 'done')).toBe(true);
    });

    it('should throw ForbiddenException for unauthorized conversation', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue({
        ...mockConversation,
        userId: 'other-user-id',
      });

      await expect(
        collectStream(
          service.sendMessage('user-id-123', {
            content: 'Hi',
            conversationId: 'conv-id-123',
          }),
        ),
      ).rejects.toThrow(ForbiddenException);
    });

    it('should throw NotFoundException for non-existent conversation', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(null);

      await expect(
        collectStream(
          service.sendMessage('user-id-123', {
            content: 'Hi',
            conversationId: 'non-existent',
          }),
        ),
      ).rejects.toThrow(NotFoundException);
    });

    it('should include expert systemPrompt in context', async () => {
      const conversationWithExpert = {
        ...mockConversation,
        expertId: 'expert-id-123',
      };
      mockPrismaService.conversation.create.mockResolvedValue(conversationWithExpert);
      mockPrismaService.expert.findUnique.mockResolvedValue(mockExpert);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(conversationWithExpert);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Response' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '标题' });

      await collectStream(
        service.sendMessage('user-id-123', {
          content: 'Hi',
          expertId: 'expert-id-123',
        }),
      );

      expect(mockLLMProvider.chat).toHaveBeenCalledWith(
        expect.arrayContaining([
          expect.objectContaining({
            role: 'system',
            content: '你是一个有帮助的助手',
          }),
        ]),
      );
    });

    it('should yield chunks from LLM', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'chunk1' };
        yield { type: 'content', content: 'chunk2' };
        yield { type: 'content', content: 'chunk3' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '标题' });

      const events = await collectStream(
        service.sendMessage('user-id-123', { content: 'Hi' }),
      );

      const contentEvents = events.filter((e) => e.type === 'content');
      expect(contentEvents).toHaveLength(3);
      expect(contentEvents.map((e) => e.content)).toEqual(['chunk1', 'chunk2', 'chunk3']);
    });

    it('should stream reasoning and persist it', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'reasoning', content: 'step1' };
        yield { type: 'content', content: 'Answer' };
        yield { type: 'reasoning', content: 'step2' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '标题' });

      const events = await collectStream(
        service.sendMessage('user-id-123', { content: 'Hi' }),
      );

      const reasoningEvents = events.filter((e) => e.type === 'reasoning');
      expect(reasoningEvents.map((e) => e.content)).toEqual(['step1', 'step2']);
      expect(mockPrismaService.message.update).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            reasoningContent: 'step1step2',
          }),
        }),
      );
    });

    it('should yield error event on LLM failure', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockLLMProvider.chat.mockImplementation(async function* () {
        throw new Error('LLM API error');
      });

      const events = await collectStream(
        service.sendMessage('user-id-123', { content: 'Hi' }),
      );

      expect(events.some((e) => e.type === 'error')).toBe(true);
      const errorEvent = events.find((e) => e.type === 'error');
      expect(errorEvent?.error).toBe('LLM API error');
    });

    it('should persist dify conversation id from provider meta', async () => {
      const difyConfig = { ...mockModelConfig, provider: 'dify' };
      mockModelConfigService.findDefaultWithDecrypted.mockResolvedValue(difyConfig);
      mockPrismaService.conversation.create.mockResolvedValue({
        ...mockConversation,
        difyConversationId: null,
      });
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield {
          type: 'provider_meta',
          provider: 'dify',
          conversationId: 'dify-conv-123',
        };
        yield { type: 'content', content: 'Hi' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: '标题' });

      await collectStream(
        service.sendMessage('user-id-123', { content: 'Hi' }),
      );

      expect(mockPrismaService.conversation.update).toHaveBeenCalledWith(
        expect.objectContaining({
          where: { id: mockConversation.id },
          data: { difyConversationId: 'dify-conv-123' },
        }),
      );
    });
  });

  describe('regenerate', () => {
    it('should delete last assistant message and regenerate', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValueOnce([
        mockAssistantMessage,
        mockUserMessage,
      ]);
      mockPrismaService.message.delete.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.message.findMany.mockResolvedValueOnce([mockUserMessage]);
      mockPrismaService.message.create.mockResolvedValue({
        ...mockAssistantMessage,
        id: 'new-assistant-msg',
        content: '',
      });
      mockPrismaService.message.update.mockResolvedValue({
        ...mockAssistantMessage,
        id: 'new-assistant-msg',
        content: 'New response',
      });
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'New response' };
      });

      const events = await collectStream(
        service.regenerate('user-id-123', { conversationId: 'conv-id-123' }),
      );

      expect(mockPrismaService.message.delete).toHaveBeenCalledWith({
        where: { id: mockAssistantMessage.id },
      });
      const metaIndex = events.findIndex((e) => e.type === 'meta');
      const contentIndex = events.findIndex((e) => e.type === 'content');
      expect(metaIndex).toBeGreaterThanOrEqual(0);
      expect(contentIndex).toBeGreaterThanOrEqual(0);
      expect(metaIndex).toBeLessThan(contentIndex);
      expect(events[metaIndex].messageId).toBe('new-assistant-msg');
      expect(events.some((e) => e.type === 'done')).toBe(true);
    });

    it('should reject regenerate for dify provider', async () => {
      const difyConfig = { ...mockModelConfig, provider: 'dify' };
      mockModelConfigService.findByIdWithDecrypted.mockResolvedValue(difyConfig);
      mockPrismaService.conversation.findUnique.mockResolvedValue({
        ...mockConversation,
        modelConfigId: 'config-dify',
      });

      await expect(
        collectStream(
          service.regenerate('user-id-123', { conversationId: 'conv-id-123' }),
        ),
      ).rejects.toThrow(BadRequestException);
    });

    it('should use specified modelConfigId for regenerate', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValueOnce([
        mockAssistantMessage,
        mockUserMessage,
      ]);
      mockPrismaService.message.delete.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.message.findMany.mockResolvedValueOnce([mockUserMessage]);
      mockPrismaService.message.create.mockResolvedValue(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Response' };
      });

      await collectStream(
        service.regenerate(
          'user-id-123',
          { conversationId: 'conv-id-123' },
          'config-id-456',
        ),
      );

      expect(mockModelConfigService.findByIdWithDecrypted).toHaveBeenCalledWith(
        'user-id-123',
        'config-id-456',
      );
    });

    it('should throw NotFoundException for invalid message sequence', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([mockUserMessage]);

      await expect(
        collectStream(
          service.regenerate('user-id-123', { conversationId: 'conv-id-123' }),
        ),
      ).rejects.toThrow(NotFoundException);
    });

    it('should throw ForbiddenException for unauthorized user', async () => {
      mockPrismaService.conversation.findUnique.mockResolvedValue({
        ...mockConversation,
        userId: 'other-user-id',
      });

      await expect(
        collectStream(
          service.regenerate('user-id-123', { conversationId: 'conv-id-123' }),
        ),
      ).rejects.toThrow(ForbiddenException);
    });
  });

  describe('generateTitle', () => {
    it('should generate short title using provider', async () => {
      mockPrismaService.conversation.create.mockResolvedValue(mockConversation);
      mockPrismaService.message.findMany.mockResolvedValue([]);
      mockPrismaService.message.create
        .mockResolvedValueOnce(mockUserMessage)
        .mockResolvedValueOnce(mockAssistantPlaceholder);
      mockPrismaService.message.update.mockResolvedValue(mockAssistantMessage);
      mockPrismaService.conversation.update.mockResolvedValue(mockConversation);
      mockLLMProvider.chat.mockImplementation(async function* () {
        yield { type: 'content', content: 'Response' };
      });
      mockLLMProvider.chatSync.mockResolvedValue({ content: 'AI对话' });

      await collectStream(
        service.sendMessage('user-id-123', { content: 'Hello' }),
      );

      await new Promise((resolve) => setTimeout(resolve, 10));

      expect(mockLLMProvider.chatSync).toHaveBeenCalledWith(
        expect.arrayContaining([
          expect.objectContaining({
            role: 'user',
            content: expect.stringContaining('10个字以内'),
          }),
        ]),
        { maxTokens: 30 },
      );
    });
  });
});
