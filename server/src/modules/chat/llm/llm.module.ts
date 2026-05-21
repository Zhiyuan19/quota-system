import { Module } from '@nestjs/common';
import { LLMFactory } from './llm-factory.service';

@Module({
  providers: [LLMFactory],
  exports: [LLMFactory],
})
export class LLMModule {}
