import { apiClient } from "./client";
import type {
  Conversation,
  ConversationDetail,
  CreateConversationRequest,
  UpdateConversationRequest,
  Message,
  PaginatedResponse,
} from "@/types/chat";

export const conversationsApi = {
  list: (params?: { page?: number; pageSize?: number }) =>
    apiClient
      .get<PaginatedResponse<Conversation>>("/conversations", { params })
      .then((res) => res.data),

  search: (params: { keyword: string; page?: number; pageSize?: number }) =>
    apiClient
      .get<PaginatedResponse<Conversation>>("/conversations/search", { params })
      .then((res) => res.data),

  create: (data?: CreateConversationRequest) =>
    apiClient.post<Conversation>("/conversations", data).then((res) => res.data),

  get: (id: string) =>
    apiClient
      .get<ConversationDetail>(`/conversations/${id}`)
      .then((res) => res.data),

  update: (id: string, data: UpdateConversationRequest) =>
    apiClient
      .patch<Conversation>(`/conversations/${id}`, data)
      .then((res) => res.data),

  delete: (id: string) =>
    apiClient
      .delete<{ success: boolean }>(`/conversations/${id}`)
      .then((res) => res.data),

  messages: (id: string, params?: { page?: number; pageSize?: number }) =>
    apiClient
      .get<PaginatedResponse<Message>>(`/conversations/${id}/messages`, {
        params,
      })
      .then((res) => res.data),
};
