"""Running times and furigana markup must not distort published film titles."""
import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cinema_modules import cinema_vera_module as vera  # noqa: E402
from cinema_modules import jinbocho_theatre_module as jinbocho  # noqa: E402


@pytest.mark.parametrize("raw, expected", [
    ("死滅の谷（98分)", ("死滅の谷", "98")),  # mixed brackets, as published
    ("死滅の谷(98分）", ("死滅の谷", "98")),
    ("ジョルスン物語（129分）", ("ジョルスン物語", "129")),
    ("飾窓の女(99 分)", ("飾窓の女", "99")),
    ("メトロポリス（1926）(148分)", ("メトロポリス（1926）", "148")),
    ("M", ("M", None)),
])
def test_cinema_vera_splits_runtime_from_title(raw, expected):
    assert vera._split_title_runtime(raw) == expected


RUBY_TITLE = """11.『<ruby>百万<rp>(</rp>
                <rt>ひゃくまん</rt>
                <rp>)</rp>
              </ruby><ruby>弗<rp>(</rp>
                <rt>どる</rt>
                <rp>)</rp>
              </ruby>を叩き出せ』"""


def test_jinbocho_ruby_title_has_no_stray_spaces():
    feature = BeautifulSoup(f"""
    <header class="featureHead"><p>2027/01/16(土)～02/12(金)</p><h1>鈴木清順</h1></header>
    <article class="filmBlock"><h3 class="filmBlock__title">{RUBY_TITLE}</h3>
      <ul class="filmTimes__list"><li>01/30（土）15:30</li></ul></article>""", "html.parser")
    original = jinbocho.fetch_soup
    jinbocho.fetch_soup = lambda _u: feature
    try:
        rows = jinbocho._parse_feature_page(
            "https://www.shogakukan.co.jp/jinbocho-theater/features/2027-01-16_suzuki-seijun.html")
    finally:
        jinbocho.fetch_soup = original
    assert [r["movie_title"] for r in rows] == ["『百万弗を叩き出せ』"]

    schedule = BeautifulSoup(f"""<section id="schedule"><section class="day" data-date="2027-01-30">
      <div class="slot"><span class="t">15:30</span><a class="title" href="/x">{RUBY_TITLE[3:]}</a></div>
    </section></section>""", "html.parser")
    rows = jinbocho._parse_schedule_page(schedule, jinbocho.BASE_URL)
    assert [r["movie_title"] for r in rows] == ["『百万弗を叩き出せ』"]


def test_jinbocho_title_keeps_separator_between_ordinary_tags():
    tag = BeautifulSoup("<h3><span>『男はつらいよ</span><span>口笛を吹く寅次郎』</span></h3>", "html.parser").h3
    assert jinbocho._title_text(tag) == "『男はつらいよ 口笛を吹く寅次郎』"
