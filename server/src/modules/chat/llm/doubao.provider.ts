import { Logger } from '@nestjs/common';
import {
  ChatMessage,
  ChatOptions,
  LLMProvider,
  LLMProviderConfig,
  LLMStreamChunk,
  SyncChatResult,
} from './llm.interface';

export class DoubaoProvider implements LLMProvider {
  private readonly logger = new Logger(DoubaoProvider.name);
  private readonly apiKey: string;
  private readonly baseUrl: string;
  private readonly defaultModel: string;

  constructor(config: LLMProviderConfig) {
    this.apiKey = config.apiKey || '';
    this.baseUrl = config.baseUrl || 'https://ark.cn-beijing.volces.com/api/v3';
    this.defaultModel = config.model || 'doubao-seed-1-8-251228';
  }

  async *chat(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): AsyncIterable<LLMStreamChunk> {
    const requestBody = {
      model: options?.model || this.defaultModel,
      input: this.formatInput(messages),
      temperature: options?.temperature ?? 0.7,
      max_output_tokens: options?.maxTokens,
      thinking: { type: 'enabled' },
      reasoning: { effort: 'medium' },
      stream: true,
    };

    this.logger.log(`Doubao request to ${this.baseUrl}/responses`);
    this.logger.log(
      `Input messages count: ${messages.length}, has images: ${messages.some((m) => m.images?.length)}`,
    );

    const response = await fetch(`${this.baseUrl}/responses`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${this.apiKey}`,
      },
      body: JSON.stringify(requestBody),
    });

    if (!response.ok) {
      const error = await response.text();
      this.logger.error(`Doubao API error: ${response.status} - ${error}`);
      throw new Error(`Doubao API error: ${response.status}`);
    }

    this.logger.log(`Doubao response status: ${response.status}`);

    const reader = response.body?.getReader();
    if (!reader) {
      throw new Error('No response body');
    }

    const decoder = new TextDecoder();
    let buffer = '';
    let sawReasoning = false;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const data = line.slice(6).trim();
          if (!data || data === '[DONE]') continue;

          try {
            const json = JSON.parse(data);
            // this.logger.log(`Doubao SSE event type: ${json.type}`);

            if (json.type === 'response.output_text.delta') {
              const delta = json.delta;
              if (delta) {
                yield { type: 'content', content: delta };
              }
            } else if (json.type === 'response.reasoning_summary_text.delta') {
              const delta = json.delta;
              if (delta) {
                sawReasoning = true;
                yield { type: 'reasoning', content: delta };
              }
            } else if (
              json.type === 'response.reasoning_summary_part.added' ||
              json.type === 'response.reasoning_summary_part.done'
            ) {
              const text = json.part?.text;
              if (text) {
                sawReasoning = true;
                yield { type: 'reasoning', content: text };
              }
            } else if (
              json.type === 'response.completed' ||
              json.type === 'response.failed'
            ) {
              if (json.type === 'response.completed' && !sawReasoning) {
                const outputItems = Array.isArray(json.response?.output)
                  ? json.response.output
                  : null;
                const reasoningSummary = outputItems?.find(
                  (item: { type?: string }) => item?.type === 'reasoning',
                )?.summary;
                if (Array.isArray(reasoningSummary)) {
                  const text = reasoningSummary
                    .map((part: { text?: string }) => part?.text || '')
                    .join('');
                  if (text) {
                    sawReasoning = true;
                    yield { type: 'reasoning', content: text };
                  }
                }
              }
              const thinkingType = json.response?.thinking?.type ?? null;
              const reasoningEffort = json.response?.reasoning?.effort ?? null;
              this.logger.log(
                `Doubao response thinking: ${thinkingType}, reasoning.effort: ${reasoningEffort}`,
              );
              if (json.type === 'response.failed') {
                this.logger.error(
                  `Doubao response failed: ${JSON.stringify(json.response?.error)}`,
                );
              }
              return;
            }
          } catch {
            // Skip invalid JSON
          }
        } else if (line.startsWith('event: ')) {
          this.logger.log(`Doubao SSE event line: ${line}`);
        }
      }
    }
  }

  async chatSync(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): Promise<SyncChatResult> {
    const response = await fetch(`${this.baseUrl}/responses`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${this.apiKey}`,
      },
      body: JSON.stringify({
        model: options?.model || this.defaultModel,
        input: this.formatInput(messages),
        // 标题生成场景不需要深度推理，关闭 thinking，降低温度，避免只返回推理或过长答案
        temperature: options?.temperature ?? 0.3,
        max_output_tokens: options?.maxTokens,
        thinking: { type: 'disabled' },
        reasoning: { effort: 'minimal' },
        stream: false,
      }),
    });

    if (!response.ok) {
      const error = await response.text();
      this.logger.error(`Doubao API error: ${error}`);
      throw new Error(`Doubao API error: ${response.status}`);
    }

    const json = await response.json();
    const thinkingType = json.thinking?.type ?? null;
    const reasoningEffort = json.reasoning?.effort ?? null;
    this.logger.log(
      `Doubao response thinking: ${thinkingType}, reasoning.effort: ${reasoningEffort}`,
    );
    const output = json.output;
    if (Array.isArray(output) && output.length) {
      // 优先使用正常的 message.output_text 作为标题文本
      for (const item of output) {
        if (item.type === 'message' && Array.isArray(item.content)) {
          for (const content of item.content) {
            if (content.type === 'output_text' && typeof content.text === 'string') {
              const text = content.text.trim();
              if (text) return { content: text };
            }
          }
        }
      }

      // 某些配置下豆包可能只返回 reasoning summary，这里做兜底，取 summary 文本
      const reasoningItem = output.find(
        (item: { type?: string }) => item?.type === 'reasoning',
      );
      const reasoningSummary = reasoningItem?.summary;
      if (Array.isArray(reasoningSummary)) {
        const text = reasoningSummary
          .map((part: { text?: string }) => part?.text || '')
          .join('')
          .trim();
        if (text) return { content: text };
      }
    }

    return { content: '' };
  }

  private formatInput(messages: ChatMessage[]) {
    return messages.map((msg) => ({
      role: msg.role,
      content: this.formatContent(msg),
    }));
  }

  private formatContent(msg: ChatMessage): string | object[] {
    if (!msg.images?.length) {
      return msg.content;
    }

    // 官方示例：先图片后文本
    return [
      ...msg.images.map((url) => ({
        type: 'input_image',
        image_url: url,
      })),
      { type: 'input_text', text: msg.content },
    ];
  }
}
