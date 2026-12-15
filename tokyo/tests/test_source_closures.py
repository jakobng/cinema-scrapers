"""Official closures must expire or disappear, rather than hide later failures."""
from datetime import date
from pathlib import Path
import sys
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cinema_modules import (
    bluestudio_module as blue,
    cine_switch_ginza_module as cine_switch,
    musashino_kan_module as musashino,
)


def test_musashino_needs_both_a_current_closure_banner_and_no_current_films(monkeypatch):
    def check(markup):
        monkeypatch.setattr(musashino, "_fetch_soup", lambda _: BeautifulSoup(markup, "html.parser"))
        return musashino.current_closure_reason()
    assert check('<div class="module-hero"><h4 class="title">臨時休館のお知らせ</h4></div><p>上映中の作品はありません。</p>')
    assert check('<div class="old-news">臨時休館のお知らせ</div><p>上映中の作品はありません。</p>') is None
    assert check('<div class="module-hero"><h4 class="title">臨時休館のお知らせ</h4></div><p>上映中の作品：A Film</p>') is None
    monkeypatch.setattr(musashino, "_fetch_soup", lambda _: None)
    assert musashino.current_closure_reason() is None


def test_blue_studio_pause_expires_at_its_announced_end(monkeypatch):
    soup = BeautifulSoup('''<p>※2026/10/14（水）〜2026/11/3（火）の間は一般公開審査会場として使用するため通常上映の予定はございません。通常上映再開は2026/11/4（水）以降を予定しております。</p>''', "html.parser")
    monkeypatch.setattr(blue, "fetch_soup", lambda _: soup)
    assert blue.current_closure_reason(today=date(2026, 10, 17))
    assert blue.current_closure_reason(today=date(2026, 11, 4)) is None


def test_verified_closure_is_a_note_and_a_missing_notice_remains_a_warning(monkeypatch):
    import main_scraper
    monkeypatch.setitem(main_scraper.LIVE_CLOSURE_CHECKS, "Shinjuku Musashino-kan", lambda: "Official temporary closure")
    report = main_scraper.ScrapeReport()
    report.add("Shinjuku Musashino-kan", "SUCCESS", 0)
    assert report.print_summary() == ([], [])
    assert report.results[0]["status"] == "DARK"
    monkeypatch.setitem(main_scraper.LIVE_CLOSURE_CHECKS, "Shinjuku Musashino-kan", lambda: None)
    report = main_scraper.ScrapeReport()
    report.add("Shinjuku Musashino-kan", "SUCCESS", 0)
    assert len(report.print_summary()[1]) == 1


def test_cine_switch_ginza_recognises_official_closure_notice(monkeypatch):
    def check(markup):
        monkeypatch.setattr(cine_switch, "_fetch_homepage_soup", lambda: BeautifulSoup(markup, "html.parser"))
        return cine_switch.current_closure_reason()

    assert check("<div>シネスイッチ銀座 閉館のお知らせ</div><p>上映中の映画情報はありません</p>")
    assert check("<div>シネスイッチ銀座 閉館のお知らせ</div><p>上映中: テスト作品</p>") is None
    assert check("<div>お知らせ</div><p>上映中の映画情報はありません</p>") is None
    monkeypatch.setattr(cine_switch, "_fetch_homepage_soup", lambda: None)
    assert cine_switch.current_closure_reason() is None


def test_cine_switch_ginza_recognises_memorial_archive_homepage(monkeypatch):
    def check(markup):
        monkeypatch.setattr(cine_switch, "_fetch_homepage_soup", lambda: BeautifulSoup(markup, "html.parser"))
        return cine_switch.current_closure_reason()

    archive_html = (
        '<div class="topCenterTxt"><p>'
        "シネスイッチ銀座は2026年10月25日をもって閉館いたしました。<br>"
        "これまで当館で上映した作品を、皆さまに観ていただいた記録として残します。"
        "</p></div>"
        '<form action="https://cineswitch.com/movie_past_year"><select><option>上映年代</option></select></form>'
    )
    assert check(archive_html)
    # Fail closed if a current-showing section or /movie_now link reappears.
    assert check(archive_html + '<p>上映中: テスト作品</p>') is None
    assert check(archive_html + '<a href="https://cineswitch.com/movie_now">上映中の作品</a>') is None
    assert check(archive_html + '<a href="/movie_now">Now Showing</a>') is None


def test_cine_switch_ginza_homepage_fetch_retries_transient_error(monkeypatch):
    import requests

    class _OkResp:
        content = b"<html><body><p>OK</p></body></html>"

        def raise_for_status(self):
            return None

    calls = {"count": 0}

    def fake_get(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise requests.HTTPError("500 Server Error")
        return _OkResp()

    monkeypatch.setattr(cine_switch.requests, "get", fake_get)
    soup = cine_switch._fetch_homepage_soup(attempts=2, retry_delay=0)
    assert soup is not None
    assert calls["count"] == 2

    def always_fail(*args, **kwargs):
        raise requests.HTTPError("500 Server Error")

    monkeypatch.setattr(cine_switch.requests, "get", always_fail)
    assert cine_switch._fetch_homepage_soup(attempts=2, retry_delay=0) is None


def test_cine_switch_registered_and_novecento_not_stale_dark():
    import main_scraper

    assert "Cine Switch Ginza" in main_scraper.LIVE_CLOSURE_CHECKS
    assert "Institut Francais Tokyo" in main_scraper.LIVE_CLOSURE_CHECKS
    assert "Athenee Francais" in main_scraper.LIVE_CLOSURE_CHECKS
    assert "Cinema Novecento" not in main_scraper.KNOWN_DARK


def test_athenee_francais_recognises_verified_empty_programme_window(monkeypatch):
    from cinema_modules import athenee_francais_module as athenee

    index_html = """
    <div id="year"><h1>2026</h1><a href="2026/schedule1011122026.html">10月.11月.12月</a></div>
    """
    quarter_html = """
    <div id="headline"><div id="article"><a href="../program/ta/test.html">詳細</a></div></div>
    """
    program_html = """
    <h2>2026年12月2日（水）―9日（水）</h2>
    <span class="date">12月9日（水）</span>
    <table class="schedule"><tr><td>15:30</td><td><span class="futo">『さようなら十七歳』</span></td></tr></table>
    """

    def fake_fetch(url):
        if url.endswith("schedule.html"):
            return BeautifulSoup(index_html, "html.parser")
        if "schedule1011122026" in url:
            return BeautifulSoup(quarter_html, "html.parser")
        return BeautifulSoup(program_html, "html.parser")

    monkeypatch.setattr(athenee, "_fetch_soup", fake_fetch)
    reason = athenee.current_closure_reason(today=date(2026, 12, 20))
    assert reason and "2026-12-09" in reason
    # Fail closed if a future screening exists.
    assert athenee.current_closure_reason(today=date(2026, 12, 8)) is None
    # Fail closed if latest historical screening is stale (>120 days).
    assert athenee.current_closure_reason(today=date(2027, 6, 1)) is None
    # Fail closed when unreachable.
    monkeypatch.setattr(athenee, "_fetch_soup", lambda _u: None)
    assert athenee.current_closure_reason(today=date(2026, 12, 20)) is None
