import {
  BadRequestException,
  ForbiddenException,
  Injectable,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import type { Prisma } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { ChatMessage, LLMProvider } from './llm/llm.interface';
import { LLMFactory } from './llm/llm-factory.service';
import { ChatStreamEvent, RegenerateDto, SendMessageDto } from './dto/chat.dto';
import { ModelConfigService } from '../model-config/model-config.service';

const MAX_CONTEXT_MESSAGES = 20;
const TITLE_GENERATION_PROMPT =
  '请用10个字以内总结以下对话的主题，直接返回标题，不要加引号：';

@Injectable()
export class ChatService {
  private readonly logger = new Logger(ChatService.name);

  constructor(
    private llmFactory: LLMFactory,
    private modelConfigService: ModelConfigService,
    private prisma: PrismaService,
  ) {}

  async *sendMessage(
    userId: string,
    dto: SendMessageDto,
  ): AsyncIterable<ChatStreamEvent> {
    const { conversation, isNew } = await this.getOrCreateConversation(
      userId,
      dto.conversationId,
      dto.expertId,
      dto.modelConfigId,
    );

    // 优先使用请求中的 modelConfigId，其次使用会话中存储的，最后使用默认配置
    const effectiveModelConfigId =
      dto.modelConfigId ?? conversation.modelConfigId;
    const { provider, providerId, providerBaseUrl } = await this.resolveProvider(
      userId,
      effectiveModelConfigId ?? undefined,
    );
    const difyBaseUrl = providerId === 'dify' ? providerBaseUrl ?? null : null;

    const systemPrompt = await this.getSystemPrompt(conversation.expertId);
    const historyMessages = await this.getHistoryMessages(conversation.id);
    const context = this.buildContext(
      systemPrompt,
      historyMessages,
      dto.content,
      dto.images,
    );

    await this.saveMessage(
      conversation.id,
      'user',
      dto.content,
      dto.images,
    );

    const assistantMessage = await this.saveMessage(
      conversation.id,
      'assistant',
      '',
    );

    // 先发送 meta 事件，让前端知道 conversationId / messageId
    yield {
      type: 'meta',
      conversationId: conversation.id,
      messageId: assistantMessage.id,
    };

    let fullResponse = '';
    let fullReasoning = '';
    let citations: Prisma.InputJsonObject = {};
    let difyConversationId = conversation.difyConversationId ?? null;
    try {
      const stream =
        providerId === 'dify'
          ? provider.chat(context, {
              userId,
              conversationId: conversation.difyConversationId ?? undefined,
            })
          : provider.chat(context);

      for await (const chunk of stream) {
        if (chunk.type === 'provider_meta') {
          if (
            chunk.provider === 'dify' &&
            chunk.conversationId &&
            chunk.conversationId !== difyConversationId
          ) {
            difyConversationId = chunk.conversationId;
            await this.prisma.conversation.update({
              where: { id: conversation.id },
              data: { difyConversationId },
            });
          }
        } else if (chunk.type === 'content') {
          fullResponse += chunk.content;
          yield { type: 'content', content: chunk.content };
        } else if (chunk.type === 'reasoning') {
          fullReasoning += chunk.content;
          yield { type: 'reasoning', content: chunk.content };
        } else if (chunk.type === 'citation_bundle') {
          const normalizedCitations = this.attachDifyBaseUrlToCitations(
            chunk.citations ?? {},
            difyBaseUrl,
          );
          citations = {
            ...citations,
            ...(normalizedCitations as Prisma.InputJsonObject),
          };
          yield { type: 'citations', citations: normalizedCitations };
        }
      }
    } catch (error) {
      this.logger.error(`LLM call failed: ${error.message}`);
      try {
        await this.prisma.message.update({
          where: { id: assistantMessage.id },
          data: {
            content: fullResponse,
            reasoningContent: fullReasoning || null,
            citations: Object.keys(citations).length ? citations : undefined,
          },
        });
      } catch (updateError) {
        this.logger.error(
          `Failed to persist assistant message: ${updateError.message}`,
        );
      }
      yield { type: 'error', error: error.message };
      return;
    }

    await this.prisma.message.update({
      where: { id: assistantMessage.id },
      data: {
        content: fullResponse,
        reasoningContent: fullReasoning || null,
        citations: Object.keys(citations).length ? citations : undefined,
      },
    });

    await this.prisma.conversation.update({
      where: { id: conversation.id },
      data: { updatedAt: new Date() },
    });

    if (isNew) {
      this.generateTitle(userId, conversation.id, dto.content, fullResponse).catch(
        (err) => this.logger.warn(`Title generation failed: ${err.message}`),
      );
    }

    yield { type: 'done' };
  }

  async *regenerate(
    userId: string,
    dto: RegenerateDto,
    modelConfigId?: string,
  ): AsyncIterable<ChatStreamEvent> {
    const conversation = await this.prisma.conversation.findUnique({
      where: { id: dto.conversationId },
    });

    if (!conversation) {
      throw new NotFoundException('Conversation not found');
    }

    if (conversation.userId !== userId) {
      throw new ForbiddenException('Access denied');
    }

    // 优先使用请求中的 modelConfigId，其次使用会话中存储的
    const effectiveModelConfigId = modelConfigId ?? conversation.modelConfigId;
    const { provider, providerId } = await this.resolveProvider(
      userId,
      effectiveModelConfigId ?? undefined,
    );
    if (providerId === 'dify') {
      throw new BadRequestException('Dify 暂不支持重新生成');
    }

    const lastMessages = await this.prisma.message.findMany({
      where: { conversationId: dto.conversationId },
      orderBy: { createdAt: 'desc' },
      take: 2,
    });

    if (lastMessages.length < 2) {
      throw new NotFoundException('No message to regenerate');
    }

    const [assistantMsg, userMsg] = lastMessages;
    if (assistantMsg.role !== 'assistant' || userMsg.role !== 'user') {
      throw new NotFoundException('Invalid message sequence for regeneration');
    }

    await this.prisma.message.delete({ where: { id: assistantMsg.id } });

    const systemPrompt = await this.getSystemPrompt(conversation.expertId);
    const historyMessages = await this.getHistoryMessages(dto.conversationId);
    const context = this.buildContext(systemPrompt, historyMessages);

    const assistantMessage = await this.saveMessage(
      dto.conversationId,
      'assistant',
      '',
    );

    yield {
      type: 'meta',
      conversationId: dto.conversationId,
      messageId: assistantMessage.id,
    };

    let fullResponse = '';
    let fullReasoning = '';
    let citations: Prisma.InputJsonObject = {};
    try {
      for await (const chunk of provider.chat(context)) {
        if (chunk.type === 'provider_meta') {
          continue;
        }
        if (chunk.type === 'content') {
          fullResponse += chunk.content;
          yield { type: 'content', content: chunk.content };
        } else if (chunk.type === 'reasoning') {
          fullReasoning += chunk.content;
          yield { type: 'reasoning', content: chunk.content };
        } else if (chunk.type === 'citation_bundle') {
          citations = {
            ...citations,
            ...((chunk.citations ?? {}) as Prisma.InputJsonObject),
          };
          yield { type: 'citations', citations: chunk.citations ?? {} };
        }
      }
    } catch (error) {
      this.logger.error(`LLM call failed: ${error.message}`);
      try {
        await this.prisma.message.update({
          where: { id: assistantMessage.id },
          data: {
            content: fullResponse,
            reasoningContent: fullReasoning || null,
            citations: Object.keys(citations).length ? citations : undefined,
          },
        });
      } catch (updateError) {
        this.logger.error(
          `Failed to persist assistant message: ${updateError.message}`,
        );
      }
      yield { type: 'error', error: error.message };
      return;
    }

    await this.prisma.message.update({
      where: { id: assistantMessage.id },
      data: {
        content: fullResponse,
        reasoningContent: fullReasoning || null,
        citations: Object.keys(citations).length ? citations : undefined,
      },
    });

    yield { type: 'done' };
  }

  private async getOrCreateConversation(
    userId: string,
    conversationId?: string,
    expertId?: string,
    modelConfigId?: string,
  ): Promise<{
    conversation: {
      id: string;
      expertId: string | null;
      modelConfigId: string | null;
      difyConversationId: string | null;
    };
    isNew: boolean;
  }> {
    if (conversationId) {
      const conversation = await this.prisma.conversation.findUnique({
        where: { id: conversationId },
        select: {
          id: true,
          userId: true,
          expertId: true,
          modelConfigId: true,
          difyConversationId: true,
        },
      });

      if (!conversation) {
        throw new NotFoundException('Conversation not found');
      }

      if (conversation.userId !== userId) {
        throw new ForbiddenException('Access denied');
      }

      return { conversation, isNew: false };
    }

    if (expertId) {
      const expert = await this.prisma.expert.findUnique({
        where: { id: expertId },
      });
      if (!expert) {
        throw new NotFoundException('Expert not found');
      }
    }

    const conversation = await this.prisma.conversation.create({
      data: {
        userId,
        title: '新对话',
        expertId: expertId ?? null,
        modelConfigId: modelConfigId ?? null,
      },
      select: { id: true, expertId: true, modelConfigId: true, difyConversationId: true },
    });

    return { conversation, isNew: true };
  }

  private async getSystemPrompt(expertId: string | null): Promise<string | null> {
    if (!expertId) return null;

    const expert = await this.prisma.expert.findUnique({
      where: { id: expertId },
      select: { systemPrompt: true },
    });

    return expert?.systemPrompt ?? null;
  }

  private async getHistoryMessages(
    conversationId: string,
  ): Promise<ChatMessage[]> {
    const messages = await this.prisma.message.findMany({
      where: { conversationId },
      orderBy: { createdAt: 'desc' },
      take: MAX_CONTEXT_MESSAGES,
      select: {
        role: true,
        content: true,
        attachments: true,
      },
    });

    return messages.reverse().map((msg) => ({
      role: msg.role as 'user' | 'assistant' | 'system',
      content: msg.content,
      images: this.extractImages(msg.attachments),
    }));
  }

  private extractImages(attachments: unknown): string[] | undefined {
    if (!attachments || !Array.isArray(attachments)) return undefined;

    const images = attachments
      .filter(
        (att: { type?: string; url?: string }) =>
          att.type === 'image' && att.url,
      )
      .map((att: { url: string }) => att.url);

    return images.length > 0 ? images : undefined;
  }

  private buildContext(
    systemPrompt: string | null,
    historyMessages: ChatMessage[],
    currentContent?: string,
    currentImages?: string[],
  ): ChatMessage[] {
    const context: ChatMessage[] = [];

    if (systemPrompt) {
      context.push({ role: 'system', content: systemPrompt });
    }

    context.push(...historyMessages);

    if (currentContent) {
      context.push({
        role: 'user',
        content: currentContent,
        images: currentImages,
      });
    }

    return context;
  }

  private async saveMessage(
    conversationId: string,
    role: 'user' | 'assistant',
    content: string,
    images?: string[],
  ) {
    const attachments = images?.map((url) => ({ type: 'image', url }));

    return this.prisma.message.create({
      data: {
        conversationId,
        role,
        content,
        attachments: attachments ?? undefined,
      },
    });
  }

  private async generateTitle(
    userId: string,
    conversationId: string,
    userMessage: string,
    assistantMessage: string,
  ): Promise<void> {
    const { provider } = await this.resolveProvider(userId);
    const prompt = `${TITLE_GENERATION_PROMPT}\n用户: ${userMessage}\n助手: ${assistantMessage}`;

    const title = await provider.chatSync(
      [{ role: 'user', content: prompt }],
      { maxTokens: 30 },
    );

    const cleanTitle = title.trim().slice(0, 50) || '新对话';

    await this.prisma.conversation.update({
      where: { id: conversationId },
      data: { title: cleanTitle },
    });
  }

  private async resolveProvider(
    userId: string,
    modelConfigId?: string,
  ): Promise<{ provider: LLMProvider; providerId: string; providerBaseUrl?: string | null }> {
    if (modelConfigId) {
      const config = await this.modelConfigService.findByIdWithDecrypted(userId, modelConfigId);
      return {
        provider: this.llmFactory.create(config),
        providerId: config.provider,
        providerBaseUrl: config.baseUrl ?? null,
      };
    }

    const defaultConfig = await this.modelConfigService.findDefaultWithDecrypted(userId);
    if (!defaultConfig) {
      throw new BadRequestException('请先在设置中配置模型');
    }
    return {
      provider: this.llmFactory.create(defaultConfig),
      providerId: defaultConfig.provider,
      providerBaseUrl: defaultConfig.baseUrl ?? null,
    };
  }

  private attachDifyBaseUrlToCitations(
    citations: Record<string, unknown>,
    difyBaseUrl: string | null,
  ): Record<string, unknown> {
    if (!difyBaseUrl) return citations;
    const withBaseUrl: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(citations)) {
      if (!value || typeof value !== 'object' || Array.isArray(value)) {
        withBaseUrl[key] = value;
        continue;
      }
      withBaseUrl[key] = {
        ...(value as Record<string, unknown>),
        difyBaseUrl,
      };
    }
    return withBaseUrl;
  }
}
