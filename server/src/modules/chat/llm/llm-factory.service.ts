import { Injectable } from '@nestjs/common';
import { DifyProvider } from './dify.provider';
import { DoubaoProvider } from './doubao.provider';
import { LLMProvider, LLMProviderConfig } from './llm.interface';
import { OpenAIProvider } from './openai.provider';
import { TeleChatProvider } from './telechat.provider';

@Injectable()
export class LLMFactory {
  create(config: LLMProviderConfig): LLMProvider {
    switch (config.provider) {
      case 'telechat':
        return new TeleChatProvider(config);
      case 'dify':
        return new DifyProvider(config);
      case 'doubao':
        return new DoubaoProvider(config);
      case 'glm':
      case 'kimi':
      case 'openai':
      case 'custom':
      default:
        return new OpenAIProvider(config);
    }
  }
}
