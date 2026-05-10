// Typed fetch wrapper with JWT auth, auto-refresh, and error handling.

const API_BASE = process.env.PUBLIC_API_URL || "http://localhost:8000";
const REQUEST_TIMEOUT_MS = 30_000;

const ACCESS_TOKEN_KEY = "teleop-access-token";
const REFRESH_TOKEN_KEY = "teleop-refresh-token";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

class ApiClient {
  private accessToken: string | null = null;
  private refreshToken: string | null = null;
  private refreshPromise: Promise<void> | null = null;
  private onAuthFailure: (() => void) | null = null;

  constructor() {
    this.loadTokens();
  }

  /**
   * Register a callback invoked when token refresh fails.
   * Used by AuthProvider to redirect to /login.
   */
  setAuthFailureHandler(handler: () => void): void {
    this.onAuthFailure = handler;
  }

  // ---- Token management ----

  setTokens(access: string, refresh: string): void {
    this.accessToken = access;
    this.refreshToken = refresh;
    localStorage.setItem(ACCESS_TOKEN_KEY, access);
    localStorage.setItem(REFRESH_TOKEN_KEY, refresh);
  }

  clearTokens(): void {
    this.accessToken = null;
    this.refreshToken = null;
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
  }

  loadTokens(): void {
    this.accessToken = localStorage.getItem(ACCESS_TOKEN_KEY);
    this.refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
  }

  private ensureTokensLoaded(): void {
    if (typeof window === "undefined") return;
    if (this.accessToken !== null && this.refreshToken !== null) return;
    this.loadTokens();
  }

  hasTokens(): boolean {
    this.ensureTokensLoaded();
    return this.accessToken !== null && this.refreshToken !== null;
  }

  getAccessToken(): string | null {
    this.ensureTokensLoaded();
    return this.accessToken;
  }

  getBaseUrl(): string {
    return API_BASE;
  }

  // ---- Core fetch with auth ----

  async fetch<T>(path: string, init?: RequestInit): Promise<T> {
    this.ensureTokensLoaded();

    const url = `${API_BASE}${path}`;

    const headers = new Headers(init?.headers);
    if (this.accessToken) {
      headers.set("Authorization", `Bearer ${this.accessToken}`);
    }
    if (!headers.has("Content-Type") && init?.body) {
      headers.set("Content-Type", "application/json");
    }

    const response = await fetch(url, {
      ...init,
      headers,
      signal: init?.signal ?? AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });

    // On 401, attempt refresh once and retry
    if (response.status === 401 && this.refreshToken) {
      await this.refresh();
      // Retry with new token
      const retryHeaders = new Headers(init?.headers);
      if (this.accessToken) {
        retryHeaders.set("Authorization", `Bearer ${this.accessToken}`);
      }
      if (!retryHeaders.has("Content-Type") && init?.body) {
        retryHeaders.set("Content-Type", "application/json");
      }
      const retryResponse = await fetch(url, {
        ...init,
        headers: retryHeaders,
        signal: init?.signal ?? AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      });
      if (!retryResponse.ok) {
        const detail = await this.extractError(retryResponse);
        throw new ApiError(retryResponse.status, detail);
      }
      return retryResponse.json() as Promise<T>;
    }

    if (!response.ok) {
      const detail = await this.extractError(response);
      throw new ApiError(response.status, detail);
    }

    // Handle 204 No Content
    if (response.status === 204) {
      return undefined as T;
    }

    return response.json() as Promise<T>;
  }

  // ---- Refresh token rotation ----

  async refresh(): Promise<void> {
    this.ensureTokensLoaded();

    // Deduplicate concurrent refresh calls
    if (this.refreshPromise) {
      return this.refreshPromise;
    }

    this.refreshPromise = this._doRefresh();
    try {
      await this.refreshPromise;
    } finally {
      this.refreshPromise = null;
    }
  }

  private async _doRefresh(): Promise<void> {
    const url = `${API_BASE}/api/v1/auth/refresh`;
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: this.refreshToken }),
    });

    if (!response.ok) {
      // Refresh failed -- clear tokens and notify (forces re-login)
      this.clearTokens();
      this.onAuthFailure?.();
      throw new ApiError(response.status, "Session expired. Please log in again.");
    }

    const data = (await response.json()) as { access_token: string; refresh_token: string };
    this.setTokens(data.access_token, data.refresh_token);
  }

  // ---- Convenience methods ----

  get<T>(path: string): Promise<T> {
    return this.fetch<T>(path, { method: "GET" });
  }

  post<T>(path: string, body?: unknown): Promise<T> {
    return this.fetch<T>(path, {
      method: "POST",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  }

  patch<T>(path: string, body?: unknown): Promise<T> {
    return this.fetch<T>(path, {
      method: "PATCH",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  }

  delete<T = void>(path: string): Promise<T> {
    return this.fetch<T>(path, { method: "DELETE" });
  }

  put<T>(path: string, body?: unknown): Promise<T> {
    return this.fetch<T>(path, {
      method: "PUT",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  }

  del(path: string): Promise<void> {
    return this.fetch<void>(path, { method: "DELETE" });
  }

  // ---- Helpers ----

  private async extractError(response: Response): Promise<string> {
    try {
      const body = await response.json();
      if (typeof body === "object" && body !== null && "detail" in body) {
        const detail = body.detail;
        if (typeof detail === "string") return detail;
        if (Array.isArray(detail)) {
          return detail
            .map((d: unknown) =>
              typeof d === "object" && d !== null && "msg" in d
                ? (d as { msg: string }).msg
                : JSON.stringify(d),
            )
            .join("; ");
        }
        return JSON.stringify(detail);
      }
      return JSON.stringify(body);
    } catch {
      return response.statusText || `HTTP ${response.status}`;
    }
  }
}

export const apiClient = new ApiClient();
