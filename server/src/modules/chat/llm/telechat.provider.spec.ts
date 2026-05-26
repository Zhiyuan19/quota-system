import { Test, TestingModule } from '@nestjs/testing';
import { ConfigService } from '@nestjs/config';
import * as https from 'https';
import { Readable } from 'stream';
import { TeleChatProvider } from './telechat.provider';
import { TeleChatAuthUtil } from '../../../common/utils/telechat-auth.util';

jest.mock('https');

describe('TeleChatProvider', () => {
  let provider: TeleChatProvider;

  const mockConfig = {
    'telechat.apiUrl': 'https://api.telechat.test/v1/completions',
    'telechat.appId': 'test-app-id',
    'telechat.orderNum': 'test-order-num',
    'telechat.model': 'telechat-35b',
  };

  const mockConfigService = {
    get: jest.fn((key: string) => mockConfig[key]),
  };

  const mockTeleChatAuthUtil = {
    getAuthorization: jest.fn().mockResolvedValue('test-authorization'),
  };

  beforeEach(async () => {
    const module: TestingModule = await Test.createTestingModule({
      providers: [
        TeleChatProvider,
        { provide: ConfigService, useValue: mockConfigService },
        { provide: TeleChatAuthUtil, useValue: mockTeleChatAuthUtil },
      ],
    }).compile();

    provider = module.get<TeleChatProvider>(TeleChatProvider);
    jest.clearAllMocks();
  });

  function createMockResponse(
    statusCode: number,
    data: string[],
  ): Readable & { statusCode: number } {
    const readable = Readable.from(data) as Readable & { statusCode: number };
    readable.statusCode = statusCode;
    return readable;
  }

  function createMockRequest(): {
    write: jest.Mock;
    end: jest.Mock;
    on: jest.Mock;
  } {
    return {
      write: jest.fn(),
      end: jest.fn(),
      on: jest.fn().mockReturnThis(),
    };
  }

  async function collectContent(
    iterable: AsyncIterable<{ type: 'content'; content: string }>,
  ): Promise<string[]> {
    const chunks: string[] = [];
    for await (const chunk of iterable) {
      if (chunk.type === 'content') {
        chunks.push(chunk.content);
      }
    }
    return chunks;
  }

  describe('chat', () => {
    it('should send correct auth headers', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(200, ['data: [DONE]\n\n']);

      let capturedOptions: https.RequestOptions | null = null;
      (https.request as jest.Mock).mockImplementation((options, callback) => {
        capturedOptions = options;
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      await collectContent(provider.chat([
        { role: 'user', content: 'Hello' },
      ]));

      expect(mockTeleChatAuthUtil.getAuthorization).toHaveBeenCalledWith(
        'https://api.telechat.test/v1/completions',
        'POST',
      );
      expect(capturedOptions?.headers?.['X-APP-ID']).toBe('test-app-id');
      expect(capturedOptions?.headers?.['Authorization']).toBe(
        'test-authorization',
      );
      expect(capturedOptions?.headers?.['Order-Num']).toBe('test-order-num');
    });

    it('should use max_completion_tokens instead of max_tokens', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(200, ['data: [DONE]\n\n']);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      await collectContent(provider.chat(
        [{ role: 'user', content: 'Hello' }],
        { maxTokens: 1000 },
      ));

      expect(mockRequest.write).toHaveBeenCalledWith(
        expect.stringContaining('"max_completion_tokens":1000'),
      );
      expect(mockRequest.write).not.toHaveBeenCalledWith(
        expect.stringContaining('"max_tokens"'),
      );
    });

    it('should parse SSE with double newline separators', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(200, [
        'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n' +
          'data: {"choices":[{"delta":{"content":" World"}}]}\n\n' +
          'data: [DONE]\n\n',
      ]);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      const chunks = await collectContent(provider.chat([
        { role: 'user', content: 'Hi' },
      ]));

      expect(chunks).toEqual(['Hello', ' World']);
    });

    it('should yield chunks for streaming response', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(200, [
        'data: {"choices":[{"delta":{"content":"chunk1"}}]}\n\n',
        'data: {"choices":[{"delta":{"content":"chunk2"}}]}\n\n',
        'data: [DONE]\n\n',
      ]);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      const chunks = await collectContent(provider.chat([
        { role: 'user', content: 'Hi' },
      ]));

      expect(chunks).toEqual(['chunk1', 'chunk2']);
    });

    it('should throw on API error', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(500, ['Internal Server Error']);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      await expect(async () => {
        await collectContent(provider.chat([
          { role: 'user', content: 'Hi' },
        ]));
      }).rejects.toThrow('TeleChat API error: 500');
    });

    it('should handle request error', async () => {
      const mockRequest = {
        write: jest.fn(),
        end: jest.fn(),
        on: jest.fn((event, handler) => {
          if (event === 'error') {
            setImmediate(() => handler(new Error('Connection refused')));
          }
          return mockRequest;
        }),
      };

      (https.request as jest.Mock).mockImplementation(() => mockRequest);

      await expect(async () => {
        await collectContent(provider.chat([
          { role: 'user', content: 'Hi' },
        ]));
      }).rejects.toThrow('TeleChat request failed: Connection refused');
    });

    it('should handle multimodal messages with images', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(200, ['data: [DONE]\n\n']);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      await collectContent(provider.chat([
        {
          role: 'user',
          content: 'Describe this image',
          images: ['http://example.com/img.png'],
        },
      ]));

      const writtenBody = mockRequest.write.mock.calls[0][0];
      const parsed = JSON.parse(writtenBody);
      expect(parsed.messages[0].content).toEqual([
        { type: 'text', text: 'Describe this image' },
        { type: 'image_url', image_url: { url: 'http://example.com/img.png' } },
      ]);
    });
  });

  describe('chatSync', () => {
    it('should return complete response', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(200, [
        JSON.stringify({
          choices: [{ message: { content: 'Complete response' } }],
        }),
      ]);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      const result = await provider.chatSync([
        { role: 'user', content: 'Hello' },
      ]);

      expect(result.content).toBe('Complete response');

      const writtenBody = mockRequest.write.mock.calls[0][0];
      const parsed = JSON.parse(writtenBody);
      expect(parsed.stream).toBe(false);
    });

    it('should throw on API error', async () => {
      const mockRequest = createMockRequest();
      const mockResponse = createMockResponse(401, ['Unauthorized']);

      (https.request as jest.Mock).mockImplementation((options, callback) => {
        setImmediate(() => callback(mockResponse));
        return mockRequest;
      });

      await expect(
        provider.chatSync([{ role: 'user', content: 'Hello' }]),
      ).rejects.toThrow('TeleChat API error: 401');
    });
  });
});
