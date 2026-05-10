import { fetchTeleopDatasetFiles } from "@/lib/api";
import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const datasetId = searchParams.get("dataset_id");

  if (!datasetId) {
    return NextResponse.json(
      { error: "Missing required query parameter: dataset_id" },
      { status: 400 }
    );
  }

  const token =
    request.cookies.get("access_token")?.value ??
    request.headers.get("authorization")?.replace(/^Bearer\s+/i, "");

  if (!token) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  try {
    const result = await fetchTeleopDatasetFiles(token, datasetId);
    return NextResponse.json(result, {
      headers: { "Cache-Control": "private, max-age=300" },
    });
  } catch {
    return NextResponse.json({ error: "Failed to fetch files" }, { status: 502 });
  }
}
