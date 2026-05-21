"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { difyApi } from "@/lib/api/dify";
import type { QueryDifyDatasetsParams } from "@/types/dify";

/**
 * 无限加载 Dify 数据集
 * @param params 查询参数（page/limit）
 * @param pageSize 每页条数，默认 20
 */
export function useDifyDatasets(params: QueryDifyDatasetsParams = {}, pageSize = 20) {
  return useInfiniteQuery({
    queryKey: ["dify", "datasets", params],
    queryFn: async ({ pageParam = 1 }) => {
      const res = await difyApi.listDatasets({ ...params, page: pageParam, limit: pageSize });
      // 把 Dify 返回结构映射成前端熟悉的分页格式
      return {
        items: res.data,
        total: res.total,
        page: res.page,
        pageSize,
        hasNextPage: res.has_more,
      };
    },
    getNextPageParam: (lastPage) => {
      if (lastPage.hasNextPage) return lastPage.page + 1;
      return undefined;
    },
    initialPageParam: 1,
  });
}
