import { NextResponse, type NextRequest } from "next/server";
import {
  DASHBOARD_SESSION_COOKIE,
  getDashboardJwtSecret,
  mintDashboardSessionToken,
} from "@/shared/utils/dashboardSessionToken";
import { verifyNexusSsoToken } from "@/server/auth/nexusSso";

export const dynamic = "force-dynamic";

/**
 * NexusCore single sign-on handoff.
 *
 * NexusCore's backend verifies the owner's Nexus session, then redirects the
 * browser here with a short-lived HMAC token. This route checks that token
 * against NEXUS_OMNIROUTE_SSO_SECRET and mints the normal OmniRoute dashboard
 * session cookie. Without a valid Nexus token, the request falls back to the
 * regular OmniRoute login page.
 */
function safeNextPath(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//")) return "/dashboard";
  if (raw === "/" || raw.startsWith("/dashboard")) return raw;
  return "/dashboard";
}

export async function GET(request: NextRequest) {
  const secret = process.env.NEXUS_OMNIROUTE_SSO_SECRET?.trim();
  const jwtSecret = getDashboardJwtSecret();
  const token = request.nextUrl.searchParams.get("token") || "";
  const nextPath = safeNextPath(request.nextUrl.searchParams.get("next"));
  const payload = verifyNexusSsoToken(token, secret);

  if (!secret || !jwtSecret || !payload) {
    return NextResponse.redirect(new URL("/login?error=nexus_sso", request.url));
  }

  const session = await mintDashboardSessionToken(jwtSecret);
  const forwardedProto = (request.headers.get("x-forwarded-proto") || "")
    .split(",")[0]
    .trim()
    .toLowerCase();
  const secure =
    process.env.AUTH_COOKIE_SECURE === "true" ||
    forwardedProto === "https" ||
    request.nextUrl.protocol === "https:";

  const response = NextResponse.redirect(new URL(nextPath, request.url));
  response.cookies.set(DASHBOARD_SESSION_COOKIE, session, {
    httpOnly: true,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 30,
  });
  return response;
}
