import { Controller, Get, UseGuards } from '@nestjs/common';
import { JwtAuthGuard } from '../../common/guards/jwt-auth.guard';
import { PermissionsGuard } from '../../common/guards/permissions.guard';
import { RequirePermissions } from '../../common/decorators/permissions.decorator';
import { PermissionService } from './permission.service';

@Controller('permissions')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class PermissionController {
  constructor(private permissionService: PermissionService) {}

  @Get()
  @RequirePermissions('permission:read')
  async findAll() {
    return this.permissionService.findAll();
  }

  @Get('groups')
  @RequirePermissions('permission:read')
  async findByGroup() {
    return this.permissionService.findByGroup();
  }
}
