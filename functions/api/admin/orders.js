// GET  /api/admin/orders           list orders, newest first (admins only)
// POST /api/admin/orders           {id, fulfilment, licenceId, adminNote}: record what was done
import { requireAdmin } from "../../_lib/adminauth.js";
import { listDocs, getDoc, updateDoc } from "../../_lib/firestore.js";
import { COLLECTION } from "../../_lib/orders.js";
import { json, oneLine } from "../../_lib/util.js";

const FULFILMENT = ["pending", "licence_sent", "refunded", "cancelled"];

async function guard(request, env) {
  try {
    return { email: await requireAdmin(request, env) };
  } catch (e) {
    return { res: json({ ok: false, error: e.message }, e.status || 401) };
  }
}

export async function onRequestGet({ request, env }) {
  const g = await guard(request, env);
  if (g.res) return g.res;
  try {
    const orders = (await listDocs(env, COLLECTION, "createdAt", 1000)).map(({ _updateTime, ...o }) => o);
    return json({ ok: true, admin: g.email, orders });
  } catch (e) {
    console.error("admin list:", e);
    return json({ ok: false, error: "Couldn't read orders from Firebase." }, 502);
  }
}

export async function onRequestPost({ request, env }) {
  const g = await guard(request, env);
  if (g.res) return g.res;
  let d;
  try { d = await request.json(); } catch { return json({ ok: false, error: "Bad request." }, 400); }
  const id = oneLine(d.id);
  if (!id || !FULFILMENT.includes(d.fulfilment)) return json({ ok: false, error: "Bad request." }, 400);
  if (!(await getDoc(env, COLLECTION, id))) return json({ ok: false, error: "No such order." }, 404);
  const change = {
    fulfilment: d.fulfilment, licenceId: oneLine(d.licenceId).slice(0, 80),
    adminNote: String(d.adminNote || "").trim().slice(0, 2000), updatedBy: g.email, fulfilmentAt: new Date(),
  };
  await updateDoc(env, COLLECTION, id, change);
  return json({ ok: true, order: { id, ...change } });
}
