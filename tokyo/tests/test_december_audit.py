"""Regressions for CinemaTokyo December 2026 audit findings."""
from pathlib import Path
import sys

TOKYO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOKYO))

import audit_showtimes  # noqa: E402
import build_site  # noqa: E402
from cinema_modules import cinema_amigo_module as amigo  # noqa: E402
from cinema_modules import kino_cinema_module as kino  # noqa: E402


EIGALAND_KINO_HTML = """
<html><body>
  <nav>
    <a class="cv-date" href="?date=2026/12/09">水 本日</a>
    <a class="cv-date" href="?date=2026/12/10">木 明日</a>
  </nav>
  <div class="cv-row">
    <div class="cv-row-title">
      <a class="cv-row-name" href="/movie/222466">RYUJI 竜二</a>
    </div>
    <div class="cv-track">
      <a class="cv-chip open" href="https://app.eigaland.com/booking?&scheduleId=abc123">10:10<span class="cv-chip-end">〜11:46</span></a>
      <a class="cv-chip open" href="https://app.eigaland.com/booking?&scheduleId=abc456">18:20<span class="cv-chip-end">〜19:56</span></a>
    </div>
  </div>
</body></html>
"""


def test_kino_cinema_falls_back_to_eigaland_when_direct_site_is_unreachable(monkeypatch):
    def fake_fetch(url):
        if "kinocinema.jp" in url:
            return None
        from bs4 import BeautifulSoup
        return BeautifulSoup(EIGALAND_KINO_HTML, "html.parser")

    monkeypatch.setattr(kino, "fetch_soup", fake_fetch)
    rows = kino.scrape_location("shinjuku", "kino cinéma新宿")
    assert len(rows) == 4
    assert rows[0]["cinema_name"] == "kino cinéma新宿"
    assert rows[0]["movie_title"] == "RYUJI 竜二"
    assert rows[0]["date_text"] == "2026-12-09"
    assert rows[0]["showtime"] == "10:10"
    assert rows[0]["cinema_site_url"] == "https://kinocinema.jp/shinjuku/"
    assert rows[0]["detail_page_url"] == "https://kinocinema.jp/shinjuku/"
    assert rows[0]["purchase_url"] == "https://app.eigaland.com/booking?&scheduleId=abc123"
    assert not audit_showtimes.is_blocked_detail_url(rows[0])


def test_kino_cinema_fetch_soup_decodes_utf8_without_charset_header(monkeypatch):
    class FakeResp:
        content = '<meta charset="utf-8"><a class="cv-row-name">RYUJI 竜二</a>'.encode("utf-8")
        encoding = "ISO-8859-1"
        text = content.decode("ISO-8859-1")

        def raise_for_status(self):
            pass

    monkeypatch.setattr(kino.requests, "get", lambda *a, **kw: FakeResp())
    soup = kino.fetch_soup("https://eigaland.com/cinema/1001")
    assert soup.select_one("a.cv-row-name").get_text() == "RYUJI 竜二"


def test_cinema_amigo_pdf_skips_date_range_headers():
    assert amigo._clean_pdf_movie_title("12 / 26 （土） ～ 1 / 9 （土）") == ""
    assert amigo._clean_pdf_movie_title("12/26(土)〜1/9(土)") == ""
    assert amigo._clean_pdf_movie_title("12/30(水)") == ""
    assert amigo._clean_pdf_movie_title("12人の怒れる男") == "12人の怒れる男"


def test_athenee_and_bacchus_have_stable_named_cinema_slugs():
    assert build_site.cinema_slug("アテネ・フランセ文化センター") == "athenee-francais"
    assert build_site.cinema_slug("高円寺シアターバッカス") == "koenji-theater-bacchus"


def test_static_pages_include_favicon_and_cinema_official_site_fallback():
    html_head = build_site.head("Title", "Desc", "https://cinematokyo.com/today/", "https://cinematokyo.com")
    assert '<link rel="icon"' in html_head

    for cname in ("角川シネマ有楽町", "シネマ・ノヴェチェント", "高円寺シアターバッカス", "アテネ・フランセ文化センター"):
        assert audit_showtimes.CINEMA_SITE_FALLBACKS.get(cname), cname

    cinema_page = build_site.render_cinema_page(
        "高円寺シアターバッカス",
        {"name": "高円寺シアターバッカス", "showings": [], "meta": {}},
        "koenji-theater-bacchus",
        {},
        {},
        "https://cinematokyo.com",
        "2026-12-09",
    )
    assert 'href="https://bacchus-tokyo.com/"' in cinema_page
    assert "公式サイト →" in cinema_page


def test_kino_clean_text_normalizes_nfd_katakana_to_nfc():
    assert kino.clean_text("アメリ テ\u3099シ\u3099タルリマスター版") == "アメリ デジタルリマスター版"


def test_laputa_asagaya_has_official_site_fallback_and_emits_cinema_site_url(monkeypatch):
    from bs4 import BeautifulSoup
    import datetime as dt
    from cinema_modules import laputa_asagaya_module as laputa

    assert audit_showtimes.CINEMA_SITE_FALLBACKS.get("ラピュタ阿佐ヶ谷") == "https://www.laputa-jp.com/"
    assert audit_showtimes.has_usable_link({"cinema_name": "ラピュタ阿佐ヶ谷", "movie_title": "荷車の歌", "detail_page_url": ""})

    html = """
    <html><body>
    <table class="px12">
      <tr><td>12/16</td><td>12/17</td><td>12/18</td></tr>
      <tr><td colspan="3">10:30</td></tr>
      <tr><td colspan="1"><p>荷車の歌</p><p>1959年</p></td><td></td><td></td></tr>
    </table>
    </body></html>
    """
    monkeypatch.setattr(laputa, "_fetch_soup", lambda _u: BeautifulSoup(html, "html.parser"))
    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 15)
    monkeypatch.setattr(laputa.dt, "date", FakeDate)
    rows = laputa.scrape_laputa_asagaya()
    assert any(r["movie_title"] == "荷車の歌" and r.get("cinema_site_url") == laputa.BASE_URL for r in rows)
