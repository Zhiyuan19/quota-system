"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import Cookies from "js-cookie";
import { authApi } from "@/lib/api/auth";
import { useAuthStore } from "@/stores/auth-store";
import type { LoginRequest, RegisterRequest, UpdateProfileRequest } from "@/types/auth";

export function useAuth() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const {
    user,
    roles,
    permissions,
    setAuth,
    setTokens,
    logout: clearAuth,
  } = useAuthStore();

  const hasToken =
    !!Cookies.get("accessToken") || !!Cookies.get("refreshToken");

  const { isLoading: isLoadingUser } = useQuery({
    queryKey: ["auth", "me"],
    queryFn: async () => {
      const data = await authApi.me();
      setAuth(data.user, data.roles, data.permissions);
      return data;
    },
    enabled: hasToken && !user,
    retry: false,
  });

  const loginMutation = useMutation({
    mutationFn: async (data: LoginRequest) => {
      const authRes = await authApi.login(data);
      setTokens(authRes.accessToken, authRes.refreshToken);
      const meRes = await authApi.me(authRes.accessToken);
      return meRes;
    },
    onSuccess: (data) => {
      setAuth(data.user, data.roles, data.permissions);
      queryClient.invalidateQueries({ queryKey: ["auth"] });
      router.push("/");
    },
  });

  const registerMutation = useMutation({
    mutationFn: (data: RegisterRequest) => authApi.register(data),
    onSuccess: () => {
      router.push("/login");
    },
  });

  const logoutMutation = useMutation({
    mutationFn: () => authApi.logout(),
    onSettled: () => {
      clearAuth();
      queryClient.clear();
      router.push("/login");
    },
  });

  const logoutAllMutation = useMutation({
    mutationFn: () => authApi.logoutAll(),
    onSettled: () => {
      clearAuth();
      queryClient.clear();
      router.push("/login");
    },
  });

  const updateProfileMutation = useMutation({
    mutationFn: (data: UpdateProfileRequest) => authApi.updateProfile(data),
    onSuccess: (updatedUser) => {
      setAuth(updatedUser, roles ?? [], permissions ?? []);
      queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
    },
  });

  const logout = () => {
    logoutMutation.mutate();
  };

  const logoutAll = () => {
    logoutAllMutation.mutate();
  };

  return {
    user,
    roles,
    permissions,
    isAuthenticated: !!user,
    isLoading: isLoadingUser,
    login: loginMutation.mutate,
    loginAsync: loginMutation.mutateAsync,
    isLoggingIn: loginMutation.isPending,
    loginError: loginMutation.error,
    register: registerMutation.mutate,
    registerAsync: registerMutation.mutateAsync,
    isRegistering: registerMutation.isPending,
    registerError: registerMutation.error,
    logout,
    logoutAll,
    isLoggingOut: logoutMutation.isPending || logoutAllMutation.isPending,
    updateProfile: updateProfileMutation.mutateAsync,
    isUpdatingProfile: updateProfileMutation.isPending,
  };
}
