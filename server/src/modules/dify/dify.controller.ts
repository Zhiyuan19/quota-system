import { Controller, Get, Param, Query, Patch, Body, Delete } from '@nestjs/common';
import { DifyService } from './dify.service';

@Controller('v1')
export class DifyController {
  constructor(private readonly difyService: DifyService) {}

  /**
   * 代理 Dify: GET /api/v1/datasets?page=1&limit=20
   */
  @Get('datasets')
  async listDatasets(
    @Query('page') page?: string,
    @Query('limit') limit?: string,
  ) {
    const pageNum = page ? Number(page) : 1;
    const limitNum = limit ? Number(limit) : 20;
    return this.difyService.listDatasets(pageNum, limitNum);
  }

  /**
   * 代理 Dify: GET /api/v1/datasets/:id/documents?page=1&limit=20
   */
  @Get('datasets/:id/documents')
  async listDocuments(
    @Param('id') id: string,
    @Query('page') page?: string,
    @Query('limit') limit?: string,
  ) {
    const pageNum = page ? Number(page) : 1;
    const limitNum = limit ? Number(limit) : 20;
    return this.difyService.listDocuments(id, pageNum, limitNum);
  }

  /**
   * 代理 Dify: PATCH /api/v1/datasets/:id/documents/status/:action
   */
  @Patch('datasets/:id/documents/status/:action')
  async updateDocumentsStatus(
    @Param('id') id: string,
    @Param('action') action: string,
    @Body() body: { document_ids: string[] },
  ) {
    return this.difyService.updateDocumentsStatus(id, action, body.document_ids);
  }

  /**
   * 代理 Dify: DELETE /api/v1/datasets/:id/documents/:documentId
   */
  @Delete('datasets/:id/documents/:documentId')
  async deleteDocument(
    @Param('id') id: string,
    @Param('documentId') documentId: string,
  ) {
    return this.difyService.deleteDocument(id, documentId);
  }
}


