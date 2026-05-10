// Auth context: login, logout, auto-restore session from localStorage tokens.

import { createContext, useContext, useEffect, useState, useCallback, useRef, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { apiClient, ApiError } from "@/lib/api-client";
import type { User } from "@/lib/types";

interface AuthContextValue {
  user: User | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<void>;
  loginWithTokens: (accessToken: string, refreshToken: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  // Wire up auth failure handler: redirect to /login on refresh failure
  useEffect(() => {
    apiClient.setAuthFailureHandler(() => {
      setUser(null);
      toast.error("Session expired. Please log in again.");
      navigateRef.current("/login");
    });
  }, []);

  // Restore session on mount: if tokens exist, fetch /auth/me
  useEffect(() => {
    let cancelled = false;

    async function restore() {
      if (!apiClient.hasTokens()) {
        setIsLoading(false);
        return;
      }

      try {
        const me = await apiClient.get<User>("/api/v1/auth/me");
        if (!cancelled) {
          setUser(me);
        }
      } catch (err) {
        // Token invalid or expired -- clear and force re-login
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          apiClient.clearTokens();
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    restore();
    return () => { cancelled = true; };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const tokens = await apiClient.post<{ access_token: string; refresh_token: string }>(
      "/api/v1/auth/login",
      { email, password },
    );
    apiClient.setTokens(tokens.access_token, tokens.refresh_token);

    const me = await apiClient.get<User>("/api/v1/auth/me");
    setUser(me);
  }, []);

  const loginWithTokens = useCallback(async (accessToken: string, refreshToken: string) => {
    apiClient.setTokens(accessToken, refreshToken);
    const me = await apiClient.get<User>("/api/v1/auth/me");
    setUser(me);
  }, []);

  const logout = useCallback(() => {
    // Fire-and-forget server-side session cleanup
    apiClient.post("/api/v1/auth/logout").catch(() => {});
    apiClient.clearTokens();
    setUser(null);
    navigate("/login");
  }, [navigate]);

  const isAuthenticated = user !== null;

  return (
    <AuthContext.Provider value={{ user, isLoading, isAuthenticated, login, loginWithTokens, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
