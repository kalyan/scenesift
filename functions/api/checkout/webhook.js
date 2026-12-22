// POST /api/checkout/webhook: Razorpay webhooks (payment.captured, payment.authorized,
// order.paid, payment.failed). Records payments even if the buyer closes the page.
import { webhookSignatureOk } from "../../_lib/razorpay.js";
import { recordPayment, recordFailure } from "../../_lib/orders.js";
import { json } from "../../_lib/util.js";

export async function onRequestPost({ request, env }) {
  const raw = await request.text();
  if (!(await webhookSignatureOk(env, raw, request.headers.get("x-razorpay-signature") || "")))
    return json({ ok: false }, 400);
  let ev;
  try { ev = JSON.parse(raw); } catch { return json({ ok: false }, 400); }
  const p = ev?.payload?.payment?.entity;
  if (!p?.order_id) return json({ ok: true, ignored: ev?.event });
  try {
    if (["payment.captured", "payment.authorized", "order.paid"].includes(ev.event)) await recordPayment(env, p.order_id, p);
    else if (ev.event === "payment.failed") await recordFailure(env, p.order_id, p);
    return json({ ok: true });
  } catch (e) {
    console.error("webhook:", ev.event, e);
    // An order we don't know (another site on the same Razorpay account) isn't worth retrying.
    if (/not found/.test(e.message)) return json({ ok: true, ignored: "unknown order" });
    return json({ ok: false }, 500); // Razorpay retries
  }
}

export const onRequest = () => json({ ok: false, error: "Use POST." }, 405);
