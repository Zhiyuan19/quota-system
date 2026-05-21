import {
  Body,
  Controller,
  Delete,
  Get,
  Param,
  Patch,
  Post,
  Query,
  UseGuards,
} from '@nestjs/common';
import { JwtAuthGuard } from '../../common/guards/jwt-auth.guard';
import { PermissionsGuard } from '../../common/guards/permissions.guard';
import {
  CurrentUser,
  JwtPayload,
} from '../../common/decorators/current-user.decorator';
import { ConversationService } from './conversation.service';
import {
  CreateConversationDto,
  GetConversationsDto,
  GetMessagesDto,
  SearchConversationsDto,
  UpdateConversationDto,
} from './dto/conversation.dto';

@Controller('conversations')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class ConversationController {
  constructor(private conversationService: ConversationService) {}

  @Get('search')
  async search(
    @CurrentUser() user: JwtPayload,
    @Query() query: SearchConversationsDto,
  ) {
    return this.conversationService.search(
      user.sub,
      query.keyword,
      query.page,
      query.pageSize,
    );
  }

  @Get()
  async findAll(
    @CurrentUser() user: JwtPayload,
    @Query() query: GetConversationsDto,
  ) {
    return this.conversationService.findAllByUser(
      user.sub,
      query.page,
      query.pageSize,
    );
  }

  @Post()
  async create(
    @CurrentUser() user: JwtPayload,
    @Body() dto: CreateConversationDto,
  ) {
    return this.conversationService.create(user.sub, dto);
  }

  @Get(':id')
  async findOne(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    return this.conversationService.findById(id, user.sub);
  }

  @Patch(':id')
  async update(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
    @Body() dto: UpdateConversationDto,
  ) {
    return this.conversationService.update(id, user.sub, dto);
  }

  @Delete(':id')
  async remove(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    await this.conversationService.delete(id, user.sub);
    return { success: true };
  }

  @Get(':id/messages')
  async getMessages(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
    @Query() query: GetMessagesDto,
  ) {
    return this.conversationService.getMessages(
      id,
      user.sub,
      query.page,
      query.pageSize,
    );
  }
}
