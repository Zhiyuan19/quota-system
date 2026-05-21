import {
  Body,
  Controller,
  Get,
  Param,
  Patch,
  Put,
  Query,
  UseGuards,
} from '@nestjs/common';
import { JwtAuthGuard } from '../../common/guards/jwt-auth.guard';
import { PermissionsGuard } from '../../common/guards/permissions.guard';
import { RequirePermissions } from '../../common/decorators/permissions.decorator';
import {
  CurrentUser,
  JwtPayload,
} from '../../common/decorators/current-user.decorator';
import { UserService } from './user.service';
import {
  SetUserRolesDto,
  UpdatePasswordDto,
  UpdateProfileDto,
} from './dto/user.dto';

@Controller('users')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class UserController {
  constructor(private userService: UserService) {}

  @Get()
  async findAll(
    @Query('page') page?: string,
    @Query('pageSize') pageSize?: string,
    @Query('search') search?: string,
  ) {
    return this.userService.findAll({
      page: page ? Number(page) : undefined,
      pageSize: pageSize ? Number(pageSize) : undefined,
      search,
    });
  }

  @Get('profile')
  async getProfile(@CurrentUser() user: JwtPayload) {
    return this.userService.findById(user.sub);
  }

  @Patch('profile')
  async updateProfile(
    @CurrentUser() user: JwtPayload,
    @Body() dto: UpdateProfileDto,
  ) {
    return this.userService.update(user.sub, dto);
  }

  @Patch('password')
  async updatePassword(
    @CurrentUser() user: JwtPayload,
    @Body() dto: UpdatePasswordDto,
  ) {
    await this.userService.updatePassword(
      user.sub,
      dto.oldPassword,
      dto.newPassword,
    );
    return { success: true };
  }

  @Get(':id/roles')
  @RequirePermissions('user:read')
  async getUserRoles(@Param('id') id: string) {
    return this.userService.getUserRoles(id);
  }

  @Put(':id/roles')
  @RequirePermissions('user:update')
  async setUserRoles(@Param('id') id: string, @Body() dto: SetUserRolesDto) {
    await this.userService.setUserRoles(id, dto.roleIds);
    return { success: true };
  }
}
