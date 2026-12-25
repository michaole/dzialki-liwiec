"""
Standalone scraper job for GitHub Actions daily cron.

Runs all portal scrapers, detects new listings vs data/seen_ids.json,
sends an email digest of them and of price drops, and updates the seen_ids file and the listing history
(data/listings.json) that the static site is built from.

Usage:
    python scraper_job.py

Required env vars:
    GMAIL_USER, GMAIL_APP_PASSWORD, NOTIFY_EMAIL
"""
import json
import os
from pathlib import Path

import pandas as pd

from liwiec import store
from liwiec.notifier import email_configured, send_digest
from liwiec.pipeline import drop_cross_posts, scrape_portals
from liwiec.rating import rate_listings
from liwiec.sources import SCRAPERS

SEEN_IDS_FILE = Path(__file__).parent / "data" / "seen_ids.json"
MIN_TRACKED = 3     # fewer plots than this can plausibly all sell in one day


def _load_seen() -> set:
    try:
        return set(json.loads(SEEN_IDS_FILE.read_text()))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def _save_seen(ids: set) -> None:
    SEEN_IDS_FILE.parent.mkdir(exist_ok=True)
    SEEN_IDS_FILE.write_text(json.dumps(sorted(ids), ensure_ascii=False, indent=2))


def _portal_problems(df, on_liwiec, history: dict) -> dict[str, str]:
    """
    Portals whose results cannot be trusted this run: nothing came back, or
    results came back but none of the several plots we track there. Both mean a
    block or a changed page format, not plots being sold.
    """
    problems = {}
    for name in SCRAPERS:
        tracked = sum(r["active"] and r["zrodlo"] == name for r in history.values())
        if df.empty or name not in set(df["zrodlo"]):
            problems[name] = f"{name}: portal nie zwrócił żadnych ogłoszeń"
        elif tracked >= MIN_TRACKED and name not in set(on_liwiec["zrodlo"]):
            problems[name] = f"{name}: żadne ogłoszenie nie pasuje do miejscowości (było {tracked})"
    return problems


def _report(problems: list[str]) -> None:
    """Print problems and hand them to the workflow, which fails after saving the data."""
    for p in problems:
        print(f"✗ {p}")
    if problems and (out := os.environ.get("GITHUB_OUTPUT")):
        with open(out, "a") as f:
            f.write(f"problems={'; '.join(problems)}\n")


def main():
    history = store.load()
    active_ids = {lid for lid, r in history.items() if r["active"]}
    df = scrape_portals(log=print, known_ids=active_ids)
    if df.empty:
        _report(["Żaden portal nie zwrócił ogłoszeń"])
        return

    on_liwiec = df[df["na_liwcu"] == True]
    print(f"▶ Łącznie nad Liwcem: {len(on_liwiec)} ogłoszeń")
    broken = _portal_problems(df, on_liwiec, history)
    problems = list(broken.values())

    seen = _load_seen()
    current_ids = set(on_liwiec["id"].astype(str))
    new_df = on_liwiec[on_liwiec["id"].astype(str).isin(current_ids - seen)]
    print(f"▶ Nowych: {len(new_df)}")

    # before the email, which rates the new plots against the whole history
    before = store.last_prices(history)
    store.update(history, on_liwiec, set(SCRAPERS) - set(broken), known_ids=seen)
    store.mark_drops(history, before, announced_ids=seen)
    drops_df = pd.DataFrame(store.pending_drops(history))
    if not drops_df.empty:      # a plot that got cheaper on two portals is one drop
        drops_df = drop_cross_posts(drops_df)
    print(f"▶ Obniżek cen: {len(drops_df)}")

    announced = True
    if new_df.empty and drops_df.empty:
        print("✓ Brak nowych ogłoszeń i obniżek – email nie wysłany.")
    elif not email_configured():
        print("⚠ Email nie skonfigurowany (brak GMAIL_USER/GMAIL_APP_PASSWORD/NOTIFY_EMAIL).")
    else:
        ratings = rate_listings(history)
        if ratings is None:
            problems.append("Nie udało się policzyć ocen, email jest bez nich")
        if send_digest(new_df, drops_df, ratings):
            print("✓ Email wysłany.")
        else:
            announced = False
            problems.append("Email nie wyszedł, nowe ogłoszenia i obniżki zostaną wysłane następnym razem")

    if announced:       # otherwise they stay pending and go into the next email
        _save_seen(seen | current_ids)
        store.clear_drops(history)
        print("✓ seen_ids.json zaktualizowany.")

    store.save(history)
    active = sum(r["active"] for r in history.values())
    print(f"✓ listings.json zaktualizowany ({active} aktywnych, {len(history) - active} zniknęło).")
    _report(problems)


if __name__ == "__main__":
    main()
