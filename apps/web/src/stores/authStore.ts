import { create } from "zustand";

import { getAccessToken, setAccessToken } from "@/api/authToken";
import type { AuthUser } from "@/api/api";

const USER_KEY = "webtest.authUser";

function readStoredUser(): AuthUser | null {
  try {
    const raw = window.localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as AuthUser) : null;
  } catch {
    return null;
  }
}

interface AuthState {
  token: string | null;
  user: AuthUser | null;
  setAuth: (token: string, user: AuthUser) => void;
  logout: () => void;
}

/** 登录态（token + 当前用户），与 localStorage 同步。 */
export const useAuthStore = create<AuthState>((set) => ({
  token: getAccessToken(),
  user: readStoredUser(),
  setAuth: (token, user) => {
    setAccessToken(token);
    try {
      window.localStorage.setItem(USER_KEY, JSON.stringify(user));
    } catch {
      /* ignore */
    }
    set({ token, user });
  },
  logout: () => {
    setAccessToken(null);
    try {
      window.localStorage.removeItem(USER_KEY);
    } catch {
      /* ignore */
    }
    set({ token: null, user: null });
  },
}));
