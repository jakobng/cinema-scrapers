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


def test_athenee_parses_single_column_workshop_screening(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import athenee_francais_module as athenee

    workshop_html = """
    <html><body>
      <h2>2026年5月―12月（全10回）</h2>
      <p>＊各回13:00開場／13:30講座開始／19:00終了予定</p>
      <p><span class="date">2026年12月19日（土）</span></p>
      <table class="schedule">
        <tbody><tr><td width="500">
          <span class="futo">第10回　公開講座2026のまとめと今後の方向性を考える</span><br>
          登壇者：<b>筒井武文</b>（映画監督）、<b>諏訪敦彦</b>（映画監督）、ほか<br>
          上映作品：<b>『2/デュオ』</b>1997 諏訪敦彦［95分／35mm］、ほか
        </td></tr></tbody>
      </table>
    </body></html>
    """
    monkeypatch.setattr(athenee, "_fetch_soup", lambda _u: BeautifulSoup(workshop_html, "html.parser"))
    rows = athenee._parse_program_page("https://athenee.net/culturalcenter/program/do/documentary_workshop2026_open-lecture.html", 2026)
    assert len(rows) == 1
    assert rows[0]["movie_title"] == "2/デュオ"
    assert rows[0]["date_text"] == "2026-12-19"
    assert rows[0]["showtime"] == "13:30"
    assert rows[0]["year"] == "1997"
    assert rows[0]["runtime_min"] == "95"


def test_uplink_extracts_retrospective_slot_title_and_booking_url(monkeypatch):
    import datetime as dt
    from bs4 import BeautifulSoup
    from cinema_modules import uplink_kichijoji_module as uplink

    schedule_html = """
    <html><body>
      <h1 class="archive_header-heading">2026.12</h1>
      <div class="list-calendar-wrap">
        <div class="list-calendar-header"><p class="list-calendar-header-inner">12.12土</p></div>
        <ul>
          <li class="tagged-film"><article>
            <h1 class="list-calendar-heading"><a href="/movie/2026/34215">ジム・ジャームッシュ レトロスペクティブ2026</a></h1>
            <div class="list-calendar-inner">
              <div class="list-calendar-information">
                <p class="list-calendar-date">14:15<span>—16:13</span></p>
                <p class="list-calendar-text">【5分前開場】『パターソン』</p>
              </div>
              <p class="button-purchase"><a href="https://uplinkkichijoji.sboticket.net/reserve?schedule=17043"><span>購入する</span></a></p>
            </div>
          </article></li>
          <li class="tagged-film"><article>
            <h1 class="list-calendar-heading"><a href="/movie/2026/34097">雷電</a></h1>
            <div class="list-calendar-inner">
              <div class="list-calendar-information">
                <p class="list-calendar-date">18:00<span>—19:48</span></p>
                <p class="list-calendar-text">【上映後舞台挨拶】登壇者：『別作品』監督</p>
              </div>
              <p class="button-purchase"><a href="https://uplinkkichijoji.sboticket.net/reserve?schedule=17052"><span>購入する</span></a></p>
            </div>
          </article></li>
        </ul>
      </div>
    </body></html>
    """
    detail_retro = """
    <html><body>
      <h1 class="single-header-heading">ジム・ジャームッシュ レトロスペクティブ2026【公開記念】</h1>
      <div class="l-wysiwyg"><p>（1995年／121分／アメリカ）</p></div>
    </body></html>
    """
    detail_raiden = """
    <html><body>
      <h1 class="single-header-heading">雷電／【同時併映】『Ovis Aries』（邦題『羊』）</h1>
      <div class="l-wysiwyg"><p>（2026年／90分／日本）</p></div>
    </body></html>
    """

    def fake_fetch(url):
        if "34215" in url:
            return BeautifulSoup(detail_retro, "html.parser")
        if "34097" in url:
            return BeautifulSoup(detail_raiden, "html.parser")
        return BeautifulSoup(schedule_html, "html.parser")

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 12)

    uplink._detail_cache.clear()
    monkeypatch.setattr(uplink, "_fetch_soup", fake_fetch)
    monkeypatch.setattr(uplink.dt, "date", FakeDate)
    rows = uplink.scrape_uplink_kichijoji()
    by_time = {r["showtime"]: r for r in rows}
    assert by_time["14:15"]["movie_title"] == "パターソン"
    assert by_time["14:15"]["program_title"] == "ジム・ジャームッシュ レトロスペクティブ2026【公開記念】"
    assert by_time["14:15"]["year"] is None
    assert by_time["14:15"]["purchase_url"] == "https://uplinkkichijoji.sboticket.net/reserve?schedule=17043"
    # Talk guest notes with 『…』 must NOT override the main feature title.
    assert by_time["18:00"]["movie_title"] == "雷電／【同時併映】『Ovis Aries』（邦題『羊』）"
    assert by_time["18:00"]["purchase_url"] == "https://uplinkkichijoji.sboticket.net/reserve?schedule=17052"


def test_image_forum_extracts_single_film_program_slot_and_keeps_jp_out_of_en(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import image_forum_module as imf

    jp, en = imf.split_title("〈特集上映〉CINEMA BAND WAGON vol.2　ヴィータウタス・カトゥクス監督作品特集")
    assert en is None
    assert "CINEMA BAND WAGON vol.2" in jp
    assert imf.split_title("コール＆レスポンス CALL & RESPONSE") == ("コール＆レスポンス", "CALL & RESPONSE")
    assert imf.split_title("NAZA  ナザ") == ("ナザ", "NAZA")

    sched_html = """
    <html><body>
      <div class="schedule-day-box">
        <h2 class="schedule-day-title2">12/12(土)</h2>
        <table class="schedule-table">
          <tr>
            <td class="schebox">
              <a href="/theatre/movies/8036/">
                <div>21:00</div>
                <p>〈特集上映〉CINEMA BAND WAGON vol.2　ヴィータウタス・カトゥクス監督作品特集</p>
                <span>〜22:55</span>
                <span>「夏の終わりの訪問者」を上映</span>
              </a>
            </td>
            <td class="schebox">
              <a href="/theatre/movies/8036/">
                <div>22:00</div>
                <p>〈特集上映〉CINEMA BAND WAGON vol.2　ヴィータウタス・カトゥクス監督作品特集</p>
                <span>〜23:35</span>
                <span>「朝の火」＋「幽明の虫」を上映</span>
              </a>
            </td>
          </tr>
        </table>
      </div>
    </body></html>
    """
    monkeypatch.setattr(imf, "fetch", lambda _u: BeautifulSoup(sched_html, "html.parser"))
    monkeypatch.setattr(
        imf,
        "parse_detail",
        lambda _u: {"director": "夏の終わりの訪問者", "year": "2025", "country": None, "runtime_min": None, "synopsis": "prog"},
    )
    rows = imf.scrape()
    by_time = {r["showtime"]: r for r in rows}
    assert by_time["21:00"]["movie_title"] == "夏の終わりの訪問者"
    assert by_time["21:00"]["movie_title_en"] is None
    assert by_time["21:00"]["director"] is None
    assert by_time["21:00"]["program_title"].startswith("〈特集上映〉")
    # Multi-film double bill keeps the program title rather than slicing out one film.
    assert "ヴィータウタス・カトゥクス" in by_time["22:00"]["movie_title"]


def test_eurospace_strips_trailing_wave_dash_truncation(monkeypatch):
    import datetime as dt
    from cinema_modules import eurospace_module as euro

    html = """
    <html><body>
      <section id="schedule">
        <article>
          <h3>2026年12月15日（火）</h3>
          <table>
            <tr><td>17:15</td><td>19:20</td></tr>
            <tr>
              <td><a href="/works/detail.php?w_id=001033">ブラジル映画祭</a> 『ジーコ〜』</td>
              <td><a href="/works/detail.php?w_id=001033">ブラジル映画祭</a> 『バクラウ〜』</td>
            </tr>
          </table>
        </article>
      </section>
    </body></html>
    """

    class FakeResp:
        text = html
        encoding = "utf-8"

        def raise_for_status(self):
            pass

    monkeypatch.setattr(euro, "TODAY", dt.date(2026, 12, 15))
    monkeypatch.setattr(euro.requests, "get", lambda *a, **kw: FakeResp())
    monkeypatch.setattr(euro, "_scrape_detail", lambda _u: {"director": None, "runtime": None, "country": None, "year": None, "movie_title_en": None})
    rows = euro.scrape()
    assert [r["title"] for r in rows] == ["ジーコ", "バクラウ"]
