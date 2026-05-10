/**
 * Zustand store for station auth state -- drives the entire app shell.
 *
 * Maps to the four-state auth machine defined in Rust:
 *   unregistered -> pending -> registered -> active
 *
 * Separate from doraStore because auth state changes on user actions
 * (login, setup), not on Dora status ticks. Mixing them would cause
 * unnecessary re-renders in both directions.
 *
 * Multi-operator support (Phase 5):
 *   - cachedOperators: list of operators with cached sessions for picker UI
 *   - switchToOperator: fast-switch via cached refresh token
 *   - switchOperator: navigates to picker (preserves cache, unlike logout)
 *   - removeCachedOperator: clears a specific operator's cached session
 *
 * Session teardown (Dora stop, task context clear) is handled by Rust
 * commands (operator_logout, switch_operator) to avoid crash windows
 * between frontend teardown and backend state transitions.
 *
 * All actions use the type-safe commands wrapper from @/lib/tauri.
 */

import { create } from "zustand";
import type {
  AuthStateSnapshot,
  CachedOperator,
  CommandError,
} from "@/lib/tauri";
import { commands } from "@/lib/tauri";
import { useSessionStore } from "@/stores/sessionStore";
import { useTaskStore } from "@/stores/taskStore";

// Re-export for components that only need the type
export type { AuthStateSnapshot, CachedOperator };

// ---------------------------------------------------------------------------
// Store interface
// ---------------------------------------------------------------------------

interface AuthStore {
  auth: AuthStateSnapshot;
  isLoading: boolean;
  error: string | null;
  tokenExpired: boolean;
  initialized: boolean;

  // Multi-operator state
  cachedOperators: CachedOperator[];
  switchError: string | null;
  switchingTo: string | null;
  /** Email of the operator whose session expired during switch (for pre-fill). */
  expiredEmail: string | null;

  // Actions
  initialize: () => Promise<void>;
  generateIdentity: (apiUrl: string, stationName: string) => Promise<void>;
  checkApproval: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  switchOperator: () => Promise<void>;
  setTokenExpired: (expired: boolean) => void;
  clearError: () => void;

  // Multi-operator actions
  loadCachedOperators: () => Promise<void>;
  switchToOperator: (operatorId: string) => Promise<void>;
  removeCachedOperator: (operatorId: string) => Promise<void>;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Extract a human-readable message from a Tauri command error. */
function errorMessage(err: unknown): string {
  // Tauri invoke errors come back as the Rust error type (CommandError)
  if (typeof err === "object" && err !== null && "message" in err) {
    return (err as CommandError).message;
  }
  if (typeof err === "string") return err;
  return "An unknown error occurred";
}

/** Extract error code from a Tauri command error, if present. */
function errorCode(err: unknown): string | null {
  if (typeof err === "object" && err !== null && "code" in err) {
    return (err as CommandError).code;
  }
  return null;
}

/**
 * Reset frontend-only UI state after a Rust-side auth transition.
 *
 * Rust commands (operator_logout, switch_operator) handle stopping Dora
 * and clearing task context. This function only resets the frontend stores
 * that have no Rust counterpart (Zustand task/session UI state).
 */
function resetFrontendStores() {
  useTaskStore.setState({
    selectedCollection: null,
    taskContext: null,
    currentEpisodeIndex: 0,
    lastEpisodeSummary: null,
    episodes: [],
    previewedCollectionId: null,
    previewedTask: null,
    error: null,
  });
  useSessionStore.setState({
    currentPage: "dashboard",
    previousPage: null,
    sessionStatus: "idle",
    startupProgress: [],
    crashError: null,
  });
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useAuthStore = create<AuthStore>((set, get) => ({
  // -- Defaults --
  auth: { status: "unregistered" },
  isLoading: false,
  error: null,
  tokenExpired: false,
  initialized: false,

  // Multi-operator defaults
  cachedOperators: [],
  switchError: null,
  switchingTo: null,
  expiredEmail: null,

  // -- Actions --

  initialize: async () => {
    try {
      const snapshot = await commands.initializeAuth();
      set({ auth: snapshot, initialized: true, error: null });
    } catch (err) {
      // Still mark initialized so the UI doesn't hang on the loading screen.
      // The error will render in the setup wizard or auth gate.
      set({ initialized: true, error: errorMessage(err) });
    }
  },

  generateIdentity: async (apiUrl: string, stationName: string) => {
    set({ isLoading: true, error: null });
    try {
      const snapshot = await commands.generateIdentity(apiUrl, stationName);
      set({ auth: snapshot, isLoading: false });
    } catch (err) {
      set({ isLoading: false, error: errorMessage(err) });
    }
  },

  checkApproval: async () => {
    set({ error: null });
    try {
      const snapshot = await commands.checkApprovalStatus();
      set({ auth: snapshot });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  login: async (email: string, password: string) => {
    set({ isLoading: true, error: null, switchError: null, expiredEmail: null });
    try {
      const snapshot = await commands.operatorLogin(email, password);
      set({ auth: snapshot, isLoading: false });
    } catch (err) {
      set({ isLoading: false, error: errorMessage(err) });
    }
  },

  logout: async () => {
    // Full logout: Rust handles Dora stop + task context clear + token save.
    // Then we remove the cached session (unlike switchOperator which preserves it).
    try {
      const { auth } = get();
      const snapshot = await commands.operatorLogout();
      resetFrontendStores();
      // Remove cached session for the operator who just logged out
      if (auth.status === "active") {
        await commands
          .removeCachedOperator(auth.operator_id)
          .catch(() => {});
      }
      set({ auth: snapshot, error: null });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  switchOperator: async () => {
    // Navigate to picker: Rust handles Dora stop + task context clear + token save.
    // Cache is preserved for fast re-login.
    try {
      const snapshot = await commands.operatorLogout();
      resetFrontendStores();
      // Load cached operators for the picker
      const cached = await commands.getCachedOperators().catch(() => []);
      set({
        auth: snapshot,
        error: null,
        switchError: null,
        switchingTo: null,
        expiredEmail: null,
        cachedOperators: cached,
      });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  setTokenExpired: (expired: boolean) => {
    // Per user decision: continue local operations, show banner.
    set({ tokenExpired: expired });
  },

  clearError: () => {
    set({ error: null, switchError: null, expiredEmail: null });
  },

  // -- Multi-operator actions --

  loadCachedOperators: async () => {
    try {
      const cached = await commands.getCachedOperators();
      set({ cachedOperators: cached });
    } catch {
      // Non-critical -- picker just won't show cached operators
      set({ cachedOperators: [] });
    }
  },

  switchToOperator: async (operatorId: string) => {
    // Frontend recording guard — Rust also checks, but we check here first
    // to avoid tearing down the session unnecessarily on error.
    const session = useSessionStore.getState();
    if (session.sessionStatus === "running" || session.sessionStatus === "starting") {
      set({
        switchError: "Stop recording before switching operators",
      });
      return;
    }

    set({ switchingTo: operatorId, switchError: null, expiredEmail: null });
    try {
      // Rust switch_operator handles: Dora stop, task context clear,
      // current operator token save, target token refresh.
      const snapshot = await commands.switchOperator(operatorId);
      resetFrontendStores();
      set({
        auth: snapshot,
        switchingTo: null,
        switchError: null,
      });
    } catch (err) {
      const code = errorCode(err);
      const message = errorMessage(err);

      if (code === "RECORDING_IN_PROGRESS") {
        set({
          switchingTo: null,
          switchError: "Stop recording before switching operators",
        });
      } else if (code === "SESSION_EXPIRED") {
        // Token expired -- preserve the target operator's email for pre-fill
        // before clearing switchingTo. Look up from current cached list.
        const expiredOp = get().cachedOperators.find(
          (op) => op.operator_id === operatorId,
        );
        resetFrontendStores();
        set({
          switchingTo: null,
          switchError: message,
          expiredEmail: expiredOp?.operator_email ?? null,
        });
        // Refresh cached operators list (stale entry was removed by backend)
        get().loadCachedOperators();
      } else {
        set({ switchingTo: null, switchError: message });
        get().loadCachedOperators();
      }
    }
  },

  removeCachedOperator: async (operatorId: string) => {
    try {
      await commands.removeCachedOperator(operatorId);
      // Refresh the list
      await get().loadCachedOperators();
    } catch {
      // Non-critical -- UI can retry
    }
  },
}));
