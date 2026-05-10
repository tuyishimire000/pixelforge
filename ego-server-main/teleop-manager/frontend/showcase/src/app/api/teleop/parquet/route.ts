import { getApiUrl } from "@/lib/api";
import { NextRequest, NextResponse } from "next/server";

const SHOWCASE_PREFIX = "/api/v1/ego/showcase";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const datasetId = searchParams.get("dataset_id");
  const episodeId = searchParams.get("episode_id");

  if (!datasetId || !episodeId) {
    return NextResponse.json(
      { error: "Missing required query parameters: dataset_id, episode_id" },
      { status: 400 }
    );
  }

  const token =
    request.cookies.get("access_token")?.value ??
    request.headers.get("authorization")?.replace(/^Bearer\s+/i, "");

  if (!token) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  // Forward remaining query params (columns, offset, limit, downsample)
  const forwardParams = new URLSearchParams();
  for (const key of ["columns", "offset", "limit", "downsample"]) {
    const val = searchParams.get(key);
    if (val) forwardParams.set(key, val);
  }
  const qs = forwardParams.toString() ? `?${forwardParams}` : "";

  try {
    const res = await fetch(
      `${getApiUrl()}${SHOWCASE_PREFIX}/teleop/datasets/${datasetId}/episodes/${episodeId}/parquet-data${qs}`,
      { headers: { Authorization: `Bearer ${token}` } }
    );

    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      return NextResponse.json(
        { error: body.detail || "Failed to fetch parquet data" },
        { status: res.status }
      );
    }

    const data = await res.json();
    return NextResponse.json(data, {
      headers: { "Cache-Control": "private, max-age=300" },
    });
  } catch {
    return NextResponse.json({ error: "Parquet fetch failed" }, { status: 502 });
  }
}
