import {
  Body,
  Controller,
  Delete,
  Get,
  Param,
  Patch,
  Post,
  Put,
  UseGuards,
} from '@nestjs/common';
import { JwtAuthGuard } from '../../common/guards/jwt-auth.guard';
import { PermissionsGuard } from '../../common/guards/permissions.guard';
import { RequirePermissions } from '../../common/decorators/permissions.decorator';
import { RoleService } from './role.service';
import {
  CreateRoleDto,
  SetPermissionsDto,
  UpdateRoleDto,
} from './dto/role.dto';

@Controller('roles')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class RoleController {
  constructor(private roleService: RoleService) {}

  @Get()
  @RequirePermissions('role:read')
  async findAll() {
    return this.roleService.findAll();
  }

  @Post()
  @RequirePermissions('role:create')
  async create(@Body() dto: CreateRoleDto) {
    return this.roleService.create(dto);
  }

  @Patch(':id')
  @RequirePermissions('role:update')
  async update(@Param('id') id: string, @Body() dto: UpdateRoleDto) {
    return this.roleService.update(id, dto);
  }

  @Delete(':id')
  @RequirePermissions('role:delete')
  async delete(@Param('id') id: string) {
    await this.roleService.delete(id);
    return { success: true };
  }

  @Get(':id/permissions')
  @RequirePermissions('role:read')
  async getPermissions(@Param('id') id: string) {
    return this.roleService.getPermissions(id);
  }

  @Put(':id/permissions')
  @RequirePermissions('role:update')
  async setPermissions(
    @Param('id') id: string,
    @Body() dto: SetPermissionsDto,
  ) {
    await this.roleService.setPermissions(id, dto.permissionIds);
    return { success: true };
  }
}
