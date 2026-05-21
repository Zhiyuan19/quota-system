import {
  IsArray,
  IsOptional,
  IsString,
  IsUUID,
  IsUrl,
  MinLength,
} from 'class-validator';

export class SetUserRolesDto {
  @IsArray()
  @IsUUID('4', { each: true })
  roleIds: string[];
}

export class UpdateProfileDto {
  @IsOptional()
  @IsString()
  @MinLength(1)
  nickname?: string;

  @IsOptional()
  @IsString()
  @IsUrl()
  avatar?: string;
}

export class UpdatePasswordDto {
  @IsString()
  @MinLength(1)
  oldPassword: string;

  @IsString()
  @MinLength(6)
  newPassword: string;
}
