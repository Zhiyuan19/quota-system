import { Injectable, Logger } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { createHmac } from 'crypto';
import { RedisService } from '../../modules/redis/redis.service';

const REDIS_KEY = 'telechat:authorization';
const DEFAULT_REGION = 'QG';
const SIGNED_HEADERS = 'x-app-id';
const PUBLIC_NETWORK_AUTH_HEADER = 'teleai-cloud-auth-v1';

@Injectable()
export class TeleChatAuthUtil {
  private readonly logger = new Logger(TeleChatAuthUtil.name);
  private readonly expirationSeconds: number;
  private readonly bufferSeconds: number;

  constructor(
    private configService: ConfigService,
    private redisService: RedisService,
  ) {
    this.expirationSeconds =
      this.configService.get<number>('telechat.authExpiration') || 43200;
    this.bufferSeconds =
      this.configService.get<number>('telechat.authBuffer') || 600;
  }

  private normalize(str: string, encodingSlash = true): string {
    const safe = encodingSlash ? "-_.~()*!'" : "-_.~()*!'/";
    return encodeURIComponent(str).replace(/[!'()*~]/g, (c) =>
      safe.includes(c) ? c : `%${c.charCodeAt(0).toString(16).toUpperCase()}`,
    );
  }

  private generateCanonicalUri(url: string): string {
    const { pathname } = new URL(url);
    return pathname
      .split('/')
      .map((segment) => this.normalize(segment, false))
      .join('/');
  }

  private generateCanonicalHeaders(appId: string): {
    canonicalHeaders: string;
    signedHeadersStr: string;
  } {
    const signedHeadersList = SIGNED_HEADERS.split(';');
    const headers: Record<string, string> = { 'x-app-id': appId };

    const sortedHeaders = signedHeadersList
      .map((h) => h.toLowerCase())
      .sort()
      .filter((h) => headers[h] !== undefined)
      .map((h) => `${h}:${encodeURIComponent(headers[h].trim())}`);

    return {
      canonicalHeaders: sortedHeaders.join(''),
      signedHeadersStr: signedHeadersList.sort().join(';'),
    };
  }

  private generateSignature(
    appId: string,
    appKey: string,
    region: string,
    timestamp: string,
    expirationInSeconds: string,
    method: string,
    canonicalUri: string,
    canonicalHeaders: string,
    signedHeadersStr: string,
    canonicalQueryString: string,
  ): string {
    const signingKeyStr = `${PUBLIC_NETWORK_AUTH_HEADER}/${appId}/${region}/${timestamp}/${expirationInSeconds}`;

    const signingKey = createHmac('sha256', appKey)
      .update(signingKeyStr)
      .digest('hex');

    const canonicalRequest = `${method.toUpperCase()}\n${canonicalUri}\n${canonicalQueryString}\n${canonicalHeaders}`;

    const signature = createHmac('sha256', signingKey)
      .update(canonicalRequest)
      .digest('hex');

    return `${signingKeyStr}/${signedHeadersStr}/${signature}`;
  }

  private createAuthorization(
    url: string,
    method: string,
    queryString = '',
  ): string {
    const appId = this.configService.get<string>('telechat.appId');
    const appKey = this.configService.get<string>('telechat.appKey');

    if (!appId || !appKey) {
      throw new Error('TELECHAT_APP_ID or TELECHAT_APP_KEY is not configured');
    }

    const timestamp = Math.floor(Date.now() / 1000).toString();
    const expirationInSeconds = this.expirationSeconds.toString();

    const canonicalUri = this.generateCanonicalUri(url);
    const { canonicalHeaders, signedHeadersStr } =
      this.generateCanonicalHeaders(appId);

    return this.generateSignature(
      appId,
      appKey,
      DEFAULT_REGION,
      timestamp,
      expirationInSeconds,
      method,
      canonicalUri,
      canonicalHeaders,
      signedHeadersStr,
      queryString,
    );
  }

  async getAuthorization(
    url: string,
    method: string,
    queryString = '',
  ): Promise<string> {
    const cached = await this.redisService.get(REDIS_KEY);
    if (cached) {
      return cached;
    }

    const authorization = this.createAuthorization(url, method, queryString);
    const ttl = this.expirationSeconds - this.bufferSeconds;

    await this.redisService.set(REDIS_KEY, authorization, ttl);
    this.logger.log('TeleChat authorization generated and cached');

    return authorization;
  }

  async refreshAuthorization(
    url: string,
    method: string,
    queryString = '',
  ): Promise<string> {
    await this.redisService.del(REDIS_KEY);
    return this.getAuthorization(url, method, queryString);
  }
}
