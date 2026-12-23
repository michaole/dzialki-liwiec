"""Run portal scrapers and merge their results — shared by the app and the daily job."""
from collections.abc import Callable, Collection, Iterable

import pandas as pd

from liwiec.sources import SCRAPERS

ProgressCallback = Callable[[str, float], None]


def drop_cross_posts(df: pd.DataFrame, known_ids: Collection[str] = frozenset()) -> pd.DataFrame:
    """
    The same plot is often posted on several portals: same place, price and
    area. Keep the copies already on the watch-list, or else those of the first
    portal. Titles are not compared, because portals reuse generic ones
    ("Działka, Brańszczyk") for different plots. Listings of one portal are
    never merged with each other.
    """
    key = ["miejscowosc", "cena_pln", "powierzchnia_m2"]
    comparable = df[key].notna().all(axis=1)
    known = df["id"].astype(str).isin(known_ids)
    groups = [df[k] for k in key]
    has_known = known.groupby(groups).transform("any")
    first_portal = df["zrodlo"].groupby(groups).transform("first")
    keep = ~comparable | known | (~has_known.eq(True) & (df["zrodlo"] == first_portal))
    return df[keep]


def scrape_portals(portals: Iterable[str] | None = None,
                   progress_callback: ProgressCallback | None = None,
                   log: Callable[[str], None] | None = None,
                   known_ids: Collection[str] = frozenset()) -> pd.DataFrame:
    """
    Scrape the given portals (default: all) and return one DataFrame,
    without cross-posted copies (see `drop_cross_posts`; `known_ids` are the
    listings currently on the watch-list). Empty DataFrame if nothing was found.
    """
    frames = []
    for name in portals or SCRAPERS:
        if log:
            log(f"▶ Scraping {name}…")
        df = SCRAPERS[name](progress_callback=progress_callback)
        if log:
            log(f"  {name}: {len(df)} ogłoszeń")
        if not df.empty:
            frames.append(df)

    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    return drop_cross_posts(df, known_ids)
