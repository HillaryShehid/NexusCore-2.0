import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import {
  publicNexusRedirectOrigin,
  verifyNexusSsoToken,
} from "../../../src/server/auth/nexusSso";

const SECRET = "unit-test-nexus-sso-secret";

type TokenPayload = { sub: string; exp: number; aud?: "browser" | "service" };

function sign(payload: TokenPayload, secret = SECRET): string {
  const part = Buffer.from(JSON.stringify(payload), "utf8").toString("base64url");
  const sig = crypto.createHmac("sha256", secret).update(part).digest("hex");
  return `${part}.${sig}`;
}

function futurePayload(aud?: "browser" | "service"): TokenPayload {
  return {
    sub: "nexus:owner",
    exp: Math.floor(Date.now() / 1000) + 120,
    ...(aud ? { aud } : {}),
  };
}

test("accepts a valid Nexus handoff token for its own audience", () => {
  const browserToken = sign(futurePayload("browser"));
  const browser = verifyNexusSsoToken(browserToken, SECRET, "browser");
  assert.equal(browser?.sub, "nexus:owner");
  assert.equal(browser?.aud, "browser");

  const serviceToken = sign(futurePayload("service"));
  const service = verifyNexusSsoToken(serviceToken, SECRET, "service");
  assert.equal(service?.sub, "nexus:owner");
  assert.equal(service?.aud, "service");
});

test("rejects browser tokens replayed as service credentials and tokens without an audience", () => {
  const browserToken = sign(futurePayload("browser"));
  assert.equal(verifyNexusSsoToken(browserToken, SECRET, "service"), null);

  const serviceToken = sign(futurePayload("service"));
  assert.equal(verifyNexusSsoToken(serviceToken, SECRET, "browser"), null);

  const legacy = sign(futurePayload(undefined));
  assert.equal(verifyNexusSsoToken(legacy, SECRET, "browser"), null);
  assert.equal(verifyNexusSsoToken(legacy, SECRET, "service"), null);
});

test("rejects expired, tampered, and foreign-secret tokens", () => {
  const expired = sign({ sub: "nexus:owner", exp: Math.floor(Date.now() / 1000) - 5, aud: "browser" });
  assert.equal(verifyNexusSsoToken(expired, SECRET, "browser"), null);

  const valid = sign(futurePayload("browser"));
  assert.equal(verifyNexusSsoToken(`${valid.slice(0, -1)}0`, SECRET, "browser"), null);

  const foreign = sign(futurePayload("browser"), "other");
  assert.equal(verifyNexusSsoToken(foreign, SECRET, "browser"), null);
});

test("rejects missing token or secret", () => {
  assert.equal(verifyNexusSsoToken("", SECRET, "browser"), null);
  assert.equal(verifyNexusSsoToken("abc.def", SECRET, "browser"), null);
  const token = sign(futurePayload("browser"));
  assert.equal(verifyNexusSsoToken(token, "", "browser"), null);
});

test("builds redirect origin from forwarded headers instead of the internal bind address", () => {
  const headers = new Headers({
    host: "0.0.0.0:10000",
    "x-forwarded-host": "nexus-route.onrender.com",
    "x-forwarded-proto": "https",
  });
  const origin = publicNexusRedirectOrigin({
    url: "http://0.0.0.0:10000/api/auth/nexus-exchange?token=bad",
    headers,
    env: {},
  });
  assert.equal(origin, "https://nexus-route.onrender.com");
});

test("prefers an explicit public URL for redirect origin", () => {
  const headers = new Headers({ host: "0.0.0.0:10000" });
  const origin = publicNexusRedirectOrigin({
    url: "http://0.0.0.0:10000/api/auth/nexus-exchange",
    headers,
    env: { OMNIROUTE_PUBLIC_URL: "https://nexus-route.onrender.com/" },
  });
  assert.equal(origin, "https://nexus-route.onrender.com");
});
