"use client";

import {
  useQuery,
  useMutation,
  useQueryClient,
  useInfiniteQuery,
} from "@tanstack/react-query";
import { expertsApi } from "@/lib/api/experts";
import type {
  QueryExpertsParams,
  CreateExpertRequest,
  UpdateExpertRequest,
} from "@/types/expert";

export function useExperts(params: QueryExpertsParams = {}, pageSize = 12) {
  return useInfiniteQuery({
    queryKey: ["experts", params],
    queryFn: ({ pageParam = 1 }) =>
      expertsApi.list({ ...params, page: pageParam, pageSize }),
    getNextPageParam: (lastPage) =>
      lastPage.page * lastPage.pageSize < lastPage.total
        ? lastPage.page + 1
        : undefined,
    initialPageParam: 1,
  });
}

export function useExpert(id: string | undefined) {
  return useQuery({
    queryKey: ["expert", id],
    queryFn: () => expertsApi.get(id!),
    enabled: !!id,
  });
}

export function useCreateExpert() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: CreateExpertRequest) => expertsApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["experts"] });
    },
  });
}

export function useUpdateExpert() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateExpertRequest }) =>
      expertsApi.update(id, data),
    onSuccess: (_, { id }) => {
      queryClient.invalidateQueries({ queryKey: ["experts"] });
      queryClient.invalidateQueries({ queryKey: ["expert", id] });
    },
  });
}

export function useDeleteExpert() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => expertsApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["experts"] });
    },
  });
}

export function useIncrementExpertView() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => expertsApi.incrementView(id),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: ["expert", id] });
    },
  });
}
