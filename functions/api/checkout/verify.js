// POST /api/checkout/verify: called by the page after Razorpay Checkout succeeds.
import { checkoutSignatureOk, getPayment } from "../../_lib/razorpay.js";
import { recordPayment } from "../../_lib/orders.js";
import { json } from "../../_lib/util.js";

export async function onRequestPost({ request, env }) {
  let d;
  try { d = await request.json(); } catch { return json({ ok: false, error: "Bad request." }, 400); }
  const { razorpay_order_id: orderId, razorpay_payment_id: paymentId, razorpay_signature: sig } = d || {};
  if (![orderId, paymentId, sig].every((x) => typeof x === "string" && x.length < 100))
    return json({ ok: false, error: "Bad request." }, 400);
  if (!(await checkoutSignatureOk(env, orderId, paymentId, sig)))
    return json({ ok: false, error: "We couldn't confirm this payment. If money left your account, contact us with your payment ID." }, 400);
  try {
    const payment = await getPayment(env, paymentId);
    if (payment.order_id !== orderId) return json({ ok: false, error: "Payment and order don't match." }, 400);
    const o = await recordPayment(env, orderId, payment);
    return json({ ok: true, status: o.status, receipt: o.receipt, email: o.customer?.email });
  } catch (e) {
    console.error("verify:", e);
    // The webhook will still record the payment.
    return json({ ok: true, status: "pending", note: "Payment received; we're still confirming it." });
  }
}

export const onRequest = () => json({ ok: false, error: "Use POST." }, 405);
