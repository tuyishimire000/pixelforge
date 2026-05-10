import { presignAsset } from "@/lib/api";
import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const segmentId = searchParams.get("id");
  const asset = searchParams.get("asset") ?? "overlay";

  if (!segmentId) {
    return NextResponse.json(
      { error: "Missing required query parameter: id" },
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
    const result = await presignAsset(
      token,
      segmentId,
      asset as "overlay" | "rrd" | "clean" | "egodex"
    );
    return NextResponse.json(result, {
      headers: { "Cache-Control": "private, max-age=3000" },
    });
  } catch {
    return NextResponse.json({ error: "Presign failed" }, { status: 502 });
  }
}
