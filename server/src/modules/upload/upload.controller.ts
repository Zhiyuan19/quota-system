import {
  Controller,
  Post,
  Get,
  Param,
  UseInterceptors,
  UploadedFile,
  BadRequestException,
} from '@nestjs/common';
import { FileInterceptor } from '@nestjs/platform-express';
import { UploadService } from './upload.service';
import { UploadResponseDto } from './dto/upload.dto';

@Controller('upload')
export class UploadController {
  constructor(private uploadService: UploadService) {}

  @Post('image')
  @UseInterceptors(FileInterceptor('file'))
  async uploadImage(
    @UploadedFile() file: Express.Multer.File,
  ): Promise<UploadResponseDto> {
    if (!file) {
      throw new BadRequestException('请选择要上传的图片');
    }

    this.uploadService.validateImage(file);

    const key = await this.uploadService.uploadFile(
      file.buffer,
      file.originalname,
      file.mimetype,
    );

    const url = await this.uploadService.getSignedUrl(key);

    return {
      key,
      url,
      filename: file.originalname,
      size: file.size,
      mimeType: file.mimetype,
    };
  }

  @Post('file')
  @UseInterceptors(FileInterceptor('file'))
  async uploadFile(
    @UploadedFile() file: Express.Multer.File,
  ): Promise<UploadResponseDto> {
    if (!file) {
      throw new BadRequestException('请选择要上传的文件');
    }

    this.uploadService.validateFile(file);

    const key = await this.uploadService.uploadFile(
      file.buffer,
      file.originalname,
      file.mimetype,
    );

    const url = await this.uploadService.getSignedUrl(key);

    return {
      key,
      url,
      filename: file.originalname,
      size: file.size,
      mimeType: file.mimetype,
    };
  }

  @Get(':key')
  async getUrl(@Param('key') key: string): Promise<{ url: string }> {
    const url = await this.uploadService.getSignedUrl(key);
    return { url };
  }
}
