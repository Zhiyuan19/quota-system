export type MessageRole = "user" | "assistant" | "system";

export interface MessageAttachment {
  key: string;
  url: string;
  type: string;
}

export interface Message {
  id: string;
  conversationId: string;
  role: MessageRole;
  content: string;
  createdAt: string;
  reasoningContent?: string | null;
  attachments?: MessageAttachment[] | null;
  citations?: Record<string, CitationPayload> | null;
}

export type CitationPayload = {
  kind: "kb" | "web";
  num: string;
  title: string;
  bodyMarkdown: string;
  documentName?: string;
  score?: number;
  sourceUrl?: string;
  queryType?: string;
  datasetId?: string;
  documentId?: string;
  difyBaseUrl?: string;
};

export interface Conversation {
  id: string;
  title: string;
  userId: string;
  expertId?: string | null;
  modelConfigId?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface ConversationDetail extends Conversation {
  expert?: {
    id: string;
    name: string;
    avatar?: string | null;
    description: string;
  } | null;
}

export interface CreateConversationRequest {
  title?: string;
  expertId?: string;
  modelConfigId?: string;
}

export interface UpdateConversationRequest {
  title: string;
}

export interface ChatSendRequest {
  conversationId?: string;
  content: string;
  images?: string[];
  expertId?: string;
  modelConfigId?: string;
}

export interface SSEMetaEvent {
  type: "meta";
  conversationId: string;
  messageId: string;
}

export interface SSEReasoningEvent {
  type: "reasoning";
  content: string;
}

export interface SSEContentEvent {
  type: "content";
  content: string;
}

export interface SSEErrorEvent {
  type: "error";
  error: string;
}

export interface SSECitationsEvent {
  type: "citations";
  citations: Record<string, CitationPayload>;
}

export interface SSEToolCallEvent {
  type: "tool_call";
  toolCall: { id: string; name: string; arguments: string };
}

export interface SSEToolResultEvent {
  type: "tool_result";
  toolResult: { name: string; content: string };
}

export type SSEEvent =
  | SSEMetaEvent
  | SSEReasoningEvent
  | SSEContentEvent
  | SSECitationsEvent
  | SSEToolCallEvent
  | SSEToolResultEvent
  | SSEErrorEvent;

export interface Expert {
  id: string;
  name: string;
  avatar?: string | null;
  description: string;
  systemPrompt: string;
  category: string;
  isPublic: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}
