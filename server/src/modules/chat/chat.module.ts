import { Module } from '@nestjs/common';
import { ConversationModule } from '../conversation/conversation.module';
import { ModelConfigModule } from '../model-config/model-config.module';
import { ChatController } from './chat.controller';
import { ChatService } from './chat.service';
import { LLMModule } from './llm/llm.module';

@Module({
  imports: [LLMModule, ConversationModule, ModelConfigModule],
  controllers: [ChatController],
  providers: [ChatService],
})
export class ChatModule {}
