import { IsArray, IsNotEmpty, IsOptional, IsString, IsUUID } from 'class-validator';

export class SendMessageDto {
  @IsString()
  @IsOptional()
  conversationId?: string;

  @IsString()
  @IsNotEmpty()
  content: string;

  @IsArray()
  @IsString({ each: true })
  @IsOptional()
  images?: string[];

  @IsString()
  @IsOptional()
  expertId?: string;

  @IsUUID()
  @IsOptional()
  modelConfigId?: string;
}

export class RegenerateDto {
  @IsString()
  @IsNotEmpty()
  conversationId: string;
}

export interface ChatStreamEvent {
  type: 'content' | 'reasoning' | 'citations' | 'meta' | 'error' | 'done' | 'tool_call' | 'tool_result';
  content?: string;
  citations?: Record<string, unknown>;
  conversationId?: string;
  messageId?: string;
  error?: string;
  toolCall?: { id: string; name: string; arguments: string };
  toolResult?: { name: string; content: string };
}
