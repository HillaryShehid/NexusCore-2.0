import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import {
  publicNexusRedirectOrigin,
  verifyNexusSsoToken,
} from "../../../src/server/auth/nexusSso";

const SECRET = "unit-test-nexus-sso-secret";

function sign(payload: { sub: string; exp: number }, secret = SECRET): string {
  const part = Buffer.from(JSON.stringify(payload), "utf8").toString("base64url");
  const sig = crypto.createHmac("sha256", secret).update(part).digest("hex");
  return `${part}.${sig}`;
}

test("accepts a valid Nexus handoff token", () => {
  const token = sign({ sub: "nexus:owner", exp: Math.floor(Date.now() / 1000) + 120 });
  const payload = verifyNexusSsoToken(token, SECRET);
  assert.equal(payload?.sub, "nexus:owner");
});

test("rejects expired, tampered, and foreign-secret tokens", () => {
  const expired = sign({ sub: "nexus:owner", exp: Math.floor(Date.now() / 1000) - 5 });
  assert.equal(verifyNexusSsoToken(expired, SECRET), null);

  const valid = sign({ sub: "nexus:owner", exp: Math.floor(Date.now() / 1000) + 120 });
  assert.equal(verifyNexusSsoToken(`${valid.slice(0, -1)}0`, SECRET), null);

  const foreign = sign({ sub: "nexus:owner", exp: Math.floor(Date.now() / 1000) + 120 }, "other");
  assert.equal(verifyNexusSsoToken(foreign, SECRET), null);
});

test("rejects missing token or secret", () => {
  assert.equal(verifyNexusSsoToken("", SECRET), null);
  assert.equal(verifyNexusSsoToken("abc.def", SECRET), null);
  const token = sign({ sub: "nexus:owner", exp: Math.floor(Date.now() / 1000) + 120 });
  assert.equal(verifyNexusSsoToken(token, ""), null);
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
