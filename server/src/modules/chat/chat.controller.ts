import { Body, Controller, Post, Res, UseGuards } from '@nestjs/common';
import { Response } from 'express';
import {
  CurrentUser,
  JwtPayload,
} from '../../common/decorators/current-user.decorator';
import { JwtAuthGuard } from '../../common/guards/jwt-auth.guard';
import { ChatService } from './chat.service';
import { ChatStreamEvent, RegenerateDto, SendMessageDto } from './dto/chat.dto';

@Controller('chat')
@UseGuards(JwtAuthGuard)
export class ChatController {
  constructor(private chatService: ChatService) {}

  @Post('send')
  async sendMessage(
    @CurrentUser() user: JwtPayload,
    @Body() dto: SendMessageDto,
    @Res() res: Response,
  ) {
    this.setupSSE(res);

    try {
      for await (const event of this.chatService.sendMessage(user.sub, dto)) {
        this.writeSSEEvent(res, event);
      }
    } catch (error) {
      this.writeSSEEvent(res, { type: 'error', error: error.message });
    } finally {
      res.end();
    }
  }

  @Post('regenerate')
  async regenerate(
    @CurrentUser() user: JwtPayload,
    @Body() dto: RegenerateDto,
    @Res() res: Response,
  ) {
    this.setupSSE(res);

    try {
      for await (const event of this.chatService.regenerate(user.sub, dto)) {
        this.writeSSEEvent(res, event);
      }
    } catch (error) {
      this.writeSSEEvent(res, { type: 'error', error: error.message });
    } finally {
      res.end();
    }
  }

  private setupSSE(res: Response) {
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('Connection', 'keep-alive');
    res.setHeader('X-Accel-Buffering', 'no');
    res.flushHeaders();
  }

  private writeSSEEvent(res: Response, event: ChatStreamEvent) {
    if (event.type === 'done') {
      res.write('data: [DONE]\n\n');
    } else {
      res.write(`data: ${JSON.stringify(event)}\n\n`);
    }
  }
}
