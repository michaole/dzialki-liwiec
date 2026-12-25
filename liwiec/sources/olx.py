"""OLX scraper — listings come from window.__PRERENDERED_STATE__, searched per place."""
import json
import re
import time

import pandas as pd

from liwiec.http import fetch
from liwiec.listings import to_dataframe, to_float
from liwiec.places import normalize, place_names

NAME = "OLX"
BASE_URL = "https://www.olx.pl/nieruchomosci"
MAX_PAGES = 5

# Bounding box of the Liwiec area (generous margin). Listings with GPS outside
# it come from a different place with the same name.
_LAT_MIN, _LAT_MAX = 52.20, 52.70
_LON_MIN, _LON_MAX = 21.40, 22.25

# Several villages share these names and OLX gives the bare slug to another one,
# so ours need the slug with OLX's city id
_SLUGS = {
    "Kamieńczyk": "kamienczyk_46557",      # gmina Wyszków
    "Pogorzelec": "pogorzelec_104351",     # gmina Łochów
    "Starowola": "starowola_73431",        # gmina Jadów
}

_STATE_RE = re.compile(r'window\.__PRERENDERED_STATE__= ("(?:[^"\\]|\\.)*")')


def city_slug(name: str) -> str:
    """'Brańszczyk-Nakieł' → 'branszczyk-nakiel' (OLX URL slug)."""
    return re.sub(r"[^a-z0-9]+", "-", normalize(name)).strip("-")


def place_slug(name: str) -> str:
    """OLX URL slug of a place from miejscowosci_liwiec.csv."""
    return _SLUGS.get(name, city_slug(name))


def in_liwiec_bbox(lat, lon) -> bool:
    if lat is None or lon is None:
        return True   # no GPS — city matching decides
    return _LAT_MIN <= lat <= _LAT_MAX and _LON_MIN <= lon <= _LON_MAX


def parse_page(html: str | None, parse_ad=None) -> tuple[list[dict], int]:
    """Return (rows, total_pages) from one OLX results page."""
    if not html:
        return [], 0
    m = _STATE_RE.search(html)
    if not m:
        return [], 0
    try:
        # The state is a JSON string containing JSON — decode twice
        listing = json.loads(json.loads(m.group(1)))["listing"]["listing"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return [], 0

    total_pages = int(listing.get("totalPages", 1) or 1)
    rows = []
    for ad in listing.get("ads", []):
        try:
            rows.append((parse_ad or _parse_ad)(ad))
        except Exception:
            continue
    return rows, total_pages


def _parse_ad(ad: dict) -> dict:
    map_data = ad.get("map") or {}
    lat, lon = map_data.get("lat"), map_data.get("lon")
    price_node = (ad.get("price") or {}).get("regularPrice") or {}

    area, plot_type = None, ""
    for p in ad.get("params") or []:
        if p.get("key") == "m":
            # value is display text ("1 957 m²"), normalizedValue the bare number
            area = to_float(p.get("normalizedValue") or p.get("value"))
        elif p.get("key") == "type":
            plot_type = p.get("value", "")

    return {
        "id": f"olx_{ad.get('id', '')}",
        "tytul": (ad.get("title") or "").strip(),
        "cena_pln": to_float(price_node.get("value")),
        "cena_negocjowalna": price_node.get("negotiable", False),
        "powierzchnia_m2": area,
        "miejscowosc": (ad.get("location") or {}).get("cityName", ""),
        "lat": float(lat) if lat is not None else None,
        "lon": float(lon) if lon is not None else None,
        "gps_dokladny": bool(lat and lon and not map_data.get("radius", 0) > 5),
        "url": ad.get("url", ""),
        "typ": plot_type,
        "data_dodania": (ad.get("createdTime") or "")[:10],
    }


def parse_house(ad: dict) -> dict:
    plot = next((p for p in ad.get("params") or [] if p.get("key") == "area"), {})
    return _parse_ad(ad) | {
        "opis": ad.get("description") or "",
        "dzialka_m2": to_float(plot.get("normalizedValue") or plot.get("value")),
    }


def _fetch_page(url: str, page: int, params: dict | None = None) -> str | None:
    params = (params or {}) | ({"page": page} if page > 1 else {})
    return fetch(url, params=params, referer="https://www.olx.pl/")


def search(category: str, slug: str, *, distance_km: int = 0, parse_ad=None) -> list[dict]:
    """Listings of one category ("dzialki", "domy") for sale in a place and up to distance_km around it."""
    url = f"{BASE_URL}/{category}/sprzedaz/{slug}/"
    params = {"search[dist]": distance_km} if distance_km else None
    rows, total_pages = parse_page(_fetch_page(url, 1, params), parse_ad)
    for page in range(2, min(MAX_PAGES, total_pages) + 1):
        time.sleep(0.8)
        more, _ = parse_page(_fetch_page(url, page, params), parse_ad)
        rows.extend(more)
    return rows


def scrape(progress_callback=None) -> pd.DataFrame:
    cities = place_names()
    rows = []
    for i, city in enumerate(cities):
        if progress_callback:
            progress_callback(f"🔍 OLX: {city}…", i / len(cities))

        rows.extend(r for r in search("dzialki", place_slug(city)) if in_liwiec_bbox(r["lat"], r["lon"]))
        time.sleep(0.4)

    return to_dataframe(rows, NAME)
