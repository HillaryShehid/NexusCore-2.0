import crypto from "node:crypto";

export interface NexusSsoPayload {
  sub: string;
  exp: number;
}

/**
 * Verify a short-lived token minted by the NexusCore backend.
 * Token shape: base64url(JSON payload) + "." + hex(HMAC-SHA256(payloadPart)).
 * The same secret signs browser handoff tokens and service-to-service headers.
 */
export function verifyNexusSsoToken(
  token: string | null | undefined,
  secret: string | null | undefined
): NexusSsoPayload | null {
  const cleanedSecret = (secret || "").trim();
  const raw = (token || "").trim();
  if (!cleanedSecret || !raw) return null;
  const [payloadPart, signaturePart] = raw.split(".");
  if (!payloadPart || !signaturePart) return null;
  if (!/^[a-f0-9]+$/i.test(signaturePart)) return null;

  const expected = crypto.createHmac("sha256", cleanedSecret).update(payloadPart).digest();
  let provided: Buffer;
  try {
    provided = Buffer.from(signaturePart, "hex");
  } catch {
    return null;
  }
  if (provided.length !== expected.length) return null;
  if (!crypto.timingSafeEqual(provided, expected)) return null;

  try {
    const payload = JSON.parse(
      Buffer.from(payloadPart, "base64url").toString("utf8")
    ) as { exp?: unknown; sub?: unknown };
    const exp = typeof payload.exp === "number" ? payload.exp : 0;
    const sub = typeof payload.sub === "string" ? payload.sub : "";
    if (!sub || exp <= Math.floor(Date.now() / 1000)) return null;
    return { sub, exp };
  } catch {
    return null;
  }
}

export function originNexusSsoHeader(): string {
  return "x-nexus-sso";
}
