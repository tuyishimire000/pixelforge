import { presignAsset } from "@/lib/api";
import { NextRequest } from "next/server";

/**
 * Proxy video bytes from R2 through our API to avoid CORS issues.
 * Supports Range requests for video seeking.
 */
export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const segmentId = searchParams.get("id");
  const asset = searchParams.get("asset") ?? "overlay";

  if (!segmentId) {
    return new Response("Missing id", { status: 400 });
  }

  const token =
    request.cookies.get("access_token")?.value ??
    request.headers.get("authorization")?.replace(/^Bearer\s+/i, "");

  if (!token) {
    return new Response("Unauthorized", { status: 401 });
  }

  let presignedUrl: string;
  try {
    const result = await presignAsset(
      token,
      segmentId,
      asset as "overlay" | "rrd" | "clean" | "egodex"
    );
    presignedUrl = result.url;
  } catch {
    return new Response("Presign failed", { status: 502 });
  }

  // Forward Range header for video seeking
  const headers: Record<string, string> = {};
  const rangeHeader = request.headers.get("Range");
  if (rangeHeader) {
    headers["Range"] = rangeHeader;
  }

  const r2Response = await fetch(presignedUrl, { headers });

  // Stream the R2 response back with proper headers
  const responseHeaders = new Headers();
  responseHeaders.set(
    "Content-Type",
    r2Response.headers.get("Content-Type") || "video/mp4"
  );
  const contentLength = r2Response.headers.get("Content-Length");
  if (contentLength) {
    responseHeaders.set("Content-Length", contentLength);
  }
  const contentRange = r2Response.headers.get("Content-Range");
  if (contentRange) {
    responseHeaders.set("Content-Range", contentRange);
  }
  responseHeaders.set("Accept-Ranges", "bytes");
  responseHeaders.set("Cache-Control", "private, max-age=3600");

  return new Response(r2Response.body, {
    status: r2Response.status,
    headers: responseHeaders,
  });
}
