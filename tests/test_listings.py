import pandas as pd

from liwiec import pipeline
from liwiec.listings import COLUMNS, to_dataframe, to_float
from liwiec.places import match_place


def test_match_place_ignores_case_and_polish_letters():
    assert match_place("Kamieńczyk").odcinek == "Ujście"
    assert match_place("KAMIENCZYK").nazwa == "Kamieńczyk"
    assert match_place("Branszczyk-Nakiel").nazwa == "Brańszczyk-Nakieł"
    assert match_place("Wyszków") is None
    assert match_place("") is None


def test_to_float():
    assert to_float("1\xa0598 454") == 1598454.0
    assert to_float("2,5") == 2.5
    assert to_float(None) is None
    assert to_float("cena do negocjacji") is None


def test_to_dataframe_dedupes_annotates_and_computes_price_per_m2():
    rows = [
        {"id": "a", "tytul": "x", "miejscowosc": "Loretto", "cena_pln": 100000.0,
         "powierzchnia_m2": 1000.0, "url": "u1"},
        {"id": "a", "tytul": "dup", "miejscowosc": "Loretto", "cena_pln": 1.0,
         "powierzchnia_m2": 1.0, "url": "u1"},
        {"id": "b", "tytul": "y", "miejscowosc": "Gdańsk", "cena_pln": None,
         "powierzchnia_m2": 500.0, "url": "u2", "lat": 54.3, "lon": 18.6},
    ]

    df = to_dataframe(rows, "Test").set_index("id")

    assert list(df.reset_index().columns[:len(COLUMNS)]) == COLUMNS
    assert len(df) == 2
    assert df.loc["a", "zrodlo"] == "Test"
    assert df.loc["a", "cena_za_m2"] == 100
    assert df.loc["a", "na_liwcu"] and df.loc["a", "odcinek"] == "Dolny bieg"
    assert df.loc["a", "lat"] == match_place("Loretto").lat       # place coords as fallback
    assert not df.loc["b", "na_liwcu"] and df.loc["b", "odcinek"] == "—"
    assert df.loc["b", "lat"] == 54.3                               # listing GPS is kept
    assert pd.isna(df.loc["b", "cena_za_m2"])


def test_to_dataframe_empty_has_schema():
    assert list(to_dataframe([], "Test").columns) == COLUMNS


def test_pipeline_merges_and_dedupes_cross_posted_listings(monkeypatch):
    def plot(id, price, area):
        return {"id": id, "tytul": "Działka", "miejscowosc": "Loretto", "url": "",
                "cena_pln": price, "powierzchnia_m2": area}

    def fake(name, rows):
        return lambda progress_callback=None: to_dataframe(rows, name)

    monkeypatch.setattr(pipeline, "SCRAPERS", {
        "A": fake("A", [plot("a1", 100.0, 1000.0), plot("a2", 200.0, 1000.0)]),
        "B": fake("B", [plot("b1", 100.0, 1000.0),      # same plot as a1
                        plot("b2", 100.0, 1500.0),      # same title, different plot
                        plot("b3", 100.0, None)]),      # not comparable
        "C": fake("C", []),
    })

    df = pipeline.scrape_portals()

    assert sorted(df["id"]) == ["a1", "a2", "b2", "b3"]
    # the copy already on the watch-list wins, so it does not look sold
    assert sorted(pipeline.scrape_portals(known_ids={"b1"})["id"]) == ["a2", "b1", "b2", "b3"]
    assert pipeline.scrape_portals(["C"]).empty


def test_store_tracks_first_seen_price_history_and_gone():
    from liwiec import store

    def df(*rows):
        return pd.DataFrame([{"id": i, "zrodlo": z, "tytul": i, "miejscowosc": "Loretto",
                              "odcinek": "Dolny bieg", "url": "", "cena_pln": c,
                              "powierzchnia_m2": 1000.0, "cena_za_m2": None,
                              "data_dodania": "2026-09-01"} for i, z, c in rows])

    h = store.update({}, df(("a", "OLX", 100.0), ("k", "Otodom", 50.0)),
                     {"OLX", "Otodom"}, today="2026-10-01", known_ids={"k"})
    assert h["a"]["first_seen"] == "2026-10-01"
    assert h["k"]["first_seen"] == "2026-09-01"          # known to the email job already

    # Next day: OLX blocked (no rows), Otodom price drop
    store.update(h, df(("k", "Otodom", 45.0)), {"Otodom"}, today="2026-10-02")
    assert h["a"]["active"]                              # not scraped → untouched
    assert h["k"]["prices"] == [["2026-10-01", 50.0], ["2026-10-02", 45.0]]

    # OLX back without "a": gone only when it is missing a second time
    store.update(h, df(("b", "OLX", 70.0), ("k", "Otodom", 45.0)), {"OLX", "Otodom"}, today="2026-10-03")
    assert h["a"]["active"]
    store.update(h, df(("b", "OLX", 70.0), ("k", "Otodom", 45.0)), {"OLX", "Otodom"}, today="2026-10-03")
    assert not h["a"]["active"] and h["b"]["active"]
    assert h["a"]["gone_on"] == "2026-10-03" and "missed" not in h["a"]
    assert h["k"]["prices"][-1] == ["2026-10-02", 45.0]  # unchanged price not repeated
