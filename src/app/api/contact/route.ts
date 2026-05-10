import { NextResponse } from "next/server";

export async function POST(req: Request) {
  try {
    const { name, phone, businessName, message } = await req.json();
    
    // In a real app, you would send an email or save to DB
    console.log("New Contact Form Submission:", { name, phone, businessName, message });

    return NextResponse.json({ message: "Message sent successfully" });
  } catch (error) {
    return NextResponse.json({ error: "Internal error" }, { status: 500 });
  }
}
