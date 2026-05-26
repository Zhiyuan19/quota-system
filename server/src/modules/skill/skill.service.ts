import {
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { Prisma } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { PaginatedResponse } from '../../common/dto/api-response.dto';
import {
  CreateSkillDto,
  QuerySkillDto,
  ToggleSkillDto,
  UpdateSkillDto,
} from './dto/skill.dto';

@Injectable()
export class SkillService {
  constructor(private prisma: PrismaService) {}

  private readonly skillInclude = {
    creator: { select: { id: true, nickname: true } },
  } as const;

  async findAll(
    userId: string,
    query: QuerySkillDto,
  ): Promise<PaginatedResponse<SkillListItem>> {
    const { category, keyword, scope, sortBy = 'latest', page = 1, pageSize = 20 } = query;
    const skip = (page - 1) * pageSize;

    const scopeCondition = this.buildScopeCondition(userId, scope);
    const where: Prisma.SkillWhereInput = {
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

    const orderBy: Prisma.SkillOrderByWithRelationInput =
      sortBy === 'popular'
        ? { createdAt: 'desc' }
        : { updatedAt: 'desc' };

    const [skills, total] = await Promise.all([
      this.prisma.skill.findMany({
        where,
        orderBy,
        skip,
        take: pageSize,
        include: this.skillInclude,
      }),
      this.prisma.skill.count({ where }),
    ]);

    return {
      items: skills.map((s) => ({
        id: s.id,
        name: s.name,
        description: s.description,
        category: s.category,
        instruction: s.instruction,
        toolDefinition: s.toolDefinition as Record<string, unknown> | null,
        handlerType: s.handlerType,
        handlerConfig: s.handlerConfig as Record<string, unknown> | null,
        icon: s.icon,
        isPublic: s.isPublic,
        creatorId: s.creatorId,
        creator: s.creator,
        createdAt: s.createdAt.toISOString(),
        updatedAt: s.updatedAt.toISOString(),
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
  ): Prisma.SkillWhereInput {
    switch (scope) {
      case 'community':
        return { isPublic: true };
      case 'mine':
        return { creatorId: userId };
      default:
        return { OR: [{ isPublic: true }, { creatorId: userId }] };
    }
  }

  async findById(id: string, userId: string): Promise<SkillDetail> {
    const skill = await this.prisma.skill.findUnique({
      where: { id },
      include: this.skillInclude,
    });

    if (!skill) {
      throw new NotFoundException('Skill not found');
    }

    if (!skill.isPublic && skill.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    return {
      id: skill.id,
      name: skill.name,
      description: skill.description,
      category: skill.category,
      instruction: skill.instruction,
      toolDefinition: skill.toolDefinition as Record<string, unknown> | null,
      handlerType: skill.handlerType,
      handlerConfig: skill.handlerConfig as Record<string, unknown> | null,
      icon: skill.icon,
      isPublic: skill.isPublic,
      creatorId: skill.creatorId,
      creator: skill.creator,
      createdAt: skill.createdAt.toISOString(),
      updatedAt: skill.updatedAt.toISOString(),
    };
  }

  async create(userId: string, dto: CreateSkillDto): Promise<SkillDetail> {
    const skill = await this.prisma.skill.create({
      data: {
        name: dto.name,
        description: dto.description,
        category: dto.category,
        instruction: dto.instruction,
        handlerType: dto.handlerType as any,
        handlerConfig: (dto.handlerConfig as any) ?? null,
        toolDefinition: (dto.toolDefinition as any) ?? null,
        icon: dto.icon ?? null,
        isPublic: dto.isPublic ?? false,
        creatorId: userId,
      },
      include: this.skillInclude,
    });

    return {
      id: skill.id,
      name: skill.name,
      description: skill.description,
      category: skill.category,
      instruction: skill.instruction,
      toolDefinition: skill.toolDefinition as Record<string, unknown> | null,
      handlerType: skill.handlerType,
      handlerConfig: skill.handlerConfig as Record<string, unknown> | null,
      icon: skill.icon,
      isPublic: skill.isPublic,
      creatorId: skill.creatorId,
      creator: skill.creator,
      createdAt: skill.createdAt.toISOString(),
      updatedAt: skill.updatedAt.toISOString(),
    };
  }

  async update(
    id: string,
    userId: string,
    dto: UpdateSkillDto,
  ): Promise<SkillDetail> {
    const skill = await this.prisma.skill.findUnique({
      where: { id },
    });

    if (!skill) {
      throw new NotFoundException('Skill not found');
    }

    if (skill.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    const updated = await this.prisma.skill.update({
      where: { id },
      data: {
        ...(dto.name !== undefined && { name: dto.name }),
        ...(dto.description !== undefined && { description: dto.description }),
        ...(dto.category !== undefined && { category: dto.category }),
        ...(dto.instruction !== undefined && { instruction: dto.instruction }),
        ...(dto.handlerType !== undefined && { handlerType: dto.handlerType as any }),
        ...(dto.handlerConfig !== undefined && { handlerConfig: dto.handlerConfig as any }),
        ...(dto.toolDefinition !== undefined && { toolDefinition: dto.toolDefinition as any }),
        ...(dto.icon !== undefined && { icon: dto.icon }),
        ...(dto.isPublic !== undefined && { isPublic: dto.isPublic }),
      },
      include: this.skillInclude,
    });

    return {
      id: updated.id,
      name: updated.name,
      description: updated.description,
      category: updated.category,
      instruction: updated.instruction,
      toolDefinition: updated.toolDefinition as Record<string, unknown> | null,
      handlerType: updated.handlerType,
      handlerConfig: updated.handlerConfig as Record<string, unknown> | null,
      icon: updated.icon,
      isPublic: updated.isPublic,
      creatorId: updated.creatorId,
      creator: updated.creator,
      createdAt: updated.createdAt.toISOString(),
      updatedAt: updated.updatedAt.toISOString(),
    };
  }

  async delete(id: string, userId: string): Promise<void> {
    const skill = await this.prisma.skill.findUnique({
      where: { id },
    });

    if (!skill) {
      throw new NotFoundException('Skill not found');
    }

    if (skill.creatorId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    // Delete related UserSkill records first
    await this.prisma.userSkill.deleteMany({ where: { skillId: id } });
    await this.prisma.skill.delete({ where: { id } });
  }

  async getEnabledSkills(userId: string): Promise<EnabledSkillResponse[]> {
    const userSkills = await this.prisma.userSkill.findMany({
      where: { userId, enabled: true },
      include: {
        skill: {
          include: this.skillInclude,
        },
      },
    });

    return userSkills.map((us) => ({
      id: us.id,
      skillId: us.skillId,
      enabled: us.enabled,
      skill: {
        id: us.skill.id,
        name: us.skill.name,
        description: us.skill.description,
        category: us.skill.category,
        instruction: us.skill.instruction,
        toolDefinition: us.skill.toolDefinition as Record<string, unknown> | null,
        handlerType: us.skill.handlerType,
        handlerConfig: us.skill.handlerConfig as Record<string, unknown> | null,
        icon: us.skill.icon,
        isPublic: us.skill.isPublic,
        creatorId: us.skill.creatorId,
        creator: us.skill.creator,
        createdAt: us.skill.createdAt.toISOString(),
        updatedAt: us.skill.updatedAt.toISOString(),
      },
    }));
  }

  async toggleEnabled(
    userId: string,
    skillId: string,
    dto: ToggleSkillDto,
  ): Promise<EnabledSkillResponse> {
    // Verify skill exists
    const skill = await this.prisma.skill.findUnique({
      where: { id: skillId },
    });

    if (!skill) {
      throw new NotFoundException('Skill not found');
    }

    const userSkill = await this.prisma.userSkill.upsert({
      where: {
        userId_skillId: { userId, skillId },
      },
      create: {
        userId,
        skillId,
        enabled: dto.enabled,
      },
      update: {
        enabled: dto.enabled,
      },
      include: {
        skill: {
          include: this.skillInclude,
        },
      },
    });

    return {
      id: userSkill.id,
      skillId: userSkill.skillId,
      enabled: userSkill.enabled,
      skill: {
        id: userSkill.skill.id,
        name: userSkill.skill.name,
        description: userSkill.skill.description,
        category: userSkill.skill.category,
        instruction: userSkill.skill.instruction,
        toolDefinition: userSkill.skill.toolDefinition as Record<string, unknown> | null,
        handlerType: userSkill.skill.handlerType,
        handlerConfig: userSkill.skill.handlerConfig as Record<string, unknown> | null,
        icon: userSkill.skill.icon,
        isPublic: userSkill.skill.isPublic,
        creatorId: userSkill.skill.creatorId,
        creator: userSkill.skill.creator,
        createdAt: userSkill.skill.createdAt.toISOString(),
        updatedAt: userSkill.skill.updatedAt.toISOString(),
      },
    };
  }
}

// Type exports
export interface SkillListItem {
  id: string;
  name: string;
  description: string;
  category: string;
  instruction: string;
  toolDefinition: Record<string, unknown> | null;
  handlerType: string;
  handlerConfig: Record<string, unknown> | null;
  icon: string | null;
  isPublic: boolean;
  creatorId: string | null;
  creator: { id: string; nickname: string } | null;
  createdAt: string;
  updatedAt: string;
}

export interface SkillDetail extends SkillListItem {}

export interface EnabledSkillResponse {
  id: string;
  skillId: string;
  enabled: boolean;
  skill: SkillDetail;
}
