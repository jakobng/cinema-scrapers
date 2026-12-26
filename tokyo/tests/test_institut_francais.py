"""Regression coverage for Institut francais Tokyo's current schedule markup."""

import sys
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cinema_modules import institut_francais_module as institut  # noqa: E402


MARIE_ROZIER_HTML = """
<div class="event-box"><div class="inner"><div class="wrap">
  <div class="title-box"><p>場所</p></div>
  <div class="text-box"><p class="text-main">東京日仏学院エスパス・イマージュ</p></div>
</div></div></div>
<div class="detail-box">
  <div class="text-box">
    <h2><strong>〈プログラム A 〉</strong></h2>
    <h3>ザ・タッチ・リタッチド</h3>
    <h3><strong>上映日時：</strong></h3>
    <p><a href="https://peatix.com/event/1">9.19（土）16:00</a></p>
    <p><a href="https://peatix.com/event/2">9.20（日）14:00 上映後トーク</a></p>
  </div>
</div>
"""


AKER_MAN_HTML = """
<div class="event-box"><div class="inner">
  <div class="wrap">
    <div class="title-box"><p>日時</p></div>
    <div class="text-box"><p class="text-main">2026年10月2日（金）～24日（土）</p></div>
  </div>
  <div class="wrap">
    <div class="title-box"><p>会場</p></div>
    <div class="text-box"><p class="text-main">東京日仏学院エスパス・イマージュ</p></div>
  </div>
</div></div>
<div class="detail-box">
  <div class="text-box">
    <h2>家からの手紙 News from Home</h2>
    <p><strong>上映日時：</strong></p>
    <p>10.3（土）14:00</p>
    <p>10.17（土）15:30</p>
    <h2>向こう側から De l'Autre Cote</h2>
    <p><strong>上映日時：</strong></p>
    <p>10.11（日）11:o0</p>
  </div>
</div>
"""


def _parse(html: str, title: str, monkeypatch):
    soup = BeautifulSoup(html, "html.parser")
    monkeypatch.setattr(institut, "fetch_soup", lambda _url: soup)
    return institut.scrape_event_page("https://example.test/event", title)


def test_dotted_peatix_dates_are_parsed_and_keep_the_program(monkeypatch):
    rows = _parse(MARIE_ROZIER_HTML, "マリー・ロジエ特集", monkeypatch)

    assert [(row["date_text"], row["showtime"]) for row in rows] == [
        ("2026-09-19", "16:00"),
        ("2026-09-20", "14:00"),
    ]
    assert all(row["movie_title"] == "マリー・ロジエ特集 — 〈プログラム A 〉" for row in rows)
    assert all(row["purchase_url"].startswith("https://peatix.com/") for row in rows)


def test_schedule_is_parsed_before_peatix_tickets_exist(monkeypatch):
    rows = _parse(AKER_MAN_HTML, "シャンタル・アケルマン映画祭", monkeypatch)
    found = {(row["movie_title"], row["date_text"], row["showtime"]) for row in rows}

    assert ("家からの手紙 News from Home", "2026-10-03", "14:00") in found
    assert ("家からの手紙 News from Home", "2026-10-17", "15:30") in found
    assert ("向こう側から De l'Autre Cote", "2026-10-11", "11:00") in found
    assert all(row["purchase_url"] is None for row in rows)


def test_non_tokyo_venue_is_rejected(monkeypatch):
    html = AKER_MAN_HTML.replace("東京日仏学院エスパス・イマージュ", "福岡市総合図書館 映像ホール・シネラ")
    assert _parse(html, "福岡の上映", monkeypatch) == []


def test_wordpress_api_bypasses_an_empty_cached_archive(monkeypatch):
    class BeforeProgramme(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 1)

    monkeypatch.setattr(institut, "datetime", BeforeProgramme)
    monkeypatch.setattr(institut, "_write_event_cache", lambda _rows: None)
    monkeypatch.setattr(
        institut,
        "fetch_event_records",
        lambda: [
            {
                "link": "https://culture.institutfrancais.jp/event/akerman",
                "title": {"rendered": "シャンタル・アケルマン映画祭"},
                "content": {"rendered": AKER_MAN_HTML},
            }
        ],
    )
    monkeypatch.setattr(
        institut,
        "fetch_soup",
        lambda _url: (_ for _ in ()).throw(AssertionError("archive fallback used")),
    )

    rows = institut.scrape_institut_francais()

    assert len(rows) == 3
    assert {row["date_text"] for row in rows} == {
        "2026-10-03",
        "2026-10-11",
        "2026-10-17",
    }


def test_checked_in_cache_survives_ci_host_block(monkeypatch, tmp_path):
    cached = [
        {
            "cinema_name": institut.CINEMA_NAME,
            "movie_title": "Cached programme",
            "date_text": "2099-10-03",
            "showtime": "14:00",
        }
    ]
    cache_path = tmp_path / "institut.json"
    cache_path.write_text(__import__("json").dumps(cached), encoding="utf-8")
    monkeypatch.setattr(institut, "CACHE_PATH", cache_path)
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [])
    monkeypatch.setattr(institut, "fetch_soup", lambda _url: None)

    assert institut.scrape_institut_francais() == cached


def test_current_closure_reason_detects_verified_empty_programme_window(monkeypatch):
    from datetime import date

    past_record = {
        "link": "https://culture.institutfrancais.jp/event/cinema20261117",
        "title": {"rendered": "ジャック・ロジエ監督生誕100周年記念『オルエットの方へ』"},
        "content": {
            "rendered": (
                "<p>場所：東京日仏学院エスパス・イマージュ</p>"
                "<p>日程 2026年12月8日（火）18:30〜</p>"
            )
        },
        "_eventorganiser_schedule_start_start": "2026-12-08 18:30:00",
    }
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [past_record])
    reason = institut.current_closure_reason(today=date(2026, 12, 10))
    assert reason and "2026-12-08" in reason

    # Fail closed (return None -> keep WARNING) when API and archive are unreachable/empty.
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [])
    monkeypatch.setattr(institut, "fetch_soup", lambda _url: None)
    assert institut.current_closure_reason(today=date(2026, 12, 10)) is None

    # Fail closed if a future event exists in API metadata (even if unparsed).
    future_record = {
        "link": "https://culture.institutfrancais.jp/event/future",
        "title": {"rendered": "次回特集"},
        "content": {"rendered": "<p>詳細は近日公開</p>"},
        "_eventorganiser_schedule_start_start": "2026-12-20 18:00:00",
    }
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [future_record, past_record])
    assert institut.current_closure_reason(today=date(2026, 12, 10)) is None

    # Fail closed if latest parsed screening is stale (>90 days old).
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [past_record])
    assert institut.current_closure_reason(today=date(2027, 4, 1)) is None

    # Fail closed if parser cannot extract any historical screening dates (markup drift).
    unparseable = {
        "link": "https://culture.institutfrancais.jp/event/broken",
        "title": {"rendered": "特集"},
        "content": {"rendered": "<p>日程表記なし</p>"},
        "_eventorganiser_schedule_start_start": "2026-12-08 18:30:00",
    }
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [unparseable])
    assert institut.current_closure_reason(today=date(2026, 12, 10)) is None


def test_current_closure_reason_falls_back_to_html_archive_when_api_is_blocked(monkeypatch):
    from datetime import date

    empty_upcoming_html = """
    <main>
      <p>東京日仏学院 / 映画</p>
      <div class="no-result">検索結果が見つかりませんでした</div>
    </main>
    """
    past_archive_html = """
    <main>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/cinema20261117">
        <p class="title-main">ジャック・ロジエ監督生誕100周年記念 35mmで甦る『オルエットの方へ』</p>
        <p>2026/12/08 東京日仏学院エスパス・イマージュ 映画</p>
      </a>
    </main>
    """
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [])

    def fake_fetch(url):
        if "status=status02" in url:
            return BeautifulSoup(past_archive_html, "html.parser")
        return BeautifulSoup(empty_upcoming_html, "html.parser")

    monkeypatch.setattr(institut, "fetch_soup", fake_fetch)
    reason = institut.current_closure_reason(today=date(2026, 12, 12))
    assert reason and "2026-12-08" in reason

    # Fail closed when upcoming archive actually contains an event card.
    non_empty_upcoming = """
    <main>
      <p>東京日仏学院 / 映画</p>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/next">次回上映</a>
    </main>
    """
    monkeypatch.setattr(
        institut,
        "fetch_soup",
        lambda url: BeautifulSoup(
            past_archive_html if "status=status02" in url else non_empty_upcoming,
            "html.parser",
        ),
    )
    assert institut.current_closure_reason(today=date(2026, 12, 12)) is None

    # Fail closed when past archive has no recent Tokyo cinema event.
    stale_past = """
    <main>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/old">
        <p>2025/01/10 東京日仏学院エスパス・イマージュ 映画</p>
      </a>
    </main>
    """
    monkeypatch.setattr(
        institut,
        "fetch_soup",
        lambda url: BeautifulSoup(
            stale_past if "status=status02" in url else empty_upcoming_html,
            "html.parser",
        ),
    )
    assert institut.current_closure_reason(today=date(2026, 12, 12)) is None


ADVANCE_PROGRAMME_DETAIL_HTML = """
<div class="detail-box">
  <div class="event-box"><div class="inner">
    <div class="wrap">
      <div class="title-box"><p>日程</p></div>
      <div class="text-box"><p class="text-main">2027年1月29日（金）〜2月14日（日）</p></div>
    </div>
    <div class="wrap">
      <div class="title-box"><p>会場</p></div>
      <div class="text-box"><p class="text-main">東京日仏学院エスパス・イマージュ</p></div>
    </div>
    <div class="wrap">
      <div class="title-box"><p>料金</p></div>
      <div class="text-box"><p class="text-main">
        *2027年1/15（金）正午より<a href="https://ifjtokyo.peatix.com/events">Peatix</a>にてチケット発売予定
      </p></div>
    </div>
  </div></div>
  <div class="text-box">
    <h2>【上映作品】</h2>
    <p>・新学期　操行ゼロ（ジャン・ヴィゴ/1933年）</p>
    <p>時代ごとの若者を描く特集。1時間程度のトークも予定。</p>
  </div>
</div>
"""


def test_current_closure_reason_recognises_advance_programme_without_showtimes(monkeypatch):
    from datetime import date

    upcoming_html = """
    <main>
      <p>東京日仏学院 / 映画</p>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/cinema202701290214">
        <p class="title-main">特集上映《動き出す若者たち》</p>
        <p>2028/01/29 - 02/14 東京日仏学院エスパス・イマージュ 映画</p>
      </a>
    </main>
    """
    past_html = """
    <main>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/cinema20261117">
        <p>2026/12/08 東京日仏学院エスパス・イマージュ 映画</p>
      </a>
    </main>
    """
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [])

    def fake_fetch(url):
        if "status=status02" in url:
            return BeautifulSoup(past_html, "html.parser")
        if url.endswith("/event/cinema202701290214"):
            return BeautifulSoup(ADVANCE_PROGRAMME_DETAIL_HTML, "html.parser")
        return BeautifulSoup(upcoming_html, "html.parser")

    monkeypatch.setattr(institut, "fetch_soup", fake_fetch)

    reason = institut.current_closure_reason(today=date(2026, 12, 26))
    assert reason is not None
    assert "2027-01-29" in reason
    assert "2026-12-08" in reason

    # Self-expires once the programme's announced start date arrives.
    assert institut.current_closure_reason(today=date(2027, 1, 29)) is None


def test_current_closure_reason_fails_closed_when_upcoming_event_has_schedule_signals(monkeypatch):
    from datetime import date

    upcoming_html = """
    <main>
      <p>東京日仏学院 / 映画</p>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/cinema202701290214">
        <p class="title-main">特集上映《動き出す若者たち》</p>
      </a>
    </main>
    """
    past_html = """
    <main>
      <a class="article-item" href="https://culture.institutfrancais.jp/event/cinema20261117">
        <p>2026/12/08 東京日仏学院エスパス・イマージュ 映画</p>
      </a>
    </main>
    """
    monkeypatch.setattr(institut, "fetch_event_records", lambda: [])

    def check_detail(detail_html):
        def fake_fetch(url):
            if "status=status02" in url:
                return BeautifulSoup(past_html, "html.parser")
            if url.endswith("/event/cinema202701290214"):
                return None if detail_html is None else BeautifulSoup(detail_html, "html.parser")
            return BeautifulSoup(upcoming_html, "html.parser")

        monkeypatch.setattr(institut, "fetch_soup", fake_fetch)
        return institut.current_closure_reason(today=date(2026, 12, 26))

    # Any HH:MM time on the detail page must fail closed (never hide a parser miss).
    assert check_detail(ADVANCE_PROGRAMME_DETAIL_HTML.replace("</h2>", "</h2><p>開映 14:00</p>")) is None
    # Any Japanese clock hour (e.g. 18時) must also fail closed.
    assert check_detail(ADVANCE_PROGRAMME_DETAIL_HTML.replace("</h2>", "</h2><p>18時より上映</p>")) is None
    # Any individual Peatix event link must fail closed.
    assert check_detail(
        ADVANCE_PROGRAMME_DETAIL_HTML.replace(
            "https://ifjtokyo.peatix.com/events",
            "https://ifjtokyo.peatix.com/event/4999999",
        )
    ) is None
    # Any PDF schedule link must fail closed.
    assert check_detail(
        ADVANCE_PROGRAMME_DETAIL_HTML.replace(
            "</h2>",
            '</h2><p><a href="https://culture.institutfrancais.jp/uploads/timetable.pdf">スケジュールPDF</a></p>',
        )
    ) is None
    # Unreachable detail page must fail closed.
    assert check_detail(None) is None
