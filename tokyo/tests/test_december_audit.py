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


def test_cinema_novecento_parses_on_the_hour_times_and_skips_talk_show_ticket_tiers(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import cinema_novecento_module as novo

    p_hour = novo.parse_item_title("12/19 9時〜「超塑性変形」", year=2026)
    assert p_hour == {"date_iso": "2026-12-19", "time": "09:00", "movie_title": "超塑性変形"}

    p_aux = novo.parse_item_title("12/20 11時〜「超塑性変形」補助席", year=2026)
    assert p_aux == {"date_iso": "2026-12-20", "time": "11:00", "movie_title": "超塑性変形"}

    p_jan = novo.parse_item_title("1/5 18時〜「おばあちゃんの秘密」", year=2027)
    assert p_jan == {"date_iso": "2027-01-05", "time": "18:00", "movie_title": "おばあちゃんの秘密"}

    # Quoted film screenings that also include a talk show must be preserved.
    p_film_talk = novo.parse_item_title("1/10 13時30分〜「祭りの準備」トークショー付", year=2027)
    assert p_film_talk == {"date_iso": "2027-01-10", "time": "13:30", "movie_title": "祭りの準備"}

    # Standalone non-film talk-show / party ticket tiers must not be scraped as duplicate films.
    assert novo.parse_item_title("1/10 15時45分〜江藤潤さんスペシャルトークショー", year=2027) is None
    assert novo.parse_item_title("1/10 15時45分〜江藤潤さんスペシャルトークショー新年会込", year=2027) is None

    home_html = """
    <html><body>
      <select name="cid">
        <option value="2996423,0">2026年12月上映</option>
        <option value="2996424,0">2027年1月上映</option>
      </select>
    </body></html>
    """
    dec_html = """
    <html><body>
      <div class="product_item"><div class="name"><a href="?pid=1">12/20 11時〜「超塑性変形」</a></div><span>SOLD OUT</span></div>
      <div class="product_item"><div class="name"><a href="?pid=2">12/20 11時〜「超塑性変形」補助席</a></div><span>販売中</span></div>
    </body></html>
    """
    jan_html = """
    <html><body>
      <div class="product_item"><div class="name"><a href="?pid=3">1/5 18時〜「おばあちゃんの秘密」</a></div><span>販売中</span></div>
      <div class="product_item"><div class="name"><a href="?pid=4">1/10 15時45分〜江藤潤さんスペシャルトークショー</a></div><span>販売中</span></div>
      <div class="product_item"><div class="name"><a href="?pid=5">1/10 15時45分〜江藤潤さんスペシャルトークショー新年会込</a></div><span>販売中</span></div>
    </body></html>
    """

    class FakeDatetime:
        @classmethod
        def now(cls):
            import datetime as dt
            return dt.datetime(2026, 12, 13, 9, 0)

    def fake_fetch(url, encoding="euc-jp"):
        if "cbid=2996423" in url:
            return BeautifulSoup(dec_html, "html.parser")
        if "cbid=2996424" in url:
            return BeautifulSoup(jan_html, "html.parser")
        return BeautifulSoup(home_html, "html.parser")

    monkeypatch.setattr(novo, "datetime", FakeDatetime)
    monkeypatch.setattr(novo, "fetch_soup", fake_fetch)
    rows = novo.scrape_cinema_novecento()
    assert [(r["date_text"], r["showtime"], r["movie_title"]) for r in rows] == [
        ("2026-12-20", "11:00", "超塑性変形"),
        ("2027-01-05", "18:00", "おばあちゃんの秘密"),
    ]
    # Deduplicated 12/20 slot prefers the purchasable 補助席 ticket URL over SOLD OUT.
    assert rows[0]["purchase_url"] == "https://cinema1900.shop-pro.jp/?pid=2"


def test_theatre_shinjuku_decodes_utf8_js_and_falls_back_to_base_00_detail_page(monkeypatch):
    import json
    from cinema_modules import theatre_shinjuku_module as ts

    utf8_payload = json.dumps({"movies": {"1373802": [{"name": "ﾎﾟｴﾄﾘｰｴﾝｼﾞｪﾙ[1215短編併映]"}]}}, ensure_ascii=False).encode("utf-8")
    sjis_payload = '{"name": "南極料理人"}'.encode("cp932")

    class FakeResp:
        def __init__(self, raw):
            self.content = raw
            self.encoding = None

        @property
        def text(self):
            return self.content.decode(self.encoding or "utf-8", errors="replace")

        def raise_for_status(self):
            pass

    monkeypatch.setattr(ts.requests, "get", lambda *a, **kw: FakeResp(utf8_payload))
    decoded_utf8 = ts._fetch_content("https://ttcg.jp/data/theatre_shinjuku.js", is_json=True)
    assert "ﾎﾟｴﾄﾘｰｴﾝｼﾞｪﾙ[1215短編併映]" in decoded_utf8

    monkeypatch.setattr(ts.requests, "get", lambda *a, **kw: FakeResp(sjis_payload))
    decoded_sjis = ts._fetch_content("https://ttcg.jp/data/theatre_shinjuku.js", is_json=True)
    assert "南極料理人" in decoded_sjis

    # Regular ASCII spaces in valid titles must never be mistaken for U+FFFD mojibake.
    assert not ts._looks_shiftjis_mojibake("劇場版 ブルーインパルスの空へ")
    assert not ts._looks_shiftjis_mojibake("南極料理人 ４Kリマスター")
    assert ts._looks_shiftjis_mojibake("broken\ufffdtitle")

    schedule = {
        "dates": [
            {"date_year": "2026", "date_month": "12", "date_day": "15", "movie": ["1373802", "1381900", "1381901", "9999901", "8888800"]},
        ],
        "movies": {
            "1373802": [{"name": "ﾎﾟｴﾄﾘｰｴﾝｼﾞｪﾙ[1215短編併映]", "running_time": 122}],
            "1381900": [{"name": "ULTRAMAN【トークショー付特別上映会】", "running_time": 97}],
            "1381901": [{"name": "ULTRAMAN【上映会のみ】", "running_time": 97}],
            "9999901": [{"name": "無関係な作品[1215イベント]", "running_time": 90}],
            "8888800": [{"name": "スペシャルトークショー", "running_time": 60}],
        },
        "screens": {
            "1373802-2026-12-15": [{"time": [{"start_time_hour": 18, "start_time_minute": 20}]}],
            "1381900-2026-12-15": [{"time": [{"start_time_hour": 18, "start_time_minute": 30}]}],
            "1381901-2026-12-15": [{"time": [{"start_time_hour": 21, "start_time_minute": 20}]}],
            "9999901-2026-12-15": [{"time": [{"start_time_hour": 12, "start_time_minute": 0}]}],
            "8888800-2026-12-15": [{"time": [{"start_time_hour": 14, "start_time_minute": 0}]}],
        },
    }
    detail_pages = {
        "https://ttcg.jp/theatre_shinjuku/movie/1373800.html": {
            "movie_title": "ポエトリーエンジェル",
            "director": "飯塚俊光",
            "year": "2017",
            "country": "日本",
            "synopsis": "synopsis",
        },
        "https://ttcg.jp/theatre_shinjuku/movie/1381900.html": {
            "movie_title": "ULTRAMAN",
            "director": "小中和哉",
            "year": "2004",
            "country": "日本",
            "synopsis": "synopsis",
        },
        "https://ttcg.jp/theatre_shinjuku/movie/9999900.html": {
            "movie_title": "全く別の映画",
            "director": None,
            "year": None,
            "country": None,
            "synopsis": None,
        },
    }

    monkeypatch.setattr(ts, "_fetch_content", lambda *a, **kw: json.dumps(schedule, ensure_ascii=False))
    monkeypatch.setattr(ts, "_parse_detail_page", lambda url, cache: dict(detail_pages.get(url, {})))

    rows = ts.scrape_theatre_shinjuku(max_days=1)
    by_time = {r["showtime"]: r for r in rows}
    assert set(by_time.keys()) == {"12:00", "18:20", "18:30", "21:20"}
    assert by_time["18:20"]["movie_title"] == "ポエトリーエンジェル"
    assert by_time["18:20"]["detail_page_url"] == "https://ttcg.jp/theatre_shinjuku/movie/1373800.html"
    assert by_time["18:30"]["movie_title"] == "ULTRAMAN"
    assert by_time["21:20"]["movie_title"] == "ULTRAMAN"
    assert by_time["21:20"]["detail_page_url"] == "https://ttcg.jp/theatre_shinjuku/movie/1381900.html"
    assert by_time["12:00"]["movie_title"] == "無関係な作品"
    assert by_time["12:00"]["detail_page_url"] == "https://ttcg.jp/theatre_shinjuku/"


def test_tollywood_emits_official_site_fallback_for_program_without_eiga_movie_link(monkeypatch):
    from cinema_modules import tollywood_module as tolly

    html = """
    <html><body>
      <section data-title="《Oh Hey Doのビデオジャーニー vol.2 with Transfiguration：Aプログラム》">
        <h2>《Oh Hey Doのビデオジャーニー vol.2 with Transfiguration：Aプログラム》</h2>
        <div class="theater-wrapper">
          <div class="movie-image">
            <img src="https://media.eiga.com/images/movie/noimg/320.png" />
          </div>
          <div class="movie-schedule">
            <table class="weekly-schedule">
              <tr><td>12/18（金） 19:00</td></tr>
            </table>
          </div>
        </div>
      </section>
    </body></html>
    """

    class FakeResp:
        text = html

        def raise_for_status(self):
            pass

    monkeypatch.setattr(tolly.requests, "get", lambda *a, **kw: FakeResp())
    rows = tolly.scrape_tollywood()
    assert len(rows) == 1
    assert rows[0]["movie_title"] == "《Oh Hey Doのビデオジャーニー vol.2 with Transfiguration：Aプログラム》"
    assert rows[0]["showtime"] == "19:00"
    assert rows[0]["detail_page_url"] == "https://tollywood.jp/"
    assert rows[0]["cinema_site_url"] == "https://tollywood.jp/"


def test_cinemart_title_key_normalizes_fullwidth_punctuation():
    from cinema_modules import cinemart_shinjuku_module as cm

    assert cm._get_title_key("ストレート・トゥ・ヘル：リターンズ") == cm._get_title_key(
        "ストレート・トゥ・ヘル:リターンズ"
    )
    assert cm._get_title_key("LONDON CALLING／ ザ・ライフ・オブ・ジョー・ストラマー") == cm._get_title_key(
        "LONDON CALLING/ ザ・ライフ・オブ・ジョー・ストラマー"
    )


def test_cinemart_details_cache_preserves_detail_url_when_detail_fetch_fails(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import cinemart_shinjuku_module as cm

    list_html = """
    <html><body><ul>
      <li class="lineupPost03_item">
        <a href="002123.html">
          <p class="lineupPost03_title">ストレート・トゥ・ヘル：リターンズ</p>
        </a>
      </li>
    </ul></body></html>
    """

    def fake_fetch(url):
        if url == cm.MOVIE_LIST_URL:
            return BeautifulSoup(list_html, "html.parser")
        return None

    monkeypatch.setattr(cm, "_fetch_soup", fake_fetch)
    cache = cm._build_details_cache()
    key = cm._get_title_key("ストレート・トゥ・ヘル:リターンズ")
    assert key in cache
    assert cache[key]["detail_page_url"] == "https://www.cinemart.co.jp/theater/shinjuku/movie/002123.html"


def test_cinemart_scrape_emits_cinema_site_url_and_detail_fallback(monkeypatch):
    from cinema_modules import cinemart_shinjuku_module as cm

    schedule_html = """
    <html><body>
      <div id="dateSlider20261219"></div>
      <div id="dateJouei20261219">
        <div class="movie-panel">
          <div class="title-jp">ストレート・トゥ・ヘル:リターンズ</div>
          <div class="movie-schedule">
            <span class="movie-schedule-begin">16:50</span>
            <span class="screen-name">スクリーン１</span>
          </div>
        </div>
        <div class="movie-panel">
          <div class="title-jp">未掲載イベント上映</div>
          <div class="movie-schedule">
            <span class="movie-schedule-begin">20:00</span>
            <span class="screen-name">スクリーン２</span>
          </div>
        </div>
      </div>
    </body></html>
    """

    class FakeTab:
        def get_attribute(self, name):
            return "dateSlider20261219" if name == "id" else None

    class FakeDriver:
        page_source = schedule_html

        def get(self, url):
            pass

        def find_elements(self, *args, **kwargs):
            return [FakeTab()]

        def quit(self):
            pass

    class FakeWait:
        def __init__(self, driver, timeout):
            pass

        def until(self, condition):
            return [FakeTab()]

    monkeypatch.setattr(
        cm,
        "_build_details_cache",
        lambda: {
            cm._get_title_key("ストレート・トゥ・ヘル：リターンズ"): {
                "director": "アレックス・コックス",
                "detail_page_url": "https://www.cinemart.co.jp/theater/shinjuku/movie/002123.html",
            }
        },
    )
    monkeypatch.setattr(cm, "_init_driver", lambda: FakeDriver())
    monkeypatch.setattr(cm, "WebDriverWait", FakeWait)
    monkeypatch.setattr(cm.time, "sleep", lambda _s: None)

    rows = cm.scrape_cinemart_shinjuku(max_days=1)
    by_title = {r["movie_title"]: r for r in rows}
    assert by_title["ストレート・トゥ・ヘル:リターンズ"]["detail_page_url"] == (
        "https://www.cinemart.co.jp/theater/shinjuku/movie/002123.html"
    )
    assert by_title["ストレート・トゥ・ヘル:リターンズ"]["director"] == "アレックス・コックス"
    assert by_title["ストレート・トゥ・ヘル:リターンズ"]["cinema_site_url"] == (
        "https://www.cinemart.co.jp/theater/shinjuku/"
    )
    assert by_title["未掲載イベント上映"]["detail_page_url"] == (
        "https://www.cinemart.co.jp/theater/shinjuku/"
    )
    assert by_title["未掲載イベント上映"]["cinema_site_url"] == (
        "https://www.cinemart.co.jp/theater/shinjuku/"
    )


def test_laputa_asagaya_inherits_section_header_program_url_for_unlinked_cells(monkeypatch):
    from bs4 import BeautifulSoup
    import datetime as dt
    from cinema_modules import laputa_asagaya_module as laputa

    html = """
    <html><body>
    <table class="px12">
      <tr><td>12/23</td><td>12/24</td><td>12/25</td></tr>
      <tr>
        <td colspan="3">
          <p><font color="#FFFFFF"><b>午前10:30〜</b></font>
          <a href="http://www.laputa-jp.com/laputa/program/yamamotosatsuo02/"><font color="#FFFFFF"><b>ヤマサツ流</b></font></a></p>
        </td>
      </tr>
      <tr>
        <td colspan="1"><p>忍びの者</p><p>1962年／出演：市川雷蔵、他</p></td>
        <td></td>
        <td></td>
      </tr>
    </table>
    </body></html>
    """
    monkeypatch.setattr(laputa, "_fetch_soup", lambda _u: BeautifulSoup(html, "html.parser"))

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 17)

    monkeypatch.setattr(laputa.dt, "date", FakeDate)
    rows = laputa.scrape_laputa_asagaya()
    shinobi = [r for r in rows if r["movie_title"] == "忍びの者"]
    assert len(shinobi) == 1
    assert shinobi[0]["showtime"] == "10:30"
    assert shinobi[0]["detail_page_url"] == "https://www.laputa-jp.com/laputa/program/yamamotosatsuo02/"
    assert shinobi[0]["cinema_site_url"] == laputa.BASE_URL


EIGA_WEEKLY_HTML = """
<html><body>
  <section id="m1001">
    <h2 class="title-xlarge"><a href="/movie/1001/">アメリ テ\u3099シ\u3099タルリマスター版</a></h2>
    <table class="weekly-schedule">
      <tr>
        <td data-date="20261218"><span>09:00</span></td>
        <td data-date="20261219"><span>10:10</span> 10:10〜12:00 <span>18:20</span></td>
        <td data-date="20261220"><span>14:05</span></td>
      </tr>
    </table>
  </section>
</body></html>
"""


def test_kino_cinema_falls_back_to_eiga_when_direct_and_eigaland_are_blocked(monkeypatch):
    import datetime as dt
    from bs4 import BeautifulSoup

    def fake_fetch(url):
        if "kinocinema.jp" in url or "eigaland.com" in url:
            return None
        if "eiga.com/theater/" in url:
            return BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser")
        return None

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 19)

    monkeypatch.setattr(kino, "fetch_soup", fake_fetch)
    monkeypatch.setattr(kino.datetime, "date", FakeDate)
    rows = kino.scrape_location("shinjuku", "kino cinéma新宿")
    assert [(r["date_text"], r["showtime"], r["movie_title"]) for r in rows] == [
        ("2026-12-19", "10:10", "アメリ デジタルリマスター版"),
        ("2026-12-19", "18:20", "アメリ デジタルリマスター版"),
        ("2026-12-20", "14:05", "アメリ デジタルリマスター版"),
    ]
    assert rows[0]["cinema_name"] == "kino cinéma新宿"
    assert rows[0]["cinema_site_url"] == "https://kinocinema.jp/shinjuku/"
    assert rows[0]["detail_page_url"] == "https://kinocinema.jp/shinjuku/"
    assert not audit_showtimes.is_blocked_detail_url(rows[0])


def test_meguro_cinema_retries_transient_timeout_and_falls_back_to_eiga(monkeypatch):
    import datetime as dt
    import requests
    from bs4 import BeautifulSoup
    from cinema_modules import meguro_cinema_module as meguro

    # 1. _fetch_soup retries transient ConnectTimeout before succeeding.
    attempts = {"count": 0}

    class FakeResp:
        encoding = None
        text = "<html><body><p>ok</p></body></html>"

        def raise_for_status(self):
            pass

    def flaky_get(*args, **kwargs):
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise requests.ConnectTimeout("timed out")
        return FakeResp()

    monkeypatch.setattr(meguro.requests, "get", flaky_get)
    monkeypatch.setattr(meguro.time, "sleep", lambda _s: None)
    soup = meguro._fetch_soup(meguro.SCHEDULE_URL)
    assert soup is not None
    assert attempts["count"] == 2

    # 2. When okura-movie.co.jp remains unreachable, fall back to eiga.com while
    # preserving Meguro Cinema's official URLs and filtering past dates.
    monkeypatch.setattr(meguro, "_fetch_soup", lambda _u: None)
    monkeypatch.setattr(
        meguro,
        "_fetch_eiga_soup",
        lambda _u: BeautifulSoup(EIGA_WEEKLY_HTML, "html.parser"),
    )
    monkeypatch.setattr(meguro, "_today_jst", lambda: dt.date(2026, 12, 19))
    rows = meguro.scrape_meguro_cinema()
    assert [(r["date_text"], r["showtime"], r["movie_title"]) for r in rows] == [
        ("2026-12-19", "10:10", "アメリ デジタルリマスター版"),
        ("2026-12-19", "18:20", "アメリ デジタルリマスター版"),
        ("2026-12-20", "14:05", "アメリ デジタルリマスター版"),
    ]
    assert rows[0]["cinema_name"] == "目黒シネマ"
    assert rows[0]["detail_page_url"] == meguro.SCHEDULE_URL
    assert rows[0]["cinema_site_url"] == meguro.BASE_URL
    assert not audit_showtimes.is_blocked_detail_url(rows[0])
    assert not audit_showtimes.expected_host_mismatch(rows[0])

    # 3. Year rollover in December parses January dates into next year.
    monkeypatch.setattr(meguro, "CURRENT_YEAR", 2026)
    assert meguro._parse_dates_from_text("1月4日(月)") == [dt.date(2027, 1, 4)]


def test_image_forum_extracts_quoted_and_lettered_retrospective_film_titles(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import image_forum_module as imf

    sched_html = """
    <html><body>
      <div class="schedule-day-box">
        <h2 class="schedule-day-title2">12/20のスケジュール</h2>
        <table class="schedule-table">
          <tr>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/10086/">
                <div>10:50</div>
                <p>〈特集上映〉タル・ベーラ 凝視せよ、抵抗せよ</p>
                <span>〜18:40</span>
                <span>『サタンタンゴ』／※予告３分／途中休憩２回</span>
              </a>
            </td>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/10086/">
                <div>13:20</div>
                <p>〈特集上映〉タル・ベーラ 凝視せよ、抵抗せよ</p>
                <span>〜15:25</span>
                <span>『ダムネーション／天罰』／※予告３分</span>
              </a>
            </td>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/8036/">
                <div>21:00</div>
                <p>〈特集上映〉CINEMA BAND WAGON vol.2　大河原恵 監督作品特集</p>
                <span>〜22:55</span>
                <span>A：夏の終わりの訪問者／※予告２分</span>
              </a>
            </td>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/8036/">
                <div>21:30</div>
                <p>〈特集上映〉CINEMA BAND WAGON vol.2　大河原恵 監督作品特集</p>
                <span>〜22:55</span>
                <span>E：３監督短編集②＋幽明の虫／※予告２分</span>
              </a>
            </td>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/8036/">
                <div>22:00</div>
                <p>〈特集上映〉CINEMA BAND WAGON vol.2　大河原恵 監督作品特集</p>
                <span>〜23:15</span>
                <span>特２：川添彩特集プラス／※予告２分／上映後トークイベントあり</span>
              </a>
            </td>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/10086/">
                <div>22:30</div>
                <p>〈特集上映〉タル・ベーラ 凝視せよ、抵抗せよ</p>
                <span>〜23:55</span>
                <span>『朝の火』＋『幽明の虫』／※予告２分</span>
              </a>
            </td>
            <td class="schebox">
              <a href="https://www.imageforum.co.jp/theatre/movies/9980/">
                <div>16:45</div>
                <p>走馬灯</p>
                <span>〜18:40</span>
                <span>『別作品』／※ゲスト登壇</span>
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
        lambda _u: {"director": "監督名", "year": "2025", "country": None, "runtime_min": None, "synopsis": "prog"},
    )
    rows = imf.scrape()
    by_time = {r["showtime"]: r for r in rows}
    assert by_time["10:50"]["movie_title"] == "サタンタンゴ"
    assert by_time["10:50"]["program_title"] == "〈特集上映〉タル・ベーラ 凝視せよ、抵抗せよ"
    assert by_time["10:50"]["director"] is None
    assert by_time["13:20"]["movie_title"] == "ダムネーション／天罰"
    assert by_time["21:00"]["movie_title"] == "夏の終わりの訪問者"
    assert by_time["21:00"]["program_title"].startswith("〈特集上映〉CINEMA BAND WAGON")
    # Multi-film anthology slots and double bills stay under the program title.
    assert by_time["21:30"]["movie_title"].startswith("〈特集上映〉CINEMA BAND WAGON")
    assert by_time["22:00"]["movie_title"].startswith("〈特集上映〉CINEMA BAND WAGON")
    assert by_time["22:30"]["movie_title"] == "〈特集上映〉タル・ベーラ 凝視せよ、抵抗せよ"
    # Standalone non-program films must never be overridden by span notes.
    assert by_time["16:45"]["movie_title"] == "走馬灯"


def test_shimotakaido_parses_per_film_boxes_and_skips_daily_rotating_umbrellas(monkeypatch):
    import datetime as dt
    from bs4 import BeautifulSoup
    from cinema_modules import shimotakaido_module as shimo

    html = """
    <html><body>
      <table class="sche-table"><tbody>
        <tr><td class="sche-td-2">12/19(土) - 12/25(金)</td></tr>
        <tr><td class="sche-td"><a href="#gururi">ぐるりのこと。/<br/>ハッシュ！<br/>11:20・作品日替り</a></td></tr>
        <tr><td class="sche-td"><a href="#hamaguchi">濱口竜介監督特集<br/>16:00・作品日替り</a></td></tr>
      </tbody></table>

      <div class="box">
        <a id="hamaguchi"></a>
        <div class="text">
          <span class="title-s">濱口竜介監督特集上映 《突然、偶然、必然》</span>
          <p class="day">12/12(土)～12/30(水) 時間変則・作品日替り</p>
        </div>
      </div>

      <div class="box">
        <a id="gururi"></a>
        <div class="text">
          <span class="eiga-title">ぐるりのこと。【4Kリマスター版】</span>
          <p class="stuff">2008年/日本/2h20<br/>監督：橋口亮輔</p>
          <p class="note">法廷画家と妻の10年。</p>
          <p class="day">12/19(土)、21(月)、23(水・祝)、25(金) 11：20<font size="-1">～(終13：45)</font></p>
        </div>
      </div>

      <div class="box">
        <a id="hash"></a>
        <div class="text">
          <span class="eiga-title">ハッシュ！【4Kリマスター版】</span>
          <p class="stuff">2001年/日本/2h15<br/>監督：橋口亮輔</p>
          <p class="day">12/20(日)、22(火)、24(木) 11：20<font size="-1">～(終13：40)</font></p>
        </div>
      </div>

      <div class="box">
        <a id="shinmitsusa"></a>
        <div class="tokusyu-r">
          <span class="eiga-title">親密さ<br/><font size="-1">英語字幕版での上映</font></span>
          <span class="stuff">2012年/日本/4h15<br/>監督・脚本：濱口竜介</span>
          <span class="note">演劇と映画の往復。</span>
          <span class="day">12/20(日) 18:00<font size="-1">〜(終22:32)</font><br/>12/23(水) 16:00<font size="-1">〜(終20:32)</font></span>
        </div>
      </div>

      <div class="box">
        <a id="tomoko"></a>
        <div class="tokusyu-r">
          <span class="eiga-title">友子の場合<br/><font size="-1">🎥35mmフィルム上映</font></span>
          <span class="stuff">1996年/日本/1h01<br/>監督：本広克行</span>
          <span class="day">12/26(土) 19：40<font size="-1">～(終20：46)</font><br/></span>
          <span class="day">12/29(火) 17：50<font size="-1">～(終18：56)</font></span>
        </div>
      </div>

      <div class="box">
        <a id="jeanne"></a>
        <div class="text">
          <span class="eiga-title">ジャンヌ・ディエルマン<br/>ブリュッセル1080</span>
          <p class="day">12/20(日)、22(火)～24(木) 19：00<font size="-1">～(終22：26)</font></p>
        </div>
      </div>

      <div class="box">
        <a id="rollover"></a>
        <div class="text">
          <span class="eiga-title">年越しテスト</span>
          <p class="day">12/30(水)～1/2(土) 9：30<font size="-1">～(終11：00)</font></p>
        </div>
      </div>
    </body></html>
    """

    monkeypatch.setattr(shimo, "_fetch_soup", lambda _u: BeautifulSoup(html, "html.parser"))
    monkeypatch.setattr(shimo, "_today_jst", lambda: dt.date(2026, 12, 20))
    rows = shimo.scrape_shimotakaido(max_days=14)

    titles = {r["movie_title"] for r in rows}
    assert "濱口竜介監督特集" not in titles
    assert "ぐるりのこと。/" not in titles

    gururi_dates = sorted(r["date_text"] for r in rows if r["movie_title"] == "ぐるりのこと。【4Kリマスター版】")
    hash_dates = sorted(r["date_text"] for r in rows if r["movie_title"] == "ハッシュ！【4Kリマスター版】")
    assert gururi_dates == ["2026-12-21", "2026-12-23", "2026-12-25"]
    assert hash_dates == ["2026-12-20", "2026-12-22", "2026-12-24"]

    shin = sorted((r["date_text"], r["showtime"]) for r in rows if r["movie_title"] == "親密さ")
    assert shin == [("2026-12-20", "18:00"), ("2026-12-23", "16:00")]
    shin_row = next(r for r in rows if r["movie_title"] == "親密さ")
    assert shin_row["director"] == "濱口竜介"
    assert shin_row["year"] == "2012"
    assert shin_row["runtime_min"] == "255"
    assert shin_row["detail_page_url"] == "https://shimotakaidocinema.com/schedule/schedule.html#shinmitsusa"
    assert shin_row["cinema_site_url"] == "https://shimotakaidocinema.com/"
    assert not audit_showtimes.expected_host_mismatch(shin_row)

    tomoko = sorted((r["date_text"], r["showtime"]) for r in rows if r["movie_title"] == "友子の場合")
    assert tomoko == [("2026-12-26", "19:40"), ("2026-12-29", "17:50")]

    jeanne_dates = sorted(r["date_text"] for r in rows if r["movie_title"] == "ジャンヌ・ディエルマン ブリュッセル1080")
    assert jeanne_dates == ["2026-12-20", "2026-12-22", "2026-12-23", "2026-12-24"]

    rollover = sorted((r["date_text"], r["showtime"]) for r in rows if r["movie_title"] == "年越しテスト")
    assert rollover == [
        ("2026-12-30", "09:30"),
        ("2026-12-31", "09:30"),
        ("2027-01-01", "09:30"),
        ("2027-01-02", "09:30"),
    ]

    # Table fallback skips 作品日替り and 休館 cells when no per-film boxes exist.
    fallback_html = """
    <html><body>
      <table class="sche-table"><tbody>
        <tr><td class="sche-td-2">12/20(日) - 12/21(月)</td></tr>
        <tr><td class="sche-td"><a href="#hindo">ヒンド・ラジャブの声<br/>9:30</a></td></tr>
        <tr><td class="sche-td"><a href="#hamaguchi">濱口竜介監督特集<br/>16:00・作品日替り</a></td></tr>
        <tr><td class="sche-td"><a href="#">休館<br/>12:00</a></td></tr>
      </tbody></table>
    </body></html>
    """
    monkeypatch.setattr(shimo, "_fetch_soup", lambda _u: BeautifulSoup(fallback_html, "html.parser"))
    fb_rows = shimo.scrape_shimotakaido(max_days=14)
    assert [(r["date_text"], r["showtime"], r["movie_title"]) for r in sorted(fb_rows, key=lambda x: x["date_text"])] == [
        ("2026-12-20", "09:30", "ヒンド・ラジャブの声"),
        ("2026-12-21", "09:30", "ヒンド・ラジャブの声"),
    ]


def test_athenee_fetches_next_quarter_across_year_rollover_and_parses_double_bills(monkeypatch):
    from datetime import date
    from bs4 import BeautifulSoup
    from cinema_modules import athenee_francais_module as athenee

    index_html = """
    <html><body>
      <div id="year"><h1>2027</h1>
        <ul>
          <li><a href="2027/schedule0102032027.html">1月.2月.3月</a></li>
        </ul>
      </div>
      <div id="year"><h1>2026</h1>
        <ul>
          <li><a href="2026/schedule1011122026.html">10月.11月.12月</a></li>
        </ul>
      </div>
    </body></html>
    """
    q4_2026_html = """
    <div id="headline"><div id="article"><a href="../program/do/past2026.html">過去</a></div></div>
    """
    q1_2027_html = """
    <div id="headline"><div id="article"><a href="../program/ga/garrel2027.html">ガレル</a></div></div>
    """
    past_prog_html = """
    <h2>2026年12月15日（火）―19日（土）</h2>
    <p><span class="date">12月19日（土）</span></p>
    <table class="schedule"><tr><td>15:00</td><td><span class="futo">『過去の作品』</span></td></tr></table>
    """
    garrel_html = """
    <h2>2027年1月26日（火）〜1月30日（土）［5日間］</h2>
    <p><span class="date">1月26日（火）</span></p>
    <table class="schedule">
      <tr>
        <td>17:10</td>
        <td><span class="futo">『内なる傷痕』</span>［60分］+<span class="futo">『アタノール』</span>［20分］</td>
      </tr>
      <tr>
        <td>19:00</td>
        <td><span class="futo">『孤高』</span>［82分］</td>
      </tr>
    </table>
    <p><span class="date">1月30日（土）</span></p>
    <table class="schedule">
      <tr>
        <td>18:00</td>
        <td>
          <span class="futo">『内なる傷痕』</span>［60分］<br>
          <span class="futo">フィリップ・ガレル監督マスタークラス</span>（オンライン）<br>
          フランス語―日本語逐次通訳
        </td>
      </tr>
    </table>
    """

    def fake_fetch(url):
        if url.endswith("schedule.html"):
            return BeautifulSoup(index_html, "html.parser")
        if "schedule1011122026" in url:
            return BeautifulSoup(q4_2026_html, "html.parser")
        if "schedule0102032027" in url:
            return BeautifulSoup(q1_2027_html, "html.parser")
        if "past2026" in url:
            return BeautifulSoup(past_prog_html, "html.parser")
        if "garrel2027" in url:
            return BeautifulSoup(garrel_html, "html.parser")
        return None

    monkeypatch.setattr(athenee, "_fetch_soup", fake_fetch)
    all_rows = athenee._collect_all_showings(date(2026, 12, 23))
    future_rows = sorted(
        (r["date_text"], r["showtime"], r["movie_title"])
        for r in all_rows
        if r["date_text"] >= "2026-12-23"
    )
    assert future_rows == [
        ("2027-01-26", "17:10", "アタノール"),
        ("2027-01-26", "17:10", "内なる傷痕"),
        ("2027-01-26", "19:00", "孤高"),
        ("2027-01-30", "18:00", "内なる傷痕"),
    ]
    # Must NOT claim the cinema is dark when next quarter's screenings are already posted.
    assert athenee.current_closure_reason(today=date(2026, 12, 23)) is None


def test_jinbocho_feature_page_recovers_transposed_month_typo_and_strips_letter_prefix(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import jinbocho_theatre_module as jinbocho

    assert jinbocho._extract_film_number_and_title("A.『学生ロマンス 若き日』") == (None, "『学生ロマンス 若き日』")
    assert jinbocho._extract_film_number_and_title("B.『和製喧嘩友達』") == (None, "『和製喧嘩友達』")
    assert jinbocho._extract_film_number_and_title("E.T.") == (None, "E.T.")

    feature_html = """
    <html><body>
      <header class="featureHead">
        <p>次回上映 2027/01/04(月)～01/15(金)</p>
        <h1>新春特番 泣いて笑って！ あっぱれ新春喜劇2027</h1>
      </header>
      <article class="filmBlock">
        <h3 class="filmBlock__title">A.『学生ロマンス 若き日』</h3>
        <p class="filmBlock__sub"><span>1929(S4)年</span> / <span>1時間43分</span></p>
        <ul class="filmTimes__list">
          <li>01/09（土）13:30　演奏：神﨑／活弁：坂本</li>
          <li>01/10（日）13:15　演奏：神﨑</li>
          <li>10/11（祝）13:30　 演奏：神﨑／活弁：坂本</li>
          <li>08/25（水）14:00　 範囲外エラー</li>
        </ul>
      </article>
      <article class="filmBlock">
        <h3 class="filmBlock__title">B.『和製喧嘩友達』</h3>
        <ul class="filmTimes__list">
          <li>01/09（土）13:30</li>
          <li>01/11（祝）13:30</li>
        </ul>
      </article>
    </body></html>
    """
    monkeypatch.setattr(jinbocho, "fetch_soup", lambda _u: BeautifulSoup(feature_html, "html.parser"))
    rows = jinbocho._parse_feature_page(
        "https://www.shogakukan.co.jp/jinbocho-theater/features/2027-01-04_shinshun_kigeki.html"
    )
    by_title = {}
    for r in rows:
        by_title.setdefault(r["movie_title"], []).append((r["date_text"], r["showtime"]))
    assert sorted(by_title["『学生ロマンス 若き日』"]) == [
        ("2027-01-09", "13:30"),
        ("2027-01-10", "13:15"),
        ("2027-01-11", "13:30"),
    ]
    assert sorted(by_title["『和製喧嘩友達』"]) == [
        ("2027-01-09", "13:30"),
        ("2027-01-11", "13:30"),
    ]

    # Year-crossing feature window assigns next year to January slots.
    cross_html = """
    <html><body>
      <header class="featureHead">
        <p>2026/12/26(土)～01/08(金)</p>
        <h1>年末年始特集</h1>
      </header>
      <article class="filmBlock">
        <h3 class="filmBlock__title">1.『年越し映画』</h3>
        <ul class="filmTimes__list">
          <li>12/28（月）12:00</li>
          <li>01/05（火）14:00</li>
        </ul>
      </article>
    </body></html>
    """
    monkeypatch.setattr(jinbocho, "fetch_soup", lambda _u: BeautifulSoup(cross_html, "html.parser"))
    cross_rows = jinbocho._parse_feature_page(
        "https://www.shogakukan.co.jp/jinbocho-theater/features/2026-12-26_newyear.html"
    )
    assert sorted((r["date_text"], r["showtime"]) for r in cross_rows) == [
        ("2026-12-28", "12:00"),
        ("2027-01-05", "14:00"),
    ]


def test_eiga_detail_director_ignores_sidebar_ads_when_staff_lacks_director(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import eiga_prefecture_module as eiga_pref

    no_director_html = """
    <html><body>
      <main>
        <article>
          <div class="movie-details">
            <p class="data">1952年製作／88分／日本配給：東宝</p>
            <section id="staff-cast">
              <dl class="movie-staff">
                <dt>演出</dt><dd>小田基義</dd>
                <dt>脚本</dt><dd>八住利雄</dd>
              </dl>
            </section>
          </div>
        </article>
        <aside>
          <div class="special-box">
            <p class="txt">タランティーノ脚本×フィンチャー監督×ブラピ主演の事件作</p>
          </div>
        </aside>
      </main>
    </body></html>
    """
    with_director_html = """
    <html><body>
      <main>
        <article>
          <div class="movie-details">
            <section id="staff-cast">
              <dl class="movie-staff">
                <dt>監督</dt><dd>坂上香</dd>
              </dl>
            </section>
          </div>
        </article>
        <aside>
          <div class="special-box">
            <p class="txt">タランティーノ脚本×フィンチャー監督×ブラピ主演の事件作</p>
          </div>
        </aside>
      </main>
    </body></html>
    """
    monkeypatch.setattr(eiga_pref, "REQUEST_DELAY_SEC", 0)
    monkeypatch.setattr(eiga_pref, "_get_soup", lambda _u, _s: BeautifulSoup(no_director_html, "html.parser"))
    details_no_dir = eiga_pref._extract_movie_details(
        object(), "https://eiga.com/movie/73717/", "73717", {}, "Eiga.com Tokyo"
    )
    assert details_no_dir["director"] == ""

    monkeypatch.setattr(eiga_pref, "_get_soup", lambda _u, _s: BeautifulSoup(with_director_html, "html.parser"))
    details_with_dir = eiga_pref._extract_movie_details(
        object(), "https://eiga.com/movie/106804/", "106804", {}, "Eiga.com Tokyo"
    )
    assert details_with_dir["director"] == "坂上香"


def test_cinemart_matches_event_screening_and_quoted_lineup_details():
    from cinema_modules import cinemart_shinjuku_module as cm

    assert cm._get_title_key("ヘヴィ･トリップ 応援上映！") == "ヘヴィ・トリップ"
    assert cm._get_title_key("極悪レミー 1日限定上映") == cm._get_title_key("極悪レミー ※１日限定追悼上映")
    assert cm._get_title_key("妖怪、化物をひろう 上映前舞台挨拶") == cm._get_title_key("妖怪、化物をひろう")
    assert cm._get_title_key("BEGOTTEN 日本最速先行《暗闇反復上映》") == cm._get_title_key(
        "『BEGOTTEN（原題）』 日本最速先行 ≪暗闇反復上映≫"
    )

    cache = {
        cm._get_title_key("ヘヴィ・トリップ／俺たち崖っぷち北欧メタル！【応援上映！】"): {
            "director": "ユッカ・ヴィドゥグレン",
            "detail_page_url": "https://www.cinemart.co.jp/theater/shinjuku/movie/002221.html",
        },
        cm._get_title_key("別の映画／パート1"): {"detail_page_url": "https://example.test/1"},
        cm._get_title_key("別の映画／パート2"): {"detail_page_url": "https://example.test/2"},
    }
    matched = cm._lookup_details(cm._get_title_key("ヘヴィ･トリップ 応援上映！"), cache)
    assert matched["detail_page_url"] == "https://www.cinemart.co.jp/theater/shinjuku/movie/002221.html"
    assert matched["director"] == "ユッカ・ヴィドゥグレン"
    # Ambiguous prefix match must return empty dict rather than guessing.
    assert cm._lookup_details(cm._get_title_key("別の映画"), cache) == {}


def test_eiga_tokyo_and_kanagawa_director_ignore_sidebar_ads(monkeypatch):
    from bs4 import BeautifulSoup
    from cinema_modules import eiga_kanagawa_module as eiga_kana
    from cinema_modules import eiga_tokyo_module as eiga_tokyo

    no_director_html = """
    <html><body>
      <main>
        <article>
          <div class="movie-details">
            <p class="data">1949年製作／93分／日本配給：東宝</p>
            <section id="staff-cast">
              <dl class="movie-staff">
                <dt>演出</dt><dd>倉田文人</dd>
              </dl>
            </section>
          </div>
        </article>
        <aside>
          <div class="special-box">
            <p class="txt">タランティーノ脚本×フィンチャー監督×ブラピ主演の事件作</p>
          </div>
        </aside>
      </main>
    </body></html>
    """
    with_director_html = """
    <html><body>
      <main>
        <article>
          <div class="movie-details">
            <section id="staff-cast">
              <dl class="movie-staff">
                <dt>監督</dt><dd>野村芳太郎</dd>
              </dl>
            </section>
          </div>
        </article>
        <aside>
          <div class="special-box">
            <p class="txt">タランティーノ脚本×フィンチャー監督×ブラピ主演の事件作</p>
          </div>
        </aside>
      </main>
    </body></html>
    """
    for mod in (eiga_tokyo, eiga_kana):
        monkeypatch.setattr(mod, "REQUEST_DELAY_SEC", 0)
        monkeypatch.setattr(mod, "_get_soup", lambda _u, _s: BeautifulSoup(no_director_html, "html.parser"))
        assert mod._extract_movie_details(object(), "https://eiga.com/movie/73717/", "73717", {})["director"] == ""
        monkeypatch.setattr(mod, "_get_soup", lambda _u, _s: BeautifulSoup(with_director_html, "html.parser"))
        assert mod._extract_movie_details(object(), "https://eiga.com/movie/790716/", "790716", {})["director"] == "野村芳太郎"


def test_laputa_sc_html_skips_closure_and_responsive_date_cells(monkeypatch):
    import datetime as dt
    from bs4 import BeautifulSoup
    from cinema_modules import laputa_asagaya_module as laputa

    sc_html = """
    <html><body>
      <table class="sc_table">
        <tr>
          <td class="item2 m-display" rowspan="3">12<br>月</td>
          <td class="item1">27<span class="px10">(日)</span> ～30<span class="px10">(水)</span></td>
          <td>13:00-14:27<br><a href="sakuhin5.html#46"><span class="futoji">昭和枯れすすき</span></a><br><span class="px10">（87分）</span></td>
          <td class="blnk">&nbsp;</td>
        </tr>
        <tr>
          <td class="item1 lastBlock" rowspan="2">31<span class="px10">(木)</span> ～1<span class="px10">(金)</span></td>
          <td class="item1 lastBlockS" rowspan="2">31<span class="px10">(木)</span> ～1.1<span class="px10">(金)</span></td>
          <td rowspan="2" colspan="5" class="lastCell">休館日</td>
        </tr>
        <tr class="lastMonth">
          <td class="item2 m-display">1月</td>
        </tr>
      </table>
    </body></html>
    """
    monkeypatch.setattr(laputa, "_fetch_soup", lambda _u: BeautifulSoup(sc_html, "html.parser"))
    monkeypatch.setattr(laputa, "_fetch_rich_metadata", lambda _u: {"movie_title": "昭和枯れすすき", "runtime_min": 87})

    rows = laputa._scrape_program_schedule_page(
        "http://www.laputa-jp.com/laputa/program/nomurayoshitaro/sc.html",
        dt.date(2026, 12, 25),
    )
    titles = {r["movie_title"] for r in rows}
    assert titles == {"昭和枯れすすき"}
    assert {r["date_text"] for r in rows} == {"2026-12-27", "2026-12-28", "2026-12-29", "2026-12-30"}
    assert all(r["showtime"] == "13:00" for r in rows)


def test_laputa_sc_html_keeps_real_screening_after_duplicate_responsive_date_cell(monkeypatch):
    import datetime as dt
    from bs4 import BeautifulSoup
    from cinema_modules import laputa_asagaya_module as laputa

    sc_html = """
    <html><body>
      <table class="sc_table">
        <tr>
          <td class="item2 m-display" rowspan="2">12<br>月</td>
          <td class="item1 lastBlock" rowspan="2">31<span class="px10">(木)</span> ～2<span class="px10">(土)</span></td>
          <td class="item1 lastBlockS" rowspan="2">31<span class="px10">(木)</span> ～1.2<span class="px10">(土)</span></td>
          <td rowspan="2">13:00-14:27<br><span class="futoji">昭和枯れすすき</span><br><span class="px10">（87分）</span></td>
        </tr>
        <tr class="lastMonth">
          <td class="item2 m-display">1月</td>
        </tr>
      </table>
    </body></html>
    """
    monkeypatch.setattr(laputa, "_fetch_soup", lambda _u: BeautifulSoup(sc_html, "html.parser"))
    rows = laputa._scrape_program_schedule_page(
        "http://www.laputa-jp.com/laputa/program/nomurayoshitaro/sc.html",
        dt.date(2026, 12, 25),
    )
    assert {(r["date_text"], r["showtime"], r["movie_title"]) for r in rows} == {
        ("2026-12-31", "13:00", "昭和枯れすすき"),
        ("2027-01-01", "13:00", "昭和枯れすすき"),
        ("2027-01-02", "13:00", "昭和枯れすすき"),
    }


def test_laputa_is_junk_rejects_closure_and_date_range_labels_but_keeps_numeric_titles():
    from cinema_modules import laputa_asagaya_module as laputa

    for junk in ("休館日", "休館", "臨時休館", "年末年始休館", "休館いたします", "31(木)～1.1(金)", "12/31(木)〜1/1(金)", "12月31日(木)"):
        assert laputa._is_junk(junk), junk
    for valid in ("昭和枯れすすき", "12人の怒れる男", "2001年宇宙の旅", "8 1/2", "2/デュオ"):
        assert not laputa._is_junk(valid), valid








