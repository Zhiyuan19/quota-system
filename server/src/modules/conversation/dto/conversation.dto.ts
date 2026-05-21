import { Type } from 'class-transformer';
import {
  IsOptional,
  IsString,
  IsUUID,
  MaxLength,
  MinLength,
} from 'class-validator';
import { PaginationDto } from '../../../common/dto/pagination.dto';

export class CreateConversationDto {
  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  title?: string;

  @IsOptional()
  @IsUUID()
  expertId?: string;

  @IsOptional()
  @IsUUID()
  modelConfigId?: string;
}

export class UpdateConversationDto {
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  title: string;
}

export class GetConversationsDto extends PaginationDto {}

export class GetMessagesDto extends PaginationDto {}

export class SearchConversationsDto extends PaginationDto {
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  keyword: string;
}

export class ConversationResponseDto {
  id: string;
  title: string;
  expertId: string | null;
  modelConfigId: string | null;
  updatedAt: Date;
}

export class ConversationDetailDto extends ConversationResponseDto {
  createdAt: Date;
  expert?: {
    id: string;
    name: string;
    avatar: string | null;
    description: string;
  };
}

export class MessageResponseDto {
  id: string;
  role: string;
  content: string;
  reasoningContent?: string | null;
  citations?: unknown;
  attachments: unknown;
  createdAt: Date;
}
