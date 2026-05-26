import {
  IsBoolean,
  IsIn,
  IsObject,
  IsOptional,
  IsString,
  MaxLength,
  MinLength,
} from 'class-validator';
import { PaginationDto } from '../../../common/dto/pagination.dto';

export const HANDLER_TYPES = [
  'knowledge_search',
  'web_search',
  'instruction_only',
  'custom_api',
] as const;

export type SkillHandlerType = (typeof HANDLER_TYPES)[number];

export class CreateSkillDto {
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  name: string;

  @IsString()
  @MinLength(1)
  @MaxLength(200)
  description: string;

  @IsString()
  @MinLength(1)
  @MaxLength(50)
  category: string;

  @IsString()
  @MinLength(1)
  @MaxLength(10000)
  instruction: string;

  @IsIn(HANDLER_TYPES)
  handlerType: SkillHandlerType;

  @IsOptional()
  @IsObject()
  handlerConfig?: Record<string, unknown>;

  @IsOptional()
  @IsObject()
  toolDefinition?: Record<string, unknown> | null;

  @IsOptional()
  @IsString()
  @MaxLength(255)
  icon?: string;

  @IsOptional()
  @IsBoolean()
  isPublic?: boolean;
}

export class UpdateSkillDto {
  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  name?: string;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(200)
  description?: string;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  category?: string;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(10000)
  instruction?: string;

  @IsOptional()
  @IsIn(HANDLER_TYPES)
  handlerType?: SkillHandlerType;

  @IsOptional()
  @IsObject()
  handlerConfig?: Record<string, unknown>;

  @IsOptional()
  @IsObject()
  toolDefinition?: Record<string, unknown> | null;

  @IsOptional()
  @IsString()
  @MaxLength(255)
  icon?: string;

  @IsOptional()
  @IsBoolean()
  isPublic?: boolean;
}

export class QuerySkillDto extends PaginationDto {
  @IsOptional()
  @IsString()
  category?: string;

  @IsOptional()
  @IsString()
  keyword?: string;

  @IsOptional()
  @IsIn(['community', 'mine'])
  scope?: 'community' | 'mine';

  @IsOptional()
  @IsIn(['popular', 'latest'])
  sortBy?: 'popular' | 'latest';
}

export class ToggleSkillDto {
  @IsBoolean()
  enabled: boolean;
}
