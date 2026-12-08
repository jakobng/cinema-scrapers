"""White Cine Quinto groups nonconsecutive dates into one timetable heading."""
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cinema_modules.cine_quinto_common import (
    _expand_date_line,
    _parse_showtimes,
    parse_cineticket_schedule_html,
    scrape_cine_quinto_weekly_schedule,
)
from cinema_modules import white_cine_quinto_module


def test_weekday_and_weekend_groups_do_not_fill_the_gap_between_them():
    anchor = date(2026, 10, 17)
    assert _expand_date_line("■10/16(金)・19(月)～22(木)", anchor) == [
        date(2026, 10, day) for day in (16, 19, 20, 21, 22)]
    assert _expand_date_line("■10/17(土)・18(日)", anchor) == [
        date(2026, 10, 17), date(2026, 10, 18)]
    assert _expand_date_line("10/16(金)～10/22(木)", anchor) == [
        date(2026, 10, day) for day in range(16, 23)]
    assert _expand_date_line("10/16(金)・未定", anchor) == []
    assert _expand_date_line("12/31(木)・1/1(金)", date(2026, 12, 30)) == [
        date(2026, 12, 31), date(2027, 1, 1)]
    assert _parse_showtimes("9:45-(12:18終)") == ["09:45"]


CINETICKET_SAMPLE = """
<div id="dateJouei20261209">
  <div class="panel movie-panel">
    <div class="title-jp">セブン 4K</div>
    <div class="title-eng">Se7en</div>
    <div class="total-time">上映時間 126分</div>
    <div class="movie-schedule"><span class="movie-schedule-begin">14:50</span></div>
    <div class="movie-schedule"><span class="movie-schedule-begin">19:30</span></div>
  </div>
  <div class="panel movie-panel">
    <div class="title-jp">【字幕版】バイオハザード</div>
    <div class="total-time">[R15+] 上映時間 94分</div>
    <div class="movie-schedule"><span class="movie-schedule-begin">17:25</span></div>
  </div>
</div>
"""


def test_cineticket_parser_extracts_dates_runtimes_and_times():
    url = "https://cinequinto.cineticket.jp/cq02/theater/white/schedule"
    rows = parse_cineticket_schedule_html(CINETICKET_SAMPLE, "ホワイト シネクイント", url)
    assert [(r["date_text"], r["showtime"], r["movie_title"], r["runtime_min"]) for r in rows] == [
        ("2026-12-09", "14:50", "セブン 4K", "126"),
        ("2026-12-09", "17:25", "【字幕版】バイオハザード", "94"),
        ("2026-12-09", "19:30", "セブン 4K", "126"),
    ]
    assert all(r["purchase_url"] == url and r["detail_page_url"] == url for r in rows)


def test_weekly_schedule_falls_back_to_cineticket_during_maintenance(monkeypatch):
    import cinema_modules.cine_quinto_common as common

    def fake_fetch(_session, url):
        if "cinequinto.com" in url:
            return "<html><head><title>サーバーメンテナンス中です。</title></head><body>メンテナンス中です。</body></html>"
        return CINETICKET_SAMPLE

    monkeypatch.setattr(common, "_fetch", fake_fetch)
    rows = white_cine_quinto_module.scrape_white_cine_quinto()
    assert len(rows) == 3
    assert rows[0]["cinema_name"] == "ホワイト シネクイント"
