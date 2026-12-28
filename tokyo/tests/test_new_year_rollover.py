"""Regressions for year-end date handling found in the 2026-12-28 audit."""
import datetime as dt
from pathlib import Path
import sys

from bs4 import BeautifulSoup
import pytest

TOKYO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOKYO))

from cinema_modules import cinemalice_module as cinemalice  # noqa: E402
from cinema_modules import jack_and_betty_module as jack  # noqa: E402
from cinema_modules import nfaj_calendar_module as nfaj  # noqa: E402
from cinema_modules import waseda_shochiku_module as waseda  # noqa: E402
from cinema_modules.year_rollover import nearest_date  # noqa: E402


@pytest.mark.parametrize(
    "today, month, day, expected",
    [
        (dt.date(2026, 12, 28), 1, 1, dt.date(2027, 1, 1)),
        (dt.date(2026, 12, 28), 12, 31, dt.date(2026, 12, 31)),
        (dt.date(2027, 1, 1), 12, 29, dt.date(2026, 12, 29)),
        (dt.date(2026, 8, 10), 2, 1, dt.date(2027, 2, 1)),
        (dt.date(2027, 12, 20), 2, 29, dt.date(2028, 2, 29)),
        (dt.date(2026, 12, 28), 13, 1, None),
    ],
)
def test_nearest_date_picks_the_closest_year(today, month, day, expected):
    assert nearest_date(month, day, today) == expected


def test_cinemalice_dates_january_one_year_ahead_not_two(monkeypatch):
    monkeypatch.setattr(cinemalice, "TODAY", dt.date(2026, 12, 28))
    assert cinemalice._resolve_schedule_date(1, 1) == "2027-01-01"
    assert cinemalice._resolve_schedule_date(12, 31) == "2026-12-31"
    monkeypatch.setattr(cinemalice, "TODAY", dt.date(2027, 1, 1))
    assert cinemalice._resolve_schedule_date(1, 2) == "2027-01-02"


def test_jack_and_betty_range_spanning_new_year_still_matches_in_january(monkeypatch):
    class January(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 2)

    monkeypatch.setattr(jack, "datetime", January)
    start, end = jack.parse_date_range("12月26日(土)〜1月8日(金)")
    assert (start.date(), end.date()) == (dt.date(2026, 12, 26), dt.date(2027, 1, 8))


# --- 国立映画アーカイブ ------------------------------------------------------

def _show(time, slug, title):
    return f'<div><time datetime="{time}">{time}</time><a href="/program/{slug}/">{title}</a></div>'


# Real layout: a 休館日 cell spans every row, so the row holding the screenings
# starts one column later than the header.
NFAJ_DECEMBER = f"""
<h2>2026年 12月</h2>
<table>
 <tr class="num"><th class="place"></th><th><em>28</em>日(月)</th><th><em>29</em>日(火)</th>
  <th><em>30</em>日(水)</th><th><em>31</em>日(木)</th></tr>
 <tr><th rowspan="2" scope="row">長瀬記念ホール<br/>OZU</th><td class="close" rowspan="4">休館日</td>
  <td colspan="3"><a href="/film-program/x/">カルト・ブランシュ</a></td></tr>
 <tr><td>{_show("15:00", "a", "甲")}</td>
  <td>{_show("13:00", "b", "乙")}{_show("19:00", "c", "丙")}</td><td>&nbsp;</td></tr>
 <tr><th rowspan="1" scope="row">小ホール</th><td>{_show("12:00", "small", "小")}</td><td></td><td></td></tr>
</table>
<table>
 <tr class="num"><th class="place"></th><th></th><th><em>1</em>日(火)</th><th><em>2</em>日(水)</th></tr>
 <tr><th rowspan="1" scope="row">長瀬記念ホール<br/>OZU</th><td></td>
  <td>{_show("15:00", "past", "過去")}</td><td></td></tr>
</table>
"""
NFAJ_JANUARY = f"""
<h2>2027年 1月</h2>
<table>
 <tr class="num"><th class="place"></th><th><em>11</em>日(月・祝日)</th><th><em>12</em>日(火)</th></tr>
 <tr><th rowspan="1" scope="row">長瀬記念ホール<br/>OZU</th><td class="close">休館日</td>
  <td>{_show("15:00", "jan", "上流に向かって")}</td></tr>
</table>
"""


def test_nfaj_uses_calendar_month_and_true_column_and_never_invents_january_dates(monkeypatch):
    class Today(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 28)

    pages = {
        nfaj.CALENDAR_URL: NFAJ_DECEMBER,
        nfaj.CALENDAR_URL + "2027-01": NFAJ_JANUARY,
    }
    fetched_details = []

    def fake_details(url, cache):
        fetched_details.append(url)
        # Detail headings run the English title straight on: "群衆The Crowd".
        return {"movie_title": "甲The Title", "director": "監督名"}

    monkeypatch.setattr(nfaj, "datetime", Today)
    monkeypatch.setattr(
        nfaj, "_fetch_soup",
        lambda url: BeautifulSoup(pages[url], "html.parser") if url in pages else None,
    )
    monkeypatch.setattr(nfaj, "_parse_detail_page", fake_details)

    rows = [(r["date_text"], r["showtime"], r["movie_title"]) for r in nfaj.scrape_nfaj_calendar()]
    assert rows == [
        ("2026-12-29", "15:00", "甲"),
        ("2026-12-30", "13:00", "乙"),
        ("2026-12-30", "19:00", "丙"),
        ("2027-01-12", "15:00", "上流に向かって"),
    ]
    assert not any("past" in url for url in fetched_details)


# --- 早稲田松竹 --------------------------------------------------------------

@pytest.mark.parametrize(
    "header, today, expected",
    [
        ("12/26(土)～28(月)", (2026, 12, 27), ["2026-12-26", "2026-12-27", "2026-12-28"]),
        ("12/29(火)～1/1(金)", (2026, 12, 28),
         ["2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"]),
        # Same header read on New Year's Day must not jump to December 2027.
        ("12/29(火)～1/1(金)", (2027, 1, 1),
         ["2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"]),
        ("1/9(土)･11(月)･13(水)･15(金)", (2026, 12, 28),
         ["2027-01-09", "2027-01-11", "2027-01-13", "2027-01-15"]),
        ("近日発表", (2026, 12, 28), []),
    ],
)
def test_waseda_header_dates(header, today, expected):
    got = waseda._parse_header_dates(header, dt.date(*today))
    assert [d.isoformat() for d in got] == expected


def _box(idx, title, meta):
    return (
        f"<div class='sakuhinjoho-box' id='film{idx}'><h3 class='sakuhin-title'>{title}</h3>"
        f"<div class='sakuhin-desc-box'>{meta}</div></div>"
    )


WASEDA_HOME = """
<div class="top-sakuhin-area"><a href="https://wasedashochiku.co.jp/archives/schedule/1#film1">x</a></div>
<table class="top-schedule-area"><thead><tr><th>12/29(火)～1/1(金)</th></tr></thead><tbody>
 <tr class="schedule-item"><th>【ﾓｰﾆﾝｸﾞ】愛染かつら 総集編</th><td>10:40<br>～12:10</td></tr>
 <tr class="schedule-item"><th>残菊物語</th><td>14:15</td><td>18:45<br>～21:10<br>※12/31(木)は休映</td></tr>
 <tr class="schedule-item"><th>東京の女 + 恋も忘れて</th><td>12:30</td></tr>
</tbody></table>
<table class="top-schedule-area"><thead><tr><th>1/10(日)･12(火)</th></tr></thead><tbody>
 <tr class="schedule-item"><th>【ﾚｲﾄｼｮｰ】白夜</th><td>20:05<br>～21:30</td></tr>
 <tr class="schedule-item"><th>詳細未掲載の映画</th><td>13:00</td></tr>
 <tr class="schedule-item"><th>【ﾚｲﾄｼｮｰ】作品は近日発表</th><td>19:00</td></tr>
</tbody></table>
"""
WASEDA_DETAIL = "".join([
    _box(1, "【モーニングショー】愛染かつら 総集編", "野村浩将監督作品／1938年／日本／89分"),
    _box(2, "残菊物語 デジタル修復版", "溝口健二監督作品／1939年／日本／142分"),
    _box(3, "東京の女", "小津安二郎監督作品／1933年／日本／47分"),
    _box(4, "恋も忘れて", "清水宏監督作品／1937年／日本／73分"),
    _box(5, "【レイトショー】白夜 4Kレストア", "ロベール・ブレッソン監督作品／1971年／フランス／83分"),
])


def test_waseda_keeps_labelled_restored_and_double_bill_screenings(monkeypatch):
    class Date(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 28)

    class Response:
        content = WASEDA_DETAIL.encode("utf-8")

        def raise_for_status(self):
            pass

    monkeypatch.setattr(waseda._dt, "date", Date)
    monkeypatch.setattr(waseda, "_fetch_soup", lambda url: BeautifulSoup(WASEDA_HOME, "html.parser"))
    monkeypatch.setattr(waseda.requests, "get", lambda *a, **k: Response())

    rows = waseda.scrape_waseda_shochiku(max_days=21)
    slots = {(r["date_text"], r["showtime"], r["movie_title"]) for r in rows}
    by_title = {r["movie_title"]: r for r in rows}

    assert ("2026-12-29", "10:40", "愛染かつら 総集編") in slots
    assert ("2026-12-30", "18:45", "残菊物語") in slots
    assert ("2026-12-31", "14:15", "残菊物語") in slots
    assert ("2026-12-31", "18:45", "残菊物語") not in slots
    assert {("2026-12-29", "12:30", "東京の女"), ("2026-12-29", "12:30", "恋も忘れて")} <= slots
    assert ("2027-01-10", "20:05", "白夜") in slots
    assert ("2027-01-11", "20:05", "白夜") not in slots
    assert ("2027-01-12", "13:00", "詳細未掲載の映画") in slots
    assert not any("近日発表" in title for title in by_title)
    assert by_title["残菊物語"]["director"] == "溝口健二"
    assert by_title["白夜"]["runtime_min"] == "83"
    assert all(r["detail_page_url"].startswith("http") for r in rows)


@pytest.mark.parametrize(
    "credit, year, director",
    [
        ("1928（米: MGM）（監・脚・原）キング・ヴィダー（脚）ジョン・V・A・ウィーバー", "1928", "キング・ヴィダー"),
        ("1973（松竹大船）（監・原・脚）山田洋次（脚）朝間義隆、宮崎晃", "1973", "山田洋次"),
        ("1966-67（監）スタン・ブラッケージ", "1966", "スタン・ブラッケージ"),
    ],
)
def test_nfaj_detail_reads_year_and_director_past_studio_credit(monkeypatch, credit, year, director):
    page = f"<main><h1>題名</h1><p>{credit}</p></main>"
    monkeypatch.setattr(nfaj, "_fetch_soup", lambda url: BeautifulSoup(page, "html.parser"))
    details = nfaj._parse_detail_page("https://www.nfaj.go.jp/program/x/", {})
    assert (details["year"], details["director"]) == (year, director)
