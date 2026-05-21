import {
  BadRequestException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { Role, User } from '@prisma/client';
import * as bcrypt from 'bcrypt';
import { PrismaService } from '../prisma/prisma.service';
import { UpdateProfileDto } from './dto/user.dto';

export type UserWithoutPassword = Omit<User, 'passwordHash'>;

@Injectable()
export class UserService {
  constructor(private prisma: PrismaService) {}

  async findById(id: string): Promise<UserWithoutPassword | null> {
    const user = await this.prisma.user.findUnique({ where: { id } });
    if (!user) return null;

    const { passwordHash, ...userWithoutPassword } = user;
    return userWithoutPassword;
  }

  async findByUsername(username: string): Promise<User | null> {
    return this.prisma.user.findUnique({ where: { username } });
  }

  async findAll(params?: {
    page?: number;
    pageSize?: number;
    search?: string;
  }): Promise<{ items: UserWithoutPassword[]; total: number }> {
    const page = params?.page ?? 1;
    const pageSize = params?.pageSize ?? 100;
    const skip = (page - 1) * pageSize;

    const where: Record<string, unknown> = {};
    if (params?.search?.trim()) {
      where.OR = [
        { username: { contains: params.search.trim() } },
        { nickname: { contains: params.search.trim() } },
      ];
    }

    const [items, total] = await Promise.all([
      this.prisma.user.findMany({
        where,
        skip,
        take: pageSize,
        orderBy: { createdAt: 'asc' },
      }),
      this.prisma.user.count({ where }),
    ]);

    return {
      items: items.map(({ passwordHash, ...rest }) => rest),
      total,
    };
  }

  async create(data: {
    username: string;
    passwordHash: string;
    nickname: string;
  }): Promise<UserWithoutPassword> {
    const user = await this.prisma.user.create({ data });
    const { passwordHash, ...userWithoutPassword } = user;
    return userWithoutPassword;
  }

  async getUserRoles(userId: string): Promise<Role[]> {
    const user = await this.findById(userId);
    if (!user) {
      throw new NotFoundException('用户不存在');
    }

    const userRoles = await this.prisma.userRole.findMany({
      where: { userId },
    });

    if (userRoles.length === 0) {
      return [];
    }

    const roleIds = userRoles.map((ur) => ur.roleId);
    return this.prisma.role.findMany({
      where: { id: { in: roleIds } },
    });
  }

  async setUserRoles(userId: string, roleIds: string[]): Promise<void> {
    const user = await this.findById(userId);
    if (!user) {
      throw new NotFoundException('用户不存在');
    }

    if (roleIds.length > 0) {
      const roles = await this.prisma.role.findMany({
        where: { id: { in: roleIds } },
      });
      if (roles.length !== roleIds.length) {
        throw new NotFoundException('部分角色 ID 不存在');
      }
    }

    await this.prisma.$transaction([
      this.prisma.userRole.deleteMany({ where: { userId } }),
      this.prisma.userRole.createMany({
        data: roleIds.map((roleId) => ({
          userId,
          roleId,
        })),
      }),
    ]);
  }

  async update(
    userId: string,
    dto: UpdateProfileDto,
  ): Promise<UserWithoutPassword> {
    const user = await this.prisma.user.findUnique({ where: { id: userId } });
    if (!user) {
      throw new NotFoundException('用户不存在');
    }

    const updated = await this.prisma.user.update({
      where: { id: userId },
      data: dto,
    });

    const { passwordHash, ...userWithoutPassword } = updated;
    return userWithoutPassword;
  }

  async updatePassword(
    userId: string,
    oldPassword: string,
    newPassword: string,
  ): Promise<void> {
    const user = await this.prisma.user.findUnique({ where: { id: userId } });
    if (!user) {
      throw new NotFoundException('用户不存在');
    }

    const isValid = await bcrypt.compare(oldPassword, user.passwordHash);
    if (!isValid) {
      throw new BadRequestException('旧密码错误');
    }

    const passwordHash = await bcrypt.hash(newPassword, 10);
    await this.prisma.user.update({
      where: { id: userId },
      data: { passwordHash },
    });
  }
}
