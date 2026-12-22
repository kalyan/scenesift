// Firestore over REST, signed in as a Google service account (Workers can't run firebase-admin).
// Secret: FIREBASE_SERVICE_ACCOUNT = the whole service-account JSON key file's contents.
import { b64url, b64urlText } from "./util.js";

const TOKEN_URL = "https://oauth2.googleapis.com/token";
const api = (env) => env.FIRESTORE_API_BASE || "https://firestore.googleapis.com"; // override only for local tests

let cached = { token: null, exp: 0 };

export function serviceAccount(env) {
  if (!env.FIREBASE_SERVICE_ACCOUNT) throw new Error("FIREBASE_SERVICE_ACCOUNT is not set");
  let sa = env.FIREBASE_SERVICE_ACCOUNT;
  if (typeof sa === "string") {
    try {
      sa = JSON.parse(sa.trim());
    } catch {
      throw new Error("FIREBASE_SERVICE_ACCOUNT must be the whole service-account JSON file, starting with { and ending with }");
    }
  }
  if (!sa || !sa.project_id || !sa.client_email || !sa.private_key)
    throw new Error("FIREBASE_SERVICE_ACCOUNT is missing project_id, client_email or private_key: paste the whole JSON file");
  return sa;
}

async function accessToken(env) {
  if (cached.token && Date.now() < cached.exp - 60_000) return cached.token;
  const sa = serviceAccount(env);
  const now = Math.floor(Date.now() / 1000);
  const tokenUrl = env.GOOGLE_TOKEN_URL || TOKEN_URL;
  const unsigned = b64urlText(JSON.stringify({ alg: "RS256", typ: "JWT" })) + "." +
    b64urlText(JSON.stringify({
      iss: sa.client_email, sub: sa.client_email, aud: TOKEN_URL,
      scope: "https://www.googleapis.com/auth/datastore", iat: now, exp: now + 3600,
    }));
  const pem = sa.private_key.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
  const der = Uint8Array.from(atob(pem), (c) => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("pkcs8", der, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(unsigned));
  const r = await fetch(tokenUrl, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer", assertion: `${unsigned}.${b64url(sig)}` }),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || !data.access_token) throw new Error(`Google token: ${r.status} ${data.error_description || data.error || ""}`);
  cached = { token: data.access_token, exp: Date.now() + (data.expires_in || 3600) * 1000 };
  return cached.token;
}

// --- value encoding -----------------------------------------------------------
export function encode(v) {
  if (v === null || v === undefined) return { nullValue: null };
  if (v instanceof Date) return { timestampValue: v.toISOString() };
  if (typeof v === "boolean") return { booleanValue: v };
  if (typeof v === "number") return Number.isInteger(v) ? { integerValue: String(v) } : { doubleValue: v };
  if (typeof v === "string") return { stringValue: v };
  if (Array.isArray(v)) return { arrayValue: { values: v.map(encode) } };
  return { mapValue: { fields: fields(v) } };
}
const fields = (o) => Object.fromEntries(Object.entries(o).filter(([, x]) => x !== undefined).map(([k, x]) => [k, encode(x)]));

export function decode(v) {
  if (!v) return null;
  if ("nullValue" in v) return null;
  if ("booleanValue" in v) return v.booleanValue;
  if ("integerValue" in v) return Number(v.integerValue);
  if ("doubleValue" in v) return v.doubleValue;
  if ("stringValue" in v) return v.stringValue;
  if ("timestampValue" in v) return v.timestampValue;
  if ("arrayValue" in v) return (v.arrayValue.values || []).map(decode);
  if ("mapValue" in v) return decodeFields(v.mapValue.fields || {});
  return null;
}
const decodeFields = (f) => Object.fromEntries(Object.entries(f).map(([k, x]) => [k, decode(x)]));

// --- documents ------------------------------------------------------------------
const docsUrl = (env) => `${api(env)}/v1/projects/${serviceAccount(env).project_id}/databases/(default)/documents`;

async function call(env, method, url, body) {
  const r = await fetch(url, {
    method,
    headers: { authorization: `Bearer ${await accessToken(env)}`, "content-type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (r.status === 404 && method === "GET") return null;
  if (!r.ok) throw new Error(`Firestore ${method}: ${r.status} ${data?.error?.message || ""}`);
  return data;
}

const enc = encodeURIComponent;

// Create a document; fails if it already exists.
export async function createDoc(env, collection, id, data) {
  return call(env, "POST", `${docsUrl(env)}/${collection}?documentId=${enc(id)}`, { fields: fields(data) });
}

// Change only the given top-level fields of an existing document. With updateTime, the write
// fails (returns false) if someone else changed the document since it was read.
export async function updateDoc(env, collection, id, data, updateTime) {
  const mask = Object.keys(data).map((k) => `updateMask.fieldPaths=${enc(k)}`).join("&");
  const pre = updateTime ? `currentDocument.updateTime=${enc(updateTime)}` : "currentDocument.exists=true";
  try {
    await call(env, "PATCH", `${docsUrl(env)}/${collection}/${enc(id)}?${mask}&${pre}`, { fields: fields(data) });
    return true;
  } catch (e) {
    if (updateTime && /FAILED_PRECONDITION|: (400|409) /.test(e.message)) return false;
    throw e;
  }
}

export async function getDoc(env, collection, id) {
  const d = await call(env, "GET", `${docsUrl(env)}/${collection}/${enc(id)}`);
  return d ? { id, ...decodeFields(d.fields || {}), _updateTime: d.updateTime } : null;
}

export async function listDocs(env, collection, orderBy, limit = 500) {
  const rows = await call(env, "POST", `${docsUrl(env)}:runQuery`, {
    structuredQuery: { from: [{ collectionId: collection }], orderBy: [{ field: { fieldPath: orderBy }, direction: "DESCENDING" }], limit },
  });
  return rows.filter((r) => r.document).map((r) => ({ id: r.document.name.split("/").pop(), ...decodeFields(r.document.fields || {}) }));
}
