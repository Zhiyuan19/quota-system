export interface ChatMessage {
  role: 'system' | 'user' | 'assistant';
  content: string;
  images?: string[];
}

export interface ChatOptions {
  model?: string;
  temperature?: number;
  maxTokens?: number;
  userId?: string;
  conversationId?: string;
}

export type LLMStreamChunk =
  | { type: 'content'; content: string }
  | { type: 'reasoning'; content: string }
  | {
      type: 'citation_bundle';
      citations: Record<string, unknown>;
    }
  | { type: 'provider_meta'; provider: string; conversationId: string };

export interface LLMProvider {
  chat(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): AsyncIterable<LLMStreamChunk>;

  chatSync(messages: ChatMessage[], options?: ChatOptions): Promise<string>;
}

export interface LLMProviderConfig {
  provider: string;
  baseUrl?: string;
  apiKey?: string;
  model?: string;
  extra?: Record<string, unknown>;
}
