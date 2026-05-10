import { presignTeleopFile } from "@/lib/api";
import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const datasetId = searchParams.get("dataset_id");
  const key = searchParams.get("key");

  if (!datasetId || !key) {
    return NextResponse.json(
      { error: "Missing required query parameters: dataset_id, key" },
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
    const result = await presignTeleopFile(token, datasetId, key);
    return NextResponse.json(result, {
      headers: { "Cache-Control": "private, max-age=3000" },
    });
  } catch {
    return NextResponse.json({ error: "Presign failed" }, { status: 502 });
  }
}
