import { apiClient } from "./client";
import type {
  ExpertWithCreator,
  QueryExpertsParams,
  CreateExpertRequest,
  UpdateExpertRequest,
} from "@/types/expert";
import type { PaginatedResponse } from "@/types/chat";

export const expertsApi = {
  list: (params?: QueryExpertsParams) =>
    apiClient
      .get<PaginatedResponse<ExpertWithCreator>>("/experts", { params })
      .then((res) => res.data),

  get: (id: string) =>
    apiClient
      .get<ExpertWithCreator>(`/experts/${id}`)
      .then((res) => res.data),

  create: (data: CreateExpertRequest) =>
    apiClient
      .post<ExpertWithCreator>("/experts", data)
      .then((res) => res.data),

  update: (id: string, data: UpdateExpertRequest) =>
    apiClient
      .patch<ExpertWithCreator>(`/experts/${id}`, data)
      .then((res) => res.data),

  delete: (id: string) =>
    apiClient
      .delete<{ success: boolean }>(`/experts/${id}`)
      .then((res) => res.data),

  incrementView: (id: string) =>
    apiClient
      .post<{ viewCount: number }>(`/experts/${id}/view`)
      .then((res) => res.data),
};
