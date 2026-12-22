// Minimal Razorpay REST client. Keys come from Cloudflare secrets:
//   RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET
import { hmacHex, safeEqual } from "./util.js";

const base = (env) => env.RAZORPAY_API_BASE || "https://api.razorpay.com"; // override only for local tests

async function call(env, method, path, body) {
  const r = await fetch(base(env) + path, {
    method,
    headers: {
      authorization: "Basic " + btoa(`${env.RAZORPAY_KEY_ID}:${env.RAZORPAY_KEY_SECRET}`),
      "content-type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`Razorpay ${method} ${path}: ${r.status} ${data?.error?.description || ""}`);
  return data;
}

export const createOrder = (env, o) => call(env, "POST", "/v1/orders", o);
export const getPayment = (env, id) => call(env, "GET", `/v1/payments/${encodeURIComponent(id)}`);

// Checkout's handler returns this signature: HMAC-SHA256(order_id + "|" + payment_id, key secret).
export async function checkoutSignatureOk(env, orderId, paymentId, signature) {
  return safeEqual(await hmacHex(env.RAZORPAY_KEY_SECRET, `${orderId}|${paymentId}`), signature);
}

// Webhooks are signed over the raw body with the webhook secret.
export async function webhookSignatureOk(env, rawBody, signature) {
  if (!env.RAZORPAY_WEBHOOK_SECRET) return false;
  return safeEqual(await hmacHex(env.RAZORPAY_WEBHOOK_SECRET, rawBody), signature);
}
