"""TTCG's booking feed mangles titles when a detail page 404s.

It appends an event annotation and truncates the base title to fit a fixed-width
field, so one film arrives as a different record per date and none of them match
TMDB. Seen live on 2026-09-10 as 361[0911ｲﾍﾞﾝﾄ] / 361[0912ｲﾍﾞﾝﾄ] /
361[0914ｲﾍﾞﾝﾄ] and 私たちは[0913しゃべれば].

Run: python3 tokyo/tests/test_human_shibuya_titles.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cinema_modules.human_shibuya_module import (  # noqa: E402
    _repair_truncated_titles,
    _strip_booking_annotation,
)


def row(title, annotated=False, date="2026-09-11"):
    return {"movie_title": title, "_annotated": annotated, "date_text": date}


class StripAnnotationTest(unittest.TestCase):
    def test_strips_full_and_half_width_brackets(self):
        for raw, want in (
            ("地上げ屋[0911イベント]", "地上げ屋"),
            ("361[0911ｲﾍﾞﾝﾄ]", "361"),
            ("私たちは[0913しゃべれば]", "私たちは"),
            ("なにか［0914イベント］", "なにか"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(_strip_booking_annotation(raw)[0], want)
                self.assertTrue(_strip_booking_annotation(raw)[1])

    def test_leaves_ordinary_titles_alone(self):
        for raw in ("フィッシュストーリー", "361 WHITE AND BLACK【アンコール上映】", "ムカデ人間 4K"):
            with self.subTest(raw=raw):
                self.assertEqual(_strip_booking_annotation(raw), (raw, False))

    def test_never_empties_a_title(self):
        # A title that is nothing but an annotation must keep something rather
        # than become "", which would render as a blank card.
        self.assertEqual(_strip_booking_annotation("[0911イベント]")[0], "[0911イベント]")
        self.assertEqual(_strip_booking_annotation(None), (None, False))


class RepairTruncatedTitlesTest(unittest.TestCase):
    def test_adopts_the_full_title_when_the_stub_is_a_prefix(self):
        rows = [row("私たちは", annotated=True), row("私たちは、ちょうどいい。")]
        self.assertEqual(
            [r["movie_title"] for r in _repair_truncated_titles(rows)],
            ["私たちは、ちょうどいい。", "私たちは、ちょうどいい。"],
        )

    def test_merges_one_film_split_across_dates(self):
        rows = [
            row("361", annotated=True, date="2026-09-11"),
            row("361", annotated=True, date="2026-09-12"),
            row("361", annotated=True, date="2026-09-14"),
            row("361 WHITE AND BLACK【アンコール上映】"),
        ]
        titles = {r["movie_title"] for r in _repair_truncated_titles(rows)}
        self.assertEqual(titles, {"361 WHITE AND BLACK【アンコール上映】"})

    def test_never_touches_a_title_that_was_not_annotated(self):
        # 敵 is a real film. It must not be swallowed by 敵前上陸 just because
        # one is a prefix of the other -- only stripped rows are repairable.
        rows = [row("敵"), row("敵前上陸")]
        self.assertEqual([r["movie_title"] for r in _repair_truncated_titles(rows)], ["敵", "敵前上陸"])

    def test_leaves_an_ambiguous_stub_alone(self):
        # Two candidates means we cannot know which; guessing would be worse
        # than showing the short form.
        rows = [row("愛の", annotated=True), row("愛のむきだし"), row("愛の不毛")]
        self.assertEqual(_repair_truncated_titles(rows)[0]["movie_title"], "愛の")

    def test_strips_the_internal_marker_from_every_row(self):
        rows = [row("361", annotated=True), row("フィッシュストーリー")]
        self.assertTrue(all("_annotated" not in r for r in _repair_truncated_titles(rows)))

    def test_variant_movie_id_falls_back_to_base_00_detail_page_when_title_matches(self):
        from unittest.mock import patch
        from cinema_modules import human_shibuya_module as hs

        base_meta = {
            "1362500": {
                "movie_title": "映画『タコピーの原罪 -ありがとう、また明日-』",
                "detail_page_url": "https://ttcg.jp/human_shibuya/movie/1362500.html",
            },
            "1374000": {
                "movie_title": "映画『SB19 Wakas at Simula: The Trilogy Concert Finale In Cinema』",
                "detail_page_url": "https://ttcg.jp/human_shibuya/movie/1374000.html",
            },
            "9999900": {
                "movie_title": "全く別の作品",
                "detail_page_url": "https://ttcg.jp/human_shibuya/movie/9999900.html",
            },
        }
        schedule_payload = {
            "dates": [{"date_year": "2026", "date_month": "12", "date_day": "10", "movie": ["1362501", "1374001", "9999901"]}],
            "movies": {
                "1362501": [{"name": "タコピーの原罪"}],
                "1374001": [{"name": "SB19[1212応援上映]"}],
                "9999901": [{"name": "無関係なイベント"}],
            },
            "screens": {
                "1362501-2026-12-10": [{"name": "スクリーン3", "time": [{"start_time_hour": 17, "start_time_minute": 25}]}],
                "1374001-2026-12-10": [{"name": "スクリーン1", "time": [{"start_time_hour": 20, "start_time_minute": 20}]}],
                "9999901-2026-12-10": [{"name": "スクリーン2", "time": [{"start_time_hour": 12, "start_time_minute": 0}]}],
            },
        }
        with patch.object(hs, "_fetch_json", side_effect=[schedule_payload, {}]), \
             patch.object(hs, "_scrape_detail_page", side_effect=lambda mid: dict(base_meta.get(mid, {}))):
            rows = hs.scrape_human_shibuya(max_days=1)

        by_time = {r["showtime"]: r for r in rows}
        self.assertEqual(by_time["17:25"]["movie_title"], "映画『タコピーの原罪 -ありがとう、また明日-』")
        self.assertEqual(by_time["17:25"]["detail_page_url"], "https://ttcg.jp/human_shibuya/movie/1362500.html")
        self.assertEqual(by_time["20:20"]["movie_title"], "映画『SB19 Wakas at Simula: The Trilogy Concert Finale In Cinema』")
        self.assertEqual(by_time["20:20"]["detail_page_url"], "https://ttcg.jp/human_shibuya/movie/1374000.html")
        # Unrelated base title must never be adopted.
        self.assertEqual(by_time["12:00"]["movie_title"], "無関係なイベント")
        self.assertIsNone(by_time["12:00"]["detail_page_url"])

    def test_variant_movie_id_adopts_base_00_for_abbreviated_double_feature_and_bracketed_event(self):
        from unittest.mock import patch
        from cinema_modules import human_shibuya_module as hs

        base_meta = {
            "1383200": {
                "movie_title": "エヴェレットの恋文／ロスト・コード",
                "director": "テスト監督",
                "detail_page_url": "https://ttcg.jp/human_shibuya/movie/1383200.html",
            },
            "1351400": {
                "movie_title": "Y2K",
                "director": "カイル・ムーニー",
                "detail_page_url": "https://ttcg.jp/human_shibuya/movie/1351400.html",
            },
            "8888800": {
                "movie_title": "全く別の前編／全く別の後編",
                "detail_page_url": "https://ttcg.jp/human_shibuya/movie/8888800.html",
            },
        }
        schedule_payload = {
            "dates": [{"date_year": "2026", "date_month": "12", "date_day": "23", "movie": ["1383207", "1351407", "8888807"]}],
            "movies": {
                "1383207": [{"name": "ｴｳﾞｪﾚｯﾄ/ﾛｽﾄ[1223ｲﾍﾞﾝﾄ]"}],
                "1351407": [{"name": "Y2K【VHSﾌﾟﾚﾐｱ先行上映会】"}],
                "8888807": [{"name": "ｱﾙﾌｧ/ﾍﾞｰﾀ[1223ｲﾍﾞﾝﾄ]"}],
            },
            "screens": {
                "1383207-2026-12-23": [{"name": "シアター1", "time": [{"start_time_hour": 19, "start_time_minute": 0}]}],
                "1351407-2026-12-23": [{"name": "シアター1", "time": [{"start_time_hour": 12, "start_time_minute": 0}]}],
                "8888807-2026-12-23": [{"name": "シアター2", "time": [{"start_time_hour": 15, "start_time_minute": 0}]}],
            },
        }
        with patch.object(hs, "_fetch_json", side_effect=[schedule_payload, {}]), \
             patch.object(hs, "_scrape_detail_page", side_effect=lambda mid: dict(base_meta.get(mid, {}))):
            rows = hs.scrape_human_shibuya(max_days=1)

        by_time = {r["showtime"]: r for r in rows}
        self.assertEqual(by_time["19:00"]["movie_title"], "エヴェレットの恋文／ロスト・コード")
        self.assertEqual(by_time["19:00"]["detail_page_url"], "https://ttcg.jp/human_shibuya/movie/1383200.html")
        self.assertEqual(by_time["12:00"]["movie_title"], "Y2K")
        self.assertEqual(by_time["12:00"]["detail_page_url"], "https://ttcg.jp/human_shibuya/movie/1351400.html")
        # Unrelated double feature must never be adopted.
        self.assertEqual(by_time["15:00"]["movie_title"], "ｱﾙﾌｧ/ﾍﾞｰﾀ")
        self.assertIsNone(by_time["15:00"]["detail_page_url"])


if __name__ == "__main__":
    unittest.main()
