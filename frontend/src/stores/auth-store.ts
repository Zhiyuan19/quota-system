import { create } from "zustand";
import { persist } from "zustand/middleware";
import Cookies from "js-cookie";
import type { Role, User } from "@/types/auth";

interface AuthState {
  user: User | null;
  roles: Role[];
  permissions: string[];
  isAuthenticated: boolean;
  _hasHydrated: boolean;
  setAuth: (user: User, roles: Role[], permissions: string[]) => void;
  setTokens: (accessToken: string, refreshToken: string) => void;
  logout: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      roles: [],
      permissions: [],
      isAuthenticated: false,
      _hasHydrated: false,

      setAuth: (user, roles, permissions) =>
        set({
          user,
          roles,
          permissions,
          isAuthenticated: true,
        }),

      setTokens: (accessToken, refreshToken) => {
        Cookies.set("accessToken", accessToken, { expires: 1 });
        Cookies.set("refreshToken", refreshToken, { expires: 7 });
      },

      logout: () => {
        Cookies.remove("accessToken");
        Cookies.remove("refreshToken");
        set({ user: null, roles: [], permissions: [], isAuthenticated: false });
      },
    }),
    {
      name: "auth-storage",
      partialize: (state) => ({
        user: state.user,
        roles: state.roles,
        permissions: state.permissions,
        isAuthenticated: state.isAuthenticated,
      }),
      onRehydrateStorage: () => {
        return (state) => {
          if (state) {
            state._hasHydrated = true;
          }
        };
      },
    }
  )
);
