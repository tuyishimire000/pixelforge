import { create } from "zustand";
import type { AuthState, CachedOperator } from "@/lib/types";
import { commands } from "@/lib/tauri";

interface AuthStore {
  authState: AuthState;
  cachedOperators: CachedOperator[];
  loading: boolean;
  error: string | null;

  initialize: () => Promise<void>;
  register: (apiUrl: string, stationName: string) => Promise<void>;
  checkApproval: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  switchOperator: (operatorId: string) => Promise<void>;
  clearError: () => void;
}

export const useAuthStore = create<AuthStore>((set) => ({
  authState: { status: "unregistered" },
  cachedOperators: [],
  loading: true,
  error: null,

  initialize: async () => {
    try {
      set({ loading: true, error: null });
      const state = await commands.initializeAuth();
      const operators = await commands.getCachedOperators().catch(() => []);
      set({ authState: state, cachedOperators: operators, loading: false });
    } catch (e) {
      set({ loading: false, error: String(e) });
    }
  },

  register: async (apiUrl, stationName) => {
    try {
      set({ loading: true, error: null });
      const state = await commands.generateIdentity(apiUrl, stationName);
      set({ authState: state, loading: false });
    } catch (e) {
      set({ loading: false, error: String(e) });
    }
  },

  checkApproval: async () => {
    try {
      const state = await commands.checkApprovalStatus();
      set({ authState: state });
    } catch {
      // Silently fail — will retry
    }
  },

  login: async (email, password) => {
    try {
      set({ loading: true, error: null });
      const state = await commands.operatorLogin(email, password);
      const operators = await commands.getCachedOperators().catch(() => []);
      set({ authState: state, cachedOperators: operators, loading: false });
    } catch (e) {
      set({ loading: false, error: String(e) });
    }
  },

  logout: async () => {
    try {
      const state = await commands.operatorLogout();
      set({ authState: state });
    } catch (e) {
      set({ error: String(e) });
    }
  },

  switchOperator: async (operatorId) => {
    try {
      set({ loading: true, error: null });
      const state = await commands.switchOperator(operatorId);
      set({ authState: state, loading: false });
    } catch (e) {
      set({ loading: false, error: String(e) });
    }
  },

  clearError: () => set({ error: null }),
}));
