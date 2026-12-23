// The deal rating shown on the site: node --test tests/rating.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { rateListings } from "../site/rating.js";

const TODAY = "2026-12-23";
let n = 0;
const plot = (ppm, over = {}) => {
  const area = over.powierzchnia_m2 ?? 1000 + ++n;      // distinct areas: distinct plots
  return {
    id: `id${++n}`, zrodlo: "Gratka", tytul: "Działka", url: "https://x.pl/1", miejscowosc: "Loretto",
    powierzchnia_m2: area, cena_pln: ppm * area, prices: [], active: true, last_seen: TODAY, ...over,
  };
};
const rateFirst = (...listings) => rateListings(listings, TODAY).get(listings[0].id);
const four = (over) => [100, 100, 100, 100].map((p) => plot(p, over));

test("levels follow the distance from the median", () => {
  for (const [ppm, level, pct] of [[30, "check", -70], [75, "deal", -25], [85, "below", -15],
    [100, "typical", 0], [130, "above", 30]]) {
    const r = rateFirst(plot(ppm), ...four());
    assert.deepEqual([r.level, r.pct, r.scope], [level, pct, "village"]);
  }
});

test("other villages are used only when the plot's own has too few", () => {
  const others = four({ miejscowosc: "Nadkole" });
  assert.equal(rateFirst(plot(70), ...others).scope, "region");
  assert.equal(rateFirst(plot(70), ...others.slice(1)).reason, "few");
  assert.equal(rateFirst(plot(70, { miejscowosc: "Loretto-Las" }), ...four()).scope, "village");
});

test("only the same kind of land of a similar size is compared", () => {
  const others = [...four({ url: "https://x.pl/dzialka-rolna-loretto" }), ...four({ tytul: "Działka ROD" }),
    ...four({ tytul: "Działka z domem" }), plot(100, { powierzchnia_m2: 2500 }), plot(100, { powierzchnia_m2: 450 })];
  assert.equal(rateFirst(plot(70), ...others).reason, "few");
  assert.equal(rateFirst(plot(70, { tytul: "Działka rolno-budowlana" }), ...four()).level, "deal");
});

test("plots with a house and plots without price or area are not rated", () => {
  assert.equal(rateFirst(plot(70, { tytul: "Zabudowana działka" }), ...four()).reason, "built");
  assert.equal(rateFirst(plot(70, { tytul: "Działka pod zabudowę" }), ...four()).level, "deal");
  assert.equal(rateFirst(plot(70, { cena_pln: null }), ...four()).reason, "no-data");
});

test("one plot posted on several portals counts once, also after a price change", () => {
  const own = plot(70);
  const copy = { ...own, id: "copy", zrodlo: "Otodom", active: false, cena_pln: 90_000, prices: [["2026-10-01", own.cena_pln]] };
  assert.equal(rateFirst(own, copy, ...four().slice(1)).reason, "few");
  assert.equal(rateFirst(own, copy, ...four()).similar.length, 4);
});

test("gone listings count for a year and get no rating themselves", () => {
  const gone = four({ active: false, last_seen: "2026-02-01" });
  const ratings = rateListings([plot(70), ...gone], TODAY);
  assert.equal(ratings.size, 1);
  assert.equal([...ratings.values()][0].level, "deal");
  assert.equal(rateFirst(plot(70), ...four({ active: false, last_seen: "2025-11-01" })).reason, "few");
});
