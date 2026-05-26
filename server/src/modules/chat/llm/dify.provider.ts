import { Logger } from '@nestjs/common';
import {
  ChatMessage,
  ChatOptions,
  LLMProvider,
  LLMProviderConfig,
  LLMStreamChunk,
  SyncChatResult,
} from './llm.interface';
import { ParseDifyCitationBundle } from './dify-citation-parser';

type DifyResponseMode = 'streaming' | 'blocking';

export class DifyProvider implements LLMProvider {
  private readonly logger = new Logger(DifyProvider.name);
  private readonly apiKey: string;
  private readonly baseUrl: string;

  constructor(config: LLMProviderConfig) {
    this.apiKey = config.apiKey || '';
    this.baseUrl = config.baseUrl || '';
  }

  async *chat(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): AsyncIterable<LLMStreamChunk> {
    const body = this.buildRequestBody(messages, options, 'streaming');
    const response = await fetch(this.buildApiUrl('/chat-messages'), {
      method: 'POST',
      headers: this.buildHeaders(),
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const error = await response.text();
      this.logger.error(`Dify API error: ${response.status} - ${error}`);
      throw new Error(`Dify API error: ${response.status}`);
    }

    const reader = response.body?.getReader();
    if (!reader) {
      throw new Error('No response body');
    }

    const decoder = new TextDecoder();
    let buffer = '';
    let emittedConversationId = false;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\n\n|\r\n\r\n/);
      buffer = parts.pop() || '';

      for (const part of parts) {
        const lines = part.split(/\n|\r\n/).filter((line) => line.trim());
        for (const line of lines) {
          if (!line.startsWith('data:')) continue;

          const data = line.slice(5).trim();
          if (!data || data === '[DONE]') continue;

          let payload: Record<string, unknown>;
          try {
            payload = JSON.parse(data);
          } catch {
            continue;
          }

          const event = payload.event as string | undefined;
          this.logEvent(event, payload, data);
          const conversationId =
            (payload.conversation_id as string | undefined) ||
            (payload.conversationId as string | undefined);

          if (
            conversationId &&
            !emittedConversationId &&
            conversationId !== options?.conversationId
          ) {
            emittedConversationId = true;
            yield {
              type: 'provider_meta',
              provider: 'dify',
              conversationId,
            };
          }

          const citations = ParseDifyCitationBundle(payload);
          if (citations) {
            yield { type: 'citation_bundle', citations };
          }

          if (event === 'message') {
            const answer = payload.answer as string | undefined;
            if (answer) {
              yield { type: 'content', content: answer };
            }
          } else if (event === 'message_end') {
            return;
          } else if (event === 'error') {
            const message =
              (payload.message as string | undefined) ||
              (payload.error as string | undefined) ||
              'Dify error';
            throw new Error(message);
          }
        }
      }
    }
  }

  async chatSync(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): Promise<SyncChatResult> {
    const body = this.buildRequestBody(messages, options, 'blocking');
    const response = await fetch(this.buildApiUrl('/chat-messages'), {
      method: 'POST',
      headers: this.buildHeaders(),
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const error = await response.text();
      this.logger.error(`Dify API error: ${response.status} - ${error}`);
      throw new Error(`Dify API error: ${response.status}`);
    }

    const json = await response.json();
    return { content: (json.answer as string | undefined) || '' };
  }

  private buildRequestBody(
    messages: ChatMessage[],
    options: ChatOptions | undefined,
    responseMode: DifyResponseMode,
  ) {
    const { query, files } = this.extractQueryAndFiles(messages);
    if (!query) {
      throw new Error('Dify requires user query');
    }

    const body: Record<string, unknown> = {
      inputs: {},
      query,
      response_mode: responseMode,
      user: options?.userId || 'anonymous',
      auto_generate_name: false,
    };

    if (options?.conversationId) {
      body.conversation_id = options.conversationId;
    }

    if (files?.length) {
      body.files = files;
    }

    return body;
  }

  private extractQueryAndFiles(messages: ChatMessage[]): {
    query: string;
    files?: Array<{ type: string; transfer_method: string; url: string }>;
  } {
    const lastUser = [...messages].reverse().find((msg) => msg.role === 'user');
    const query = lastUser?.content?.trim() || '';

    const files = lastUser?.images?.length
      ? lastUser.images.map((url) => ({
          type: 'image',
          transfer_method: 'remote_url',
          url,
        }))
      : undefined;

    return { query, files };
  }

  private buildHeaders() {
    return {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${this.apiKey}`,
    };
  }

  private buildApiUrl(path: string) {
    return `${this.baseUrl.replace(/\/$/, '')}${path}`;
  }

  private logEvent(
    event: string | undefined,
    payload: Record<string, unknown>,
    raw: string,
  ) {
    const conversationId =
      (payload.conversation_id as string | undefined) ||
      (payload.conversationId as string | undefined);
    const messageId =
      (payload.message_id as string | undefined) ||
      (payload.messageId as string | undefined);
    const answer = payload.answer as string | undefined;
    const hasReasoning =
      'reasoning' in payload || 'thoughts' in payload || 'analysis' in payload;

    if (event === 'message') {
      this.logger.log(
        `Dify SSE keys: ${Object.keys(payload)
          .sort()
          .join(',')}`,
      );
      this.logger.log(
        `Dify SSE message: conversationId=${conversationId ?? '-'} messageId=${messageId ?? '-'} answerLen=${answer?.length ?? 0} hasReasoning=${hasReasoning}`,
      );
      if (answer) {
        this.logger.log(`Dify SSE answer chunk: ${this.truncate(answer, 200)}`);
      }
      return;
    }

    if (event) {
      this.logger.log(
        `Dify SSE keys: ${Object.keys(payload)
          .sort()
          .join(',')}`,
      );
      this.logger.log(
        `Dify SSE event: ${event} conversationId=${conversationId ?? '-'} messageId=${messageId ?? '-'}`,
      );
      return;
    }

    this.logger.log(`Dify SSE raw: ${this.truncate(raw, 500)}`);
  }

  private truncate(value: string, maxLength: number) {
    if (value.length <= maxLength) return value;
    return `${value.slice(0, maxLength)}...`;
  }
}
