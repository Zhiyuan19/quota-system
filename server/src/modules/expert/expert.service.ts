import {
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { Prisma } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { PaginatedResponse } from '../../common/dto/api-response.dto';
import {
  CreateExpertDto,
  ExpertListItemDto,
  ExpertResponseDto,
  QueryExpertDto,
  UpdateExpertDto,
} from './dto/expert.dto';

@Injectable()
export class ExpertService {
  constructor(private prisma: PrismaService) {}

  async findAll(
    userId: string,
    query: QueryExpertDto,
  ): Promise<PaginatedResponse<ExpertListItemDto>> {
    const {
      category,
      keyword,
      scope,
      sortBy = 'latest',
      page = 1,
      pageSize = 20,
    } = query;
    const skip = (page - 1) * pageSize;

    const scopeCondition = this.buildScopeCondition(userId, scope);
    const where: Prisma.ExpertWhereInput = {
      AND: [
        scopeCondition,
        category ? { category } : {},
        keyword
          ? {
              OR: [
                { name: { contains: keyword } },
                { description: { contains: keyword } },
              ],
            }
          : {},
      ],
    };

    const orderBy: Prisma.ExpertOrderByWithRelationInput[] =
      sortBy === 'popular'
        ? [{ viewCount: 'desc' }, { updatedAt: 'desc' }]
        : [{ updatedAt: 'desc' }];

    const [experts, total] = await Promise.all([
      this.prisma.expert.findMany({
        where,
        orderBy,
        skip,
        take: pageSize,
        select: {
          id: true,
          name: true,
          avatar: true,
          description: true,
          category: true,
          isPublic: true,
          viewCount: true,
          creatorId: true,
          creator: { select: { nickname: true } },
        },
      }),
      this.prisma.expert.count({ where }),
    ]);

    return {
      items: experts.map((e) => ({
        id: e.id,
        name: e.name,
        avatar: e.avatar,
        description: e.description,
        category: e.category,
        isPublic: e.isPublic,
        viewCount: e.viewCount,
        creatorId: e.creatorId,
        creatorName: e.creator?.nickname ?? null,
      })),
      total,
      page,
      pageSize,
      totalPages: Math.ceil(total / pageSize),
    };
  }

  private buildScopeCondition(
    userId: string,
    scope?: string,
  ): Prisma.ExpertWhereInput {
    switch (scope) {
      case 'community':
        return { isPublic: true };
      case 'mine':
        return { creatorId: userId };
      default:
        return { OR: [{ isPublic: true }, { creatorId: userId }] };
    }
  }

  async findById(id: string, userId: string): Promise<ExpertResponseDto> {
    const expert = await this.prisma.expert.findUnique({
      where: { id },
    });

    if (!expert) {
      throw new NotFoundException('Expert not found');
    }

    if (!expert.isPublic && expert.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    return expert;
  }

  async create(
    userId: string,
    dto: CreateExpertDto,
  ): Promise<ExpertResponseDto> {
    return this.prisma.expert.create({
      data: {
        name: dto.name,
        avatar: dto.avatar ?? null,
        description: dto.description,
        systemPrompt: dto.systemPrompt,
        category: dto.category,
        isPublic: dto.isPublic ?? false,
        creatorId: userId,
      },
    });
  }

  async update(
    id: string,
    userId: string,
    dto: UpdateExpertDto,
  ): Promise<ExpertResponseDto> {
    const expert = await this.prisma.expert.findUnique({
      where: { id },
    });

    if (!expert) {
      throw new NotFoundException('Expert not found');
    }

    if (expert.creatorId === null) {
      throw new ForbiddenException('Cannot modify system expert');
    }

    if (expert.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    return this.prisma.expert.update({
      where: { id },
      data: {
        ...(dto.name !== undefined && { name: dto.name }),
        ...(dto.avatar !== undefined && { avatar: dto.avatar }),
        ...(dto.description !== undefined && { description: dto.description }),
        ...(dto.systemPrompt !== undefined && {
          systemPrompt: dto.systemPrompt,
        }),
        ...(dto.category !== undefined && { category: dto.category }),
        ...(dto.isPublic !== undefined && { isPublic: dto.isPublic }),
      },
    });
  }

  async delete(id: string, userId: string): Promise<void> {
    const expert = await this.prisma.expert.findUnique({
      where: { id },
    });

    if (!expert) {
      throw new NotFoundException('Expert not found');
    }

    if (expert.creatorId === null) {
      throw new ForbiddenException('Cannot delete system expert');
    }

    if (expert.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    await this.prisma.expert.delete({ where: { id } });
  }

  async incrementView(id: string, userId: string): Promise<{ viewCount: number }> {
    const expert = await this.prisma.expert.findUnique({
      where: { id },
    });

    if (!expert) {
      throw new NotFoundException('Expert not found');
    }

    if (!expert.isPublic && expert.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    const updated = await this.prisma.expert.update({
      where: { id },
      data: { viewCount: { increment: 1 } },
      select: { viewCount: true },
    });

    return { viewCount: updated.viewCount };
  }
}
