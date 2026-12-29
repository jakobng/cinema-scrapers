"""Projection-format and slot notes must not be published as part of film titles."""
import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cinema_modules import jinbocho_theatre_module as jinbocho  # noqa: E402
from cinema_modules import waseda_shochiku_module as waseda  # noqa: E402

COMPOUND = "『殺しの烙印』 フィルム上映／デジタル上映（４Kデジタル修復版の2K上映）＝日替わり上映"


@pytest.mark.parametrize("raw, expected", [
    (COMPOUND, "『殺しの烙印』"),
    ("『男はつらいよ 寅次郎忘れな草』 ＊デジタル上映（変更になりました）", "『男はつらいよ 寅次郎忘れな草』"),
    ("『けものの眠り』 ＊デジタル上映", "『けものの眠り』"),
    ("『けんかえれじい』", "『けんかえれじい』"),
    ("『上映禁止』", "『上映禁止』"),
    ("『短篇A』＋『短篇B』", "『短篇A』＋『短篇B』"),
    ("デジタル上映の夜", "デジタル上映の夜"),
])
def test_jinbocho_title_drops_projection_note(raw, expected):
    assert jinbocho._extract_film_number_and_title(raw) == (None, expected)
    assert jinbocho._extract_film_number_and_title(f"③{raw}") == (3, expected)


def test_jinbocho_feature_and_schedule_pages_drop_projection_note(monkeypatch):
    feature = f"""
    <header class="featureHead"><p>2027/01/16(土)～02/12(金)</p><h1>鈴木清順</h1></header>
    <article class="filmBlock"><h3 class="filmBlock__title">{COMPOUND}</h3>
      <ul class="filmTimes__list"><li>02/06（土）17:45</li></ul></article>"""
    monkeypatch.setattr(jinbocho, "fetch_soup", lambda _u: BeautifulSoup(feature, "html.parser"))
    rows = jinbocho._parse_feature_page(
        "https://www.shogakukan.co.jp/jinbocho-theater/features/2027-01-16_suzuki-seijun.html")
    assert [(r["movie_title"], r["date_text"], r["showtime"]) for r in rows] == [
        ("『殺しの烙印』", "2027-02-06", "17:45")]

    schedule = f"""<section id="schedule"><section class="day" data-date="2027-02-06">
      <div class="slot"><span class="t">17:45</span><a class="title" href="/x">{COMPOUND}</a></div>
    </section></section>"""
    rows = jinbocho._parse_schedule_page(BeautifulSoup(schedule, "html.parser"), jinbocho.BASE_URL)
    assert [r["movie_title"] for r in rows] == ["『殺しの烙印』"]


@pytest.mark.parametrize("english, expected", [
    ("【Morning & Late Show】Scattered Clouds", "Scattered Clouds"),
    ("【Late Show】Four Nights of a Dreamer", "Four Nights of a Dreamer"),
    ("Women Are Born Twice", "Women Are Born Twice"),
])
def test_waseda_english_title_drops_slot_label(english, expected):
    page = BeautifulSoup(
        '<div class="sakuhinjoho-box" id="film1"><h3 class="sakuhin-title">'
        f"【レイトショー】作品<br/><span>{english.replace('&', '&amp;')}</span></h3></div>", "html.parser")
    details = waseda._parse_film_details(page, "https://wasedashochiku.co.jp/archives/schedule/6509")
    assert [d["title_en"] for d in details.values()] == [expected]
