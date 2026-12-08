import re
import unittest
from pathlib import Path


TEMPLATE = Path(__file__).resolve().parents[1] / "site_template" / "index.html"


class SiteTemplateUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = TEMPLATE.read_text(encoding="utf-8")

    def test_recent_intro_and_schedule_links_are_removed(self):
        self.assertNotIn(
            "東京のミニシアター・名画座・インディペンデント映画館の上映時間を毎日更新。",
            self.source,
        )
        for path in ("today", "tonight", "weekend"):
            self.assertNotIn(f'href="/{path}/"', self.source)

    def test_multiday_showtime_chips_include_the_date(self):
        self.assertRegex(
            self.source,
            r'const includeDate = state\.filters\.date === "all"\s*\|\|\s*'
            r'state\.filters\.date === "next-7";',
        )

    def test_clear_filters_reapplies_the_smart_available_date(self):
        start = self.source.index('elements.clearFilters.addEventListener("click"')
        end = self.source.index("elements.viewButtons.forEach", start)
        handler = self.source[start:end]

        self.assertIn("applySmartDefaultDate(false);", handler)
        self.assertLess(
            handler.index("state.filters.date = getDefaultDateForView();"),
            handler.index("applySmartDefaultDate(false);"),
        )
        self.assertLess(
            handler.index("applySmartDefaultDate(false);"),
            handler.index("elements.dateSelect.value = state.filters.date;"),
        )

    def test_smart_date_probe_does_not_mutate_shared_filters(self):
        start = self.source.index("const presetHasResults")
        end = self.source.index('// "Smart today"', start)
        helper = self.source[start:end]

        self.assertNotIn("state.filters.date =", helper)
        self.assertIn("{ ...state.filters, date: preset }", helper)

    def test_explicit_cinema_site_url_wins_before_inference(self):
        self.assertIn("cinemaSiteUrl: item.cinema_site_url || \"\"", self.source)
        start = self.source.index("function getCinemaWebsite")
        end = self.source.index("function getShowtimeTargetUrl", start)
        helper = self.source[start:end]

        self.assertIn("showing.cinemaSiteUrl", helper)
        self.assertLess(helper.index("showing.cinemaSiteUrl"), helper.index("cinemaWebsiteOverrides"))
        self.assertLess(helper.index("showing.cinemaSiteUrl"), helper.index("const counts"))

    def test_canonical_slim_film_key_survives_normalization(self):
        self.assertIn("filmKey: filmKey", self.source)
        start = self.source.index("const getFilmKey")
        end = self.source.index("const groupByFilm", start)
        helper = self.source[start:end]

        self.assertIn("showing.filmKey", helper)
        self.assertNotIn("showing.titleDisplay", helper)

    def test_state_controls_and_results_expose_accessible_state(self):
        self.assertRegex(self.source, r'<h1>\s*<a[^>]+id="site-title"[^>]+href="/"')
        self.assertNotIn('document.querySelector("h1").addEventListener', self.source)
        self.assertIn('id="cinema-title" tabindex="-1"', self.source)
        self.assertRegex(
            self.source,
            r'id="film-results-count"[^>]+role="status"[^>]+aria-live="polite"',
        )
        self.assertGreaterEqual(self.source.count('aria-pressed="'), 4)
        self.assertGreaterEqual(
            self.source.count('button.setAttribute("aria-pressed", isActive ? "true" : "false");'),
            2,
        )
        self.assertIn("elements.cinemaTitle.focus", self.source)
        self.assertIn("returningButton.focus", self.source)

    def test_cinema_detail_retains_language_specific_film_fields(self):
        start = self.source.index("function renderCinemaShowtimes")
        end = self.source.index("function renderCinemaView", start)
        renderer = self.source[start:end]

        for assignment in (
            "titleJp: showing.titleJp",
            "titleEn: showing.titleEn",
            "directorEn: showing.directorEn",
        ):
            self.assertIn(assignment, renderer)

    def test_time_of_day_bands_tile_the_day_without_gaps_or_overlap(self):
        start = self.source.index("const timeBands = [")
        end = self.source.index("function getTimeBandLabel", start)
        block = self.source[start:end]

        bands = re.findall(
            r'value: "(\w+)".*?start: (null|[\d\s*]+), end: (null|[\d\s*]+)', block
        )
        parsed = [
            (name, None if a.strip() == "null" else eval(a), None if b.strip() == "null" else eval(b))
            for name, a, b in bands
        ]
        self.assertEqual([b[0] for b in parsed], ["all", "morning", "afternoon", "evening", "late"])

        # "all" is the escape hatch and carries no bounds; the four real bands
        # must cover midnight-to-midnight edge to edge, so no showtime can fall
        # between two bands or be counted by both.
        real = parsed[1:]
        self.assertEqual(real[0][1], 0)
        self.assertIsNone(real[-1][2])
        for earlier, later in zip(real, real[1:]):
            self.assertEqual(earlier[2], later[1])

    def test_time_filter_never_hides_a_showing_with_an_unparseable_time(self):
        start = self.source.index('if (filters.time !== "all") {')
        end = self.source.index("return true;", start)
        block = self.source[start:end]

        self.assertIn("showing.timeMinutes !== null", block)
        self.assertIn("showing.timeMinutes !== undefined", block)

    def test_time_select_reads_state_not_the_dom(self):
        start = self.source.index("function updateTimeSelect")
        end = self.source.index("function updateDateSelect", start)
        builder = self.source[start:end]

        # Preferring elements.timeSelect.value here would let a stale selection
        # survive back/forward navigation and overwrite what readUrlState parsed.
        self.assertIn('const currentValue = state.filters.time || "all";', builder)
        self.assertNotIn("elements.timeSelect.value ||", builder)

    def test_time_filter_is_wired_into_url_state_and_clearing(self):
        self.assertIn('params.set("time", state.filters.time)', self.source)
        self.assertIn('state.filters.time = timeBands.some', self.source)

        start = self.source.index('elements.clearFilters.addEventListener("click"')
        end = self.source.index("elements.viewButtons.forEach", start)
        handler = self.source[start:end]
        self.assertIn('state.filters.time = "all";', handler)
        self.assertIn('elements.timeSelect.value = "all";', handler)

    def test_template_declares_favicon_and_clears_cinema_hash_when_leaving_cinema_view(self):
        self.assertRegex(self.source, r'<link\s+rel="icon"\s')
        start = self.source.index("function setView(view)")
        end = self.source.index("function setLang(lang)", start)
        set_view = self.source[start:end]
        self.assertIn('if (view !== "cinema")', set_view)
        self.assertIn('state.selectedCinema = "";', set_view)
        self.assertIn('if (state.view === "cinema" && state.selectedCinema) params.set("cinema", state.selectedCinema);', self.source)


if __name__ == "__main__":
    unittest.main()
