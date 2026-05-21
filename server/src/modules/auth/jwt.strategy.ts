import { Injectable, UnauthorizedException } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { PassportStrategy } from '@nestjs/passport';
import { ExtractJwt, Strategy } from 'passport-jwt';
import { JwtPayload } from '../../common/decorators/current-user.decorator';
import { TokenService } from './token.service';

@Injectable()
export class JwtStrategy extends PassportStrategy(Strategy) {
  constructor(
    configService: ConfigService,
    private tokenService: TokenService,
  ) {
    super({
      jwtFromRequest: ExtractJwt.fromAuthHeaderAsBearerToken(),
      ignoreExpiration: false,
      secretOrKey: configService.get<string>('jwt.secret'),
    });
  }

  async validate(payload: JwtPayload & { exp?: number }): Promise<JwtPayload> {
    if (
      payload.jti &&
      (await this.tokenService.isAccessTokenBlacklisted(payload.jti))
    ) {
      throw new UnauthorizedException('Token has been revoked');
    }

    return {
      sub: payload.sub,
      username: payload.username,
      permissions: payload.permissions || [],
      jti: payload.jti,
      exp: payload.exp,
      deviceId: payload.deviceId,
    };
  }
}
