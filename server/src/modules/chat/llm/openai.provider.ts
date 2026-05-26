import { Logger } from '@nestjs/common';
import {
  ChatMessage,
  ChatOptions,
  LLMProvider,
  LLMProviderConfig,
  LLMStreamChunk,
  SyncChatResult,
  ToolCall,
  ToolDefinition,
} from './llm.interface';

export class OpenAIProvider implements LLMProvider {
  private readonly logger = new Logger(OpenAIProvider.name);
  private readonly apiKey: string;
  private readonly baseUrl: string;
  private readonly defaultModel: string;

  constructor(config: LLMProviderConfig) {
    this.apiKey = config.apiKey || '';
    this.baseUrl = config.baseUrl || 'https://api.openai.com/v1';
    this.defaultModel = config.model || 'gpt-4o-mini';
  }

  async *chat(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): AsyncIterable<LLMStreamChunk> {
    const body: Record<string, unknown> = {
      model: options?.model || this.defaultModel,
      messages: this.formatMessages(messages),
      temperature: options?.temperature ?? 0.7,
      max_tokens: options?.maxTokens,
      stream: true,
    };
    if (options?.tools?.length) {
      body.tools = this.formatTools(options.tools);
      body.tool_choice = options.tool_choice ?? 'auto';
    }

    const response = await fetch(`${this.baseUrl}/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${this.apiKey}`,
      },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const error = await response.text();
      this.logger.error(`LLM API error: ${error}`);
      throw new Error(`LLM API error: ${response.status}`);
    }

    const reader = response.body?.getReader();
    if (!reader) {
      throw new Error('No response body');
    }

    const decoder = new TextDecoder();
    let buffer = '';
    const toolCallAccumulators = new Map<number, ToolCall>();

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const data = line.slice(6);
          if (data === '[DONE]') break;

          try {
            const json = JSON.parse(data);
            const delta = json.choices?.[0]?.delta;
            if (!delta) continue;

            if (delta.content) {
              yield { type: 'content', content: delta.content };
            }

            if (delta.tool_calls) {
              for (const tc of delta.tool_calls) {
                let acc = toolCallAccumulators.get(tc.index);
                if (!acc) {
                  acc = {
                    id: tc.id || '',
                    type: 'function',
                    function: { name: tc.function?.name || '', arguments: '' },
                  };
                  toolCallAccumulators.set(tc.index, acc);
                }
                if (tc.id) acc.id = tc.id;
                if (tc.function?.name) acc.function.name = tc.function.name;
                if (tc.function?.arguments) {
                  acc.function.arguments += tc.function.arguments;
                }
              }
            }
          } catch {
            // Skip invalid JSON
          }
        }
      }
    }

    // Yield accumulated tool calls
    if (toolCallAccumulators.size > 0) {
      const sorted = [...toolCallAccumulators.entries()].sort(([a], [b]) => a - b);
      for (const [, tc] of sorted) {
        yield { type: 'tool_call', toolCall: tc };
      }
    }
  }

  async chatSync(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): Promise<SyncChatResult> {
    const body: Record<string, unknown> = {
      model: options?.model || this.defaultModel,
      messages: this.formatMessages(messages),
      temperature: options?.temperature ?? 0.7,
      max_tokens: options?.maxTokens,
      stream: false,
    };
    if (options?.tools?.length) {
      body.tools = this.formatTools(options.tools);
      body.tool_choice = options.tool_choice ?? 'auto';
    }

    const response = await fetch(`${this.baseUrl}/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${this.apiKey}`,
      },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const error = await response.text();
      this.logger.error(`LLM API error: ${error}`);
      throw new Error(`LLM API error: ${response.status}`);
    }

    const json = await response.json();
    const message = json.choices?.[0]?.message;
    return {
      content: message?.content || '',
      tool_calls: message?.tool_calls?.length ? message.tool_calls : undefined,
    };
  }

  private formatTools(tools: ToolDefinition[]) {
    return tools.map((tool) => ({
      type: 'function',
      function: {
        name: tool.name,
        description: tool.description,
        parameters: tool.parameters,
      },
    }));
  }

  private formatMessages(messages: ChatMessage[]) {
    return messages.map((msg) => {
      if (msg.role === 'tool') {
        return {
          role: 'tool',
          tool_call_id: msg.tool_call_id,
          content: msg.content,
        };
      }
      if (msg.role === 'assistant' && msg.tool_calls?.length) {
        return {
          role: 'assistant',
          content: msg.content || null,
          tool_calls: msg.tool_calls,
        };
      }
      if (msg.images?.length) {
        return {
          role: msg.role,
          content: [
            { type: 'text', text: msg.content },
            ...msg.images.map((image) => ({
              type: 'image_url',
              image_url: { url: image },
            })),
          ],
        };
      }
      return { role: msg.role, content: msg.content };
    });
  }
}
