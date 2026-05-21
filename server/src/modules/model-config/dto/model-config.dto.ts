import {
  IsBoolean,
  IsIn,
  IsObject,
  IsOptional,
  IsString,
  IsUrl,
  MaxLength,
  MinLength,
} from 'class-validator';

export const PROVIDER_IDS = [
  'openai',
  'dify',
  'doubao',
  'glm',
  'kimi',
  'telechat',
  'custom',
] as const;

export type ProviderId = (typeof PROVIDER_IDS)[number];

export class CreateModelConfigDto {
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  name: string;

  @IsIn(PROVIDER_IDS)
  provider: ProviderId;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  model?: string;

  @IsOptional()
  @IsUrl({ require_tld: false })
  baseUrl?: string;

  @IsOptional()
  @IsString()
  apiKey?: string;

  @IsOptional()
  @IsObject()
  extra?: Record<string, unknown>;

  @IsOptional()
  @IsBoolean()
  isDefault?: boolean;
}

export class UpdateModelConfigDto {
  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(50)
  name?: string;

  @IsOptional()
  @IsIn(PROVIDER_IDS)
  provider?: ProviderId;

  @IsOptional()
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  model?: string;

  @IsOptional()
  @IsUrl({ require_tld: false })
  baseUrl?: string;

  @IsOptional()
  @IsString()
  apiKey?: string;

  @IsOptional()
  @IsObject()
  extra?: Record<string, unknown>;

  @IsOptional()
  @IsBoolean()
  isDefault?: boolean;
}

export class ModelConfigResponseDto {
  id: string;
  name: string;
  provider: string;
  model: string;
  baseUrl: string | null;
  apiKey: string | null;
  extra: Record<string, unknown> | null;
  isDefault: boolean;
  createdAt: Date;
  updatedAt: Date;
}
