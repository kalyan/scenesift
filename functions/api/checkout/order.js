// POST /api/checkout/order: price the basket on the server, create a Razorpay order and store it.
import { quote } from "../../_lib/pricing.js";
import { createOrder } from "../../_lib/razorpay.js";
import { createDoc, serviceAccount } from "../../_lib/firestore.js";
import { COLLECTION } from "../../_lib/orders.js";
import { json, oneLine } from "../../_lib/util.js";

const EMAIL_RE = /^[^\s@<>()",;:]+@[^\s@<>()",;:]+\.[a-z]{2,}$/i;
const GSTIN_RE = /^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$/;
const LIMITS = { name: 100, email: 200, organisation: 150, phone: 40, address: 400, state: 60, gstin: 15 };

export async function onRequestPost({ request, env }) {
  let d;
  try { d = await request.json(); } catch { return json({ ok: false, error: "We couldn't read the order. Please try again." }, 400); }
  if (oneLine(d.website)) return json({ ok: false, error: "Please try again." }, 400); // hidden spam field

  const c = {
    name: oneLine(d.name), email: oneLine(d.email).toLowerCase(), organisation: oneLine(d.organisation),
    phone: oneLine(d.phone), country: oneLine(d.country).toUpperCase(), state: oneLine(d.state),
    gstin: oneLine(d.gstin).toUpperCase(), address: oneLine(d.address),
  };
  if (c.country !== "IN") { c.state = ""; c.gstin = ""; } // GST details only apply to buyers in India
  const errors = {};
  if (!c.name) errors.name = "Please enter your name.";
  if (!EMAIL_RE.test(c.email)) errors.email = "Please enter a valid email address.";
  if (!/^[A-Z]{2}$/.test(c.country)) errors.country = "Please choose your country.";
  if (!c.address) errors.address = "Please enter your billing address.";
  if (c.country === "IN" && !c.state) errors.state = "Please choose your state.";
  if (c.gstin && !GSTIN_RE.test(c.gstin)) errors.gstin = "That doesn't look like a GSTIN (15 characters).";
  for (const [k, max] of Object.entries(LIMITS)) if (c[k].length > max) errors[k] = `Please keep this under ${max} characters.`;

  let q;
  try {
    q = quote({ plan: d.plan, years: d.years, extraCameras: d.extraCameras, currency: d.currency, country: c.country });
  } catch (e) {
    errors.plan = e.message;
  }
  if (Object.keys(errors).length) return json({ ok: false, error: "Please check the highlighted fields.", fields: errors }, 422);

  let setupOk = Boolean(env.RAZORPAY_KEY_ID && env.RAZORPAY_KEY_SECRET);
  try { serviceAccount(env); } catch (e) { setupOk = false; console.error("checkout:", e.message); }
  if (!setupOk) {
    console.error("checkout: Razorpay or Firebase secrets are not set up");
    return json({ ok: false, error: "Online payment isn't switched on yet. Please message us on WhatsApp to buy." }, 503);
  }

  const day = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  const rand = [...crypto.getRandomValues(new Uint8Array(4))].map((b) => "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"[b % 32]).join("");
  const receipt = `SS-${day}-${rand}`;
  try {
    const rz = await createOrder(env, {
      amount: q.total, currency: q.currency, receipt,
      notes: { plan: q.planName, years: String(q.years), extra_cameras: String(q.extraCameras), email: c.email },
    });
    await createDoc(env, COLLECTION, rz.id, {
      receipt, status: "created", ...q, customer: c, testMode: env.RAZORPAY_KEY_ID.startsWith("rzp_test_"),
      fulfilment: "pending", createdAt: new Date(),
    });
    return json({
      ok: true, keyId: env.RAZORPAY_KEY_ID, orderId: rz.id, amount: q.total, currency: q.currency, receipt,
      description: `${q.planName}, ${q.years} year${q.years > 1 ? "s" : ""}`, quote: q,
      prefill: { name: c.name, email: c.email, contact: c.phone },
    });
  } catch (e) {
    console.error("checkout: order failed", e);
    return json({ ok: false, error: "We couldn't start the payment. Please try again, or message us on WhatsApp." }, 502);
  }
}

export const onRequest = () => json({ ok: false, error: "Use POST." }, 405);
