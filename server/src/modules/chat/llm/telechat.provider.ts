import { Logger } from '@nestjs/common';
import * as https from 'https';
import { createHmac } from 'crypto';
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

const DEFAULT_REGION = 'QG';
const SIGNED_HEADERS = 'x-app-id';
const PUBLIC_NETWORK_AUTH_HEADER = 'teleai-cloud-auth-v1';
const AUTH_EXPIRATION_SECONDS = 43200;

export class TeleChatProvider implements LLMProvider {
  private readonly logger = new Logger(TeleChatProvider.name);
  private readonly apiUrl: string;
  private readonly appId: string;
  private readonly appKey: string;
  private readonly orderNum: string;
  private readonly defaultModel: string;

  constructor(config: LLMProviderConfig) {
    this.apiUrl = config.baseUrl || '';
    this.appId = (config.extra?.appId as string) || '';
    this.appKey = (config.extra?.appKey as string) || '';
    this.orderNum = (config.extra?.orderNum as string) || '';
    this.defaultModel = config.model || 'telechat-35b';
  }

  async *chat(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): AsyncIterable<LLMStreamChunk> {
    const requestData: Record<string, unknown> = {
      model: options?.model || this.defaultModel,
      messages: this.formatMessages(messages),
      max_completion_tokens: options?.maxTokens ?? 2048,
      stream: true,
      stream_options: { include_usage: true },
    };
    if (options?.tools?.length) {
      requestData.tools = this.formatTools(options.tools);
      requestData.tool_choice = options.tool_choice ?? 'auto';
    }

    const response = await this.makeStreamRequest(requestData);

    for await (const chunk of response) {
      yield chunk;
    }
  }

  async chatSync(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): Promise<SyncChatResult> {
    const requestData: Record<string, unknown> = {
      model: options?.model || this.defaultModel,
      messages: this.formatMessages(messages),
      max_completion_tokens: options?.maxTokens ?? 2048,
      stream: false,
    };
    if (options?.tools?.length) {
      requestData.tools = this.formatTools(options.tools);
      requestData.tool_choice = options.tool_choice ?? 'auto';
    }

    return this.makeRequest(requestData);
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

  private async *makeStreamRequest(
    requestData: Record<string, unknown>,
  ): AsyncIterable<LLMStreamChunk> {
    const url = new URL(this.apiUrl);
    const body = JSON.stringify(requestData);
    const authorization = this.createAuthorization(this.apiUrl, 'POST');

    const options: https.RequestOptions = {
      hostname: url.hostname,
      port: url.port || 443,
      path: url.pathname,
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-APP-ID': this.appId,
        'Order-Num': this.orderNum,
        Authorization: authorization,
        'Content-Length': Buffer.byteLength(body),
      },
      rejectUnauthorized: false,
    };

    const { readable, statusCode } = await this.sendRequest(options, body);

    if (statusCode !== 200) {
      const errorBody = await this.readFullResponse(readable);
      this.logger.error(`TeleChat API error: ${errorBody}`);
      throw new Error(`TeleChat API error: ${statusCode}`);
    }

    let buffer = '';
    const toolCallAccumulators = new Map<number, ToolCall>();

    for await (const chunk of readable) {
      buffer += chunk.toString('utf-8');
      const { results, remaining } = this.parseSSEBuffer(buffer, toolCallAccumulators);
      buffer = remaining;

      for (const item of results) {
        if (item.done) {
          return;
        }
        if (item.content) {
          yield { type: 'content', content: item.content };
        }
        if (item.toolCall) {
          yield { type: 'tool_call', toolCall: item.toolCall };
        }
      }
    }

    // Remaining tool calls after stream ends
    if (toolCallAccumulators.size > 0) {
      const sorted = [...toolCallAccumulators.entries()].sort(([a], [b]) => a - b);
      for (const [, tc] of sorted) {
        yield { type: 'tool_call', toolCall: tc };
      }
    }
  }

  private async makeRequest(
    requestData: Record<string, unknown>,
  ): Promise<SyncChatResult> {
    const url = new URL(this.apiUrl);
    const body = JSON.stringify(requestData);
    const authorization = this.createAuthorization(this.apiUrl, 'POST');

    const options: https.RequestOptions = {
      hostname: url.hostname,
      port: url.port || 443,
      path: url.pathname,
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-APP-ID': this.appId,
        'Order-Num': this.orderNum,
        Authorization: authorization,
        'Content-Length': Buffer.byteLength(body),
      },
      rejectUnauthorized: false,
    };

    const { readable, statusCode } = await this.sendRequest(options, body);
    const responseBody = await this.readFullResponse(readable);

    if (statusCode !== 200) {
      this.logger.error(`TeleChat API error: ${responseBody}`);
      throw new Error(`TeleChat API error: ${statusCode}`);
    }

    const json = JSON.parse(responseBody);
    const message = json.choices?.[0]?.message;
    return {
      content: message?.content || '',
      tool_calls: message?.tool_calls?.length ? message.tool_calls : undefined,
    };
  }

  private sendRequest(
    options: https.RequestOptions,
    body: string,
  ): Promise<{ readable: NodeJS.ReadableStream; statusCode: number }> {
    return new Promise((resolve, reject) => {
      const req = https.request(options, (res) => {
        resolve({ readable: res, statusCode: res.statusCode || 0 });
      });

      req.on('error', (e) => {
        this.logger.error(`Request error: ${e.message}`);
        reject(new Error(`TeleChat request failed: ${e.message}`));
      });

      req.write(body);
      req.end();
    });
  }

  private async readFullResponse(
    readable: NodeJS.ReadableStream,
  ): Promise<string> {
    const chunks: Buffer[] = [];
    for await (const chunk of readable) {
      chunks.push(Buffer.from(chunk));
    }
    return Buffer.concat(chunks).toString('utf-8');
  }

  private parseSSEBuffer(
    buffer: string,
    toolCallAccumulators?: Map<number, ToolCall>,
  ): {
    results: Array<{ done?: boolean; content?: string; toolCall?: ToolCall }>;
    remaining: string;
  } {
    const results: Array<{ done?: boolean; content?: string; toolCall?: ToolCall }> = [];
    const parts = buffer.split(/\n\n|\r\n\r\n/);
    const remaining = parts.pop() || '';

    for (const part of parts) {
      const lines = part.split(/\n|\r\n/).filter((line) => line.trim());
      for (const line of lines) {
        if (line.startsWith('data:')) {
          const data = line.slice(5).trim();
          if (data === '[DONE]') {
            results.push({ done: true });
          } else {
            try {
              const json = JSON.parse(data);
              const delta = json.choices?.[0]?.delta;
              if (!delta) continue;

              if (delta.content) {
                results.push({ content: delta.content });
              }

              if (delta.tool_calls && toolCallAccumulators) {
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
    }

    return { results, remaining };
  }

  private createAuthorization(
    url: string,
    method: string,
    queryString = '',
  ): string {
    const timestamp = Math.floor(Date.now() / 1000).toString();
    const expirationInSeconds = AUTH_EXPIRATION_SECONDS.toString();

    const canonicalUri = this.generateCanonicalUri(url);
    const { canonicalHeaders, signedHeadersStr } =
      this.generateCanonicalHeaders();

    return this.generateSignature(
      timestamp,
      expirationInSeconds,
      method,
      canonicalUri,
      canonicalHeaders,
      signedHeadersStr,
      queryString,
    );
  }

  private normalize(str: string, encodingSlash = true): string {
    const safe = encodingSlash ? "-_.~()*!'" : "-_.~()*!'/";
    return encodeURIComponent(str).replace(/[!'()*~]/g, (c) =>
      safe.includes(c) ? c : `%${c.charCodeAt(0).toString(16).toUpperCase()}`,
    );
  }

  private generateCanonicalUri(url: string): string {
    const { pathname } = new URL(url);
    return pathname
      .split('/')
      .map((segment) => this.normalize(segment, false))
      .join('/');
  }

  private generateCanonicalHeaders(): {
    canonicalHeaders: string;
    signedHeadersStr: string;
  } {
    const signedHeadersList = SIGNED_HEADERS.split(';');
    const headers: Record<string, string> = { 'x-app-id': this.appId };

    const sortedHeaders = signedHeadersList
      .map((h) => h.toLowerCase())
      .sort()
      .filter((h) => headers[h] !== undefined)
      .map((h) => `${h}:${encodeURIComponent(headers[h].trim())}`);

    return {
      canonicalHeaders: sortedHeaders.join(''),
      signedHeadersStr: signedHeadersList.sort().join(';'),
    };
  }

  private generateSignature(
    timestamp: string,
    expirationInSeconds: string,
    method: string,
    canonicalUri: string,
    canonicalHeaders: string,
    signedHeadersStr: string,
    canonicalQueryString: string,
  ): string {
    const signingKeyStr = `${PUBLIC_NETWORK_AUTH_HEADER}/${this.appId}/${DEFAULT_REGION}/${timestamp}/${expirationInSeconds}`;

    const signingKey = createHmac('sha256', this.appKey)
      .update(signingKeyStr)
      .digest('hex');

    const canonicalRequest = `${method.toUpperCase()}\n${canonicalUri}\n${canonicalQueryString}\n${canonicalHeaders}`;

    const signature = createHmac('sha256', signingKey)
      .update(canonicalRequest)
      .digest('hex');

    return `${signingKeyStr}/${signedHeadersStr}/${signature}`;
  }
}
