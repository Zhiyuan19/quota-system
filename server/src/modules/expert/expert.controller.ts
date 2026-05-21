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
import { ExpertService } from './expert.service';
import {
  CreateExpertDto,
  QueryExpertDto,
  UpdateExpertDto,
} from './dto/expert.dto';

@Controller('experts')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class ExpertController {
  constructor(private expertService: ExpertService) {}

  @Get()
  async findAll(
    @CurrentUser() user: JwtPayload,
    @Query() query: QueryExpertDto,
  ) {
    return this.expertService.findAll(user.sub, query);
  }

  @Get(':id')
  async findOne(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    return this.expertService.findById(id, user.sub);
  }

  @Post()
  async create(
    @CurrentUser() user: JwtPayload,
    @Body() dto: CreateExpertDto,
  ) {
    return this.expertService.create(user.sub, dto);
  }

  @Patch(':id')
  async update(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
    @Body() dto: UpdateExpertDto,
  ) {
    return this.expertService.update(id, user.sub, dto);
  }

  @Delete(':id')
  async remove(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    await this.expertService.delete(id, user.sub);
    return { success: true };
  }

  @Post(':id/view')
  async incrementView(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
  ) {
    return this.expertService.incrementView(id, user.sub);
  }
}
