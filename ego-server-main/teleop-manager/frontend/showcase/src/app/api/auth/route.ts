import { authenticateCode } from "@/lib/api";

export async function POST(request: Request) {
  try {
    const { code } = await request.json();
    const result = await authenticateCode(code);

    const response = Response.json({
      ok: true,
      customer: result.customer_name,
      token: result.token,
    });
    response.headers.set(
      "Set-Cookie",
      `access_token=${result.token}; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=${result.expires_in}`
    );

    return response;
  } catch (err) {
    const message = err instanceof Error ? err.message : "Internal server error";
    const status = message.includes("Invalid") ? 401 : 500;
    return Response.json({ error: message }, { status });
  }
}
