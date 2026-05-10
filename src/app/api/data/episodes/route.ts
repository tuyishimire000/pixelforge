import { NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { verifyToken } from "@/lib/jwt";
import { getUploadUrl } from "@/lib/s3";
import { cookies } from "next/headers";

export async function POST(req: Request) {
  try {
    const cookieStore = await cookies();
    const token = cookieStore.get("token")?.value;

    if (!token) {
      return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
    }

    const decoded = verifyToken(token) as { userId: string } | null;
    if (!decoded) {
      return NextResponse.json({ error: "Invalid token" }, { status: 401 });
    }

    const { collectionId, stationId, fileName, contentType } = await req.json();

    if (!collectionId || !fileName) {
      return NextResponse.json({ error: "Missing required fields" }, { status: 400 });
    }

    // Create episode record
    const episode = await prisma.episode.create({
      data: {
        collectionId,
        stationId,
        operatorId: decoded.userId,
        status: "UPLOADING",
      },
    });

    // Generate S3 key: episodes/{collectionId}/{episodeId}/{fileName}
    const s3Key = `episodes/${collectionId}/${episode.id}/${fileName}`;
    const uploadUrl = await getUploadUrl(s3Key, contentType || "video/mp4");

    // Update episode with the planned video URL (final URL after upload)
    const videoUrl = `${process.env.S3_ENDPOINT}/${process.env.S3_BUCKET}/${s3Key}`;
    await prisma.episode.update({
      where: { id: episode.id },
      data: { videoUrl },
    });

    return NextResponse.json({
      episodeId: episode.id,
      uploadUrl,
      videoUrl,
    });
  } catch (error) {
    console.error("Error creating episode:", error);
    return NextResponse.json({ error: "Failed to create episode" }, { status: 500 });
  }
}

export async function GET(req: Request) {
  try {
    const { searchParams } = new URL(req.url);
    const collectionId = searchParams.get("collectionId");

    const episodes = await prisma.episode.findMany({
      where: collectionId ? { collectionId } : {},
      include: {
        operator: {
          select: { name: true, email: true },
        },
        collection: {
          select: { name: true },
        },
      },
      orderBy: { createdAt: "desc" },
    });

    // Convert BigInt to string/number for JSON
    const serializedEpisodes = episodes.map(ep => ({
      ...ep,
      sizeBytes: ep.sizeBytes ? ep.sizeBytes.toString() : "0",
    }));

    return NextResponse.json(serializedEpisodes);
  } catch (error) {
    console.error("Error fetching episodes:", error);
    return NextResponse.json({ error: "Failed to fetch episodes" }, { status: 500 });
  }
}
