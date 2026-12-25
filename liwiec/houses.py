"""
Houses for sale in and around Wyszków and Łochów: the "Domy" tab of the site.

The area is a set of whole gminy. Otodom, Gratka and Adresowo say which gmina
a listing is in; OLX gives only the village, looked up in miejscowosci_domy.csv.
"""
import csv
import re
from collections.abc import Callable, Collection
from pathlib import Path

import pandas as pd

from liwiec.listings import price_per_m2
from liwiec.places import normalize
from liwiec.sources import adresowo, gratka, olx, otodom

CSV_PATH = Path(__file__).resolve().parent.parent / "miejscowosci_domy.csv"

# Gmina → its path on Otodom
GMINY = {
    "Wyszków": "mazowieckie/wyszkowski/wyszkow",
    "Łochów": "mazowieckie/wegrowski/lochow",
    "Brańszczyk": "mazowieckie/wyszkowski/branszczyk",
    "Somianka": "mazowieckie/wyszkowski/somianka",
    "Zabrodzie": "mazowieckie/wyszkowski/zabrodzie",
    "Rząśnik": "mazowieckie/wyszkowski/rzasnik",
    "Jadów": "mazowieckie/wolominski/jadow",
}
POWIATY = ["wyszkowski", "wegrowski", "wolominski"]

# OLX: everything within 15 km of the two towns. "lochow" alone is another
# Łochów, near Rawa Mazowiecka.
OLX_CENTRES = ["wyszkow", "lochow_101021"]
OLX_DISTANCE_KM = 15

COLUMNS = ["id", "zrodlo", "tytul", "miejscowosc", "gmina", "url", "cena_pln", "powierzchnia_m2",
           "cena_za_m2", "dzialka_m2", "pokoje", "data_dodania"]

_GMINA_BY_NAME = {normalize(g): g for g in GMINY}
with CSV_PATH.open(encoding="utf-8") as f:
    _GMINA_BY_VILLAGE = {normalize(r["Nazwa"]): r["Gmina"] for r in csv.DictReader(f, delimiter=";")}

_PLOT_AREA = re.compile(
    r"dzia[łl]\w{1,4}\b[^\d.;|]{0,30}?(\d{1,3}(?:[ \xa0.]\d{3})+|\d+)(,\d+)?\s*(m(?:²|2|kw|\b)|ar|ha\b)", re.I)
_UNIT_M2 = {"m": 1, "a": 100, "h": 10_000}
MIN_PLOT_M2 = 100       # anything smaller is a terrace or a misread number


def plot_area(text: str) -> float | None:
    """'Dom 166 m² | Działka 1 253 m²' → 1253.0, for portals without a plot area field."""
    for whole, fraction, unit in _PLOT_AREA.findall(text or ""):
        area = float(re.sub(r"\D", "", whole) + fraction.replace(",", ".")) * _UNIT_M2[unit[0].lower()]
        if area >= MIN_PLOT_M2:
            return round(area)
    return None


def _village(name: str, gmina: str) -> str:
    """Parts of a town come after its name: 'Wyszków Rybienko Leśne', 'Wyszków Centrum'."""
    part = name.removeprefix(f"{gmina} ")
    return part if part == name or normalize(part) in _GMINA_BY_VILLAGE else gmina


def _adresowo_gmina(url: str) -> str:
    """The URL is …/o/dom-<gmina>[-<village>]-…"""
    slug = url.rsplit("/", 1)[-1]
    return next((g for g in GMINY if slug.startswith(f"dom-{olx.city_slug(g)}-")), "")


def _otodom() -> list[dict]:
    return otodom.search("dom", list(GMINY.values()), parse_item=otodom.parse_house)


def _olx() -> list[dict]:
    rows = [r for c in OLX_CENTRES
            for r in olx.search("domy", c, distance_km=OLX_DISTANCE_KM, parse_ad=olx.parse_house)]
    return [r | {"gmina": _GMINA_BY_VILLAGE.get(normalize(r["miejscowosc"]), "")} for r in rows]


def _gratka() -> list[dict]:
    return gratka.search("domy", [f"mazowieckie/{p}" for p in POWIATY], parse_item=gratka.parse_house)


def _adresowo() -> list[dict]:
    rows = adresowo.search([f"/domy/powiat-{p}/" for p in POWIATY], parse_card=adresowo.parse_house)
    return [r | {"gmina": _adresowo_gmina(r["url"])} for r in rows]


SEARCHES = {otodom.NAME: _otodom, olx.NAME: _olx, gratka.NAME: _gratka, adresowo.NAME: _adresowo}


def to_dataframe(rows: list[dict], zrodlo: str) -> pd.DataFrame:
    """One row per listing id; `gmina` is empty outside the area."""
    unique = {}
    for row in rows:
        row = {**dict.fromkeys(COLUMNS), **row, "zrodlo": zrodlo}
        row["gmina"] = _GMINA_BY_NAME.get(normalize(row["gmina"] or ""), "")
        row["miejscowosc"] = _village(row["miejscowosc"], row["gmina"])
        row["cena_za_m2"] = row["cena_za_m2"] or price_per_m2(row["cena_pln"], row["powierzchnia_m2"])
        if (row["dzialka_m2"] or 0) < MIN_PLOT_M2:
            row["dzialka_m2"] = plot_area(f"{row['tytul']} | {row.get('opis') or ''}")
        unique.setdefault(row["id"], row)
    return pd.DataFrame(unique.values(), columns=COLUMNS)


def scrape(log: Callable[[str], None] = print) -> pd.DataFrame:
    """Houses from all portals, also those outside the area (without a gmina)."""
    frames = []
    for name, search in SEARCHES.items():
        df = to_dataframe(search(), name)
        log(f"  {name}: {len(df)} domów, w okolicy {(df['gmina'] != '').sum()}")
        if not df.empty:
            frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)


def _same_house(a: dict, b: dict) -> bool:
    """Two listings of one house. The portals often disagree about its village or area, not its price."""
    if a["gmina"] != b["gmina"] or not a["cena_pln"] or a["cena_pln"] != b["cena_pln"]:
        return False
    # Gratka and Adresowo cut the decimals off
    same_area = a["powierzchnia_m2"] and b["powierzchnia_m2"] and int(a["powierzchnia_m2"]) == int(b["powierzchnia_m2"])
    same_title = a["tytul"] == b["tytul"]
    if a["zrodlo"] == b["zrodlo"]:
        return bool(same_title and same_area)
    if a["dzialka_m2"] and b["dzialka_m2"] and a["dzialka_m2"] != b["dzialka_m2"]:
        return False
    # In a village the price is enough; in a town it can be a coincidence
    same_village = a["miejscowosc"] == b["miejscowosc"] and a["miejscowosc"] not in GMINY
    return bool(same_area or same_title or same_village)


def in_area(df: pd.DataFrame, known_ids: Collection[str] = frozenset()) -> pd.DataFrame:
    """
    Houses in the area, each once: the copy already on the list (`known_ids`),
    or else the first one. It takes over details that only the other copies have.
    """
    rows = df[df["gmina"] != ""].astype(object).where(df.notna(), None).to_dict("records")
    kept: list[dict] = []
    for row in sorted(rows, key=lambda r: r["id"] not in known_ids):
        copy = None if row["id"] in known_ids else next((k for k in kept if _same_house(k, row)), None)
        if copy is None:
            kept.append(row)
        else:
            for field in ("dzialka_m2", "pokoje"):
                copy[field] = copy[field] or row[field]
    return pd.DataFrame(kept, columns=COLUMNS)
