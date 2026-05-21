import {
  IsBoolean,
  IsIn,
  IsOptional,
  IsString,
  MaxLength,
  MinLength,
} from 'class-validator';
import { PaginationDto } from '../../../common/dto/pagination.dto';

export type ExpertScope = 'community' | 'mine';
export type ExpertSortBy = 'popular' | 'latest';

export class CreateExpertDto {
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  name: string;

  @IsOptional()
  @IsString()
  @MaxLength(255)
  avatar?: string;

  @IsString()
  @MinLength(1)
  @MaxLength(200)
  description: string;

  @IsString()
  @MinLength(1)
  @MaxLength(10000)
  systemPrompt: string;

  @IsString()
  @MinLength(1)
  @MaxLength(50)
  category: string;

  @IsOptional()
  @IsBoolean()
  isPublic?: boolean;
}

export class UpdateExpertDto {
  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  name?: string;

  @IsOptional()
  @IsString()
  @MaxLength(255)
  avatar?: string;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(200)
  description?: string;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(10000)
  systemPrompt?: string;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  category?: string;

  @IsOptional()
  @IsBoolean()
  isPublic?: boolean;
}

export class QueryExpertDto extends PaginationDto {
  @IsOptional()
  @IsString()
  category?: string;

  @IsOptional()
  @IsString()
  keyword?: string;

  @IsOptional()
  @IsIn(['community', 'mine'])
  scope?: ExpertScope;

  @IsOptional()
  @IsIn(['popular', 'latest'])
  sortBy?: ExpertSortBy;
}

export class ExpertResponseDto {
  id: string;
  name: string;
  avatar: string | null;
  description: string;
  systemPrompt: string;
  category: string;
  isPublic: boolean;
  creatorId: string | null;
  createdAt: Date;
  updatedAt: Date;
}

export class ExpertListItemDto {
  id: string;
  name: string;
  avatar: string | null;
  description: string;
  category: string;
  isPublic: boolean;
  viewCount: number;
  creatorId: string | null;
  creatorName: string | null;
}
