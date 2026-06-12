import {
  BadRequestException,
  ConflictException,
  Injectable,
  UnauthorizedException,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { JwtService } from '@nestjs/jwt';
import * as bcrypt from 'bcrypt';
import { ModelConfigService } from '../model-config/model-config.service';
import { PrismaService } from '../prisma/prisma.service';
import { UserService } from '../user/user.service';
import { LoginDto, RegisterDto } from './dto/auth.dto';
import { TokenService } from './token.service';

@Injectable()
export class AuthService {
  constructor(
    private jwtService: JwtService,
    private configService: ConfigService,
    private userService: UserService,
    private prisma: PrismaService,
    private tokenService: TokenService,
    private modelConfigService: ModelConfigService,
  ) {}

  async hashPassword(password: string): Promise<string> {
    return bcrypt.hash(password, 10);
  }

  async validatePassword(
    password: string,
    hashedPassword: string,
  ): Promise<boolean> {
    return bcrypt.compare(password, hashedPassword);
  }

  generateTokens(userId: string, username: string, permissions: string[]) {
    const payload = { sub: userId, username, permissions };

    const accessToken = this.jwtService.sign(payload);
    const refreshToken = this.jwtService.sign(payload, {
      secret: this.configService.get<string>('jwt.refreshSecret'),
      expiresIn: this.configService.get<string>('jwt.refreshExpiresIn') || '7d',
    } as any);

    return { accessToken, refreshToken };
  }

  async getUserPermissions(userId: string): Promise<string[]> {
    const userRoles = await this.prisma.userRole.findMany({
      where: { userId },
    });

    if (userRoles.length === 0) {
      return [];
    }

    const roleIds = userRoles.map((ur) => ur.roleId);
    const rolePermissions = await this.prisma.rolePermission.findMany({
      where: { roleId: { in: roleIds } },
    });

    const permissionIds = [
      ...new Set(rolePermissions.map((rp) => rp.permissionId)),
    ];
    if (permissionIds.length === 0) {
      return [];
    }

    const permissions = await this.prisma.permission.findMany({
      where: { id: { in: permissionIds } },
    });

    return permissions.map((p) => p.code);
  }

  async getUserRoles(userId: string) {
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

  async register(dto: RegisterDto) {
    const existing = await this.userService.findByUsername(dto.username);
    if (existing) {
      throw new ConflictException('用户名已存在');
    }

    const passwordHash = await this.hashPassword(dto.password);
    const user = await this.userService.create({
      username: dto.username,
      passwordHash,
      nickname: dto.nickname,
    });

    // 为新用户创建默认 Dify 模型配置
    try {
      const baseUrl = this.configService.get<string>('dify.baseUrl');
      const apiKey = this.configService.get<string>('dify.chatApiKey');
      if (baseUrl && apiKey) {
        await this.modelConfigService.create(user.id, {
          name: '默认模型',
          provider: 'dify',
          model: '',
          baseUrl: `${baseUrl}/v1`,
          apiKey: apiKey,
          isDefault: true,
        });
      }
    } catch (error) {
      // 默认配置创建失败不影响注册
      console.error('创建默认模型配置失败:', error);
    }

    return { success: true };
  }

  async login(dto: LoginDto, deviceId: string = 'default') {
    const user = await this.userService.findByUsername(dto.username);
    if (!user) {
      throw new BadRequestException('用户名或密码错误');
    }

    const isValid = await this.validatePassword(
      dto.password,
      user.passwordHash,
    );

    if (!isValid) {
      throw new BadRequestException('用户名或密码错误');
    }

    const permissions = await this.getUserPermissions(user.id);
    const tokens = this.tokenService.generateTokens(
      user.id,
      user.username,
      permissions,
      deviceId,
    );

    await this.tokenService.storeRefreshToken(
      user.id,
      deviceId,
      tokens.refreshToken,
    );

    return {
      accessToken: tokens.accessToken,
      refreshToken: tokens.refreshToken,
    };
  }

  async getMe(userId: string) {
    // console.log('get in');

    const user = await this.userService.findById(userId);
    // console.log(user);

    if (!user) {
      throw new BadRequestException('用户不存在');
    }

    const [roles, permissions] = await Promise.all([
      this.getUserRoles(userId),
      this.getUserPermissions(userId),
    ]);

    return { user, roles, permissions };
  }

  async refreshTokens(refreshToken: string, deviceId: string = 'default') {
    try {
      const payload = this.jwtService.verify(refreshToken, {
        secret: this.configService.get<string>('jwt.refreshSecret'),
      });

      const isValid = await this.tokenService.validateRefreshToken(
        payload.sub,
        deviceId,
        refreshToken,
      );
      if (!isValid) {
        throw new UnauthorizedException('Refresh token has been revoked');
      }

      const permissions = await this.getUserPermissions(payload.sub);
      const tokens = this.tokenService.generateTokens(
        payload.sub,
        payload.username,
        permissions,
        deviceId,
      );

      await this.tokenService.storeRefreshToken(
        payload.sub,
        deviceId,
        tokens.refreshToken,
      );

      return {
        accessToken: tokens.accessToken,
        refreshToken: tokens.refreshToken,
      };
    } catch {
      throw new UnauthorizedException('Invalid refresh token');
    }
  }

  async logout(
    userId: string,
    jti: string | undefined,
    exp: number | undefined,
    deviceId: string = 'default',
  ): Promise<void> {
    if (jti && exp) {
      await this.tokenService.blacklistAccessToken(jti, exp);
    }
    await this.tokenService.revokeDevice(userId, deviceId);
  }

  async logoutAll(
    userId: string,
    jti: string | undefined,
    exp: number | undefined,
  ): Promise<void> {
    if (jti && exp) {
      await this.tokenService.blacklistAccessToken(jti, exp);
    }
    await this.tokenService.revokeAllDevices(userId);
  }
}
