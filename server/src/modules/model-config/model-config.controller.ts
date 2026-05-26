import {
  Body,
  Controller,
  Delete,
  Get,
  Param,
  Patch,
  Post,
  UseGuards,
} from '@nestjs/common';
import { JwtAuthGuard } from '../../common/guards/jwt-auth.guard';
import { PermissionsGuard } from '../../common/guards/permissions.guard';
import {
  CurrentUser,
  JwtPayload,
} from '../../common/decorators/current-user.decorator';
import { ModelConfigService } from './model-config.service';
import {
  CreateModelConfigDto,
  UpdateModelConfigDto,
} from './dto/model-config.dto';
import { PROVIDERS } from './providers.config';
import { LLMFactory } from '../chat/llm/llm-factory.service';

@Controller('model-configs')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class ModelConfigController {
  constructor(
    private modelConfigService: ModelConfigService,
    private llmFactory: LLMFactory,
  ) {}

  @Get('providers')
  getProviders() {
    return PROVIDERS;
  }

  @Get()
  async findAll(@CurrentUser() user: JwtPayload) {
    return this.modelConfigService.findAll(user.sub);
  }

  @Get(':id')
  async findOne(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    return this.modelConfigService.findById(user.sub, id);
  }

  @Post()
  async create(
    @CurrentUser() user: JwtPayload,
    @Body() dto: CreateModelConfigDto,
  ) {
    return this.modelConfigService.create(user.sub, dto);
  }

  @Patch(':id')
  async update(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
    @Body() dto: UpdateModelConfigDto,
  ) {
    return this.modelConfigService.update(user.sub, id, dto);
  }

  @Delete(':id')
  async remove(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    await this.modelConfigService.delete(user.sub, id);
    return { success: true };
  }

  @Post(':id/default')
  async setDefault(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    return this.modelConfigService.setDefault(user.sub, id);
  }

  @Post(':id/test')
  async testConnection(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
  ): Promise<{ success: boolean; message?: string; error?: string }> {
    try {
      const config = await this.modelConfigService.findByIdWithDecrypted(user.sub, id);
      const provider = this.llmFactory.create(config);
      const { content: response } = await provider.chatSync(
        [{ role: 'user', content: 'Hi' }],
        { maxTokens: 10 },
      );

      if (response && response.length > 0) {
        return { success: true, message: '连接成功' };
      }
      return { success: false, error: '未收到响应' };
    } catch (error) {
      return { success: false, error: error.message || '连接失败' };
    }
  }
}
