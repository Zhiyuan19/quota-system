import { apiClient } from "./client";
import { getDeviceId } from "@/lib/utils";
import type {
  AuthResponse,
  LoginRequest,
  MeResponse,
  RegisterRequest,
  RegisterResponse,
  LogoutResponse,
  UpdateProfileRequest,
  User,
} from "@/types/auth";

export const authApi = {
  login: async (data: LoginRequest): Promise<AuthResponse> => {
    const response = await apiClient.post<AuthResponse>("/auth/login", data, {
      headers: { "x-device-id": getDeviceId() },
    });
    return response.data;
  },

  register: async (data: RegisterRequest): Promise<RegisterResponse> => {
    const response = await apiClient.post<RegisterResponse>("/auth/register", data);
    return response.data;
  },

  refresh: async (refreshToken: string): Promise<AuthResponse> => {
    const response = await apiClient.post<AuthResponse>(
      "/auth/refresh",
      { refreshToken },
      { headers: { "x-device-id": getDeviceId() } }
    );
    return response.data;
  },

  me: async (token?: string): Promise<MeResponse> => {
    const config = token
      ? { headers: { Authorization: `Bearer ${token}` } }
      : {};
    const response = await apiClient.get<MeResponse>("/auth/me", config);
    return response.data;
  },

  logout: async (): Promise<LogoutResponse> => {
    const response = await apiClient.post<LogoutResponse>("/auth/logout");
    return response.data;
  },

  logoutAll: async (): Promise<LogoutResponse> => {
    const response = await apiClient.post<LogoutResponse>("/auth/logout-all");
    return response.data;
  },

  updateProfile: async (data: UpdateProfileRequest): Promise<User> => {
    const response = await apiClient.patch<User>("/users/profile", data);
    return response.data;
  },
};
