import { apiClient } from "./client";

export interface UserWithoutPassword {
  id: string;
  username: string;
  nickname: string | null;
  avatar: string | null;
  status: number;
  createdAt: string;
  updatedAt: string;
}

export interface UserListResponse {
  items: UserWithoutPassword[];
  total: number;
}

export async function getUsers(params?: {
  page?: number;
  pageSize?: number;
  search?: string;
}): Promise<UserListResponse> {
  const res = await apiClient.get<UserListResponse>("/users", { params });
  return res.data;
}
