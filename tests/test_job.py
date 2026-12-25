"""The nightly job: what is announced, remembered and reported as a problem."""
import json

import pandas as pd
import pytest

import scraper_job
from liwiec import notifier, rating, store


def listing(id, zrodlo, na_liwcu=True):
    return {"id": id, "zrodlo": zrodlo, "tytul": id, "miejscowosc": "Loretto", "odcinek": "Dolny bieg",
            "url": "", "cena_pln": 100.0, "powierzchnia_m2": 1000.0, "cena_za_m2": 0.1,
            "data_dodania": None, "na_liwcu": na_liwcu}


ALL_PORTALS = [listing(n, n) for n in scraper_job.SCRAPERS]

NONE = pd.DataFrame()
mailed = {}      # what the last email was given


@pytest.fixture
def job(tmp_path, monkeypatch):
    """run(rows, mail_ok) → (seen ids, history, reported problems)"""
    history, output = {}, tmp_path / "output"
    mailed.clear()
    monkeypatch.setattr(scraper_job, "SEEN_IDS_FILE", tmp_path / "seen.json")
    monkeypatch.setattr(scraper_job, "email_configured", lambda: True)
    monkeypatch.setattr(store, "load", lambda: history)
    monkeypatch.setattr(store, "save", lambda h: None)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    def run(rows, mail_ok=True):
        output.write_text("")
        mailed.clear()
        monkeypatch.setattr(scraper_job, "scrape_portals", lambda **kw: pd.DataFrame(rows))
        monkeypatch.setattr(scraper_job, "send_digest",
                            lambda new, drops, ratings: mailed.update(
                                new=new, drops=drops, ratings=ratings) or mail_ok)
        scraper_job.main()
        seen = scraper_job.SEEN_IDS_FILE
        return set(json.loads(seen.read_text())) if seen.exists() else set(), history, output.read_text()

    return run


def test_listings_stay_new_until_the_email_goes_out(job):
    seen, history, problems = job(ALL_PORTALS, mail_ok=False)
    assert seen == set() and len(history) == 4      # on the site, but not announced yet
    assert "Email nie wyszedł" in problems

    seen, _, problems = job(ALL_PORTALS)
    assert seen == set(scraper_job.SCRAPERS) and problems == ""


def test_portal_that_stops_matching_is_reported_and_kept(job):
    others = [r for r in ALL_PORTALS if r["zrodlo"] != "Otodom"]
    job(others + [listing(f"o{i}", "Otodom") for i in range(3)])

    for _ in range(3):
        _, history, problems = job(others + [listing("x", "Otodom", na_liwcu=False)])
        assert "Otodom: żadne ogłoszenie nie pasuje" in problems
    assert all(history[f"o{i}"]["active"] for i in range(3))


def test_empty_scrape_is_a_problem(job):
    assert "Żaden portal" in job([])[2]


def test_email_rates_new_plots_against_the_whole_history(job):
    def plot(i, price):
        return {**listing(f"p{i}", "OLX"), "cena_pln": price, "powierzchnia_m2": 1000.0 + i}

    others = [r for r in ALL_PORTALS if r["zrodlo"] != "OLX"]
    old = others + [plot(i, 100_000.0) for i in range(5)]
    job(old)
    job(old + [plot(9, 60_000.0)])
    assert mailed["ratings"]["p9"] == {"level": "deal", "pct": "−40%", "label": "okazja"}

    html = notifier._build_html(pd.DataFrame([plot(9, 60_000.0)]), NONE, mailed["ratings"])
    assert "−40%" in html and "okazja" in html
    assert "Ocena" not in notifier._build_html(pd.DataFrame([plot(9, 60_000.0)]), NONE)


def test_email_goes_out_without_ratings_when_rating_fails(job, monkeypatch, tmp_path):
    monkeypatch.setattr(rating, "SCRIPT", tmp_path / "missing.mjs")
    seen, _, problems = job(ALL_PORTALS)
    assert mailed["ratings"] is None and seen == set(scraper_job.SCRAPERS)
    assert "Nie udało się policzyć ocen" in problems


def at_price(price, id="OLX"):
    """All portals, with one plot at the given price"""
    return [{**r, "cena_pln": price} if r["id"] == id else r for r in ALL_PORTALS]


def dropped():
    """[(id, price before, price now)] in the last email"""
    df = mailed.get("drops", NONE)
    return [] if df.empty else list(df[["id", "drop_from", "cena_pln"]].itertuples(index=False, name=None))


def test_price_drop_is_emailed_once(job):
    job(at_price(200.0))
    assert dropped() == []
    _, history, _ = job(at_price(150.0))
    assert mailed["new"].empty and dropped() == [("OLX", 200.0, 150.0)]
    assert "drop_from" not in history["OLX"]
    job(at_price(150.0))
    assert mailed == {}
    job(at_price(180.0))        # a rise is not news
    assert mailed == {}


def test_price_drop_waits_for_the_email_to_go_out(job):
    job(at_price(200.0))
    job(at_price(150.0), mail_ok=False)
    job(at_price(140.0), mail_ok=False)
    job(at_price(140.0))
    assert dropped() == [("OLX", 200.0, 140.0)]

    job(at_price(120.0), mail_ok=False)
    job(at_price(140.0))        # back where it was: nothing to announce
    assert mailed == {}


def test_plot_not_announced_yet_is_emailed_as_new_only(job):
    job(at_price(200.0), mail_ok=False)
    job(at_price(150.0))
    assert "OLX" in set(mailed["new"]["id"]) and dropped() == []


def test_drop_on_two_portals_is_one_row(job):
    def both(price):
        return at_price(price) + [{**listing("g2", "Gratka"), "cena_pln": price}]

    job(both(200.0))
    _, history, _ = job(both(150.0))
    assert len(dropped()) == 1
    assert not any("drop_from" in r for r in history.values())


def test_email_shows_old_price_and_drop():
    drop = pd.DataFrame([{**listing("a", "OLX"), "cena_pln": 100_000.0, "drop_from": 110_000.0}])
    html = notifier._build_html(NONE, drop)
    assert "110 000 PLN</s>" in html and "−10 000 PLN (−9%)" in html
    assert "Obniżki cen" in html and "Nowe działki" not in html
    assert "Obniżki cen" not in notifier._build_html(pd.DataFrame(ALL_PORTALS), NONE)


@pytest.mark.parametrize("new, drops, subject", [
    (1, 0, "🌊 1 nowa działka nad Liwcem"),
    (3, 1, "🌊 3 nowe działki i 1 obniżka ceny nad Liwcem"),
    (12, 5, "🌊 12 nowych działek i 5 obniżek cen nad Liwcem"),
    (0, 22, "📉 22 obniżki cen nad Liwcem"),
])
def test_subject(new, drops, subject):
    assert notifier._subject(new, drops) == subject


class FakeSMTP:
    def __init__(self, fail_at=None):
        self.fail_at, self.sent = fail_at, 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.fail_at == "quit" and exc[0] is None:
            raise notifier.smtplib.SMTPServerDisconnected("closed")

    def login(self, *a):
        if self.fail_at == "login":
            raise notifier.smtplib.SMTPServerDisconnected("Connection unexpectedly closed")

    def sendmail(self, *a):
        self.sent += 1


def test_email_falls_back_to_the_other_port_and_never_sends_twice(monkeypatch):
    for k in ("GMAIL_USER", "GMAIL_APP_PASSWORD", "NOTIFY_EMAIL"):
        monkeypatch.setenv(k, "x@example.com")
    monkeypatch.setattr(notifier.time, "sleep", lambda s: None)
    df = pd.DataFrame(ALL_PORTALS)
    ssl, tls = FakeSMTP("login"), FakeSMTP()
    monkeypatch.setattr(notifier, "_connect_ssl", lambda: ssl)
    monkeypatch.setattr(notifier, "_connect_starttls", lambda: tls)
    assert notifier.send_digest(df, NONE) and (ssl.sent, tls.sent) == (0, 1)

    ssl.fail_at = "quit"
    assert notifier.send_digest(df, NONE) and (ssl.sent, tls.sent) == (1, 1)

    ssl.fail_at = tls.fail_at = "login"
    assert not notifier.send_digest(df, NONE)
