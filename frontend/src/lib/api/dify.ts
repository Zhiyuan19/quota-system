import { apiClient } from "./client";
import type {
  DifyDataset,
  QueryDifyDatasetsParams,
  DifyPaginatedResponse,
  DifyDocument,
  QueryDifyDocumentsParams,
} from "@/types/dify";

/**
 * 调用 Dify 数据集接口
 * 注意：
 * 1. 需要后端在 /api/v1/datasets 做一层代理，把外部 Dify 域名与鉴权头透传
 * 2. 如果前端直接访问 Dify，需改 baseURL 并处理 CORS，这里统一走本地代理
 */
export const difyApi = {
  /**
   * GET /api/v1/datasets
   * 代理到 https://172.16.56.70/v1/datasets
   */
  listDatasets: (params?: QueryDifyDatasetsParams) =>
    apiClient
      .get<DifyPaginatedResponse<DifyDataset>>("/v1/datasets", { params })
      .then((res) => res.data),

  /**
   * GET /api/v1/datasets/:id/documents
   * 获取知识库文档列表
   */
  listDocuments: (datasetId: string, params?: QueryDifyDocumentsParams) =>
    apiClient
      .get<DifyPaginatedResponse<DifyDocument>>(
        `/v1/datasets/${datasetId}/documents`,
        { params }
      )
      .then((res) => res.data),

  /**
   * PATCH /api/v1/datasets/:id/documents/status/:action
   * 批量更新文档状态
   */
  updateDocumentsStatus: (
    datasetId: string,
    action: string,
    documentIds: string[]
  ) =>
    apiClient
      .patch<unknown>(
        `/v1/datasets/${datasetId}/documents/status/${action}`,
        { document_ids: documentIds }
      )
      .then((res) => res.data),

  /**
   * DELETE /api/v1/datasets/:id/documents/:documentId
   * 删除文档
   */
  deleteDocument: (datasetId: string, documentId: string) =>
    apiClient
      .delete<unknown>(`/v1/datasets/${datasetId}/documents/${documentId}`)
      .then((res) => res.data),
};
