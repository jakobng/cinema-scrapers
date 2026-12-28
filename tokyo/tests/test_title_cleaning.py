"""Fast, offline unit tests for clean_title_for_tmdb and the null-cache reset.

These don't hit the network — they lock in the decoration-stripping behaviour that
lets the nightly TMDB pass resolve posters + Letterboxd links for re-releases and
JP-titled classics, and guard against over-stripping good titles.

Run: python -m pytest tokyo/tests/test_title_cleaning.py
 or: python tokyo/tests/test_title_cleaning.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main_scraper as m  # noqa: E402


# (raw scraped title -> expected cleaned query) for titles that SHOULD now resolve.
SHOULD_CLEAN = {
    "字幕版】プラダを着た悪魔": "プラダを着た悪魔",
    "字幕版】『プロジェクト・ヘイル・メアリー": "プロジェクト・ヘイル・メアリー",
    "【吹替】マーズ・エクスプレス": "マーズ・エクスプレス",
    "ノスタルジア 4K修復版": "ノスタルジア",
    "暗殺の森 4K修復版": "暗殺の森",
    "乱 4Kデジタル修復版": "乱",
    "プッシャー修復版": "プッシャー",
    "『犬神家の一族』４Ｋデジタル修復版": "犬神家の一族",
    "『蘇える金狼』４Ｋデジタル修復版": "蘇える金狼",
    "台北ストーリー 4Kデジタル修復版": "台北ストーリー",
    "トニー滝谷 ４Ｋリマスター版": "トニー滝谷",
    "何食わぬ顔（long version）": "何食わぬ顔",
    "『カラオケ行こ！』": "カラオケ行こ！",
    # A 『…』 wrap with the restoration suffix OUTSIDE the brackets — needs the
    # unwrap and the suffix strip to both fire (iterated cleaning).
    "『サムライ 4Kレストア』": "サムライ",
    "『戦国自衛隊』４Ｋデジタル修復版": "戦国自衛隊",
    # Anniversary "特別版" (not 記念版) suffix.
    "花様年華 25周年特別版": "花様年華",
    # Trailing re-release year annotation.
    "サムライ（1967）": "サムライ",
    "罠(1949)": "罠",
    # Leading festival-series 【…】 prefix with no decoration keyword inside.
    "【ミケランジェロ・フランマルティーノの驚くべき世界】四つのいのち": "四つのいのち",
    "【フェリーニ特集】道": "道",
    # Full-width angle brackets ＜…＞ (U+FF1C/U+FF1E) used by CineMalice etc.
    "オアシス 4Kレストア ＜イ・チャンドン特集＞": "オアシス",
    "もしもの愛 ＜イ・チャンドン特集＞": "もしもの愛",
    "シークレット・サンシャイン 4Kレストア ＜イ・チャンドン特集＞": "シークレット・サンシャイン",
    # Dotted ディレクターズ・カット版 and 〈…ver.〉 / 【…アップデート版】 / unbracketed stage greetings.
    "ソウ 4Kレストア ディレクターズ・カット版": "ソウ",
    "ミッシェル・ガン・エレファント “THEE MOVIE” -LAST HEAVEN 031011-〈幕張ブーストver.〉": "ミッシェル・ガン・エレファント “THEE MOVIE” -LAST HEAVEN 031011-",
    "ヒポクラテスの盲点【2026年アップデート版】": "ヒポクラテスの盲点",
    "『ラスト・ソング・フォー・ユー　邂逅の浜辺』舞台挨拶付": "ラスト・ソング・フォー・ユー 邂逅の浜辺",
    "OiBokkeShi 99歳の看板俳優バリアフリー上映": "OiBokkeShi 99歳の看板俳優",
    # NFD combining dakuten (e.g. from Eigaland) must normalize before stripping suffixes.
    "アメリ テ\u3099シ\u3099タルリマスター版": "アメリ",
    # Distributor/format label wrapping a quoted title.
    "Vシネクスト「仮面ライダーカブト20th 天を継ぐもの」": "仮面ライダーカブト20th 天を継ぐもの",
    "映画『タコピーの原罪 -ありがとう、また明日-』": "タコピーの原罪 -ありがとう、また明日-",
    "映画『SB19 Wakas at Simula: The Trilogy Concert Finale In Cinema』": "SB19 Wakas at Simula: The Trilogy Concert Finale In Cinema",
    # Inline/trailing pure-kana furigana reading glosses after kanji or digits.
    "身土不二（しんどふじ）": "身土不二",
    "島の光（きぼう）": "島の光",
    "怪奇蒐集者（コレクター） THE MOVIE": "怪奇蒐集者 THE MOVIE",
    "こちら55(ゴーゴー)号応答せよ！危機百発": "こちら55号応答せよ！危機百発",
    # Trailing asterisked screening format note.
    "『飢餓海峡』 ＊デジタル上映": "飢餓海峡",
    # Mixed full-width/half-width 4K/2K tokens (e.g. TTCG's "４Kリマスター").
    "南極料理人 ４Kリマスター": "南極料理人",
    "東京物語 4Ｋデジタル修復版": "東京物語",
    "羅生門 ２Kリマスター版": "羅生門",
    # Film festival tags in angle brackets (e.g. CineMalice's "＜島んちゅぬ映画祭＞").
    "祖父 ＜島んちゅぬ映画祭＞": "祖父",
    # Co-feature trailer annotation appended to the main feature title.
    "雷電／【同時併映】『Ovis Aries』（邦題『羊』）": "雷電",
    # Presenter/organizer bracket (【主催:...】) after a restoration suffix must strip both.
    "白痴デジタルリマスター版【主催:神奈川独立映画館】": "白痴",
    # Unbracketed trailing event/limited screening suffixes and theatrical-release anniversaries.
    "ヘヴィ･トリップ 応援上映！": "ヘヴィ･トリップ",
    "『老人Z』4Kリマスター 先行上映": "老人Z",
    "極悪レミー 1日限定上映": "極悪レミー",
    "ラブ・アクチュアリー\u30004Kデジタルリマスター\u3000クリスマス限定上映": "ラブ・アクチュアリー",
    "人生フルーツ 劇場公開10周年記念上映": "人生フルーツ",
}

# Titles that must pass through UNCHANGED (no over-stripping of real titles).
SHOULD_KEEP = [
    "秒速5センチメートル",
    "PERFECT DAYS",
    "ドライブ・マイ・カー",
    "君たちはどう生きるか",
    "4分間のピアニスト",  # leading "4" must not be eaten as a "4K"/numbering artifact
    "映画ちいかわ 人魚の島のひみつ",  # unbracketed 映画 prefix is part of the title
    "さようなら十七歳（再會十七歳）",  # kanji alt-title in parens is not furigana
    "サッカー日本代表 FIFAワールドカップ2026 「最高の景色」への挑戦 ONE CREATURE 2nd Leg",
]

# Multi-part / event titles with internal brackets must not be mangled.
SHOULD_NOT_MANGLE = [
    "『歌舞伎役者 片岡仁左衛門』「登仙の巻」",
]


def test_decorations_are_stripped():
    for raw, expected in SHOULD_CLEAN.items():
        assert m.clean_title_for_tmdb(raw) == expected, raw


def test_good_titles_untouched():
    for title in SHOULD_KEEP:
        assert m.clean_title_for_tmdb(title) == title, title


def test_internal_brackets_not_mangled():
    for title in SHOULD_NOT_MANGLE:
        cleaned = m.clean_title_for_tmdb(title)
        # internal quotation brackets must survive (we only unwrap whole/orphan ones)
        assert "』" in cleaned and "「" in cleaned, title


def test_never_returns_empty():
    for raw in ["4K修復版", "字幕版】", "リマスター版", "　"]:
        assert m.clean_title_for_tmdb(raw), raw  # falls back to the original, never ""


def test_reissue_detection():
    # Restorations/anniversary revivals list the RE-RELEASE year, so must be flagged
    # so the enrichment pass ignores the (wrong) listing year.
    for raw in ["『戦国自衛隊』４Ｋデジタル修復版", "花様年華 25周年特別版", "ノスタルジア 4K修復版",
                "乱 4Kデジタル修復版"]:
        assert m._is_reissue_title(raw), raw
    # Current-release films (even with a year in a paren) must NOT be flagged.
    for raw in ["PERFECT DAYS", "ドライブ・マイ・カー", "サムライ（1967）", "国宝"]:
        assert not m._is_reissue_title(raw), raw


def test_ai_title_annotation_stripped():
    cases = {
        "In the Mood for Love (25th Anniversary Special Edition)": "In the Mood for Love",
        "The Gift (4K Restored Version)": "The Gift",
        "Ran (4K Digital Restoration)": "Ran",
    }
    for raw, expected in cases.items():
        assert m._strip_ai_title_annotation(raw) == expected, raw
    # Real subtitles / parentheticals that are part of the title must survive.
    for keep in ["Blade Runner", "Le Samouraï", "Back to the Future Part II", "8½"]:
        assert m._strip_ai_title_annotation(keep) == keep, keep


def test_ai_year_match_rejects_dateless_historical():
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).year
    # AI dated the film to a historical year but the TMDB candidate has no release
    # date (unreleased/post-production) — must reject (this is the ゴーレム/Golem bug).
    assert m._gemini_year_matches({"release_date": ""}, 1979, "Golem") is False
    # A current/recent film may legitimately lack a TMDB date yet still be the film.
    assert m._gemini_year_matches({"release_date": None}, now, "X") is True
    assert m._gemini_year_matches({"release_date": None}, now - 1, "X") is True
    # Exact dated matches still pass; far-off dated years still fail.
    assert m._gemini_year_matches({"release_date": "1954-04-30"}, 1954, "Executive Suite") is True
    assert m._gemini_year_matches({"release_date": "1980-01-01"}, 1978, "X") is False


def test_reset_clears_nulls_once_and_preserves_hits():
    d = tempfile.mkdtemp()
    orig_cache, orig_meta = m.TMDB_CACHE_FILE, m.TMDB_CACHE_META_FILE
    m.TMDB_CACHE_FILE = os.path.join(d, "tmdb_cache.json")
    m.TMDB_CACHE_META_FILE = os.path.join(d, "tmdb_cache_meta.json")
    try:
        cache = {
            "プラダを着た悪魔": {"tmdb_id": 12345},  # confirmed hit
            "tmdb:999": {"tmdb_id": 999},             # id-keyed hit
            "字幕版】プラダを着た悪魔": None,          # stale null
            "ノスタルジア 4K修復版": None,             # stale null
        }
        assert m.reset_stale_tmdb_nulls(cache) is True
        assert cache["プラダを着た悪魔"] and "tmdb:999" in cache  # hits preserved
        assert all(v is not None for v in cache.values())        # nulls gone
        assert json.load(open(m.TMDB_CACHE_META_FILE))["clean_title_version"] == m.CLEAN_TITLE_VERSION
        # idempotent: a second call (version already current) changes nothing
        assert m.reset_stale_tmdb_nulls(cache) is False
    finally:
        m.TMDB_CACHE_FILE, m.TMDB_CACHE_META_FILE = orig_cache, orig_meta


def test_normalize_and_merge_dedupes_cross_source_title_variants():
    # Full-width parens/punctuation normalize cleanly and keep ー (prolonged sound mark).
    assert m._normalize_title_for_match("身土不二（しんどふじ）") == m._normalize_title_for_match("身土不二")
    assert m._normalize_title_for_match("島の光（きぼう）") == m._normalize_title_for_match("島の光")
    assert m._normalize_title_for_match("怪奇蒐集者（コレクター） THE MOVIE") == m._normalize_title_for_match("怪奇蒐集者 THE MOVIE")
    assert m._normalize_title_for_match("こちら55号応答せよ! 危機百発") == m._normalize_title_for_match("こちら55(ゴーゴー)号応答せよ！危機百発")
    assert "ー" in m._normalize_title_for_match("仮面ライダーカブト 20th 天を継ぐもの")

    eiga = [
        {"cinema_name": "kino cinéma新宿", "date_text": "2026-12-10", "showtime": "18:15", "movie_title": "アメリ", "detail_page_url": "https://eiga.com/movie/1254/"},
        {"cinema_name": "kino cinéma立川髙島屋S.C.館", "date_text": "2026-12-10", "showtime": "17:20", "movie_title": "仮面ライダーカブト 20th 天を継ぐもの", "detail_page_url": "https://eiga.com/movie/105953/"},
        {"cinema_name": "Cinema Neko (シネマネコ)", "date_text": "2026-12-11", "showtime": "11:50", "movie_title": "身土不二（しんどふじ）", "detail_page_url": "https://eiga.com/movie/106046/"},
        {"cinema_name": "K2 Cinema", "date_text": "2026-12-10", "showtime": "20:15", "movie_title": "鯛と雨とゆきおんな", "detail_page_url": "https://eiga.com/movie/106890/"},
        {"cinema_name": "ヒューマントラストシネマ渋谷", "date_text": "2026-12-10", "showtime": "17:25", "movie_title": "タコピーの原罪\u3000ありがとう、また明日", "detail_page_url": "https://eiga.com/movie/106246/"},
        {"cinema_name": "kino cinéma立川髙島屋S.C.館", "date_text": "2026-12-10", "showtime": "18:45", "movie_title": "ピリオン", "detail_page_url": "https://eiga.com/movie/1/"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-10", "showtime": "14:00", "movie_title": "ゴッドファーザー", "detail_page_url": "https://eiga.com/movie/2/"},
    ]
    legacy = [
        {"cinema_name": "kino cinéma新宿", "date_text": "2026-12-10", "showtime": "18:15", "movie_title": "アメリ テ\u3099シ\u3099タルリマスター版", "purchase_url": "https://app.eigaland.com/booking?id=1"},
        {"cinema_name": "kino cinéma立川髙島屋S.C.館", "date_text": "2026-12-10", "showtime": "17:20", "movie_title": "Vシネクスト「仮面ライダーカブト20th 天を継ぐもの」", "purchase_url": "https://app.eigaland.com/booking?id=2"},
        {"cinema_name": "Cinema Neko (シネマネコ)", "date_text": "2026-12-11", "showtime": "11:50", "movie_title": "身土不二", "detail_page_url": "https://cinema-neko.com/movie_detail.php?id=1"},
        {"cinema_name": "K2 Cinema", "date_text": "2026-12-10", "showtime": "20:15", "movie_title": "鯛と雨とゆきおんなTRIPLEXプロジェクト", "purchase_url": "https://reel.lumiere.theater/bo_seats?id=1"},
        {"cinema_name": "ヒューマントラストシネマ渋谷", "date_text": "2026-12-10", "showtime": "17:25", "movie_title": "タコピーの原罪", "purchase_url": "https://ttcg-shibuya.cineticket.jp/1"},
        {"cinema_name": "kino cinéma立川髙島屋S.C.館", "date_text": "2026-12-10", "showtime": "18:45", "movie_title": "HOLE／ホール 呼び戻したら、戻れない", "purchase_url": "https://app.eigaland.com/booking?id=3"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-10", "showtime": "14:00", "movie_title": "ゴッドファーザー PART II", "purchase_url": "https://cinema.example/p2"},
    ]

    merged = m._merge_eiga_with_legacy(eiga, legacy)
    # 5 cross-source variants merge cleanly; 2 unrelated / sequel rows remain separate -> 7 + 2 = 9.
    assert len(merged) == 9
    by_cinema_time = {(r["cinema_name"], r["showtime"]): [] for r in merged}
    for r in merged:
        by_cinema_time[(r["cinema_name"], r["showtime"])].append(r)
    assert len(by_cinema_time[("kino cinéma新宿", "18:15")]) == 1
    assert by_cinema_time[("kino cinéma新宿", "18:15")][0]["purchase_url"] == "https://app.eigaland.com/booking?id=1"
    assert len(by_cinema_time[("kino cinéma立川髙島屋S.C.館", "17:20")]) == 1
    assert len(by_cinema_time[("Cinema Neko (シネマネコ)", "11:50")]) == 1
    assert len(by_cinema_time[("K2 Cinema", "20:15")]) == 1
    assert by_cinema_time[("K2 Cinema", "20:15")][0]["purchase_url"] == "https://reel.lumiere.theater/bo_seats?id=1"
    assert len(by_cinema_time[("ヒューマントラストシネマ渋谷", "17:25")]) == 1
    assert by_cinema_time[("ヒューマントラストシネマ渋谷", "17:25")][0]["purchase_url"] == "https://ttcg-shibuya.cineticket.jp/1"
    assert len(by_cinema_time[("kino cinéma立川髙島屋S.C.館", "18:45")]) == 2
    assert len(by_cinema_time[("テスト映画館", "14:00")]) == 2


def test_normalize_and_merge_dedupes_dec12_variant_duplicates():
    # Wave dash U+301C (〜) and ASCII angle brackets (<...>, produced by NFKC of ＜…＞)
    # must normalize cleanly for cross-source matching.
    assert m._normalize_title_for_match("バクラウ〜") == "バクラウ"
    assert m._normalize_title_for_match("ジーコ〜") == "ジーコ"
    assert m._normalize_title_for_match("祖父 ＜島んちゅぬ映画祭＞") == "祖父"
    assert m._normalize_title_for_match("南極料理人 ４Kリマスター") == "南極料理人"
    assert m._normalize_title_for_match("雷電／【同時併映】『Ovis Aries』（邦題『羊』）") == "雷電"

    eiga = [
        {"cinema_name": "ヒューマントラストシネマ有楽町", "date_text": "2026-12-14", "showtime": "13:50", "movie_title": "南極料理人", "detail_page_url": "https://eiga.com/movie/54331/"},
        {"cinema_name": "シネマリス", "date_text": "2026-12-11", "showtime": "16:30", "movie_title": "祖父", "detail_page_url": "https://eiga.com/movie/107530/"},
        {"cinema_name": "アップリンク吉祥寺", "date_text": "2026-12-12", "showtime": "18:00", "movie_title": "雷電", "detail_page_url": "https://eiga.com/movie/106839/"},
        {"cinema_name": "ユーロスペース", "date_text": "2026-12-13", "showtime": "14:20", "movie_title": "ジーコ\u3000キンチーノの侍", "detail_page_url": "https://eiga.com/movie/106498/"},
        {"cinema_name": "ユーロスペース", "date_text": "2026-12-17", "showtime": "15:30", "movie_title": "ジーコ\u3000キンチーノの侍", "detail_page_url": "https://eiga.com/movie/106498/"},
        {"cinema_name": "ユーロスペース", "date_text": "2026-12-15", "showtime": "19:20", "movie_title": "バクラウ\u3000地図から消された村", "detail_page_url": "https://eiga.com/movie/91141/"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-15", "showtime": "10:00", "movie_title": "愛 その後", "detail_page_url": "https://eiga.com/movie/999/"},
    ]
    legacy = [
        {"cinema_name": "ヒューマントラストシネマ有楽町", "date_text": "2026-12-14", "showtime": "13:50", "movie_title": "南極料理人 ４Kリマスター", "screen_name": "シアター2", "detail_page_url": "https://ttcg.jp/human_yurakucho/movie/1347900.html"},
        {"cinema_name": "シネマリス", "date_text": "2026-12-11", "showtime": "16:30", "movie_title": "祖父 ＜島んちゅぬ映画祭＞", "detail_page_url": "https://cinemalice.theater/schedules"},
        {"cinema_name": "アップリンク吉祥寺", "date_text": "2026-12-12", "showtime": "18:00", "movie_title": "雷電／【同時併映】『Ovis Aries』（邦題『羊』）", "purchase_url": "https://uplinkkichijoji.sboticket.net/reserve?schedule=17052"},
        {"cinema_name": "ユーロスペース", "date_text": "2026-12-13", "showtime": "14:20", "movie_title": "ジーコ〜", "detail_page_url": "http://www.eurospace.co.jp/works/detail.php?w_id=001033"},
        {"cinema_name": "ユーロスペース", "date_text": "2026-12-17", "showtime": "15:30", "movie_title": "ジーコ", "detail_page_url": "http://www.eurospace.co.jp/works/detail.php?w_id=001033"},
        {"cinema_name": "ユーロスペース", "date_text": "2026-12-15", "showtime": "19:20", "movie_title": "バクラウ〜", "detail_page_url": "http://www.eurospace.co.jp/works/detail.php?w_id=001033"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-15", "showtime": "10:00", "movie_title": "愛", "detail_page_url": "https://example.test/ai"},
    ]

    merged = m._merge_eiga_with_legacy(eiga, legacy)
    # 6 cross-source duplicates merge cleanly; 1-char "愛" vs "愛 その後" stays separate -> 7 + 1 = 8.
    assert len(merged) == 8
    by_slot = {}
    for r in merged:
        by_slot.setdefault((r["cinema_name"], r["date_text"], r["showtime"]), []).append(r)
    assert len(by_slot[("ヒューマントラストシネマ有楽町", "2026-12-14", "13:50")]) == 1
    assert by_slot[("ヒューマントラストシネマ有楽町", "2026-12-14", "13:50")][0]["screen_name"] == "シアター2"
    assert len(by_slot[("シネマリス", "2026-12-11", "16:30")]) == 1
    assert len(by_slot[("アップリンク吉祥寺", "2026-12-12", "18:00")]) == 1
    assert by_slot[("アップリンク吉祥寺", "2026-12-12", "18:00")][0]["purchase_url"] == "https://uplinkkichijoji.sboticket.net/reserve?schedule=17052"
    assert len(by_slot[("ユーロスペース", "2026-12-13", "14:20")]) == 1
    assert len(by_slot[("ユーロスペース", "2026-12-17", "15:30")]) == 1
    assert len(by_slot[("ユーロスペース", "2026-12-15", "19:20")]) == 1
    assert len(by_slot[("テスト映画館", "2026-12-15", "10:00")]) == 2


def test_normalize_and_merge_dedupes_organizer_and_leading_prefix_variants():
    assert m._normalize_title_for_match("白痴デジタルリマスター版【主催:神奈川独立映画館】") == "白痴"

    eiga = [
        {"cinema_name": "横浜シネマ・ジャック＆ベティ", "date_text": "2026-12-20", "showtime": "13:00", "movie_title": "白痴", "detail_page_url": "https://eiga.com/movie/75783/"},
        {"cinema_name": "シネマヴェーラ渋谷", "date_text": "2026-12-21", "showtime": "13:10", "movie_title": "青い指紋", "detail_page_url": "https://eiga.com/movie/71163/"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-21", "showtime": "14:00", "movie_title": "必殺仕掛人", "detail_page_url": "https://eiga.com/movie/101/"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-21", "showtime": "16:00", "movie_title": "ウルトラマン", "detail_page_url": "https://eiga.com/movie/102/"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-21", "showtime": "18:00", "movie_title": "ホーム", "detail_page_url": "https://eiga.com/movie/103/"},
    ]
    legacy = [
        {
            "cinema_name": "横浜シネマ・ジャック＆ベティ",
            "date_text": "2026-12-20",
            "showtime": "13:00",
            "movie_title": "白痴デジタルリマスター版【主催:神奈川独立映画館】",
            "detail_page_url": "https://www.jackandbetty.net/cinema/detail/41043/",
            "purchase_url": "https://schedule.eigaland.com/schedule?webKey=f005657d",
        },
        {
            "cinema_name": "シネマヴェーラ渋谷",
            "date_text": "2026-12-21",
            "showtime": "13:10",
            "movie_title": "犯罪ドキューメタリー映画 青い指紋",
            "detail_page_url": "http://www.cinemavera.com/schedule.html",
        },
        # Sequel prefixes and short (<4 char) suffixes must stay separate.
        {"cinema_name": "テスト映画館", "date_text": "2026-12-21", "showtime": "14:00", "movie_title": "続・必殺仕掛人", "detail_page_url": "https://example.test/s1"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-21", "showtime": "16:00", "movie_title": "シン・ウルトラマン", "detail_page_url": "https://example.test/s2"},
        {"cinema_name": "テスト映画館", "date_text": "2026-12-21", "showtime": "18:00", "movie_title": "スパイダーマン ノー・ウェイ・ホーム", "detail_page_url": "https://example.test/s3"},
    ]

    merged = m._merge_eiga_with_legacy(eiga, legacy)
    # 2 cross-source variants merge cleanly; 3 sequel/short-suffix rows stay separate -> 5 + 3 = 8.
    assert len(merged) == 8
    by_slot = {}
    for r in merged:
        by_slot.setdefault((r["cinema_name"], r["date_text"], r["showtime"]), []).append(r)
    assert len(by_slot[("横浜シネマ・ジャック＆ベティ", "2026-12-20", "13:00")]) == 1
    assert by_slot[("横浜シネマ・ジャック＆ベティ", "2026-12-20", "13:00")][0]["purchase_url"] == "https://schedule.eigaland.com/schedule?webKey=f005657d"
    assert len(by_slot[("シネマヴェーラ渋谷", "2026-12-21", "13:10")]) == 1
    assert len(by_slot[("テスト映画館", "2026-12-21", "14:00")]) == 2
    assert len(by_slot[("テスト映画館", "2026-12-21", "16:00")]) == 2
    assert len(by_slot[("テスト映画館", "2026-12-21", "18:00")]) == 2


def test_normalize_and_merge_dedupes_unbracketed_event_screening_variants():
    assert m._normalize_title_for_match("ヘヴィ･トリップ 応援上映！") == "ヘヴィ トリップ"
    assert m._normalize_title_for_match("極悪レミー 1日限定上映") == "極悪レミー"

    eiga = [
        {
            "cinema_name": "シネマート新宿",
            "date_text": "2026-12-27",
            "showtime": "16:15",
            "movie_title": "ヘヴィ・トリップ\u3000俺たち崖っぷち北欧メタル！",
            "detail_page_url": "https://eiga.com/movie/89997/",
        },
        {
            "cinema_name": "シネマート新宿",
            "date_text": "2026-12-28",
            "showtime": "20:50",
            "movie_title": "極悪レミー",
            "detail_page_url": "https://eiga.com/movie/55590/",
        },
        {
            "cinema_name": "テスト映画館",
            "date_text": "2026-12-27",
            "showtime": "19:00",
            "movie_title": "ヘヴィ・トリップ",
            "detail_page_url": "https://eiga.com/movie/89997/",
        },
    ]
    legacy = [
        {
            "cinema_name": "シネマート新宿",
            "date_text": "2026-12-27",
            "showtime": "16:15",
            "movie_title": "ヘヴィ･トリップ 応援上映！",
            "screen_name": "スクリーン1",
            "cinema_site_url": "https://www.cinemart.co.jp/theater/shinjuku/",
            "detail_page_url": "https://www.cinemart.co.jp/theater/shinjuku/movie/002221.html",
        },
        {
            "cinema_name": "シネマート新宿",
            "date_text": "2026-12-28",
            "showtime": "20:50",
            "movie_title": "極悪レミー 1日限定上映",
            "screen_name": "スクリーン2",
            "cinema_site_url": "https://www.cinemart.co.jp/theater/shinjuku/",
        },
        # Sequel must stay separate.
        {
            "cinema_name": "テスト映画館",
            "date_text": "2026-12-27",
            "showtime": "19:00",
            "movie_title": "ヘヴィ・トリップ2 応援上映！",
            "cinema_site_url": "https://example.test/",
        },
    ]

    merged = m._merge_eiga_with_legacy(eiga, legacy)
    assert len(merged) == 4
    by_slot = {}
    for r in merged:
        by_slot.setdefault((r["cinema_name"], r["date_text"], r["showtime"]), []).append(r)
    heavy = by_slot[("シネマート新宿", "2026-12-27", "16:15")]
    assert len(heavy) == 1
    assert heavy[0]["screen_name"] == "スクリーン1"
    assert heavy[0]["cinema_site_url"] == "https://www.cinemart.co.jp/theater/shinjuku/"
    lemmy = by_slot[("シネマート新宿", "2026-12-28", "20:50")]
    assert len(lemmy) == 1
    assert lemmy[0]["screen_name"] == "スクリーン2"
    assert len(by_slot[("テスト映画館", "2026-12-27", "19:00")]) == 2


def test_mid_title_series_bracket_does_not_block_cross_source_dedupe():
    # Removing 【第1部】 must leave a word boundary, not glue the series label to the title.
    assert m._normalize_title_for_match(
        "劇場シリーズ【第1部】メイドインアビス 目覚める神秘"
    ) == "劇場シリーズ メイドインアビス 目覚める神秘"

    neko = "Cinema Neko (シネマネコ)"
    slot = {"cinema_name": neko, "date_text": "2027-01-03", "showtime": "14:35"}
    official = {
        **slot,
        "movie_title": "劇場シリーズ【第1部】メイドインアビス 目覚める神秘",
        "cinema_site_url": "https://cinema-neko.com/",
        "detail_page_url": "https://cinema-neko.com/movie_detail.php?id=1",
    }
    eiga = [{**slot, "movie_title": "メイドインアビス\u3000目覚める神秘", "detail_page_url": "https://eiga.com/movie/104435/"}]
    merged = m._merge_eiga_with_legacy(eiga, [official])
    assert len(merged) == 1
    assert merged[0]["movie_title"] == "メイドインアビス\u3000目覚める神秘"
    assert merged[0]["cinema_site_url"] == "https://cinema-neko.com/"

    # A different film, or the same film at another time, stays separate.
    other = [
        {**official, "movie_title": "劇場シリーズ【第1部】別の映画"},
        {**official, "showtime": "17:00"},
    ]
    assert len(m._merge_eiga_with_legacy(eiga, other)) == 3


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {exc!r}")
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)
