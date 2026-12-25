// Rate the listing history (JSON on stdin) with the site's own code, for the email:
// node liwiec/rate.mjs 2026-12-23 < listings → {id: {level, pct, label}}
import { readFileSync } from "node:fs";

import { ratingText, rateListings } from "../site/rating.js";

const ratings = rateListings(JSON.parse(readFileSync(0, "utf8")), process.argv[2]);
console.log(JSON.stringify(Object.fromEntries(
  [...ratings].map(([id, r]) => [id, { level: r.level, ...ratingText(r) }]))));
