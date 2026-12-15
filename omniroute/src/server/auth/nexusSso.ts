import crypto from "node:crypto";

export type NexusSsoAudience = "browser" | "service";

export interface NexusSsoPayload {
  sub: string;
  exp: number;
  aud: NexusSsoAudience;
}

/**
 * Verify a short-lived token minted by the NexusCore backend.
 * Token shape: base64url(JSON payload) + "." + hex(HMAC-SHA256(payloadPart)).
 * The shared secret signs both browser handoff tokens (aud=browser) and
 * service-to-service headers (aud=service); callers must state which one
 * they expect so a captured URL token cannot be replayed as a management key.
 */
export function verifyNexusSsoToken(
  token: string | null | undefined,
  secret: string | null | undefined,
  expectedAudience: NexusSsoAudience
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
    ) as { exp?: unknown; sub?: unknown; aud?: unknown };
    const exp = typeof payload.exp === "number" ? payload.exp : 0;
    const sub = typeof payload.sub === "string" ? payload.sub : "";
    const aud = payload.aud === "browser" || payload.aud === "service" ? payload.aud : null;
    if (!sub || !aud || aud !== expectedAudience || exp <= Math.floor(Date.now() / 1000)) {
      return null;
    }
    return { sub, exp, aud };
  } catch {
    return null;
  }
}

export function originNexusSsoHeader(): string {
  return "x-nexus-sso";
}

/**
 * Build the browser-facing origin for redirects. Behind a cloud proxy,
 * request.url can point at the container's internal bind address, so prefer
 * the configured public URL, then forwarded headers, then the request URL.
 */
export function publicNexusRedirectOrigin(args: {
  url: string;
  headers: { get(name: string): string | null };
  env?: Record<string, string | undefined>;
}): string {
  const env = args.env || process.env;
  const configured = (
    env.NEXUSROUTE_PUBLIC_URL ||
    env.OMNIROUTE_PUBLIC_URL ||
    env.NEXT_PUBLIC_BASE_URL ||
    ""
  )
    .split(",")[0]
    .trim()
    .replace(/\/+$/, "");
  if (configured) return configured;

  const forwardedProto = (args.headers.get("x-forwarded-proto") || "")
    .split(",")[0]
    .trim()
    .toLowerCase();
  const forwardedHost = (args.headers.get("x-forwarded-host") || "")
    .split(",")[0]
    .trim();
  const requestUrl = new URL(args.url);
  const scheme =
    forwardedProto === "https" || forwardedProto === "http"
      ? forwardedProto
      : requestUrl.protocol.replace(":", "");
  const host = forwardedHost || args.headers.get("host") || requestUrl.host;
  return `${scheme}://${host}`;
}
