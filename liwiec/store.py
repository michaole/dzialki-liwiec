"""
Listing history kept in data/listings.json, committed by the nightly job and
published with the static site.

Per listing: current fields, first/last seen dates, whether it is still on
the market, and its price history as [[date, price], ...]. `drop_from` is the
price before a drop that has not been emailed yet.
"""
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

LISTINGS_FILE = Path(__file__).resolve().parent.parent / "data" / "listings.json"

# A listing is gone only after this many scrapes in a row without it: portals
# sometimes return just part of their results for a night.
GONE_AFTER = 2

_FIELDS = ["zrodlo", "tytul", "miejscowosc", "odcinek", "url",
           "cena_pln", "powierzchnia_m2", "cena_za_m2", "data_dodania"]


# Houses (data/houses.json) have a gmina instead of a river section
HOUSE_FIELDS = ["zrodlo", "tytul", "miejscowosc", "gmina", "url", "cena_pln", "powierzchnia_m2",
                "cena_za_m2", "dzialka_m2", "pokoje", "data_dodania"]


def load(path: Path = LISTINGS_FILE) -> dict[str, dict]:
    try:
        return {r["id"]: r for r in json.loads(path.read_text())["listings"]}
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        return {}


def save(listings: dict[str, dict], path: Path = LISTINGS_FILE) -> None:
    path.parent.mkdir(exist_ok=True)
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "listings": sorted(listings.values(), key=lambda r: (r["first_seen"], r["id"]), reverse=True),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1))


def _clean(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v


def _first_seen(row: dict, today: str, known: bool) -> str:
    """For listings first recorded here: today, unless the email job already
    knew them (seen_ids.json), then the portal's own date or yesterday."""
    if not known:
        return today
    listed = row.get("data_dodania")
    if isinstance(listed, str) and len(listed) == 10 and listed < today:
        return listed
    return date.fromordinal(date.fromisoformat(today).toordinal() - 1).isoformat()


def update(listings: dict[str, dict], df: pd.DataFrame, scraped_sources: set[str],
           today: str | None = None, known_ids: set[str] = frozenset(),
           fields_kept: list[str] = _FIELDS) -> dict[str, dict]:
    """
    Merge one scrape into the history (in place) and return it.
    Listings of `scraped_sources` missing from `df` GONE_AFTER times in a row
    become inactive; listings of other portals are left as they were.
    """
    today = today or date.today().isoformat()
    current = set()
    for row in df.to_dict("records"):
        lid = str(row["id"])
        current.add(lid)
        fields = {k: _clean(row.get(k)) for k in fields_kept}
        rec = listings.get(lid)
        if rec is None:
            rec = listings[lid] = {
                "id": lid, "first_seen": _first_seen(fields, today, lid in known_ids), "prices": [],
            }
        rec.update(fields, last_seen=today, active=True)
        rec.pop("missed", None)
        rec.pop("gone_on", None)
        price = fields["cena_pln"]
        if price is not None and (not rec["prices"] or abs(rec["prices"][-1][1] - price) > 0.5):
            rec["prices"].append([today, price])

    for lid, rec in listings.items():
        if rec["active"] and lid not in current and rec["zrodlo"] in scraped_sources:
            rec["missed"] = rec.get("missed", 0) + 1
            if rec["missed"] >= GONE_AFTER:
                rec["active"] = False
                rec["gone_on"] = today
                del rec["missed"]
    return listings


def last_prices(listings: dict[str, dict]) -> dict[str, float]:
    return {lid: r["prices"][-1][1] for lid, r in listings.items() if r["prices"]}


def mark_drops(listings: dict[str, dict], before: dict[str, float], announced_ids: set[str]) -> None:
    """
    Set `drop_from` on listings now cheaper than `before` (last_prices from
    before the update). It stays until clear_drops, so a drop whose email
    failed is kept, and goes away if the price returns to where it was.
    Listings not announced yet are skipped: they will be emailed as new.
    """
    for lid, now in last_prices(listings).items():
        rec = listings[lid]
        was = rec.pop("drop_from", before.get(lid))
        if lid in announced_ids and was is not None and was - now > 0.5:
            rec["drop_from"] = was


def pending_drops(listings: dict[str, dict]) -> list[dict]:
    """Listings on the market with a drop to announce, the deepest first."""
    drops = [r for r in listings.values() if r["active"] and "drop_from" in r]
    return sorted(drops, key=lambda r: r["prices"][-1][1] / r["drop_from"])


def clear_drops(listings: dict[str, dict]) -> None:
    for rec in listings.values():
        rec.pop("drop_from", None)
