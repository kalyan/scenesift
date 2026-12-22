// GET /api/checkout/status: whether online payment is set up, so the page can show Buy buttons.
// Also says what's wrong (without revealing any key) so setup problems are easy to spot.
import { json } from "../../_lib/util.js";
import { serviceAccount } from "../../_lib/firestore.js";

export function onRequestGet({ env }) {
  const problems = [];
  if (!env.RAZORPAY_KEY_ID) problems.push("RAZORPAY_KEY_ID is not set");
  else if (!/^rzp_(test|live)_/.test(env.RAZORPAY_KEY_ID)) problems.push("RAZORPAY_KEY_ID should start with rzp_test_ or rzp_live_");
  if (!env.RAZORPAY_KEY_SECRET) problems.push("RAZORPAY_KEY_SECRET is not set");
  if (!env.RAZORPAY_WEBHOOK_SECRET) problems.push("RAZORPAY_WEBHOOK_SECRET is not set (payments work, but closed tabs won't be recorded)");
  if (!env.ADMIN_EMAILS) problems.push("ADMIN_EMAILS is not set (no one can open /admin)");
  let firebase = false;
  if (!env.FIREBASE_SERVICE_ACCOUNT) problems.push("FIREBASE_SERVICE_ACCOUNT is not set");
  else {
    try { serviceAccount(env); firebase = true; } catch (e) { problems.push(e.message); }
  }
  const enabled = Boolean(env.RAZORPAY_KEY_ID && env.RAZORPAY_KEY_SECRET && firebase && /^rzp_(test|live)_/.test(env.RAZORPAY_KEY_ID));
  return json({ enabled, testMode: enabled && env.RAZORPAY_KEY_ID.startsWith("rzp_test_"), problems });
}
