/**
 * Backend API client for the teleop-manager showcase endpoints.
 *
 * All data requests flow through the central API instead of querying
 * Neon/R2 directly. The SHOWCASE_API_URL env var points to the backend
 * (e.g. https://api.verlet.co).
 */

async function fetchWithRetry(
  input: RequestInfo | URL,
  init?: RequestInit,
  retries = 2,
  baseDelayMs = 1500,
): Promise<Response> {
  let lastError: Error | undefined;
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetch(input, init);
      if (res.status >= 500 && attempt < retries) {
        lastError = new Error(`HTTP ${res.status}`);
        await new Promise((r) => setTimeout(r, baseDelayMs * (attempt + 1)));
        continue;
      }
      return res;
    } catch (err) {
      lastError = err instanceof Error ? err : new Error(String(err));
      if (attempt < retries) {
        await new Promise((r) => setTimeout(r, baseDelayMs * (attempt + 1)));
      }
    }
  }
  throw lastError ?? new Error("fetchWithRetry exhausted");
}

export function getApiUrl(): string {
  const url = process.env.SHOWCASE_API_URL;
  if (!url) throw new Error("SHOWCASE_API_URL is not set");
  return url.replace(/\/$/, "");
}

const SHOWCASE_PREFIX = "/api/v1/ego/showcase";

/**
 * Authenticate with an access code. Returns a showcase JWT + customer name.
 */
export async function authenticateCode(code: string): Promise<{
  token: string;
  customer_name: string;
  expires_in: number;
}> {
  const res = await fetch(`${getApiUrl()}${SHOWCASE_PREFIX}/auth`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || "Invalid access code");
  }

  return res.json();
}

export interface ShowcaseSegment {
  id: string;
  episode_id: string;
  dataset_id: string;
  dataset_name: string;
  duration_s: number;
  category: string | null;
  subcategory: string | null;
  hand_coverage: number | null;
  mean_hand_confidence: number | null;
  has_overlay: boolean;
  has_rrd: boolean;
  has_egodex: boolean;
  camera_info: { fx: number; fy: number; ppx: number; ppy: number } | null;
  thumbnail_url: string | null;
}

export interface ShowcaseCatalog {
  segments: ShowcaseSegment[];
  total: number;
  categories: string[];
}

/**
 * Fetch the showcase catalog from the backend.
 */
export async function fetchCatalog(
  token: string,
  category?: string
): Promise<ShowcaseCatalog> {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  const qs = params.toString() ? `?${params}` : "";

  const res = await fetchWithRetry(
    `${getApiUrl()}${SHOWCASE_PREFIX}/catalog${qs}`,
    { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" },
  );

  if (!res.ok) {
    throw new Error(`Catalog fetch failed: ${res.status}`);
  }

  return res.json();
}

/**
 * Presign a segment asset via the backend.
 */
export async function presignAsset(
  token: string,
  segmentId: string,
  asset: "overlay" | "rrd" | "clean" | "egodex"
): Promise<{ url: string; key: string; asset: string }> {
  const res = await fetch(
    `${getApiUrl()}${SHOWCASE_PREFIX}/segments/${segmentId}/presign?asset=${asset}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );

  if (!res.ok) {
    throw new Error(`Presign failed: ${res.status}`);
  }

  return res.json();
}


// ---------------------------------------------------------------------------
// Teleop showcase API
// ---------------------------------------------------------------------------

import type { TeleopCatalog, TeleopDatasetDetail } from "@/types/teleop";

export async function fetchTeleopCatalog(
  token: string
): Promise<TeleopCatalog> {
  const res = await fetchWithRetry(
    `${getApiUrl()}${SHOWCASE_PREFIX}/teleop/catalog`,
    { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" },
  );

  if (!res.ok) {
    throw new Error(`Teleop catalog fetch failed: ${res.status}`);
  }
  return res.json();
}

export async function fetchTeleopDataset(
  token: string,
  datasetId: string
): Promise<TeleopDatasetDetail> {
  const res = await fetch(
    `${getApiUrl()}${SHOWCASE_PREFIX}/teleop/datasets/${datasetId}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  if (!res.ok) throw new Error(`Teleop dataset fetch failed: ${res.status}`);
  return res.json();
}

export async function fetchTeleopDatasetFiles(
  token: string,
  datasetId: string
): Promise<{ keys: string[]; prefix: string | null }> {
  const res = await fetch(
    `${getApiUrl()}${SHOWCASE_PREFIX}/teleop/datasets/${datasetId}/files`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  if (!res.ok) throw new Error(`Teleop files fetch failed: ${res.status}`);
  return res.json();
}

export async function presignTeleopFile(
  token: string,
  datasetId: string,
  key: string
): Promise<{ url: string; key: string }> {
  const params = new URLSearchParams({ dataset_id: datasetId, key });
  const res = await fetch(
    `${getApiUrl()}${SHOWCASE_PREFIX}/teleop/presign-file?${params}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  if (!res.ok) throw new Error(`Teleop presign failed: ${res.status}`);
  return res.json();
}
