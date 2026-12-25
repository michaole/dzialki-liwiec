"""
Nightly scrape of houses for sale around Wyszków and Łochów (the "Domy" tab).

Runs after scraper_job.py as a step of its own, so neither can break the other.
Updates data/houses.json and sends no email.

Usage:
    python houses_job.py
"""
from pathlib import Path

from liwiec import houses, store
from scraper_job import _portal_problems, _report

HOUSES_FILE = Path(__file__).parent / "data" / "houses.json"


def main():
    history = store.load(HOUSES_FILE)
    active_ids = {lid for lid, r in history.items() if r["active"]}
    print("▶ Domy: Wyszków, Łochów i okolice")
    df = houses.scrape()
    if df.empty:
        _report(["Domy: żaden portal nie zwrócił ogłoszeń"])
        return

    in_area = houses.in_area(df, active_ids)
    broken = _portal_problems(df, df[df["gmina"] != ""], history)

    # On the first run nothing is news: date the houses by the portals
    known = set() if history else set(in_area["id"])
    store.update(history, in_area, set(houses.SEARCHES) - set(broken), known_ids=known,
                 fields_kept=store.HOUSE_FIELDS)
    store.save(history, HOUSES_FILE)
    active = sum(r["active"] for r in history.values())
    print(f"✓ houses.json zaktualizowany ({active} aktywnych, {len(history) - active} zniknęło).")
    _report([f"Domy, {p}" for p in broken.values()])


if __name__ == "__main__":
    main()
