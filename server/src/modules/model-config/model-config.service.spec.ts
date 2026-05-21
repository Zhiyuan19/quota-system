import { Test, TestingModule } from '@nestjs/testing';
import {
  BadRequestException,
  ConflictException,
  ForbiddenException,
  NotFoundException,
} from '@nestjs/common';
import { ModelConfigService } from './model-config.service';
import { PrismaService } from '../prisma/prisma.service';
import * as cryptoUtil from '../../common/utils/crypto.util';

jest.mock('../../common/utils/crypto.util', () => ({
  encrypt: jest.fn((val: string) => `encrypted:${val}`),
  decrypt: jest.fn((val: string) => val.replace('encrypted:', '')),
  maskSecret: jest.fn((val: string) => (val ? `****${val.slice(-4)}` : null)),
}));

describe('ModelConfigService', () => {
  let service: ModelConfigService;

  const userId = 'user-id-123';
  const otherUserId = 'other-user-456';

  const mockConfig = {
    id: 'config-id-1',
    userId,
    provider: 'openai',
    name: '我的GPT-4',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o',
    apiKey: 'encrypted:sk-test-api-key-1234',
    extra: null,
    isDefault: true,
    createdAt: new Date('2025-01-01'),
    updatedAt: new Date('2025-01-01'),
  };

  const mockTeleChatConfig = {
    id: 'config-id-2',
    userId,
    provider: 'telechat',
    name: 'TeleChat配置',
    baseUrl: 'https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35',
    model: 'telechat-35b',
    apiKey: null,
    extra: {
      appId: 'app-123',
      appKey: 'encrypted:secret-key',
      orderNum: 'order-456',
    },
    isDefault: false,
    createdAt: new Date('2025-01-02'),
    updatedAt: new Date('2025-01-02'),
  };

  const mockPrismaService = {
    modelConfig: {
      findMany: jest.fn(),
      findUnique: jest.fn(),
      findFirst: jest.fn(),
      create: jest.fn(),
      update: jest.fn(),
      updateMany: jest.fn(),
      delete: jest.fn(),
      count: jest.fn(),
    },
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        ModelConfigService,
        { provide: PrismaService, useValue: mockPrismaService },
      ],
    }).compile();

    service = module.get<ModelConfigService>(ModelConfigService);
    jest.clearAllMocks();
  });

  describe('findAll', () => {
    it('should return configs with masked apiKey', async () => {
      mockPrismaService.modelConfig.findMany.mockResolvedValue([mockConfig]);

      const result = await service.findAll(userId);

      expect(result).toHaveLength(1);
      expect(result[0].apiKey).toBe('****1234');
      expect(result[0].name).toBe('我的GPT-4');
    });

    it('should return configs with masked extra.appKey for telechat', async () => {
      mockPrismaService.modelConfig.findMany.mockResolvedValue([mockTeleChatConfig]);

      const result = await service.findAll(userId);

      expect(result[0].extra?.appKey).toBe('****-key');
    });

    it('should return empty array if no configs', async () => {
      mockPrismaService.modelConfig.findMany.mockResolvedValue([]);

      const result = await service.findAll(userId);

      expect(result).toEqual([]);
    });
  });

  describe('findById', () => {
    it('should return config for owner', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      const result = await service.findById(userId, mockConfig.id);

      expect(result.id).toBe(mockConfig.id);
    });

    it('should throw ForbiddenException for other user config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      await expect(service.findById(otherUserId, mockConfig.id)).rejects.toThrow(
        ForbiddenException,
      );
    });

    it('should throw NotFoundException for non-existent config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(null);

      await expect(service.findById(userId, 'non-existent')).rejects.toThrow(
        NotFoundException,
      );
    });
  });

  describe('findDefault', () => {
    it('should return default config', async () => {
      mockPrismaService.modelConfig.findFirst.mockResolvedValue(mockConfig);

      const result = await service.findDefault(userId);

      expect(result?.isDefault).toBe(true);
    });

    it('should return null if no default config', async () => {
      mockPrismaService.modelConfig.findFirst.mockResolvedValue(null);

      const result = await service.findDefault(userId);

      expect(result).toBeNull();
    });
  });

  describe('findByIdWithDecrypted', () => {
    it('should return decrypted apiKey', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      const result = await service.findByIdWithDecrypted(userId, mockConfig.id);

      expect(result.apiKey).toBe('sk-test-api-key-1234');
    });

    it('should return decrypted extra.appKey for telechat', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockTeleChatConfig);

      const result = await service.findByIdWithDecrypted(userId, mockTeleChatConfig.id);

      expect(result.extra?.appKey).toBe('secret-key');
    });
  });

  describe('create', () => {
    it('should create config with encrypted apiKey', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(0);
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(null);
      mockPrismaService.modelConfig.create.mockResolvedValue(mockConfig);

      await service.create(userId, {
        name: '我的GPT-4',
        provider: 'openai',
        model: 'gpt-4o',
        apiKey: 'sk-test-api-key-1234',
      });

      expect(cryptoUtil.encrypt).toHaveBeenCalledWith('sk-test-api-key-1234');
      expect(mockPrismaService.modelConfig.create).toHaveBeenCalledWith({
        data: expect.objectContaining({
          apiKey: 'encrypted:sk-test-api-key-1234',
        }),
      });
    });

    it('should create telechat config with encrypted extra.appKey', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(0);
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(null);
      mockPrismaService.modelConfig.create.mockResolvedValue(mockTeleChatConfig);

      await service.create(userId, {
        name: 'TeleChat配置',
        provider: 'telechat',
        model: 'telechat-35b',
        baseUrl: 'https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35',
        extra: {
          appId: 'app-123',
          appKey: 'secret-key',
          orderNum: 'order-456',
        },
      });

      expect(cryptoUtil.encrypt).toHaveBeenCalledWith('secret-key');
    });

    it('should create dify config with default model when missing', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(0);
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(null);
      mockPrismaService.modelConfig.create.mockResolvedValue({
        ...mockConfig,
        provider: 'dify',
        model: 'dify-chat',
      });

      await service.create(userId, {
        name: 'Dify配置',
        provider: 'dify',
        baseUrl: 'http://dify.example/v1',
        apiKey: 'dify-key',
      });

      expect(mockPrismaService.modelConfig.create).toHaveBeenCalledWith({
        data: expect.objectContaining({
          provider: 'dify',
          model: 'dify-chat',
        }),
      });
    });

    it('should set isDefault=true and unset others', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(1);
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(null);
      mockPrismaService.modelConfig.updateMany.mockResolvedValue({ count: 1 });
      mockPrismaService.modelConfig.create.mockResolvedValue({
        ...mockConfig,
        isDefault: true,
      });

      await service.create(userId, {
        name: 'New Config',
        provider: 'openai',
        model: 'gpt-4o',
        apiKey: 'sk-test',
        isDefault: true,
      });

      expect(mockPrismaService.modelConfig.updateMany).toHaveBeenCalledWith({
        where: { userId, isDefault: true },
        data: { isDefault: false },
      });
    });

    it('should reject duplicate name for same user', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(1);
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      await expect(
        service.create(userId, {
          name: '我的GPT-4',
          provider: 'openai',
          model: 'gpt-4o',
          apiKey: 'sk-test',
        }),
      ).rejects.toThrow(ConflictException);
    });

    it('should validate required fields per provider', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(0);

      await expect(
        service.create(userId, {
          name: 'Missing API Key',
          provider: 'openai',
          model: 'gpt-4o',
        }),
      ).rejects.toThrow(BadRequestException);
    });

    it('should reject when exceeding max configs per user', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(10);

      await expect(
        service.create(userId, {
          name: 'Too Many',
          provider: 'openai',
          model: 'gpt-4o',
          apiKey: 'sk-test',
        }),
      ).rejects.toThrow(BadRequestException);
    });

    it('should validate telechat requires baseUrl and extra fields', async () => {
      mockPrismaService.modelConfig.count.mockResolvedValue(0);

      await expect(
        service.create(userId, {
          name: 'TeleChat Invalid',
          provider: 'telechat',
          model: 'telechat-35b',
        }),
      ).rejects.toThrow(BadRequestException);
    });
  });

  describe('update', () => {
    it('should update and re-encrypt apiKey if changed', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);
      mockPrismaService.modelConfig.update.mockResolvedValue({
        ...mockConfig,
        apiKey: 'encrypted:new-api-key',
      });

      await service.update(userId, mockConfig.id, {
        apiKey: 'new-api-key',
      });

      expect(cryptoUtil.encrypt).toHaveBeenCalledWith('new-api-key');
      expect(mockPrismaService.modelConfig.update).toHaveBeenCalledWith({
        where: { id: mockConfig.id },
        data: expect.objectContaining({
          apiKey: 'encrypted:new-api-key',
        }),
      });
    });

    it('should not change apiKey if not provided', async () => {
      mockPrismaService.modelConfig.findUnique
        .mockResolvedValueOnce(mockConfig)
        .mockResolvedValueOnce(null);
      mockPrismaService.modelConfig.update.mockResolvedValue({
        ...mockConfig,
        name: 'New Name',
      });

      await service.update(userId, mockConfig.id, {
        name: 'New Name',
      });

      expect(mockPrismaService.modelConfig.update).toHaveBeenCalledWith({
        where: { id: mockConfig.id },
        data: { name: 'New Name' },
      });
    });

    it('should throw ForbiddenException for other user config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      await expect(
        service.update(otherUserId, mockConfig.id, { name: 'New Name' }),
      ).rejects.toThrow(ForbiddenException);
    });
  });

  describe('delete', () => {
    it('should delete own config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);
      mockPrismaService.modelConfig.delete.mockResolvedValue(mockConfig);

      await service.delete(userId, mockConfig.id);

      expect(mockPrismaService.modelConfig.delete).toHaveBeenCalledWith({
        where: { id: mockConfig.id },
      });
    });

    it('should throw ForbiddenException for other user config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      await expect(service.delete(otherUserId, mockConfig.id)).rejects.toThrow(
        ForbiddenException,
      );
    });

    it('should throw NotFoundException for non-existent config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(null);

      await expect(service.delete(userId, 'non-existent')).rejects.toThrow(
        NotFoundException,
      );
    });
  });

  describe('setDefault', () => {
    it('should set config as default', async () => {
      const nonDefaultConfig = { ...mockConfig, isDefault: false };
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(nonDefaultConfig);
      mockPrismaService.modelConfig.updateMany.mockResolvedValue({ count: 1 });
      mockPrismaService.modelConfig.update.mockResolvedValue({
        ...nonDefaultConfig,
        isDefault: true,
      });

      const result = await service.setDefault(userId, nonDefaultConfig.id);

      expect(result.isDefault).toBe(true);
    });

    it('should unset previous default', async () => {
      const nonDefaultConfig = { ...mockConfig, isDefault: false };
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(nonDefaultConfig);
      mockPrismaService.modelConfig.updateMany.mockResolvedValue({ count: 1 });
      mockPrismaService.modelConfig.update.mockResolvedValue({
        ...nonDefaultConfig,
        isDefault: true,
      });

      await service.setDefault(userId, nonDefaultConfig.id);

      expect(mockPrismaService.modelConfig.updateMany).toHaveBeenCalledWith({
        where: { userId, isDefault: true },
        data: { isDefault: false },
      });
    });

    it('should throw ForbiddenException for other user config', async () => {
      mockPrismaService.modelConfig.findUnique.mockResolvedValue(mockConfig);

      await expect(service.setDefault(otherUserId, mockConfig.id)).rejects.toThrow(
        ForbiddenException,
      );
    });
  });
});
