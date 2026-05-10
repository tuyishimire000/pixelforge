import { NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";

export async function PATCH(
  req: Request,
  { params }: { params: { id: string } }
) {
  try {
    const { status, duration, sizeBytes, metaData } = await req.json();
    const { id } = await params;

    const episode = await prisma.episode.update({
      where: { id },
      data: {
        status,
        duration,
        sizeBytes: sizeBytes ? BigInt(sizeBytes) : undefined,
        metaData,
      },
    });

    return NextResponse.json({
      ...episode,
      sizeBytes: episode.sizeBytes ? episode.sizeBytes.toString() : "0",
    });
  } catch (error) {
    console.error("Error updating episode:", error);
    return NextResponse.json({ error: "Failed to update episode" }, { status: 500 });
  }
}

export async function DELETE(
  req: Request,
  { params }: { params: { id: string } }
) {
  try {
    const { id } = await params;
    await prisma.episode.delete({
      where: { id },
    });

    return NextResponse.json({ message: "Episode deleted" });
  } catch (error) {
    console.error("Error deleting episode:", error);
    return NextResponse.json({ error: "Failed to delete episode" }, { status: 500 });
  }
}
