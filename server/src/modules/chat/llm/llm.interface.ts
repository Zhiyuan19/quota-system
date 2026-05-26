export interface ToolDefinition {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export interface ToolCall {
  id: string;
  type: 'function';
  function: {
    name: string;
    arguments: string;
  };
}

export interface SyncChatResult {
  content: string;
  tool_calls?: ToolCall[];
}

export interface ChatMessage {
  role: 'system' | 'user' | 'assistant' | 'tool';
  content: string;
  images?: string[];
  tool_calls?: ToolCall[];
  tool_call_id?: string;
  name?: string;
}

export interface ChatOptions {
  model?: string;
  temperature?: number;
  maxTokens?: number;
  userId?: string;
  conversationId?: string;
  tools?: ToolDefinition[];
  tool_choice?: 'auto' | 'none' | 'required';
}

export type LLMStreamChunk =
  | { type: 'content'; content: string }
  | { type: 'reasoning'; content: string }
  | { type: 'tool_call'; toolCall: ToolCall }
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

  chatSync(
    messages: ChatMessage[],
    options?: ChatOptions,
  ): Promise<SyncChatResult>;
}

export interface LLMProviderConfig {
  provider: string;
  baseUrl?: string;
  apiKey?: string;
  model?: string;
  extra?: Record<string, unknown>;
}
