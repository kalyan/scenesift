// The prices customers pay online. The server always recalculates from this table, so a
// visitor can't change the amount. Keep it in step with the pricing section of
// docs/website/index.html (const cur), which is only for display.

export const CURRENCIES = {
  //       Starter, Professional per year; extra live camera per year; minor units per major unit
  INR: { plans: { starter: 9999, professional: 32999 }, camera: 1499, minor: 100, symbol: "₹" },
  USD: { plans: { starter: 249, professional: 799 }, camera: 40, minor: 100, symbol: "$" },
  GBP: { plans: { starter: 199, professional: 629 }, camera: 32, minor: 100, symbol: "£" },
  EUR: { plans: { starter: 229, professional: 749 }, camera: 37, minor: 100, symbol: "€" },
};

export const PLANS = {
  starter: { name: "Starter", cameras: 4 },
  professional: { name: "Professional", cameras: 16 },
};

export const YEAR_DISCOUNT = { 1: 0, 2: 0.1, 3: 0.15 };
export const MAX_EXTRA_CAMERAS = 32;
export const GST_RATE = 0.18;

// Returns every amount in minor units (paise, cents, pence), or throws with a message for the buyer.
export function quote({ plan, years, extraCameras, currency, country }) {
  const cur = CURRENCIES[currency];
  if (!cur) throw new Error("Please choose a currency.");
  if (!PLANS[plan]) throw new Error("Please choose Starter or Professional.");
  years = Number(years);
  if (!(years in YEAR_DISCOUNT)) throw new Error("Please choose 1, 2 or 3 years.");
  extraCameras = Number(extraCameras || 0);
  if (!Number.isInteger(extraCameras) || extraCameras < 0 || extraCameras > MAX_EXTRA_CAMERAS)
    throw new Error(`Extra cameras must be between 0 and ${MAX_EXTRA_CAMERAS}.`);
  const india = country === "IN";
  if (india && currency !== "INR") throw new Error("Buyers in India pay in rupees (INR).");

  const m = cur.minor;
  const planPerYear = cur.plans[plan] * m;
  const camerasPerYear = cur.camera * extraCameras * m;
  const listTotal = (planPerYear + camerasPerYear) * years;
  const discount = Math.round(listTotal * YEAR_DISCOUNT[years]);
  const subtotal = listTotal - discount;
  const gst = india ? Math.round(subtotal * GST_RATE) : 0;
  return {
    plan, planName: PLANS[plan].name, years, extraCameras, currency,
    liveCameras: PLANS[plan].cameras + extraCameras,
    planPerYear, camerasPerYear, listTotal, discount, subtotal,
    gstRate: india ? GST_RATE : 0, gst, total: subtotal + gst,
  };
}

export const money = (minor, currency) => {
  const cur = CURRENCIES[currency];
  const v = minor / cur.minor;
  return cur.symbol + v.toLocaleString(currency === "INR" ? "en-IN" : "en-GB",
    { minimumFractionDigits: Number.isInteger(v) ? 0 : 2, maximumFractionDigits: 2 });
};
