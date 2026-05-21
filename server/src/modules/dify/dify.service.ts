import { Injectable, InternalServerErrorException } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import * as http from 'http';
import * as https from 'https';

@Injectable()
export class DifyService {
  constructor(private readonly configService: ConfigService) {}

  async listDatasets(page = 1, limit = 20) {
    const baseUrl = this.configService.get<string>('dify.baseUrl');
    const datasetToken = this.configService.get<string>('dify.datasetToken');
    const insecureTLS = this.configService.get<boolean>('dify.insecureTLS');

    if (!baseUrl) {
      throw new InternalServerErrorException('Dify baseUrl is not configured');
    }
    if (!datasetToken) {
      throw new InternalServerErrorException('DIFY_DATASET_TOKEN is not configured');
    }

    const url = new URL('/v1/datasets', baseUrl);
    url.searchParams.set('page', String(page));
    url.searchParams.set('limit', String(limit));

    return await this.getJson(
      url,
      {
        Authorization: `Bearer ${datasetToken}`,
      },
      insecureTLS,
    );
  }

  async listDocuments(datasetId: string, page = 1, limit = 20) {
    const baseUrl = this.configService.get<string>('dify.baseUrl');
    const datasetToken = this.configService.get<string>('dify.datasetToken');
    const insecureTLS = this.configService.get<boolean>('dify.insecureTLS');

    if (!baseUrl) {
      throw new InternalServerErrorException('Dify baseUrl is not configured');
    }
    if (!datasetToken) {
      throw new InternalServerErrorException('DIFY_DATASET_TOKEN is not configured');
    }

    const url = new URL(`/v1/datasets/${encodeURIComponent(datasetId)}/documents`, baseUrl);
    url.searchParams.set('page', String(page));
    url.searchParams.set('limit', String(limit));

    return await this.getJson(
      url,
      {
        Authorization: `Bearer ${datasetToken}`,
      },
      insecureTLS,
    );
  }

  async updateDocumentsStatus(
    datasetId: string,
    action: string,
    documentIds: string[],
  ) {
    const baseUrl = this.configService.get<string>('dify.baseUrl');
    const datasetToken = this.configService.get<string>('dify.datasetToken');
    const insecureTLS = this.configService.get<boolean>('dify.insecureTLS');

    if (!baseUrl) {
      throw new InternalServerErrorException('Dify baseUrl is not configured');
    }
    if (!datasetToken) {
      throw new InternalServerErrorException('DIFY_DATASET_TOKEN is not configured');
    }

    const url = new URL(
      `/v1/datasets/${encodeURIComponent(datasetId)}/documents/status/${encodeURIComponent(action)}`,
      baseUrl,
    );

    return await this.sendJson(
      url,
      'PATCH',
      {
        document_ids: documentIds,
      },
      {
        Authorization: `Bearer ${datasetToken}`,
        'Content-Type': 'application/json',
      },
      insecureTLS,
    );
  }

  async deleteDocument(datasetId: string, documentId: string) {
    const baseUrl = this.configService.get<string>('dify.baseUrl');
    const datasetToken = this.configService.get<string>('dify.datasetToken');
    const insecureTLS = this.configService.get<boolean>('dify.insecureTLS');

    if (!baseUrl) {
      throw new InternalServerErrorException('Dify baseUrl is not configured');
    }
    if (!datasetToken) {
      throw new InternalServerErrorException('DIFY_DATASET_TOKEN is not configured');
    }

    const url = new URL(
      `/v1/datasets/${encodeURIComponent(datasetId)}/documents/${encodeURIComponent(documentId)}`,
      baseUrl,
    );

    return await this.sendJson(
      url,
      'DELETE',
      undefined,
      {
        Authorization: `Bearer ${datasetToken}`,
      },
      insecureTLS,
    );
  }

  private getJson(
    url: URL,
    headers: Record<string, string>,
    insecureTLS?: boolean,
  ): Promise<unknown> {
    return this.sendJson(url, 'GET', undefined, headers, insecureTLS);
  }

  private sendJson(
    url: URL,
    method: string,
    body: unknown,
    headers: Record<string, string>,
    insecureTLS?: boolean,
  ): Promise<unknown> {
    return new Promise((resolve, reject) => {
      const protocol = url.protocol;
      const requestFn =
        protocol === 'https:'
          ? https.request
          : protocol === 'http:'
            ? http.request
            : null;

      if (!requestFn) {
        return reject(
          new InternalServerErrorException(
            `Unsupported protocol "${protocol}" for Dify baseUrl`,
          ),
        );
      }

      const bodyString = body ? JSON.stringify(body) : undefined;

      const req = requestFn(
        {
          protocol: url.protocol,
          hostname: url.hostname,
          port: url.port ? Number(url.port) : undefined,
          path: `${url.pathname}${url.search}`,
          method,
          headers: {
            Accept: 'application/json',
            ...(bodyString ? { 'Content-Type': 'application/json' } : {}),
            ...headers,
          },
          ...(protocol === 'https:'
            ? { rejectUnauthorized: insecureTLS ? false : true }
            : {}),
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on('data', (d) => chunks.push(Buffer.from(d)));
          res.on('end', () => {
            const text = Buffer.concat(chunks).toString('utf8');
            if (!res.statusCode || res.statusCode < 200 || res.statusCode >= 300) {
              return reject(
                new InternalServerErrorException(
                  `Dify request failed: ${res.statusCode} ${text}`,
                ),
              );
            }
            try {
              resolve(text ? JSON.parse(text) : {});
            } catch (e) {
              reject(
                new InternalServerErrorException(
                  `Dify returned non-JSON response: ${text.slice(0, 200)}`,
                ),
              );
            }
          });
        },
      );

      req.on('error', (err) => reject(err));
      if (bodyString) {
        req.write(bodyString);
      }
      req.end();
    });
  }
}


