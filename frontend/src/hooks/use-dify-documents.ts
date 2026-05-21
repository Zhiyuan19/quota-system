"use client";

import { useQuery } from "@tanstack/react-query";
import { difyApi } from "@/lib/api/dify";
import type { QueryDifyDocumentsParams } from "@/types/dify";

/**
 * 获取 Dify 知识库文档列表
 * @param datasetId 知识库ID
 * @param params 查询参数（page/limit）
 */
export function useDifyDocuments(
  datasetId: string | null,
  params: QueryDifyDocumentsParams = {}
) {
  return useQuery({
    queryKey: ["dify", "documents", datasetId, params],
    queryFn: () => difyApi.listDocuments(datasetId!, params),
    enabled: !!datasetId,
  });
}


