"""Regression tests for CI timeout retries and Eiga.com fallbacks across active Tokyo modules."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from selenium.common.exceptions import TimeoutException, WebDriverException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import audit_showtimes  # noqa: E402
from cinema_modules import (  # noqa: E402
    bunkamura_module as bunkamura,
    cinema_vera_module as cinema_vera,
    laputa_asagaya_module as laputa,
    morc_asagaya_module as morc,
    waseda_shochiku_module as waseda,
    yebisu_garden_module as yebisu,
)


EIGA_WEEKLY_HTML = """
<html><body>
  <section id="m1001">
    <h2 class="title-xlarge"><a href="/movie/1001/">静かな友人</a></h2>
    <table class="weekly-schedule">
      <tr>
        <td data-date="20261220"><span>09:30</span></td>
        <td data-date="20261221"><span>9:45</span> <span>19:00</span>～21:10</td>
        <td data-date="20261222">14:05〜16:15</td>
      </tr>
    </table>
  </section>
</body></html>
"""


class _DummyResponse:
    def __init__(self, text: str = "<html><body>ok</body></html>", status_code: int = 200):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err


def _assert_clean_fallback_rows(rows, *, cinema_name: str, expected_host: str):
    assert [(r["date_text"], r["showtime"], r["movie_title"]) for r in rows] == [
        ("2026-12-21", "09:45", "静かな友人"),
        ("2026-12-21", "19:00", "静かな友人"),
        ("2026-12-22", "14:05", "静かな友人"),
    ]
    for row in rows:
        assert row["cinema_name"] == cinema_name
        assert expected_host in (row.get("detail_page_url") or "")
        assert expected_host in (row.get("cinema_site_url") or "")
        assert not audit_showtimes.is_blocked_detail_url(row)
        assert not audit_showtimes.expected_host_mismatch(row)
        assert audit_showtimes.has_usable_link(row)


def test_shared_eiga_fallback_parses_weekly_schedule_cleanly(monkeypatch):
    from cinema_modules import eiga_fallback

    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = eiga_fallback.scrape_eiga_theater_fallback(
        "https://eiga.com/theater/13/130301/3321/",
        cinema_name="Bunkamura ル・シネマ 渋谷宮下",
        cinema_site_url="https://www.bunkamura.co.jp/cinema_miyashita/",
        detail_page_url="https://www.bunkamura.co.jp/cinema_miyashita/",
        max_days=7,
        today=dt.date(2026, 12, 21),
    )
    _assert_clean_fallback_rows(
        rows,
        cinema_name="Bunkamura ル・シネマ 渋谷宮下",
        expected_host="bunkamura.co.jp",
    )


def test_bunkamura_retries_timeout_and_falls_back_to_eiga_on_ci_block(monkeypatch):
    from cinema_modules import eiga_fallback

    calls = {"n": 0}

    def flaky_get(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise requests.ConnectTimeout("timed out")
        return _DummyResponse("[]")

    monkeypatch.setattr(bunkamura.requests, "get", flaky_get)
    assert bunkamura._fetch("https://www.bunkamura.co.jp/test", attempts=2, retry_delay=0) == "[]"
    assert calls["n"] == 2

    # HTTP 404 must not be retried so missing time snippets stay fast.
    not_found_calls = {"n": 0}

    def missing_get(*_args, **_kwargs):
        not_found_calls["n"] += 1
        return _DummyResponse("not found", status_code=404)

    monkeypatch.setattr(bunkamura.requests, "get", missing_get)
    assert bunkamura._grab_times("/missing.html") == []
    assert not_found_calls["n"] == 1

    # When JSON_FEED times out completely, fall back to Eiga.com instead of raising FAILURE.
    monkeypatch.setattr(
        bunkamura,
        "_fetch",
        lambda *_a, **_kw: (_ for _ in ()).throw(requests.ConnectTimeout("CI IP blocked")),
    )
    monkeypatch.setattr(eiga_fallback, "_today_jst", lambda: dt.date(2026, 12, 21))
    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = bunkamura.scrape_bunkamura(days_ahead=7)
    _assert_clean_fallback_rows(
        rows,
        cinema_name=bunkamura.CINEMA_NAME,
        expected_host="bunkamura.co.jp",
    )


def test_laputa_retries_timeout_and_falls_back_to_eiga_on_ci_block(monkeypatch):
    from cinema_modules import eiga_fallback

    laputa._soup_cache.clear()
    calls = {"n": 0}

    def flaky_get(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise requests.ConnectTimeout("timed out")
        return _DummyResponse("<html><body>ok</body></html>")

    monkeypatch.setattr(laputa.requests, "get", flaky_get)
    assert laputa._fetch_soup("https://www.laputa-jp.com/test", attempts=2, retry_delay=0) is not None
    assert calls["n"] == 2

    monkeypatch.setattr(laputa, "_fetch_soup", lambda _url: None)
    monkeypatch.setattr(eiga_fallback, "_today_jst", lambda: dt.date(2026, 12, 21))
    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = laputa.scrape_laputa_asagaya()
    _assert_clean_fallback_rows(
        rows,
        cinema_name=laputa.CINEMA_NAME,
        expected_host="laputa-jp.com",
    )


def test_waseda_retries_timeout_and_falls_back_to_eiga_on_ci_block(monkeypatch):
    from cinema_modules import eiga_fallback

    calls = {"n": 0}

    def flaky_get(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise requests.ConnectTimeout("timed out")
        return _DummyResponse("<html><body>ok</body></html>")

    monkeypatch.setattr(waseda.requests, "get", flaky_get)
    assert waseda._fetch_soup(waseda.BASE_URL, attempts=2, retry_delay=0) is not None
    assert calls["n"] == 2

    monkeypatch.setattr(waseda, "_fetch_soup", lambda *_a, **_kw: None)
    monkeypatch.setattr(eiga_fallback, "_today_jst", lambda: dt.date(2026, 12, 21))
    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = waseda.scrape_waseda_shochiku()
    _assert_clean_fallback_rows(
        rows,
        cinema_name=waseda.CINEMA_NAME,
        expected_host="wasedashochiku.co.jp",
    )


def test_yebisu_falls_back_to_eiga_on_selenium_timeouts_and_driver_errors(monkeypatch):
    from cinema_modules import eiga_fallback

    class _TimeoutDriver:
        def __init__(self):
            self.gets = 0
            self.quit_called = False

        def get(self, _url):
            self.gets += 1
            raise TimeoutException("page load timed out")

        def quit(self):
            self.quit_called = True

    driver = _TimeoutDriver()
    monkeypatch.setattr(yebisu, "_init_driver", lambda: driver)
    monkeypatch.setattr(eiga_fallback, "_today_jst", lambda: dt.date(2026, 12, 21))
    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = yebisu.scrape_yebisu_garden_cinema(days_ahead=5)
    assert driver.quit_called
    assert driver.gets <= 2  # breaks early on consecutive CI timeouts
    _assert_clean_fallback_rows(
        rows,
        cinema_name=yebisu.CINEMA_NAME,
        expected_host="unitedcinemas.jp",
    )

    # Also falls back cleanly if Chrome driver initialization itself fails.
    monkeypatch.setattr(
        yebisu,
        "_init_driver",
        lambda: (_ for _ in ()).throw(WebDriverException("chrome failed")),
    )
    rows2 = yebisu.scrape_yebisu_garden_cinema(days_ahead=5)
    _assert_clean_fallback_rows(
        rows2,
        cinema_name=yebisu.CINEMA_NAME,
        expected_host="unitedcinemas.jp",
    )


def test_morc_retries_timeout_and_falls_back_to_eiga_on_ci_block(monkeypatch):
    from cinema_modules import eiga_fallback

    calls = {"n": 0}

    def flaky_get(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise requests.ConnectTimeout("timed out")
        return _DummyResponse("<html><body>ok</body></html>")

    monkeypatch.setattr(morc.requests, "get", flaky_get)
    assert morc.fetch_soup(morc.LIST_URL, attempts=2, retry_delay=0) is not None
    assert calls["n"] == 2

    monkeypatch.setattr(morc, "fetch_soup", lambda *_a, **_kw: None)
    monkeypatch.setattr(eiga_fallback, "_today_jst", lambda: dt.date(2026, 12, 21))
    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = morc.fetch_morc_asagaya_showings()
    _assert_clean_fallback_rows(
        rows,
        cinema_name="Morc阿佐ヶ谷",
        expected_host="morc-asagaya.com",
    )


def test_cinema_vera_sends_user_agent_retries_and_falls_back_to_eiga_on_ci_block(monkeypatch):
    from cinema_modules import eiga_fallback

    seen_headers = []

    def flaky_get(_url, **kwargs):
        seen_headers.append(kwargs.get("headers") or {})
        if len(seen_headers) == 1:
            raise requests.ConnectTimeout("timed out")
        return _DummyResponse("<html><body>ok</body></html>")

    monkeypatch.setattr(cinema_vera.requests, "get", flaky_get)
    assert cinema_vera.fetch_soup(cinema_vera.BASE_URL, attempts=2, retry_delay=0) is not None
    assert len(seen_headers) == 2
    assert "Mozilla" in seen_headers[0].get("User-Agent", "")

    monkeypatch.setattr(cinema_vera, "fetch_soup", lambda *_a, **_kw: None)
    monkeypatch.setattr(eiga_fallback, "_today_jst", lambda: dt.date(2026, 12, 21))
    monkeypatch.setattr(
        eiga_fallback,
        "fetch_eiga_soup",
        lambda _url: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    rows = cinema_vera.scrape_cinema_vera()
    _assert_clean_fallback_rows(
        rows,
        cinema_name=cinema_vera.CINEMA_NAME,
        expected_host="cinemavera.com",
    )
