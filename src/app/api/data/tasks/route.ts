import { NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";

export async function GET() {
  try {
    const tasks = await prisma.dataTask.findMany({
      where: {
        status: "ACTIVE",
      },
      include: {
        collections: true,
      },
      orderBy: {
        createdAt: "desc",
      },
    });

    return NextResponse.json(tasks);
  } catch (error) {
    console.error("Error fetching data tasks:", error);
    return NextResponse.json({ error: "Failed to fetch tasks" }, { status: 500 });
  }
}

export async function POST(req: Request) {
  try {
    const { title, description } = await req.json();

    const task = await prisma.dataTask.create({
      data: {
        title,
        description,
        status: "ACTIVE",
      },
    });

    return NextResponse.json(task);
  } catch (error) {
    console.error("Error creating data task:", error);
    return NextResponse.json({ error: "Failed to create task" }, { status: 500 });
  }
}
