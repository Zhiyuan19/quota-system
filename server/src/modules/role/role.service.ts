import {
  BadRequestException,
  ConflictException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { Permission, Role } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { PermissionService } from '../permission/permission.service';
import { CreateRoleDto, UpdateRoleDto } from './dto/role.dto';

export interface RoleWithPermissions extends Role {
  permissions: Permission[];
}

@Injectable()
export class RoleService {
  constructor(
    private prisma: PrismaService,
    private permissionService: PermissionService,
  ) {}

  async findAll(): Promise<Role[]> {
    return this.prisma.role.findMany({
      orderBy: { createdAt: 'asc' },
    });
  }

  async findById(id: string): Promise<Role | null> {
    return this.prisma.role.findUnique({ where: { id } });
  }

  async findByName(name: string): Promise<Role | null> {
    return this.prisma.role.findUnique({ where: { name } });
  }

  async create(dto: CreateRoleDto): Promise<Role> {
    const existing = await this.findByName(dto.name);
    if (existing) {
      throw new ConflictException('角色名已存在');
    }

    return this.prisma.role.create({
      data: {
        name: dto.name,
        description: dto.description,
      },
    });
  }

  async update(id: string, dto: UpdateRoleDto): Promise<Role> {
    const role = await this.findById(id);
    if (!role) {
      throw new NotFoundException('角色不存在');
    }

    if (dto.name && dto.name !== role.name) {
      const existing = await this.findByName(dto.name);
      if (existing) {
        throw new ConflictException('角色名已存在');
      }
    }

    return this.prisma.role.update({
      where: { id },
      data: dto,
    });
  }

  async delete(id: string): Promise<void> {
    const role = await this.findById(id);
    if (!role) {
      throw new NotFoundException('角色不存在');
    }

    if (role.name === 'admin') {
      throw new BadRequestException('不能删除 admin 角色');
    }

    await this.prisma.$transaction([
      this.prisma.userRole.deleteMany({ where: { roleId: id } }),
      this.prisma.rolePermission.deleteMany({ where: { roleId: id } }),
      this.prisma.role.delete({ where: { id } }),
    ]);
  }

  async getPermissions(roleId: string): Promise<Permission[]> {
    const role = await this.findById(roleId);
    if (!role) {
      throw new NotFoundException('角色不存在');
    }

    const rolePermissions = await this.prisma.rolePermission.findMany({
      where: { roleId },
    });

    const permissionIds = rolePermissions.map((rp) => rp.permissionId);
    return this.permissionService.findByIds(permissionIds);
  }

  async setPermissions(roleId: string, permissionIds: string[]): Promise<void> {
    const role = await this.findById(roleId);
    if (!role) {
      throw new NotFoundException('角色不存在');
    }

    if (permissionIds.length > 0) {
      const permissions = await this.permissionService.findByIds(permissionIds);
      if (permissions.length !== permissionIds.length) {
        throw new BadRequestException('部分权限 ID 不存在');
      }
    }

    await this.prisma.$transaction([
      this.prisma.rolePermission.deleteMany({ where: { roleId } }),
      this.prisma.rolePermission.createMany({
        data: permissionIds.map((permissionId) => ({
          roleId,
          permissionId,
        })),
      }),
    ]);
  }
}
