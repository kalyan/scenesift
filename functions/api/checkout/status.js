// GET /api/checkout/status: whether online payment is set up, so the page can show Buy buttons.
import { json } from "../../_lib/util.js";

export function onRequestGet({ env }) {
  const enabled = Boolean(env.RAZORPAY_KEY_ID && env.RAZORPAY_KEY_SECRET && env.FIREBASE_SERVICE_ACCOUNT);
  return json({ enabled, testMode: enabled && env.RAZORPAY_KEY_ID.startsWith("rzp_test_") });
}
