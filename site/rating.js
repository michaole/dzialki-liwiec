// Deal rating: a plot's price per m² against the median of similar plots.
// Pure functions, no DOM, so they run in the browser, in the
// nightly job (liwiec/rate.mjs, for the email) and under `node --test`.
//
// Similar = same village, same kind of land, between half and twice the area.
// With too few of those, the other villages on the list are added.

export const MIN_SIMILAR = 4;
export const DEAL_PCT = -25;      // this much below the median, or more, is a deal
const TOO_CHEAP_PCT = -60;        // so far below that it is likely a different kind of land
const TYPICAL_PCT = 10;
const AREA_FACTOR = 2;
const ROD_MAX_AREA = 500;         // legal maximum for an allotment garden plot
const MAX_AGE_DAYS = 365;         // gone listings count as similar for a year

const BUILT = /zabudowan[aey]|\bdom(?:em|kiem)\b|\bdom \d+ ?m/i;
const ROD = /\brod\b/i;
const FARM = /roln|le[sś]n[aey]|siedlisk/i;
const BUILDABLE = /budowlan|\bmpzp\b/i;

// Portals file the same plots under the hamlet or under the village
const village = (r) => r.miejscowosc.split("-")[0];
const ppm = (r) => r.cena_pln / r.powierzchnia_m2;
const isPriced = (r) => r.cena_pln > 0 && r.powierzchnia_m2 > 0;

function landKind(records) {
  // Adresowo keeps the kind of land only in the URL: /o/dzialka-rolna-…
  const text = records.map((r) => `${r.tytul} ${r.url.split("/").at(-1).replaceAll("-", " ")}`).join(" ");
  if (ROD.test(text) || records[0].powierzchnia_m2 <= ROD_MAX_AREA) return "rod";
  if (FARM.test(text) && !BUILDABLE.test(text)) return "farm";
  return "plot";
}

// The same plot on two portals: equal area and a price they once shared
function samePlot(a, b) {
  if (a.zrodlo === b.zrodlo || a.powierzchnia_m2 !== b.powierzchnia_m2) return false;
  const prices = (r) => [r.cena_pln, ...(r.prices ?? []).map(([, p]) => p)];
  return prices(a).some((x) => prices(b).some((y) => Math.abs(x - y) <= 0.01 * y));
}

function groupPlots(listings) {
  const plots = [];
  for (const r of listings.filter(isPriced)) {
    const plot = plots.find((p) => p.records.every((other) => samePlot(r, other)));
    if (plot) plot.records.push(r);
    else plots.push({ records: [r] });
  }
  for (const p of plots) {
    p.records.sort((a, b) => b.active - a.active || b.last_seen.localeCompare(a.last_seen));
    p.current = p.records[0];
    p.kind = landKind(p.records);
    p.built = p.records.some((r) => BUILT.test(r.tytul));
  }
  return plots;
}

export function median(values) {
  const v = [...values].sort((a, b) => a - b);
  const mid = v.length >> 1;
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
}

function rate(r, own, plots) {
  if (own.built) return { level: "none", reason: "built" };
  const area = r.powierzchnia_m2;
  const similar = plots.filter((p) => p !== own && !p.built && p.kind === own.kind
    && p.current.powierzchnia_m2 >= area / AREA_FACTOR && p.current.powierzchnia_m2 <= area * AREA_FACTOR);
  const local = similar.filter((p) => village(p.current) === village(r));
  const scope = local.length >= MIN_SIMILAR ? "village" : "region";
  const used = scope === "village" ? local : similar;
  if (used.length < MIN_SIMILAR) return { level: "none", reason: "few" };

  // The plot itself counts too: in a village with a cheap and an expensive
  // half, leaving it out would push every plot away from the median.
  const typical = median([ppm(r), ...used.map((p) => ppm(p.current))]);
  const pct = Math.round((ppm(r) / typical - 1) * 100) + 0;   // + 0 turns -0 into 0
  const level = pct <= TOO_CHEAP_PCT ? "check"
    : pct <= DEAL_PCT ? "deal"
    : pct < -TYPICAL_PCT ? "below"
    : pct <= TYPICAL_PCT ? "typical" : "above";
  const distance = (p) => Math.abs(Math.log(p.current.powierzchnia_m2 / area));
  return { level, pct, typical, scope, similar: used.sort((a, b) => distance(a) - distance(b)).map((p) => p.current) };
}

/** Map of listing id → rating, for the listings still on the market. */
export function rateListings(listings, today) {
  const oldest = new Date(Date.parse(today) - MAX_AGE_DAYS * 86_400_000).toISOString().slice(0, 10);
  const plots = groupPlots(listings.filter((r) => r.active || r.last_seen >= oldest));
  const plotOf = new Map(plots.flatMap((p) => p.records.map((r) => [r.id, p])));
  return new Map(listings.filter((r) => r.active).map((r) => [r.id,
    plotOf.has(r.id) ? rate(r, plotOf.get(r.id), plots) : { level: "none", reason: "no-data" }]));
}

const LABEL = {
  deal: "okazja", below: "taniej", typical: "typowo", above: "drożej", check: "sprawdź",
  built: "z domem", few: "mało danych", "no-data": "brak",
};
export const RATING_MISSING = {
  built: "Cena obejmuje dom, więc nie da się jej porównać z cenami samych działek.",
  few: "Za mało podobnych działek, żeby ocenić cenę.",
  "no-data": "W ogłoszeniu brakuje ceny albo powierzchni.",
};

/** The rating in words, the same on the site and in the email. */
export function ratingText({ level, reason, pct }) {
  if (level === "none") return { pct: null, label: LABEL[reason] };
  return { pct: `${pct < 0 ? "−" : pct > 0 ? "+" : ""}${Math.abs(pct)}%`, label: LABEL[level] };
}
