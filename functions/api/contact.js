// Cloudflare Pages Function: POST /api/contact
// Sends the website's contact form to the SceneSift inbox through Resend.
//
// Set these in Cloudflare Pages → Settings → Variables and Secrets (Production and Preview):
//   RESEND_API_KEY  (secret)  the Resend API key; never commit it
//   CONTACT_TO      optional  defaults to scenesift@flugelsoft.com
//   CONTACT_FROM    optional  a sender on a domain verified in Resend,
//                             defaults to "SceneSift website <website@flugelsoft.com>"

const LIMITS = { name: 100, email: 200, organisation: 150, interest: 40, phone: 40, message: 5000 };
const INTERESTS = ["30-day trial", "Pricing and licences", "Reseller or partner", "Support", "Something else"];
const EMAIL_RE = /^[^\s@<>()",;:]+@[^\s@<>()",;:]+\.[a-z]{2,}$/i;

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });

const esc = (s) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// Strip line breaks from single-line fields so they can't alter email headers.
const oneLine = (s) => s.replace(/[\r\n\t]+/g, " ").trim();

export async function onRequestPost({ request, env }) {
  let data;
  try {
    const type = request.headers.get("content-type") || "";
    if (type.includes("application/json")) data = await request.json();
    else data = Object.fromEntries(await request.formData());
  } catch {
    return json({ ok: false, error: "We couldn't read the form. Please try again." }, 400);
  }

  const field = (k) => (typeof data[k] === "string" ? data[k] : "");

  // Spam checks: a hidden field people never see, and a form filled in under 3 seconds.
  // Bots get a normal-looking success so they don't retry.
  if (field("website")) return json({ ok: true });
  const started = Number(field("started"));
  if (started && Date.now() - started < 3000) return json({ ok: true });

  const f = {
    name: oneLine(field("name")),
    email: oneLine(field("email")),
    organisation: oneLine(field("organisation")),
    phone: oneLine(field("phone")),
    interest: oneLine(field("interest")),
    message: field("message").trim(),
  };

  const errors = {};
  if (!f.name) errors.name = "Please enter your name.";
  if (!EMAIL_RE.test(f.email)) errors.email = "Please enter a valid email address.";
  if (f.message.length < 10) errors.message = "Please write a little more about what you need.";
  for (const [k, max] of Object.entries(LIMITS)) {
    if (f[k].length > max) errors[k] = `Please keep this under ${max} characters.`;
  }
  if (f.interest && !INTERESTS.includes(f.interest)) f.interest = "Something else";
  if (Object.keys(errors).length) {
    return json({ ok: false, error: "Please check the highlighted fields.", fields: errors }, 422);
  }

  if (!env.RESEND_API_KEY) {
    console.error("contact: RESEND_API_KEY is not set");
    return json({ ok: false, error: "The form isn't set up yet. Please message us on WhatsApp instead." }, 503);
  }

  const to = env.CONTACT_TO || "scenesift@flugelsoft.com";
  const from = env.CONTACT_FROM || "SceneSift website <website@flugelsoft.com>";
  const topic = f.interest || "General enquiry";
  const rows = [
    ["Name", f.name],
    ["Email", f.email],
    ["Organisation", f.organisation],
    ["Phone / WhatsApp", f.phone],
    ["Interested in", topic],
  ].filter(([, v]) => v);

  const text =
    rows.map(([k, v]) => `${k}: ${v}`).join("\n") +
    `\n\nMessage:\n${f.message}\n\n— Sent from the contact form on scenesift.flugelsoft.com`;
  const html =
    `<table cellpadding="6" style="font:15px/1.5 system-ui,sans-serif;border-collapse:collapse">` +
    rows.map(([k, v]) => `<tr><td style="color:#666">${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`).join("") +
    `</table><p style="font:15px/1.6 system-ui,sans-serif;white-space:pre-wrap">${esc(f.message)}</p>` +
    `<p style="font:13px system-ui,sans-serif;color:#888">Sent from the contact form on scenesift.flugelsoft.com. Reply to answer ${esc(f.name)} directly.</p>`;

  const res = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      from,
      to: [to],
      reply_to: f.email,
      subject: `SceneSift enquiry: ${topic} from ${f.name}`.slice(0, 180),
      text,
      html,
    }),
  });

  if (!res.ok) {
    console.error("contact: Resend returned", res.status, await res.text());
    return json({ ok: false, error: "Sorry, your message didn't send. Please try again or message us on WhatsApp." }, 502);
  }
  return json({ ok: true });
}

export function onRequest() {
  return json({ ok: false, error: "Use POST to send the contact form." }, 405);
}
