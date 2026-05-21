import {
  BadRequestException,
  ConflictException,
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { Prisma } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { decrypt, encrypt, maskSecret } from '../../common/utils/crypto.util';
import { PROVIDER_MAP } from './providers.config';
import {
  CreateModelConfigDto,
  ModelConfigResponseDto,
  UpdateModelConfigDto,
} from './dto/model-config.dto';

const MAX_CONFIGS_PER_USER = 10;
const DEFAULT_DIFY_MODEL = 'dify-chat';

@Injectable()
export class ModelConfigService {
  constructor(private prisma: PrismaService) {}

  async findAll(userId: string): Promise<ModelConfigResponseDto[]> {
    const configs = await this.prisma.modelConfig.findMany({
      where: { userId },
      orderBy: [{ isDefault: 'desc' }, { updatedAt: 'desc' }],
    });

    return configs.map((c) => this.toResponse(c));
  }

  async findById(
    userId: string,
    id: string,
  ): Promise<ModelConfigResponseDto> {
    const config = await this.prisma.modelConfig.findUnique({
      where: { id },
    });

    if (!config) {
      throw new NotFoundException('模型配置不存在');
    }

    if (config.userId !== userId) {
      throw new ForbiddenException('无权访问');
    }

    return this.toResponse(config);
  }

  async findDefault(userId: string): Promise<ModelConfigResponseDto | null> {
    const config = await this.prisma.modelConfig.findFirst({
      where: { userId, isDefault: true },
    });

    return config ? this.toResponse(config) : null;
  }

  async findByIdWithDecrypted(
    userId: string,
    id: string,
  ): Promise<{
    provider: string;
    baseUrl: string | null;
    apiKey: string | null;
    model: string;
    extra: Record<string, unknown> | null;
  }> {
    const config = await this.prisma.modelConfig.findUnique({
      where: { id },
    });

    if (!config) {
      throw new NotFoundException('模型配置不存在');
    }

    if (config.userId !== userId) {
      throw new ForbiddenException('无权访问');
    }

    return {
      provider: config.provider,
      baseUrl: config.baseUrl,
      apiKey: config.apiKey ? decrypt(config.apiKey) : null,
      model: config.model,
      extra: this.decryptExtra(config.provider, config.extra),
    };
  }

  async findDefaultWithDecrypted(userId: string): Promise<{
    provider: string;
    baseUrl: string | null;
    apiKey: string | null;
    model: string;
    extra: Record<string, unknown> | null;
  } | null> {
    const config = await this.prisma.modelConfig.findFirst({
      where: { userId, isDefault: true },
    });

    if (!config) return null;

    return {
      provider: config.provider,
      baseUrl: config.baseUrl,
      apiKey: config.apiKey ? decrypt(config.apiKey) : null,
      model: config.model,
      extra: this.decryptExtra(config.provider, config.extra),
    };
  }

  async create(
    userId: string,
    dto: CreateModelConfigDto,
  ): Promise<ModelConfigResponseDto> {
    const count = await this.prisma.modelConfig.count({ where: { userId } });
    if (count >= MAX_CONFIGS_PER_USER) {
      throw new BadRequestException(`最多只能创建 ${MAX_CONFIGS_PER_USER} 个模型配置`);
    }

    this.validateProviderFields(dto);
    const resolvedModel = this.resolveModel(dto.provider, dto.model);

    const existing = await this.prisma.modelConfig.findUnique({
      where: { userId_name: { userId, name: dto.name } },
    });
    if (existing) {
      throw new ConflictException('配置名称已存在');
    }

    if (dto.isDefault) {
      await this.prisma.modelConfig.updateMany({
        where: { userId, isDefault: true },
        data: { isDefault: false },
      });
    }

    const config = await this.prisma.modelConfig.create({
      data: {
        userId,
        provider: dto.provider,
        name: dto.name,
        baseUrl: dto.baseUrl ?? this.getDefaultBaseUrl(dto.provider),
        model: resolvedModel,
        apiKey: dto.apiKey ? encrypt(dto.apiKey) : null,
        extra: (this.encryptExtra(dto.provider, dto.extra) as Prisma.InputJsonValue) ?? undefined,
        isDefault: dto.isDefault ?? false,
      },
    });

    return this.toResponse(config);
  }

  async update(
    userId: string,
    id: string,
    dto: UpdateModelConfigDto,
  ): Promise<ModelConfigResponseDto> {
    const config = await this.prisma.modelConfig.findUnique({
      where: { id },
    });

    if (!config) {
      throw new NotFoundException('模型配置不存在');
    }

    if (config.userId !== userId) {
      throw new ForbiddenException('无权访问');
    }

    if (dto.name && dto.name !== config.name) {
      const existing = await this.prisma.modelConfig.findUnique({
        where: { userId_name: { userId, name: dto.name } },
      });
      if (existing) {
        throw new ConflictException('配置名称已存在');
      }
    }

    if (dto.isDefault) {
      await this.prisma.modelConfig.updateMany({
        where: { userId, isDefault: true, id: { not: id } },
        data: { isDefault: false },
      });
    }

    const provider = dto.provider ?? config.provider;

    const updateData: Parameters<typeof this.prisma.modelConfig.update>[0]['data'] = {};
    if (dto.provider !== undefined) updateData.provider = dto.provider;
    if (dto.name !== undefined) updateData.name = dto.name;
    if (dto.baseUrl !== undefined) updateData.baseUrl = dto.baseUrl;
    if (dto.model !== undefined) updateData.model = dto.model;
    if (dto.apiKey !== undefined) {
      updateData.apiKey = dto.apiKey ? encrypt(dto.apiKey) : null;
    }
    if (dto.extra !== undefined) {
      const encrypted = this.encryptExtra(provider, dto.extra);
      updateData.extra = (encrypted as Prisma.InputJsonValue) ?? undefined;
    }
    if (dto.isDefault !== undefined) updateData.isDefault = dto.isDefault;

    const updated = await this.prisma.modelConfig.update({
      where: { id },
      data: updateData,
    });

    return this.toResponse(updated);
  }

  async delete(userId: string, id: string): Promise<void> {
    const config = await this.prisma.modelConfig.findUnique({
      where: { id },
    });

    if (!config) {
      throw new NotFoundException('模型配置不存在');
    }

    if (config.userId !== userId) {
      throw new ForbiddenException('无权访问');
    }

    await this.prisma.modelConfig.delete({ where: { id } });
  }

  async setDefault(userId: string, id: string): Promise<ModelConfigResponseDto> {
    const config = await this.prisma.modelConfig.findUnique({
      where: { id },
    });

    if (!config) {
      throw new NotFoundException('模型配置不存在');
    }

    if (config.userId !== userId) {
      throw new ForbiddenException('无权访问');
    }

    await this.prisma.modelConfig.updateMany({
      where: { userId, isDefault: true },
      data: { isDefault: false },
    });

    const updated = await this.prisma.modelConfig.update({
      where: { id },
      data: { isDefault: true },
    });

    return this.toResponse(updated);
  }

  private validateProviderFields(dto: CreateModelConfigDto): void {
    const provider = PROVIDER_MAP.get(dto.provider);
    if (!provider) {
      throw new BadRequestException(`不支持的 provider: ${dto.provider}`);
    }

    if (dto.provider !== 'dify' && !dto.model) {
      throw new BadRequestException('模型名称不能为空');
    }

    if (provider.requiresApiKey && !dto.apiKey) {
      throw new BadRequestException(`${provider.name} 需要提供 API Key`);
    }

    if (provider.requiresBaseUrl && !dto.baseUrl) {
      throw new BadRequestException(`${provider.name} 需要提供 Base URL`);
    }

    for (const field of provider.extraFields) {
      if (field.required && !dto.extra?.[field.key]) {
        throw new BadRequestException(`${provider.name} 需要提供 ${field.label}`);
      }
    }
  }

  private resolveModel(provider: string, model?: string): string {
    if (provider === 'dify') {
      return model?.trim() || DEFAULT_DIFY_MODEL;
    }
    if (!model || !model.trim()) {
      throw new BadRequestException('模型名称不能为空');
    }
    return model;
  }

  private getDefaultBaseUrl(provider: string): string | null {
    return PROVIDER_MAP.get(provider)?.defaultBaseUrl ?? null;
  }

  private encryptExtra(
    provider: string,
    extra?: Record<string, unknown>,
  ): Record<string, unknown> | null {
    if (!extra) return null;

    const providerInfo = PROVIDER_MAP.get(provider);
    if (!providerInfo) return extra;

    const encrypted = { ...extra };
    for (const field of providerInfo.extraFields) {
      if (field.type === 'password' && encrypted[field.key]) {
        encrypted[field.key] = encrypt(String(encrypted[field.key]));
      }
    }
    return encrypted;
  }

  private decryptExtra(
    provider: string,
    extra: unknown,
  ): Record<string, unknown> | null {
    if (!extra || typeof extra !== 'object') return null;

    const providerInfo = PROVIDER_MAP.get(provider);
    if (!providerInfo) return extra as Record<string, unknown>;

    const decrypted = { ...(extra as Record<string, unknown>) };
    for (const field of providerInfo.extraFields) {
      if (field.type === 'password' && decrypted[field.key]) {
        decrypted[field.key] = decrypt(String(decrypted[field.key]));
      }
    }
    return decrypted;
  }

  private maskExtra(
    provider: string,
    extra: unknown,
  ): Record<string, unknown> | null {
    if (!extra || typeof extra !== 'object') return null;

    const providerInfo = PROVIDER_MAP.get(provider);
    if (!providerInfo) return extra as Record<string, unknown>;

    const masked = { ...(extra as Record<string, unknown>) };
    for (const field of providerInfo.extraFields) {
      if (field.type === 'password' && masked[field.key]) {
        const decrypted = decrypt(String(masked[field.key]));
        masked[field.key] = maskSecret(decrypted);
      }
    }
    return masked;
  }

  private toResponse(config: {
    id: string;
    userId: string;
    provider: string;
    name: string;
    baseUrl: string | null;
    model: string;
    apiKey: string | null;
    extra: unknown;
    isDefault: boolean;
    createdAt: Date;
    updatedAt: Date;
  }): ModelConfigResponseDto {
    return {
      id: config.id,
      name: config.name,
      provider: config.provider,
      model: config.model,
      baseUrl: config.baseUrl,
      apiKey: config.apiKey ? maskSecret(decrypt(config.apiKey)) : null,
      extra: this.maskExtra(config.provider, config.extra),
      isDefault: config.isDefault,
      createdAt: config.createdAt,
      updatedAt: config.updatedAt,
    };
  }
}
