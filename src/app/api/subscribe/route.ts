import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { verifyToken } from "@/lib/jwt";
import { initiatePaypackPayment } from "@/lib/payments";
import { Plan, BillingCycle } from "@prisma/client";

export async function POST(req: NextRequest) {
  try {
    const token = req.cookies.get("token")?.value;
    if (!token) {
      return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
    }

    const decoded = verifyToken(token) as any;
    if (!decoded || !decoded.userId) {
      return NextResponse.json({ error: "Invalid session" }, { status: 401 });
    }

    const { plan, billingCycle, phone } = await req.json();

    if (!plan || !billingCycle || !phone) {
      return NextResponse.json({ error: "Plan, billing cycle, and phone are required" }, { status: 400 });
    }

    // 1. Calculate amount based on plan and cycle
    const planPrices: Record<string, number> = {
      STARTER: 25000,
      GROWTH: 50000,
      PRO: 100000,
    };

    let amount = planPrices[plan as string];
    if (billingCycle === "QUARTERLY") {
      amount = amount * 3 * 0.9; // 10% discount
    }

    // 2. Initiate payment
    const payment = await initiatePaypackPayment(amount, phone, {
      userId: decoded.userId,
      plan,
      billingCycle,
    });

    // 3. Create or update subscription record (status pending)
    await prisma.subscription.upsert({
      where: { userId: decoded.userId },
      update: {
        plan: plan as Plan,
        billingCycle: billingCycle as BillingCycle,
        status: "INACTIVE", // Will become ACTIVE after successful payment callback
      },
      create: {
        userId: decoded.userId,
        plan: plan as Plan,
        billingCycle: billingCycle as BillingCycle,
        status: "INACTIVE",
      },
    });

    // In a real app, we'd wait for a webhook from Paypack.
    // For this demo/dev phase, we'll return the payment details.
    
    return NextResponse.json({
      message: "Subscription initiated",
      paymentUrl: payment.paymentUrl,
      transactionId: payment.transactionId,
    });
  } catch (error) {
    console.error("Subscription error:", error);
    return NextResponse.json({ error: "Internal server error" }, { status: 500 });
  }
}
