import { Injectable } from '@nestjs/common';
import { Permission } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';

export interface PermissionGroup {
  group: string;
  permissions: Permission[];
}

@Injectable()
export class PermissionService {
  constructor(private prisma: PrismaService) {}

  async findAll(): Promise<Permission[]> {
    return this.prisma.permission.findMany({
      orderBy: [{ group: 'asc' }, { code: 'asc' }],
    });
  }

  async findByGroup(): Promise<PermissionGroup[]> {
    const permissions = await this.findAll();

    const groupMap = new Map<string, Permission[]>();
    for (const permission of permissions) {
      const list = groupMap.get(permission.group) || [];
      list.push(permission);
      groupMap.set(permission.group, list);
    }

    return Array.from(groupMap.entries()).map(([group, permissions]) => ({
      group,
      permissions,
    }));
  }

  async findByIds(ids: string[]): Promise<Permission[]> {
    return this.prisma.permission.findMany({
      where: { id: { in: ids } },
    });
  }
}
