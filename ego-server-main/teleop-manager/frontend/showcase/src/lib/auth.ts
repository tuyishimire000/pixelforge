import { jwtVerify } from "jose";

/**
 * Verify a showcase JWT and return the payload.
 * Tokens are minted by the backend — we only verify here.
 */
export async function verifyToken(
  token: string
): Promise<{ customer: string; sub: string }> {
  const secret = new TextEncoder().encode(process.env.JWT_SECRET);
  const { payload } = await jwtVerify(token, secret);
  return {
    customer: (payload.name as string) ?? (payload.customer as string) ?? "Customer",
    sub: payload.sub as string,
  };
}
