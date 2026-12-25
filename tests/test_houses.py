"""Houses tab: which listings are in the area, their plot size, and copies between portals."""
import pandas as pd
import pytest

import houses_job
from liwiec import houses, store
from liwiec.sources import adresowo, gratka, olx, otodom


def house(id, **over):
    return {"id": id, "tytul": id, "miejscowosc": "Barchów", "gmina": "Łochów", "url": "",
            "cena_pln": 500_000.0, "powierzchnia_m2": 100.0} | over


def area(**portals):
    df = pd.concat([houses.to_dataframe(rows, name) for name, rows in portals.items()], ignore_index=True)
    return lambda known=frozenset(): houses.in_area(df, known)


@pytest.mark.parametrize("text, expected", [
    ("Dom 166 m² | Działka 1 253 m²", 1253), ("na działce o powierzchni 29 arów", 2900),
    ("działce o powierzchni 0,0598 ha", 598), ("Działka: 1.200 m2", 1200),
    ("Piękna działka leśna", None), ("Dom 120 m²", None), ("", None),
])
def test_plot_area_from_text(text, expected):
    assert houses.plot_area(text) == expected


def test_only_houses_in_the_area_are_kept():
    ids = area(Gratka=[house("a"), house("b", gmina="Tłuszcz"), house("c", gmina="")])()["id"]
    assert list(ids) == ["a"]


def test_parts_of_a_town_and_misread_plot_areas():
    df = houses.to_dataframe([
        house("a", miejscowosc="Wyszków Rybienko Leśne", gmina="Wyszków"),
        house("b", miejscowosc="Wyszków Centrum", gmina="Wyszków", dzialka_m2=2.0, opis="działka 2 ha")], "OLX")
    assert list(df["miejscowosc"]) == ["Rybienko Leśne", "Wyszków"]
    assert df["dzialka_m2"][1] == 20_000


def test_copies_are_merged_and_complete_each_other():
    find = area(Otodom=[house("o", powierzchnia_m2=100.9)],
                Gratka=[house("g", miejscowosc="Łochów", dzialka_m2=900.0)])
    assert find().iloc[0][["id", "dzialka_m2"]].tolist() == ["o", 900.0]
    assert list(find({"g"})["id"]) == ["g"]             # the copy already listed stays


def test_different_houses_at_one_price_are_not_merged():
    town = {"miejscowosc": "Łochów"}
    assert len(area(Otodom=[house("a", **town)], Gratka=[house("b", powierzchnia_m2=150.0, **town)])()) == 2
    assert len(area(Otodom=[house("a", dzialka_m2=800.0)], Gratka=[house("b", dzialka_m2=900.0)])()) == 2
    assert len(area(Otodom=[house("a"), house("b")])()) == 2


def test_portal_fields_for_houses():
    oto = otodom.parse_house({"id": 1, "roomsNumber": "FOUR", "terrainAreaInSquareMeters": 900, "location": {
        "reverseGeocoding": {"locations": [{"locationLevel": "commune", "name": "Łochów"}]}}})
    assert (oto["gmina"], oto["pokoje"], oto["dzialka_m2"]) == ("Łochów", 4, 900.0)
    gr = gratka.parse_house({"idOnFrontend": "1", "numberOfRooms": "4 pokoje", "description": "x",
                             "location": {"location": ["mazowieckie", "wyszkowski", "Wyszków", "Skuszew"]}})
    assert (gr["gmina"], gr["miejscowosc"], gr["pokoje"]) == ("Wyszków", "Skuszew", 4)
    ol = olx.parse_house({"id": 1, "params": [{"key": "area", "normalizedValue": "900"}]})
    assert ol["dzialka_m2"] == 900.0
    html = ('<div data-offer-card data-id="7"><p><span>300 000</span><span>zł</span></p><p><span>5</span><span>pok.</span></p><a href="/o/dom-lochow-brzuza-1">'
            '<span class="line-clamp-1">Brzuza</span> Dom na sprzedaż przez agenta</a></div>')
    ad = adresowo.parse_page(html, adresowo.parse_house)[0][0]
    assert (ad["tytul"], ad["pokoje"], houses._adresowo_gmina(ad["url"])) == ("Brzuza Dom na sprzedaż", 5, "Łochów")


def test_job_first_run_is_not_news_and_a_blocked_portal_keeps_its_houses(tmp_path, monkeypatch):
    monkeypatch.setattr(houses_job, "HOUSES_FILE", tmp_path / "houses.json")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    results = {n: [house(n, cena_pln=1e5 * i)] for i, n in enumerate(houses.SEARCHES, 1)}
    monkeypatch.setattr(houses, "SEARCHES", {n: (lambda n=n: results[n]) for n in results})
    houses_job.main()
    first = store.load(houses_job.HOUSES_FILE)
    assert len(first) == 4 and all(r["first_seen"] < r["last_seen"] for r in first.values())

    results["OLX"] = []
    results["Gratka"].append(house("new", cena_pln=9e5))
    for _ in range(3):
        houses_job.main()
    after = store.load(houses_job.HOUSES_FILE)
    assert after["OLX"]["active"] and after["new"]["first_seen"] == after["new"]["last_seen"]
    assert "Domy, OLX" in (tmp_path / "out").read_text()
