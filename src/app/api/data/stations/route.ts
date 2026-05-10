import { NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";

export async function POST(req: Request) {
  try {
    const { name, os, hardwareInfo } = await req.json();

    const station = await prisma.station.create({
      data: {
        name,
        os: os || "Windows",
        hardwareInfo,
        isOnline: true,
        lastSeen: new Date(),
      },
    });

    return NextResponse.json(station);
  } catch (error) {
    console.error("Error registering station:", error);
    return NextResponse.json({ error: "Failed to register station" }, { status: 500 });
  }
}

export async function GET() {
  try {
    const stations = await prisma.station.findMany({
      orderBy: { lastSeen: "desc" },
    });

    return NextResponse.json(stations);
  } catch (error) {
    console.error("Error fetching stations:", error);
    return NextResponse.json({ error: "Failed to fetch stations" }, { status: 500 });
  }
}
