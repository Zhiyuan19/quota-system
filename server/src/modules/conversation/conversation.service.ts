import {
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { PrismaService } from '../prisma/prisma.service';
import { PaginatedResponse } from '../../common/dto/api-response.dto';
import {
  ConversationDetailDto,
  ConversationResponseDto,
  CreateConversationDto,
  MessageResponseDto,
  UpdateConversationDto,
} from './dto/conversation.dto';

@Injectable()
export class ConversationService {
  constructor(private prisma: PrismaService) {}

  async findAllByUser(
    userId: string,
    page: number,
    pageSize: number,
  ): Promise<PaginatedResponse<ConversationResponseDto>> {
    const skip = (page - 1) * pageSize;

    const [conversations, total] = await Promise.all([
      this.prisma.conversation.findMany({
        where: { userId },
        orderBy: { updatedAt: 'desc' },
        skip,
        take: pageSize,
        select: {
          id: true,
          title: true,
          expertId: true,
          modelConfigId: true,
          updatedAt: true,
        },
      }),
      this.prisma.conversation.count({ where: { userId } }),
    ]);

    return {
      items: conversations,
      total,
      page,
      pageSize,
      totalPages: Math.ceil(total / pageSize),
    };
  }

  async create(
    userId: string,
    dto: CreateConversationDto,
  ): Promise<ConversationDetailDto> {
    if (dto.expertId) {
      const expert = await this.prisma.expert.findUnique({
        where: { id: dto.expertId },
      });
      if (!expert) {
        throw new NotFoundException('Expert not found');
      }
    }

    const conversation = await this.prisma.conversation.create({
      data: {
        userId,
        title: dto.title ?? '新对话',
        expertId: dto.expertId ?? null,
        modelConfigId: dto.modelConfigId ?? null,
      },
    });

    return {
      id: conversation.id,
      title: conversation.title,
      expertId: conversation.expertId,
      modelConfigId: conversation.modelConfigId,
      createdAt: conversation.createdAt,
      updatedAt: conversation.updatedAt,
    };
  }

  async findById(id: string, userId: string): Promise<ConversationDetailDto> {
    const conversation = await this.prisma.conversation.findUnique({
      where: { id },
    });

    if (!conversation) {
      throw new NotFoundException('Conversation not found');
    }

    if (conversation.userId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    let expert: ConversationDetailDto['expert'] | undefined;
    if (conversation.expertId) {
      const expertData = await this.prisma.expert.findUnique({
        where: { id: conversation.expertId },
        select: {
          id: true,
          name: true,
          avatar: true,
          description: true,
        },
      });
      if (expertData) {
        expert = expertData;
      }
    }

    return {
      id: conversation.id,
      title: conversation.title,
      expertId: conversation.expertId,
      modelConfigId: conversation.modelConfigId,
      createdAt: conversation.createdAt,
      updatedAt: conversation.updatedAt,
      expert,
    };
  }

  async update(
    id: string,
    userId: string,
    dto: UpdateConversationDto,
  ): Promise<ConversationResponseDto> {
    const conversation = await this.prisma.conversation.findUnique({
      where: { id },
    });

    if (!conversation) {
      throw new NotFoundException('Conversation not found');
    }

    if (conversation.userId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    const updated = await this.prisma.conversation.update({
      where: { id },
      data: { title: dto.title },
      select: {
        id: true,
        title: true,
        expertId: true,
        modelConfigId: true,
        updatedAt: true,
      },
    });

    return updated;
  }

  async delete(id: string, userId: string): Promise<void> {
    const conversation = await this.prisma.conversation.findUnique({
      where: { id },
    });

    if (!conversation) {
      throw new NotFoundException('Conversation not found');
    }

    if (conversation.userId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    await this.prisma.$transaction([
      this.prisma.message.deleteMany({ where: { conversationId: id } }),
      this.prisma.conversation.delete({ where: { id } }),
    ]);
  }

  async getMessages(
    conversationId: string,
    userId: string,
    page: number,
    pageSize: number,
  ): Promise<PaginatedResponse<MessageResponseDto>> {
    const conversation = await this.prisma.conversation.findUnique({
      where: { id: conversationId },
    });

    if (!conversation) {
      throw new NotFoundException('Conversation not found');
    }

    if (conversation.userId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    const skip = (page - 1) * pageSize;

    const [messages, total] = await Promise.all([
      this.prisma.message.findMany({
        where: { conversationId },
        orderBy: { createdAt: 'asc' },
        skip,
        take: pageSize,
        select: {
          id: true,
          role: true,
          content: true,
          reasoningContent: true,
          citations: true,
          attachments: true,
          createdAt: true,
        },
      }),
      this.prisma.message.count({ where: { conversationId } }),
    ]);

    return {
      items: messages,
      total,
      page,
      pageSize,
      totalPages: Math.ceil(total / pageSize),
    };
  }

  async search(
    userId: string,
    keyword: string,
    page: number,
    pageSize: number,
  ): Promise<PaginatedResponse<ConversationResponseDto>> {
    const skip = (page - 1) * pageSize;

    const where = {
      userId,
      title: { contains: keyword },
    };

    const [conversations, total] = await Promise.all([
      this.prisma.conversation.findMany({
        where,
        orderBy: { updatedAt: 'desc' },
        skip,
        take: pageSize,
        select: {
          id: true,
          title: true,
          expertId: true,
          modelConfigId: true,
          updatedAt: true,
        },
      }),
      this.prisma.conversation.count({ where }),
    ]);

    return {
      items: conversations,
      total,
      page,
      pageSize,
      totalPages: Math.ceil(total / pageSize),
    };
  }
}
