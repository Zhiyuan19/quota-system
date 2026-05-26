import {
  BadRequestException,
  ForbiddenException,
  Injectable,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import type { Prisma } from '@prisma/client';
import * as http from 'http';
import * as https from 'https';
import { PrismaService } from '../prisma/prisma.service';
import {
  ChatMessage,
  LLMProvider,
  ToolCall,
  ToolDefinition,
} from './llm/llm.interface';
import { LLMFactory } from './llm/llm-factory.service';
import { ChatStreamEvent, RegenerateDto, SendMessageDto } from './dto/chat.dto';
import { ModelConfigService } from '../model-config/model-config.service';
import { SkillService } from '../skill/skill.service';

interface ToolHandlerInfo {
  handlerType: string;
  handlerConfig: Record<string, unknown> | null;
}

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
    private skillService: SkillService,
    private configService: ConfigService,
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
    let context = this.buildContext(
      systemPrompt,
      historyMessages,
      dto.content,
      dto.images,
    );

    // ========== 技能集成：构建 tools + 注入指令到 system prompt ==========
    let tools: ToolDefinition[] | undefined;
    let handlerMap: Map<string, ToolHandlerInfo> | undefined;
    if (providerId !== 'dify') {
      const enrichment = await this.buildSkillTools(userId, systemPrompt);
      if (enrichment) {
        tools = enrichment.tools;
        handlerMap = enrichment.handlerMap;
        if (enrichment.enrichedSystemPrompt !== systemPrompt) {
          context = this.buildContext(
            enrichment.enrichedSystemPrompt,
            historyMessages,
            dto.content,
            dto.images,
          );
        }
      }
    }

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

    const buildOptions = () =>
      providerId === 'dify'
        ? {
            userId,
            conversationId: conversation.difyConversationId ?? undefined,
          }
        : {};

    try {
      // 第一轮：流式调用（携带 tools）
      const firstStream = provider.chat(
        context,
        tools?.length
          ? { ...buildOptions(), tools, tool_choice: 'auto' as const }
          : buildOptions(),
      );

      const accumulatedToolCalls: ToolCall[] = [];

      for await (const chunk of firstStream) {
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
        } else if (chunk.type === 'tool_call') {
          accumulatedToolCalls.push(chunk.toolCall);
          yield {
            type: 'tool_call' as const,
            toolCall: {
              id: chunk.toolCall.id,
              name: chunk.toolCall.function.name,
              arguments: chunk.toolCall.function.arguments,
            },
          };
        }
      }

      // 如果有工具调用：执行工具 → 第二轮流式返回最终答案
      if (accumulatedToolCalls.length > 0) {
        // 构造 tool 结果上下文
        const toolMessages: ChatMessage[] = [];

        // 将第一轮的 assistant 响应（含 tool_calls）加入上下文
        toolMessages.push({
          role: 'assistant',
          content: fullResponse || null,
          tool_calls: accumulatedToolCalls,
        });

        for (const tc of accumulatedToolCalls) {
          const resultContent = await this.executeTool(tc, handlerMap);
          toolMessages.push({
            role: 'tool',
            content: resultContent,
            tool_call_id: tc.id,
            name: tc.function.name,
          });
          yield {
            type: 'tool_result' as const,
            toolResult: {
              name: tc.function.name,
              content: resultContent,
            },
          };
        }

        // 重置，第二轮不带 tools
        fullResponse = '';

        const secondStream = provider.chat(
          [...context, ...toolMessages],
          buildOptions(),
        );

        for await (const chunk of secondStream) {
          if (chunk.type === 'content') {
            fullResponse += chunk.content;
            yield { type: 'content', content: chunk.content };
          } else if (chunk.type === 'reasoning') {
            fullReasoning += chunk.content;
            yield { type: 'reasoning', content: chunk.content };
          }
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

  /**
   * 获取用户已启用的技能，构建 tools 数组 + 注入 instruction_only 技能指令到 system prompt
   * 同时返回 tool name → handler 映射表，供 executeTool 查找 custom_api 配置
   */
  private async buildSkillTools(
    userId: string,
    originalSystemPrompt: string | null,
  ): Promise<{ tools: ToolDefinition[]; enrichedSystemPrompt: string; handlerMap: Map<string, ToolHandlerInfo> } | null> {
    const enabledSkills = await this.skillService.getEnabledSkills(userId);
    if (!enabledSkills.length) return null;

    const tools: ToolDefinition[] = [];
    const handlerMap = new Map<string, ToolHandlerInfo>();
    let enrichedSystemPrompt = originalSystemPrompt || '';

    for (const es of enabledSkills) {
      const td = es.skill.toolDefinition as { name?: string } | null;
      if (td) {
        tools.push(td as unknown as ToolDefinition);
        if (td.name && es.skill.handlerType !== 'instruction_only') {
          handlerMap.set(td.name, {
            handlerType: es.skill.handlerType,
            handlerConfig: es.skill.handlerConfig as Record<string, unknown> | null,
          });
        }
      }
      if (es.skill.handlerType === 'instruction_only' && es.skill.instruction) {
        enrichedSystemPrompt +=
          (enrichedSystemPrompt ? '\n\n' : '') + es.skill.instruction;
      }
    }

    return { tools, enrichedSystemPrompt: enrichedSystemPrompt || originalSystemPrompt || '', handlerMap };
  }

  /**
   * 执行工具调用
   * - webSearch / searchKnowledge：内置硬编码实现
   * - custom_api：查询 handlerMap 中对应的 endpoint，发起 HTTP 请求
   * - 其他：返回占位文本
   */
  private async executeTool(
    toolCall: ToolCall,
    handlerMap?: Map<string, ToolHandlerInfo>,
  ): Promise<string> {
    const { name, arguments: argsStr } = toolCall.function;
    let args: Record<string, unknown> = {};
    try {
      args = JSON.parse(argsStr || '{}');
    } catch {
      // ignore parse errors
    }

    this.logger.log(`Executing tool: ${name} with args: ${JSON.stringify(args)}`);

    switch (name) {
      case 'webSearch':
        return this.webSearch(args);
      case 'searchKnowledge':
        return this.searchKnowledge(args);
      default: {
        const handler = handlerMap?.get(name);
        if (handler?.handlerType === 'custom_api') {
          return this.executeCustomApi(name, argsStr, handler.handlerConfig);
        }
        return `[工具执行结果] 工具 "${name}" 已调用，参数：${argsStr}`;
      }
    }
  }

  /**
   * 执行 custom_api 类型的工具：向配置的 endpoint 发起 POST 请求
   */
  private async executeCustomApi(
    toolName: string,
    argsStr: string,
    handlerConfig: Record<string, unknown> | null,
  ): Promise<string> {
    const endpoint = handlerConfig?.endpoint as string | undefined;
    if (!endpoint) {
      return `[${toolName}] 未配置 endpoint，请在 handlerConfig 中设置`;
    }

    const method = (handlerConfig?.method as string) || 'POST';
    const extraHeaders = (handlerConfig?.headers as Record<string, string>) || {};

    try {
      const parsedUrl = new URL(endpoint);
      const body = JSON.stringify({ tool: toolName, arguments: argsStr });
      const requestFn = parsedUrl.protocol === 'https:' ? https.request : http.request;

      const text = await new Promise<string>((resolve, reject) => {
        const req = requestFn(
          {
            hostname: parsedUrl.hostname,
            port: parsedUrl.port || (parsedUrl.protocol === 'https:' ? 443 : 80),
            path: parsedUrl.pathname + parsedUrl.search,
            method,
            headers: {
              'Content-Type': 'application/json',
              'Content-Length': Buffer.byteLength(body),
              ...extraHeaders,
            },
          },
          (res) => {
            const chunks: Buffer[] = [];
            res.on('data', (d) => chunks.push(Buffer.from(d)));
            res.on('end', () => {
              const text = Buffer.concat(chunks).toString('utf-8');
              if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
                resolve(text);
              } else {
                reject(new Error(`${endpoint} returned ${res.statusCode}: ${text.slice(0, 200)}`));
              }
            });
          },
        );

        req.on('error', (err) => reject(err));
        req.write(body);
        req.end();
      });

      // 尝试解析 JSON 返回美化文本，否则返回原始文本
      try {
        const json = JSON.parse(text);
        return `[${toolName}] 执行结果：\n${JSON.stringify(json, null, 2).slice(0, 2000)}`;
      } catch {
        return `[${toolName}] 执行结果：\n${text.slice(0, 2000)}`;
      }
    } catch (error) {
      this.logger.error(`Custom API tool "${toolName}" failed: ${error.message}`);
      return `[${toolName}] 执行失败：${error.message}`;
    }
  }

  /**
   * 通过 SearXNG 搜索引擎检索互联网信息
   */
  private async webSearch(args: Record<string, unknown>): Promise<string> {
    const searchEngineUrl = this.configService.get<string>('searchEngine.baseUrl');
    if (!searchEngineUrl) {
      return '[网页搜索] 搜索引擎未配置（SEARCH_ENGINE_URL）';
    }

    const query = (args.query as string) || '';
    const maxResults = (args.maxResults as number) || 5;

    if (!query.trim()) {
      return '[网页搜索] 搜索关键词为空';
    }

    try {
      const url = new URL('/search', searchEngineUrl);
      const form = new URLSearchParams();
      form.append('q', query);
      form.append('format', 'json');
      form.append('pageno', '1');
      form.append('categories', 'general');

      const response = await this.httpPostForm(url.toString(), form);

      if (!response) {
        return `[网页搜索] 搜索"${query}"未返回结果`;
      }

      const parsed = typeof response === 'string' ? JSON.parse(response) : response;
      const results = parsed.results || [];

      if (!results.length) {
        return `[网页搜索] 未找到与"${query}"相关的结果`;
      }

      const topResults = results.slice(0, maxResults);
      const formatted = topResults.map(
        (r: { title?: string; url?: string; content?: string }, i: number) =>
          `${i + 1}. ${r.title || '无标题'}\n   链接: ${r.url || ''}\n   摘要: ${(r.content || '').slice(0, 300)}`,
      );

      return `网页搜索结果（共 ${results.length} 条）：\n\n${formatted.join('\n\n')}`;
    } catch (error) {
      this.logger.error(`Web search failed: ${error.message}`);
      return `[网页搜索] 搜索"${query}"时出错：${error.message}`;
    }
  }

  /**
   * 通过 Dify Retrieval API 检索知识库
   */
  private async searchKnowledge(args: Record<string, unknown>): Promise<string> {
    const difyBaseUrl = this.configService.get<string>('dify.baseUrl');
    const datasetToken = this.configService.get<string>('dify.datasetToken');

    if (!difyBaseUrl || !datasetToken) {
      return '[知识库搜索] Dify 知识库未配置（DIFY_BASE_URL / DIFY_DATASET_TOKEN）';
    }

    const query = (args.query as string) || '';
    if (!query.trim()) {
      return '[知识库搜索] 搜索关键词为空';
    }

    try {
      const url = new URL('/v1/retrieval', difyBaseUrl);
      const body = JSON.stringify({
        query,
        retrieval_model: {
          search_method: 'hybrid',
          reranking_enable: true,
          top_k: 5,
        },
      });

      const response = await this.httpPostJson(
        url.toString(),
        body,
        {
          Authorization: `Bearer ${datasetToken}`,
          'Content-Type': 'application/json',
        },
      );

      if (!response) {
        return `[知识库搜索] 搜索"${query}"未返回结果`;
      }

      const parsed = typeof response === 'string' ? JSON.parse(response) : response;
      const records = parsed.results?.records || parsed.results || [];

      if (!records.length) {
        return `[知识库搜索] 未找到与"${query}"相关的知识库内容`;
      }

      const formatted = records.map(
        (r: { content?: string; segment?: { content?: string }; score?: number; title?: string }, i: number) => {
          const content = r.content || r.segment?.content || '';
          const score = r.score !== undefined ? `(匹配度: ${(r.score * 100).toFixed(1)}%)` : '';
          return `${i + 1}. ${content.slice(0, 500)} ${score}`;
        },
      );

      return `知识库搜索结果（找到 ${records.length} 条相关记录）：\n\n${formatted.join('\n\n')}`;
    } catch (error) {
      this.logger.error(`Knowledge search failed: ${error.message}`);
      return `[知识库搜索] 搜索"${query}"时出错：${error.message}`;
    }
  }

  /**
   * HTTP POST 发送 form-urlencoded 数据并返回响应文本
   */
  private httpPostForm(url: string, form: URLSearchParams): Promise<string | null> {
    return new Promise((resolve, reject) => {
      const parsedUrl = new URL(url);
      const body = form.toString();
      const requestFn = parsedUrl.protocol === 'https:' ? https.request : http.request;

      const req = requestFn(
        {
          hostname: parsedUrl.hostname,
          port: parsedUrl.port || (parsedUrl.protocol === 'https:' ? 443 : 80),
          path: parsedUrl.pathname,
          method: 'POST',
          headers: {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Content-Length': Buffer.byteLength(body),
          },
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on('data', (d) => chunks.push(Buffer.from(d)));
          res.on('end', () => {
            const text = Buffer.concat(chunks).toString('utf-8');
            if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
              resolve(text);
            } else {
              reject(new Error(`SearXNG returned ${res.statusCode}: ${text.slice(0, 200)}`));
            }
          });
        },
      );

      req.on('error', (err) => reject(err));
      req.write(body);
      req.end();
    });
  }

  /**
   * HTTP POST 发送 JSON 数据并返回响应文本
   */
  private httpPostJson(url: string, body: string, headers: Record<string, string>): Promise<string | null> {
    return new Promise((resolve, reject) => {
      const parsedUrl = new URL(url);
      const requestFn = parsedUrl.protocol === 'https:' ? https.request : http.request;

      const req = requestFn(
        {
          hostname: parsedUrl.hostname,
          port: parsedUrl.port || (parsedUrl.protocol === 'https:' ? 443 : 80),
          path: parsedUrl.pathname + parsedUrl.search,
          method: 'POST',
          headers: {
            ...headers,
            'Content-Length': Buffer.byteLength(body),
          },
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on('data', (d) => chunks.push(Buffer.from(d)));
          res.on('end', () => {
            const text = Buffer.concat(chunks).toString('utf-8');
            if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
              resolve(text);
            } else {
              reject(new Error(`Dify API returned ${res.statusCode}: ${text.slice(0, 200)}`));
            }
          });
        },
      );

      req.on('error', (err) => reject(err));
      req.write(body);
      req.end();
    });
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

    // Regenerate 也支持技能
    let tools: ToolDefinition[] | undefined;
    let handlerMap: Map<string, ToolHandlerInfo> | undefined;
    let effectiveContext = context;
    if (providerId !== 'dify') {
      const enrichment = await this.buildSkillTools(userId, systemPrompt);
      if (enrichment) {
        tools = enrichment.tools;
        handlerMap = enrichment.handlerMap;
        if (enrichment.enrichedSystemPrompt !== systemPrompt) {
          effectiveContext = this.buildContext(
            enrichment.enrichedSystemPrompt,
            historyMessages,
          );
        }
      }
    }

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
      const firstStream = provider.chat(
        effectiveContext,
        tools?.length
          ? { tools, tool_choice: 'auto' as const }
          : undefined,
      );

      const accumulatedToolCalls: ToolCall[] = [];

      for await (const chunk of firstStream) {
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
        } else if (chunk.type === 'tool_call') {
          accumulatedToolCalls.push(chunk.toolCall);
          yield {
            type: 'tool_call' as const,
            toolCall: {
              id: chunk.toolCall.id,
              name: chunk.toolCall.function.name,
              arguments: chunk.toolCall.function.arguments,
            },
          };
        }
      }

      if (accumulatedToolCalls.length > 0) {
        const toolMessages: ChatMessage[] = [];
        toolMessages.push({
          role: 'assistant',
          content: fullResponse || null,
          tool_calls: accumulatedToolCalls,
        });

        for (const tc of accumulatedToolCalls) {
          const resultContent = await this.executeTool(tc, handlerMap);
          toolMessages.push({
            role: 'tool',
            content: resultContent,
            tool_call_id: tc.id,
            name: tc.function.name,
          });
          yield {
            type: 'tool_result' as const,
            toolResult: {
              name: tc.function.name,
              content: resultContent,
            },
          };
        }

        fullResponse = '';

        const secondStream = provider.chat(
          [...effectiveContext, ...toolMessages],
          undefined,
        );

        for await (const chunk of secondStream) {
          if (chunk.type === 'content') {
            fullResponse += chunk.content;
            yield { type: 'content', content: chunk.content };
          } else if (chunk.type === 'reasoning') {
            fullReasoning += chunk.content;
            yield { type: 'reasoning', content: chunk.content };
          }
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

    const { content: title } = await provider.chatSync(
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
