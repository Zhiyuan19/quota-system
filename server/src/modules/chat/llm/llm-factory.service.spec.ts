import { LLMFactory } from './llm-factory.service';
import { OpenAIProvider } from './openai.provider';
import { TeleChatProvider } from './telechat.provider';

describe('LLMFactory', () => {
  let factory: LLMFactory;

  beforeEach(() => {
    factory = new LLMFactory();
  });

  describe('create', () => {
    it('should create OpenAIProvider for openai', () => {
      const provider = factory.create({
        provider: 'openai',
        apiKey: 'sk-test',
        baseUrl: 'https://api.openai.com/v1',
        model: 'gpt-4o',
      });

      expect(provider).toBeInstanceOf(OpenAIProvider);
    });

    it('should create OpenAIProvider for deepseek', () => {
      const provider = factory.create({
        provider: 'deepseek',
        apiKey: 'sk-test',
        baseUrl: 'https://api.deepseek.com/v1',
        model: 'deepseek-chat',
      });

      expect(provider).toBeInstanceOf(OpenAIProvider);
    });

    it('should create OpenAIProvider for ollama', () => {
      const provider = factory.create({
        provider: 'ollama',
        baseUrl: 'http://localhost:11434/v1',
        model: 'llama3',
      });

      expect(provider).toBeInstanceOf(OpenAIProvider);
    });

    it('should create OpenAIProvider for custom', () => {
      const provider = factory.create({
        provider: 'custom',
        baseUrl: 'https://my-llm-server.com/v1',
        apiKey: 'custom-key',
        model: 'custom-model',
      });

      expect(provider).toBeInstanceOf(OpenAIProvider);
    });

    it('should create TeleChatProvider for telechat', () => {
      const provider = factory.create({
        provider: 'telechat',
        baseUrl: 'https://openapi.teleagi.cn:443/aipaas/lm/v1/telechat/completions35',
        model: 'telechat-35b',
        extra: {
          appId: 'app-123',
          appKey: 'secret-key',
          orderNum: 'order-456',
        },
      });

      expect(provider).toBeInstanceOf(TeleChatProvider);
    });

    it('should default to OpenAIProvider for unknown provider', () => {
      const provider = factory.create({
        provider: 'unknown',
        apiKey: 'test-key',
        model: 'some-model',
      });

      expect(provider).toBeInstanceOf(OpenAIProvider);
    });
  });
});
