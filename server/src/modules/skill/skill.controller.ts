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
import { SkillService } from './skill.service';
import {
  CreateSkillDto,
  QuerySkillDto,
  ToggleSkillDto,
  UpdateSkillDto,
} from './dto/skill.dto';

@Controller('skills')
@UseGuards(JwtAuthGuard, PermissionsGuard)
export class SkillController {
  constructor(private skillService: SkillService) {}

  @Get()
  async findAll(
    @CurrentUser() user: JwtPayload,
    @Query() query: QuerySkillDto,
  ) {
    return this.skillService.findAll(user.sub, query);
  }

  @Get('enabled')
  async getEnabled(@CurrentUser() user: JwtPayload) {
    return this.skillService.getEnabledSkills(user.sub);
  }

  @Get(':id')
  async findOne(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    return this.skillService.findById(id, user.sub);
  }

  @Post()
  async create(
    @CurrentUser() user: JwtPayload,
    @Body() dto: CreateSkillDto,
  ) {
    return this.skillService.create(user.sub, dto);
  }

  @Patch(':id')
  async update(
    @CurrentUser() user: JwtPayload,
    @Param('id') id: string,
    @Body() dto: UpdateSkillDto,
  ) {
    return this.skillService.update(id, user.sub, dto);
  }

  @Delete(':id')
  async remove(@CurrentUser() user: JwtPayload, @Param('id') id: string) {
    await this.skillService.delete(id, user.sub);
    return { success: true };
  }

  @Post(':skillId/toggle')
  async toggleEnabled(
    @CurrentUser() user: JwtPayload,
    @Param('skillId') skillId: string,
    @Body() dto: ToggleSkillDto,
  ) {
    return this.skillService.toggleEnabled(user.sub, skillId, dto);
  }
}
