// Order records in Firestore (collection "orders", document id = Razorpay order id) and the
// emails sent when a payment completes.
import { getDoc, updateDoc } from "./firestore.js";
import { money } from "./pricing.js";
import { esc } from "./util.js";

export const COLLECTION = "orders";

// Record a successful (captured) or authorised payment once, however many times we hear about it
// (Checkout's handler and Razorpay's webhooks can both arrive). Returns the order.
export async function recordPayment(env, orderId, payment) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const order = await getDoc(env, COLLECTION, orderId);
    if (!order) throw new Error(`order ${orderId} not found`);
    if (payment.amount !== order.total || payment.currency !== order.currency)
      throw new Error(`payment ${payment.id} amount ${payment.amount} ${payment.currency} doesn't match order ${orderId}`);
    const status = payment.status === "captured" ? "paid" : payment.status === "authorized" ? "authorized" : null;
    if (!status) return order;
    if (order.status === "paid" || order.status === status) return order;
    const change = {
      status, paymentId: payment.id, paymentMethod: payment.method || null,
      paymentEmail: payment.email || null, paymentContact: payment.contact || null,
      [status === "paid" ? "paidAt" : "authorizedAt"]: new Date(),
    };
    if (await updateDoc(env, COLLECTION, orderId, change, order._updateTime)) {
      const updated = { ...order, ...change };
      if (status === "paid") await sendPaidEmails(env, updated);
      return updated;
    }
    // someone else updated it first: read again
  }
  throw new Error(`order ${orderId}: too many concurrent updates`);
}

export async function recordFailure(env, orderId, payment) {
  const order = await getDoc(env, COLLECTION, orderId);
  if (!order || order.status === "paid" || order.status === "authorized") return;
  await updateDoc(env, COLLECTION, orderId, {
    status: "failed", paymentId: payment.id,
    failureReason: payment.error_description || payment.error_reason || "Payment failed", failedAt: new Date(),
  }, order._updateTime);
}

export function summaryLines(o) {
  const lines = [
    ["Order", o.receipt],
    ["Plan", `SceneSift ${o.planName}, ${o.years} year${o.years > 1 ? "s" : ""}`],
    ["Live cameras", `${o.liveCameras}${o.extraCameras ? ` (including ${o.extraCameras} extra)` : ""}`],
    ["Subtotal", money(o.subtotal, o.currency)],
  ];
  if (o.discount) lines.splice(3, 0, ["Multi-year discount", "−" + money(o.discount, o.currency)]);
  if (o.gst) lines.push(["GST 18%", money(o.gst, o.currency)]);
  lines.push(["Total paid", money(o.total, o.currency)]);
  return lines;
}

async function send(env, msg) {
  if (!env.RESEND_API_KEY) return console.error("orders: RESEND_API_KEY is not set; no email sent");
  const r = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
    body: JSON.stringify({ from: env.CONTACT_FROM || "SceneSift website <website@flugelsoft.com>", ...msg }),
  });
  if (!r.ok) console.error("orders: Resend", r.status, await r.text());
}

const table = (rows) =>
  `<table cellpadding="6" style="border-collapse:collapse;font:15px system-ui">${rows
    .map(([k, v]) => `<tr><td style="color:#555">${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table>`;

async function sendPaidEmails(env, o) {
  const c = o.customer || {};
  const lines = summaryLines(o);
  const buyer = [
    ...lines,
    ["Name", c.name], ["Organisation", c.organisation], ["Email", c.email], ["Phone", c.phone],
    ["Country", c.country], ["State", c.state], ["GSTIN", c.gstin], ["Billing address", c.address],
    ["Razorpay payment", o.paymentId], ["Method", o.paymentMethod],
  ].filter(([, v]) => v);
  try {
    await send(env, {
      to: [env.CONTACT_TO || "scenesift@flugelsoft.com"], reply_to: c.email,
      subject: `New SceneSift order ${o.receipt}: ${o.planName}, ${money(o.total, o.currency)}`,
      text: buyer.map(([k, v]) => `${k}: ${v}`).join("\n") + "\n\nIssue the licence file and mark the order in the admin dashboard.",
      html: `<p>A new order has been paid. Issue the licence file, then mark it as sent in the admin dashboard.</p>${table(buyer)}`,
    });
    await send(env, {
      to: [c.email], reply_to: env.CONTACT_TO || "scenesift@flugelsoft.com",
      subject: `Your SceneSift order ${o.receipt}`,
      text: `Hello ${c.name},\n\nThank you for buying SceneSift. We've received your payment.\n\n${lines.map(([k, v]) => `${k}: ${v}`).join("\n")}\n\nWe'll email your licence file within one working day. Download SceneSift from https://scenesift.flugelsoft.com/#download, then add the licence on its Licence page.\n\nFlugelsoft Labs`,
      html: `<p>Hello ${esc(c.name)},</p><p>Thank you for buying SceneSift. We've received your payment.</p>${table(lines)}<p>We'll email your licence file within one working day. <a href="https://scenesift.flugelsoft.com/#download">Download SceneSift</a>, then add the licence on its Licence page.</p><p>Flugelsoft Labs</p>`,
    });
  } catch (e) {
    console.error("orders: email failed", e);
  }
}
