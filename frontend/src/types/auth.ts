export interface User {
  id: string;
  username: string;
  nickname: string;
  avatar?: string | null;
  createdAt?: string;
  updatedAt?: string;
}

export interface Role {
  id: string;
  name: string;
  description?: string | null;
}

export interface AuthResponse {
  accessToken: string;
  refreshToken: string;
}

export interface MeResponse {
  user: User;
  roles: Role[];
  permissions: string[];
}

export interface RegisterResponse {
  success: boolean;
}

export interface LogoutResponse {
  success: boolean;
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface UpdateProfileRequest {
  nickname?: string;
  avatar?: string;
}

export interface RegisterRequest {
  username: string;
  password: string;
  nickname: string;
}
