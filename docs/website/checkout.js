// SceneSift website checkout: a dialog that prices the order, then hands over to Razorpay.
// Prices here are for display only; /api/checkout/order recalculates them on the server
// (functions/_lib/pricing.js), and that amount is what Razorpay charges.
(() => {
  const CUR = {
    INR: { plans: { starter: 9999, professional: 32999 }, camera: 1499, sym: "₹" },
    USD: { plans: { starter: 249, professional: 799 }, camera: 40, sym: "$" },
    GBP: { plans: { starter: 199, professional: 629 }, camera: 32, sym: "£" },
    EUR: { plans: { starter: 229, professional: 749 }, camera: 37, sym: "€" },
  };
  const NAMES = { starter: "Starter", professional: "Professional" };
  const BASE_CAMS = { starter: 4, professional: 16 };
  const DISC = { 1: 0, 2: 0.1, 3: 0.15 };
  const COUNTRIES = "AF AX AL DZ AS AD AO AI AQ AG AR AM AW AU AT AZ BS BH BD BB BY BE BZ BJ BM BT BO BQ BA BW BV BR IO BN BG BF BI CV KH CM CA KY CF TD CL CN CX CC CO KM CG CD CK CR CI HR CU CW CY CZ DK DJ DM DO EC EG SV GQ ER EE SZ ET FK FO FJ FI FR GF PF TF GA GM GE DE GH GI GR GL GD GP GU GT GG GN GW GY HT HM VA HN HK HU IS IN ID IR IQ IE IM IL IT JM JP JE JO KZ KE KI KP KR KW KG LA LV LB LS LR LY LI LT LU MO MG MW MY MV ML MT MH MQ MR MU YT MX FM MD MC MN ME MS MA MZ MM NA NR NP NL NC NZ NI NE NG NU NF MK MP NO OM PK PW PS PA PG PY PE PH PN PL PT PR QA RE RO RU RW BL SH KN LC MF PM VC WS SM ST SA SN RS SC SL SG SX SK SI SB SO ZA GS SS ES LK SD SR SJ SE CH SY TW TJ TZ TH TL TG TK TO TT TN TR TM TC TV UG UA AE GB US UM UY UZ VU VE VN VG VI WF EH YE ZM ZW".split(" ");
  const STATES = ["Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"];

  const dlg = document.getElementById("buy");
  if (!dlg) return;
  // Show Buy buttons only when online payment is set up; otherwise the quote links stay.
  fetch("/api/checkout/status").then((r) => r.json()).then((st) => {
    if (!st.enabled) return;
    document.documentElement.classList.add("pay-on");
    dlg.querySelector(".testmode").hidden = !st.testMode;
  }).catch(() => {});
  const form = dlg.querySelector("form");
  const $ = (n) => form.elements[n];
  const status = dlg.querySelector(".status");
  const payBtn = dlg.querySelector("button[type=submit]");
  const sumEl = dlg.querySelector(".sum-lines");

  let dn;
  try { dn = new Intl.DisplayNames(["en"], { type: "region" }); } catch { dn = { of: (c) => c }; }
  const opts = COUNTRIES.map((c) => [c, dn.of(c) || c]).sort((a, b) => a[1].localeCompare(b[1]));
  $("country").innerHTML = '<option value="">Choose…</option>' + opts.map(([c, n]) => `<option value="${c}">${n}</option>`).join("");
  $("state").innerHTML = '<option value="">Choose…</option>' + STATES.map((s) => `<option>${s}</option>`).join("");

  const fmt = (cur, v) => CUR[cur].sym + v.toLocaleString(cur === "INR" ? "en-IN" : "en-GB", { minimumFractionDigits: Number.isInteger(v) ? 0 : 2, maximumFractionDigits: 2 });

  function quote() {
    const plan = form.querySelector("[name=plan]:checked").value;
    const years = Number($("years").value);
    const extra = Math.max(0, Math.min(32, Math.floor(Number($("extraCameras").value) || 0)));
    const cur = $("currency").value;
    const india = $("country").value === "IN";
    const c = CUR[cur];
    const list = Math.round((c.plans[plan] + c.camera * extra) * years * 100);
    const disc = Math.round(list * DISC[years]);
    const sub = list - disc;
    const gst = india ? Math.round(sub * 0.18) : 0;
    return { plan, years, extra, cur, india, list, disc, sub, gst, total: sub + gst };
  }

  function draw() {
    const india = $("country").value === "IN";
    dlg.querySelector(".in-only").hidden = !india;
    $("state").required = india;
    for (const o of $("currency").options) o.disabled = india && o.value !== "INR";
    if (india) $("currency").value = "INR";
    dlg.querySelector(".cur-note").hidden = !india;
    const q = quote();
    const m = (v) => fmt(q.cur, v / 100);
    const rows = [[`SceneSift ${NAMES[q.plan]}, ${q.years} year${q.years > 1 ? "s" : ""}`, m(q.list)]];
    rows[0][0] += ` · ${BASE_CAMS[q.plan] + q.extra} live cameras`;
    if (q.disc) rows.push([`Multi-year discount (${DISC[q.years] * 100}%)`, "−" + m(q.disc)]);
    if (q.india) rows.push(["GST 18%", m(q.gst)]);
    else if ($("country").value) rows.push(["GST", "Not charged outside India"]);
    sumEl.innerHTML = rows.map(([a, b]) => `<div><span>${a}</span><b>${b}</b></div>`).join("") +
      `<div class="tot"><span>Total</span><b>${m(q.total)}</b></div>`;
    payBtn.textContent = `Pay ${m(q.total)}`;
  }

  function setErrors(fields = {}) {
    form.querySelectorAll("em[data-for]").forEach((em) => {
      const msg = fields[em.dataset.for] || "";
      em.textContent = msg;
      const input = $(em.dataset.for);
      if (input && input.setAttribute) msg ? input.setAttribute("aria-invalid", "true") : input.removeAttribute("aria-invalid");
    });
    const first = Object.keys(fields).map((k) => $(k)).find((el) => el && el.focus);
    if (first) first.focus();
  }

  function say(msg, kind = "") { status.textContent = msg; status.className = "status " + kind; }

  let rzpLoaded;
  const loadRzp = () => rzpLoaded ||= new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = ok;
    s.onerror = () => { rzpLoaded = null; fail(new Error("Razorpay didn't load")); };
    document.head.appendChild(s);
  });

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-buy]");
    if (!b) return;
    e.preventDefault();
    form.querySelector(`[name=plan][value=${b.dataset.buy}]`).checked = true;
    let cur = "USD";
    try { cur = localStorage.getItem("ss-cur") || "USD"; } catch {}
    if (CUR[cur] && $("country").value !== "IN") $("currency").value = cur;
    dlg.querySelector(".done").hidden = true;
    form.hidden = false;
    say("");
    setErrors();
    draw();
    dlg.showModal();
  });
  dlg.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => dlg.close()));
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  form.addEventListener("input", draw);
  form.addEventListener("change", draw);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    setErrors();
    const need = { name: "Please enter your name.", email: "Please enter a valid email address.", country: "Please choose your country.", address: "Please enter your billing address." };
    const errs = {};
    for (const [k, msg] of Object.entries(need)) if (!$(k).value.trim() || (k === "email" && !$(k).checkValidity())) errs[k] = msg;
    if ($("country").value === "IN" && !$("state").value) errs.state = "Please choose your state.";
    if (Object.keys(errs).length) { say("Please check the highlighted fields.", "err"); return setErrors(errs); }

    const q = quote();
    const body = {
      plan: q.plan, years: q.years, extraCameras: q.extra, currency: q.cur,
      ...Object.fromEntries(["name", "email", "organisation", "phone", "country", "state", "gstin", "address", "website"].map((k) => [k, $(k).value])),
    };
    payBtn.disabled = true;
    say("Starting secure payment…");
    try {
      const [res] = await Promise.all([
        fetch("/api/checkout/order", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }),
        loadRzp().catch(() => null),
      ]);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        if (data.fields) setErrors(data.fields);
        throw new Error(data.error || "We couldn't start the payment. Please try again.");
      }
      await loadRzp();
      say("Complete the payment in the Razorpay window.");
      const rzp = new window.Razorpay({
        key: data.keyId, order_id: data.orderId, amount: data.amount, currency: data.currency,
        name: "SceneSift", description: data.description, image: location.origin + "/assets/apple-touch-icon.png",
        prefill: data.prefill, notes: { receipt: data.receipt }, theme: { color: "#0b1433" },
        modal: { ondismiss: () => { payBtn.disabled = false; say("Payment cancelled. You can try again."); } },
        handler: async (r) => {
          say("Confirming your payment…");
          let v = {};
          try {
            v = await (await fetch("/api/checkout/verify", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(r) })).json();
          } catch {}
          payBtn.disabled = false;
          if (v.ok === false) return say(v.error + ` Payment ID: ${r.razorpay_payment_id}`, "err");
          form.hidden = true;
          const done = dlg.querySelector(".done");
          done.querySelector(".rcpt").textContent = data.receipt;
          done.querySelector(".mail").textContent = body.email;
          done.hidden = false;
          done.querySelector("h3").focus();
        },
      });
      rzp.on("payment.failed", (r) => say(`Payment failed: ${r.error?.description || "please try another method"}.`, "err"));
      rzp.open();
    } catch (err) {
      payBtn.disabled = false;
      say(err.message, "err");
    }
  });
})();
