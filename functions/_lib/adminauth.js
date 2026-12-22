// Checks a Firebase Authentication ID token (from Google sign-in on /admin) and that its email
// is in ADMIN_EMAILS (comma-separated, set in Cloudflare so it isn't in the public code).
import { b64urlDecode } from "./util.js";
import { serviceAccount } from "./firestore.js";

const JWKS = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com";
let keys = { list: null, exp: 0 };

async function signingKeys(env) {
  if (keys.list && Date.now() < keys.exp) return keys.list;
  const r = await fetch(env.FIREBASE_JWKS_URL || JWKS);
  if (!r.ok) throw new Error(`JWKS ${r.status}`);
  const maxAge = Number((r.headers.get("cache-control") || "").match(/max-age=(\d+)/)?.[1] || 3600);
  keys = { list: (await r.json()).keys, exp: Date.now() + maxAge * 1000 };
  return keys.list;
}

export const adminEmails = (env) =>
  (env.ADMIN_EMAILS || "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);

// Returns the admin's email, or throws.
export async function requireAdmin(request, env) {
  const token = (request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  const parts = token.split(".");
  if (parts.length !== 3) throw new Error("Sign in first.");
  const dec = new TextDecoder();
  let header, claims;
  try {
    header = JSON.parse(dec.decode(b64urlDecode(parts[0])));
    claims = JSON.parse(dec.decode(b64urlDecode(parts[1])));
  } catch {
    throw new Error("Invalid sign-in. Sign in again.");
  }
  let project = env.FIREBASE_PROJECT_ID;
  if (!project) {
    try { project = serviceAccount(env).project_id; } catch (e) { const err = new Error("Server setup: " + e.message); err.status = 503; throw err; }
  }
  const jwk = (await signingKeys(env)).find((k) => k.kid === header.kid);
  if (header.alg !== "RS256" || !jwk) throw new Error("Unknown sign-in key.");
  const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64urlDecode(parts[2]),
    new TextEncoder().encode(`${parts[0]}.${parts[1]}`));
  const now = Date.now() / 1000;
  if (!ok) throw new Error("Invalid sign-in.");
  if (claims.aud !== project || claims.iss !== `https://securetoken.google.com/${project}`) throw new Error("Sign-in is for another project.");
  if (!(claims.exp > now) || claims.iat > now + 300) throw new Error("Sign-in expired. Sign in again.");
  const email = String(claims.email || "").toLowerCase();
  if (!claims.email_verified || !adminEmails(env).includes(email)) {
    const e = new Error("This account isn't an admin.");
    e.status = 403;
    throw e;
  }
  return email;
}
