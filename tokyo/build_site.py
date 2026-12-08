#!/usr/bin/env python3
"""Build the static cinematokyo.com site from the enriched showtimes feed.

Reads the canonical, enriched ``tokyo/data/showtimes.json`` (the flat list produced
by ``main_scraper.py``) and emits a fully static, crawlable site:

  out/
    index.html              # the existing SPA, with a pre-rendered SEO block + JSON-LD
    cinema/<slug>/index.html# one page per cinema  (MovieTheater + ScreeningEvent schema)
    film/<slug>/index.html  # one page per film    (Movie + ScreeningEvent schema)
    data/showtimes.json     # copy of the full feed (SPA fallback)
    data/showtimes_slim.json# regenerated slim feed the SPA consumes
    data/film_catalog.json  # film metadata and stable URLs for the next build
    sitemap.xml             # index + every cinema + every film page
    robots.txt
    CNAME

The slim feed is regenerated to stay byte-compatible with what the SPA expects:
``inflateSlim`` merges ``films[showing.f]`` with each showing, so the film key is
``t<tmdb_id>`` (or ``n<movie_title>`` when there is no TMDB id) and showings carry
the fields that differ from the shared film record.

Stdlib only — no third-party deps, so it runs unchanged in CI.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path

from build_slim_showtimes import FILM_FIELDS, build_slim
from listing_identity import canonicalize_listings, film_identity_key
from publication_health import load_status
from audit_showtimes import CINEMA_SITE_FALLBACKS, is_blocked_detail_url

try:
    from zoneinfo import ZoneInfo
    JST = ZoneInfo("Asia/Tokyo")
except Exception:  # pragma: no cover - zoneinfo always present on 3.9+
    JST = dt.timezone(dt.timedelta(hours=9))

TMDB_IMG = "https://image.tmdb.org/t/p"

# Extra field aggregated only for the rich static pages (not part of slim).
PAGE_FILM_FIELDS = (*FILM_FIELDS, "country")
FILM_CATALOG_FIELDS = (
    "movie_title", "movie_title_jp", "movie_title_en", "movie_title_original",
    "director", "director_en", "year", "runtime", "runtime_min", "genres", "genres_en",
    "tmdb_poster_path", "image_url", "synopsis", "synopsis_en", "tmdb_overview_en",
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def jst_today() -> str:
    return dt.datetime.now(JST).strftime("%Y-%m-%d")


def first_nonempty(values):
    for v in values:
        if v not in (None, "", [], {}):
            return v
    return None


_slug_re = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    if not text:
        return ""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return _slug_re.sub("-", ascii_text.lower()).strip("-")


def short_hash(text: str, n: int = 8) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def unique(slug: str, taken: set, fallback: str) -> str:
    slug = slug or fallback
    base = slug
    i = 2
    while slug in taken:
        slug = f"{base}-{i}"
        i += 1
    taken.add(slug)
    return slug


# Curated romaji slugs for the ~56 venues (most are Japanese-only names with no Latin
# text to slugify). Romaji sourced from the tokyo/cinema_modules/ filenames. Any cinema
# not listed here falls back to the Latin-portion slug, then a hash — so new venues
# still get a working (if uglier) URL until added here.
CINEMA_SLUG_MAP = {
    "Bunkamura ル・シネマ 渋谷宮下": "bunkamura",
    "CINEMA AMIGO": "cinema-amigo",
    "CINEMA Chupki TABATA": "cinema-chupki-tabata",
    "Cinema Neko (シネマネコ)": "cinema-neko",
    "K's Cinema (ケイズシネマ)": "ks-cinema",
    "K2 Cinema": "k2-cinema",
    "Kadokawa Cinema Yurakucho (角川シネマ有楽町)": "kadokawa-cinema-yurakucho",
    "Morc阿佐ヶ谷": "morc-asagaya",
    "Stranger (ストレンジャー)": "stranger",
    "YEBISU GARDEN CINEMA": "yebisu-garden-cinema",
    "kino cinéma新宿": "kino-cinema-shinjuku",
    "kino cinéma横浜みなとみらい": "kino-cinema-yokohama-minatomirai",
    "kino cinéma立川髙島屋S.C.館": "kino-cinema-tachikawa",
    "あつぎのえいがかんkiki": "atsugi-no-eigakan-kiki",
    "アテネ・フランセ文化センター": "athenee-francais",
    "アップリンク吉祥寺": "uplink-kichijoji",
    "アンスティチュ・フランセ東京": "institut-francais-tokyo",
    "キネカ大森": "cineka-omori",
    "キネマ旬報シアター": "kinema-junpo-theater",
    "シアターギルド代官山": "theater-guild-daikanyama",
    "シアター・イメージフォーラム": "theatre-image-forum",
    "シネクイント": "cine-quinto",
    "シネコヤ": "cinekoya",
    "シネスイッチ銀座": "cine-switch-ginza",
    "シネマシティ": "cinema-city",
    "シネマブルースタジオ": "cinema-blue-studio",
    "シネマリス": "cinemaris",
    "シネマヴェーラ渋谷": "cinema-vera-shibuya",
    "シネマ・ノヴェチェント": "cinema-novecento",
    "シネマート新宿": "cinemart-shinjuku",
    "テアトル新宿": "theatre-shinjuku",
    "ヒューマントラストシネマ有楽町": "human-trust-cinema-yurakucho",
    "ヒューマントラストシネマ渋谷": "human-trust-cinema-shibuya",
    "ホワイト シネクイント": "white-cine-quinto",
    "ポレポレ東中野": "pole-pole-higashi-nakano",
    "ユーロスペース": "eurospace",
    "ラピュタ阿佐ヶ谷": "laputa-asagaya",
    "下北沢トリウッド": "shimokitazawa-tollywood",
    "下高井戸シネマ": "shimotakaido-cinema",
    "千葉劇場": "chiba-gekijo",
    "吉祥寺オデヲン": "kichijoji-odeon",
    "国立映画アーカイブ": "national-film-archive",
    "小田原シネマ館": "odawara-cinema",
    "川崎市アートセンター アルテリオ映像館": "kawasaki-art-center",
    "川越スカラ座": "kawagoe-scalaza",
    "新宿武蔵野館": "shinjuku-musashinokan",
    "新文芸坐": "shin-bungeiza",
    "早稲田松竹": "waseda-shochiku",
    "東京都写真美術館": "tokyo-photographic-art-museum",
    "東劇": "togeki",
    "横浜シネマリン": "yokohama-cinemarine",
    "横浜シネマ・ジャック＆ベティ": "yokohama-cinema-jack-and-betty",
    "池袋シネマ・ロサ": "ikebukuro-cinema-rosa",
    "深谷シネマ": "fukaya-cinema",
    "目黒シネマ": "meguro-cinema",
    "神保町シアター": "jinbocho-theater",
    "角川シネマ有楽町": "kadokawa-cinema-yurakucho",
    "高円寺シアターバッカス": "koenji-theater-bacchus",
}


def cinema_slug(name: str) -> str:
    """Curated romaji slug; else the Latin portion of "K's Cinema (ケイズシネマ)"."""
    if name in CINEMA_SLUG_MAP:
        return CINEMA_SLUG_MAP[name]
    latin = re.split(r"[（(]", name, maxsplit=1)[0]
    return slugify(latin) or slugify(name)


def film_slug(fid: str, film: dict) -> str:
    title = first_nonempty([
        film.get("movie_title_en"), film.get("movie_title_original"),
        film.get("movie_title"),
    ]) or ""
    base = slugify(title)
    if fid.startswith("t"):
        tmdb = fid[1:]
        return f"{tmdb}-{base}".rstrip("-")
    legacy_fid = "n" + str(
        film.get("movie_title") or film.get("movie_title_jp") or ""
    ).strip()
    return f"{base}-{short_hash(legacy_fid)}".lstrip("-") \
        if base else f"film-{short_hash(legacy_fid)}"


def load_film_catalog(seed: Path | None, previous: Path | None) -> dict:
    catalog = json.loads(seed.read_text(encoding="utf-8")) if seed is not None else {}
    if previous is not None and previous.exists():
        catalog.update(json.loads(previous.read_text(encoding="utf-8")))
    slugs = [entry["slug"] for entry in catalog.values()]
    if len(slugs) != len(set(slugs)) or any(
        not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) for slug in slugs
    ):
        raise ValueError("Film catalog contains duplicate or invalid URL slugs")
    return catalog


def iso_start(date_text: str, showtime: str) -> str | None:
    if not date_text:
        return None
    t = (showtime or "").strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", t):
        h, m = t.split(":")
        return f"{date_text}T{int(h):02d}:{m}:00+09:00"
    return f"{date_text}T00:00:00+09:00"


def e(text) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def clip_description(text: str, limit: int = 160) -> str:
    compact = re.sub(r"\s+", " ", str(text or "")).strip()
    return compact if len(compact) <= limit else compact[:limit - 1].rstrip() + "…"


def poster_url(path: str | None, size: str = "w342") -> str | None:
    return f"{TMDB_IMG}/{size}{path}" if path else None


def jsonld(obj) -> str:
    return ('<script type="application/ld+json">'
            + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
            + "</script>")


# --------------------------------------------------------------------------- #
# Aggregation
# --------------------------------------------------------------------------- #
def aggregate(showings: list[dict]):
    """Return (films, cinemas) keyed structures from the flat showings list."""
    films: dict[str, dict] = {}
    film_recs: dict[str, list] = defaultdict(list)
    cinemas: dict[str, dict] = {}

    for rec in canonicalize_listings(showings):
        fid = film_identity_key(rec)
        film_recs[fid].append(rec)
        cname = (rec.get("cinema_name") or "").strip()
        if not cname:
            continue
        cin = cinemas.setdefault(cname, {"name": cname, "showings": [], "meta": {}})
        cin["showings"].append({
            "f": fid,
            "date_text": rec.get("date_text", ""),
            "showtime": rec.get("showtime", ""),
            **showtime_link_fields(rec),
        })
        for key in ("cinema_address", "cinema_site_url"):
            if not cin["meta"].get(key) and rec.get(key):
                cin["meta"][key] = rec[key]

    for fid, recs in film_recs.items():
        film = {k: first_nonempty([r.get(k) for r in recs]) for k in PAGE_FILM_FIELDS}
        film["_showings"] = [{
            "cinema_name": (r.get("cinema_name") or "").strip(),
            "date_text": r.get("date_text", ""),
            "showtime": r.get("showtime", ""),
            **showtime_link_fields(r),
        } for r in recs]
        films[fid] = film

    return films, cinemas


def showtime_url(row):
    detail = row.get("detail_page_url") or ""
    candidates = (row.get("booking_url"), row.get("purchase_url"),
                  detail if not is_blocked_detail_url(row) else "",
                  row.get("cinema_site_url"),
                  CINEMA_SITE_FALLBACKS.get(row.get("cinema_name")),
                  row.get("official_site"), detail)
    return next((str(url) for url in candidates
                 if str(url or "").startswith(("https://", "http://"))), "")


def showtime_link_fields(row):
    target = showtime_url(row)
    return {
        "booking_url": target,
        "is_booking_link": bool(target and target in (row.get("booking_url"), row.get("purchase_url"))),
    }


def booking_click_attribute(showing):
    return ' data-booking-click' if showing.get("is_booking_link") else ''


def with_publication_details(page, template, status):
    # Reuse the template's existing beacon and token, including on search landing pages.
    beacon = re.search(r'<script[^>]+src="https://static\.cloudflareinsights\.com/beacon\.min\.js"[^>]*></script>', template)
    page = page.replace("</head>", beacon.group(0) + "\n</head>", 1) \
        if beacon and "static.cloudflareinsights.com/beacon.min.js" not in page else page
    try:
        collected = dt.datetime.fromisoformat(status["scraped_at"].replace("Z", "+00:00"))
        if collected.tzinfo is None:
            raise ValueError("Collection time needs a timezone")
        label = collected.astimezone(JST).strftime("%Y-%m-%d %H:%M JST")
        notice = f'最終取得 / Listings collected: <time datetime="{e(status["scraped_at"])}">{label}</time>'
    except (KeyError, ValueError, TypeError):
        notice = "最終取得日時を確認できません / Collection time unavailable"
    return page.replace('<div class="wrap">', '<div class="wrap">\n<p class="meta">' + notice + '</p>', 1)


# --------------------------------------------------------------------------- #
# Page rendering
# --------------------------------------------------------------------------- #
PAGE_CSS = """
:root{--bg:#f5f3ef;--ink:#1a1a1a;--muted:#6b6660;--line:#e0dcd4;--accent:#b3331f}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
 font-family:'Space Grotesk',system-ui,-apple-system,'Hiragino Kaku Gothic ProN',sans-serif;
 line-height:1.5}
a{color:inherit}
.wrap{max-width:860px;margin:0 auto;padding:24px 20px 64px}
.crumb{font-size:.85rem;color:var(--muted);margin-bottom:20px}
.crumb a{text-decoration:none;border-bottom:1px solid var(--line)}
h1{font-size:1.7rem;line-height:1.2;margin:0 0 4px}
.sub{color:var(--muted);font-size:1.05rem;margin:0 0 16px}
.meta{font-size:.9rem;color:var(--muted);margin:0 0 20px}
.hero{display:flex;gap:20px;flex-wrap:wrap;margin-bottom:24px}
.hero img{width:200px;height:auto;aspect-ratio:2/3;object-fit:cover;border-radius:8px;background:var(--line)}
.hero .info{flex:1;min-width:240px}
.synopsis{margin:16px 0;max-width:62ch}
.synopsis.en{color:var(--muted)}
h2{font-size:1.1rem;border-top:1px solid var(--line);padding-top:18px;margin:28px 0 12px}
.group{margin-bottom:16px}
.group h3{font-size:.95rem;margin:0 0 6px}
.group h3 a{text-decoration:none;border-bottom:1px solid var(--line)}
.times{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}
.times li{background:#fff;border:1px solid var(--line);border-radius:6px;
 padding:3px 9px;font-size:.9rem}
.btn{display:inline-block;margin-top:6px;font-size:.85rem;text-decoration:none;
 border-bottom:1px solid var(--accent);color:var(--accent)}
.foot{margin-top:40px;font-size:.8rem;color:var(--muted);
 border-top:1px solid var(--line);padding-top:16px}
"""


def head(title: str, description: str, canonical: str, base_url: str,
         image: str | None = None, extra_ld: list | None = None) -> str:
    tags = [
        "<!DOCTYPE html>", '<html lang="ja">', "<head>",
        '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        f"<title>{e(title)}</title>",
        f'<meta name="description" content="{e(description)}">',
        f'<link rel="canonical" href="{e(canonical)}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(description)}">',
        f'<meta property="og:url" content="{e(canonical)}">',
        '<meta property="og:locale" content="ja_JP">',
        f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">',
    ]
    if image:
        tags.append(f'<meta property="og:image" content="{e(image)}">')
        tags.append(f'<meta name="twitter:image" content="{e(image)}">')
    tags += [
        '<link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png">',
        '<link rel="preconnect" href="https://fonts.googleapis.com">',
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>',
        '<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&display=swap" rel="stylesheet">',
        f"<style>{PAGE_CSS}</style>",
        '<script defer src="/booking-clicks.js"></script>',
    ]
    if extra_ld:
        graph = [{key: value for key, value in ld.items() if key != "@context"}
                 for ld in extra_ld]
        tags.append(jsonld({"@context": "https://schema.org", "@graph": graph}))
    tags.append("</head>")
    return "\n".join(tags)


def render_film_page(fid, film, slug, base_url, today, *, last_listed=None):
    title_jp = film.get("movie_title_jp") or film.get("movie_title") or "(無題)"
    title_en = film.get("movie_title_en") or film.get("movie_title_original") or ""
    canonical = f"{base_url}/film/{slug}/"
    img = poster_url(film.get("tmdb_poster_path"), "w500") or film.get("image_url")

    upcoming = [s for s in film["_showings"] if s["date_text"] >= today]
    upcoming.sort(key=lambda s: (s["date_text"], s["showtime"]))

    # group by cinema for the human view
    by_cinema = defaultdict(list)
    for s in upcoming:
        by_cinema[s["cinema_name"]].append(s)

    meta_bits = []
    if film.get("year"):
        meta_bits.append(e(film["year"]))
    if film.get("director"):
        meta_bits.append("監督: " + e(film["director"]))
    rt = film.get("runtime") or film.get("runtime_min")
    if rt:
        meta_bits.append(f"{e(rt)}分")
    genres = film.get("genres") or []
    if genres:
        meta_bits.append(e(" / ".join(genres)))

    title_label = f"『{title_jp}』（{title_en}）" if title_en and title_en != title_jp \
        else f"『{title_jp}』"
    if upcoming:
        description = clip_description(
            f"{title_label}の東京での上映時間と上映館。"
            f"{len(by_cinema)}館・{len(upcoming)}回の最新ミニシアター上映スケジュール。"
        )
    else:
        description = clip_description(
            f"{title_label}の作品情報。" + (film.get("synopsis") or "現在掲載中の上映はありません。")
        )

    # JSON-LD: Movie + ScreeningEvents
    movie_ld = {"@context": "https://schema.org", "@type": "Movie",
                "name": title_en or title_jp, "url": canonical}
    if title_en and title_jp != title_en:
        movie_ld["alternateName"] = title_jp
    if img:
        movie_ld["image"] = img
    if film.get("director"):
        movie_ld["director"] = {"@type": "Person",
                                "name": film.get("director_en") or film["director"]}
    if film.get("year"):
        movie_ld["datePublished"] = str(film["year"])
    if film.get("synopsis_en") or film.get("tmdb_overview_en") or film.get("synopsis"):
        movie_ld["description"] = film.get("synopsis_en") or film.get("tmdb_overview_en") or film.get("synopsis")
    if film.get("genres_en") or film.get("genres"):
        movie_ld["genre"] = film.get("genres_en") or film.get("genres")
    events = []
    for s in upcoming:
        start = iso_start(s["date_text"], s["showtime"])
        if not start:
            continue
        events.append({"@context": "https://schema.org", "@type": "ScreeningEvent",
                       "name": f"{title_jp} @ {s['cinema_name']}",
                       "startDate": start,
                       "workPresented": {"@type": "Movie", "name": title_en or title_jp},
                       "location": {"@type": "MovieTheater", "name": s["cinema_name"]}})

    parts = [head(f"{title_jp}｜東京の上映スケジュール - cinematokyo", description,
                  canonical, base_url, image=img, extra_ld=[movie_ld] + events),
             "<body>", '<div class="wrap">',
             f'<div class="crumb"><a href="{base_url}/">← Tokyo Cinema</a></div>',
             '<div class="hero">']
    if img:
        parts.append(f'<img src="{e(img)}" alt="{e(title_jp)} poster" '
                     'width="500" height="750" loading="lazy">')
    parts.append('<div class="info">')
    parts.append(f"<h1>{e(title_jp)}</h1>")
    if title_en and title_en != title_jp:
        parts.append(f'<p class="sub">{e(title_en)}</p>')
    if meta_bits:
        parts.append(f'<p class="meta">{" · ".join(meta_bits)}</p>')
    parts.append("</div></div>")

    if film.get("synopsis"):
        parts.append(f'<p class="synopsis">{e(film["synopsis"])}</p>')
    if film.get("synopsis_en") or film.get("tmdb_overview_en"):
        parts.append(f'<p class="synopsis en">{e(film.get("synopsis_en") or film["tmdb_overview_en"])}</p>')

    parts.append("<h2>上映スケジュール / Showtimes</h2>")
    if not upcoming:
        parts.append("<p>現在掲載中の上映はありません。 / No upcoming screenings listed.</p>")
        if last_listed and last_listed < today:
            parts.append(f'<p>最終掲載上映日 / Last listed screening: <time>{e(last_listed)}</time></p>')
    cinema_slugs = render_film_page.cinema_slugs
    for cname, slist in by_cinema.items():
        cslug = cinema_slugs.get(cname)
        link = f'<a href="{base_url}/cinema/{cslug}/">{e(cname)}</a>' if cslug else e(cname)
        parts.append(f'<div class="group"><h3>{link}</h3><ul class="times">')
        for s in slist:
            label = f'{s["date_text"][5:]} {s["showtime"]}'.strip()
            target = showtime_url(s)
            parts.append(f'<li><a href="{e(target)}" rel="noopener"{booking_click_attribute(s)}>'
                         f'{e(label)}</a></li>'
                         if target else f"<li>{e(label)}</li>")
        parts.append("</ul></div>")

    parts.append('<p class="foot">Source: <a href="' + base_url + '/">cinematokyo.com</a> · '
                 'Tokyo mini-theater &amp; independent cinema showtimes.</p>')
    parts.append("</div></body></html>")
    return "\n".join(parts)


def render_cinema_page(cname, cin, slug, films, film_slugs, base_url, today):
    canonical = f"{base_url}/cinema/{slug}/"
    upcoming = [s for s in cin["showings"] if s["date_text"] >= today]
    upcoming.sort(key=lambda s: (s["date_text"], s["showtime"]))
    by_date = defaultdict(list)
    for s in upcoming:
        by_date[s["date_text"]].append(s)

    n_films = len({s["f"] for s in upcoming})
    description = clip_description(
        f"{cname}の上映時間と上映作品。今後{len(upcoming)}回・{n_films}作品の"
        "最新ミニシアタースケジュール。 Tokyo cinema showtimes."
    )

    site = cin["meta"].get("cinema_site_url") or CINEMA_SITE_FALLBACKS.get(cname)
    theater_ld = {"@context": "https://schema.org", "@type": "MovieTheater",
                  "name": cname, "url": canonical}
    if cin["meta"].get("cinema_address"):
        theater_ld["address"] = cin["meta"]["cinema_address"]
    if site:
        theater_ld["sameAs"] = site
    events = []
    for s in upcoming:
        start = iso_start(s["date_text"], s["showtime"])
        film = films.get(s["f"], {})
        ftitle = film.get("movie_title_jp") or film.get("movie_title") or ""
        if not start or not ftitle:
            continue
        events.append({"@context": "https://schema.org", "@type": "ScreeningEvent",
                       "name": f"{ftitle} @ {cname}", "startDate": start,
                       "workPresented": {"@type": "Movie", "name": ftitle},
                       "location": {"@type": "MovieTheater", "name": cname}})

    parts = [head(f"{cname}｜上映スケジュール - cinematokyo", description, canonical,
                  base_url, extra_ld=[theater_ld] + events),
             "<body>", '<div class="wrap">',
             f'<div class="crumb"><a href="{base_url}/">← Tokyo Cinema</a></div>',
             f"<h1>{e(cname)}</h1>"]
    if cin["meta"].get("cinema_address"):
        parts.append(f'<p class="meta">{e(cin["meta"]["cinema_address"])}</p>')
    if site:
        parts.append(f'<a class="btn" href="{e(site)}" rel="nofollow">公式サイト →</a>')

    parts.append("<h2>上映スケジュール / Showtimes</h2>")
    if not upcoming:
        parts.append("<p>現在予定されている上映はありません。</p>")
    for date_text, slist in by_date.items():
        parts.append(f'<div class="group"><h3>{e(date_text)}</h3><ul class="times">')
        for s in sorted(slist, key=lambda x: x["showtime"]):
            film = films.get(s["f"], {})
            ftitle = film.get("movie_title_jp") or film.get("movie_title") or "?"
            fslug = film_slugs.get(s["f"])
            label = f'{s["showtime"]} {ftitle}'.strip()
            if fslug:
                parts.append(f'<li><a href="{base_url}/film/{fslug}/" '
                             f'style="text-decoration:none">{e(label)}</a></li>')
            else:
                parts.append(f"<li>{e(label)}</li>")
            target = showtime_url(s)
            if target:
                parts.append(f'<li><a href="{e(target)}" rel="noopener"{booking_click_attribute(s)}>'
                             '公式・予約 / Book</a></li>')
        parts.append("</ul></div>")

    parts.append('<p class="foot">Source: <a href="' + base_url + '/">cinematokyo.com</a></p>')
    parts.append("</div></body></html>")
    return "\n".join(parts)


def next_weekend_dates(today: str) -> set[str]:
    current = dt.date.fromisoformat(today)
    saturday = current - dt.timedelta(days=1) if current.weekday() == 6 else \
        current + dt.timedelta(days=(5 - current.weekday()) % 7)
    return {
        day.isoformat()
        for day in (saturday, saturday + dt.timedelta(days=1))
        if day >= current
    }


def is_evening_showtime(showtime: str) -> bool:
    match = re.fullmatch(r"(\d{2}):(\d{2})", str(showtime or ""))
    return bool(match and int(match.group(1)) >= 18)


def guide_refresh_script(slug, film_slugs, cinema_slugs):
    config = json.dumps({"intent": slug, "films": film_slugs, "cinemas": cinema_slugs},
                        ensure_ascii=False).replace("<", "\\u003c")
    return r'''<script>
(() => {
    const config = __CONFIG__;
    const guideDateText = (now = new Date()) => new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit"
    }).format(now);
    const selectGuideShowings = (rows, today, intent) => {
        const day = new Date(today + "T00:00:00Z").getUTCDay();
        const saturday = new Date(today + "T00:00:00Z");
        saturday.setUTCDate(saturday.getUTCDate() + (day === 0 ? -1 : (6 - day + 7) % 7));
        const sunday = new Date(saturday);
        sunday.setUTCDate(sunday.getUTCDate() + 1);
        const weekend = [saturday, sunday].map(date => date.toISOString().slice(0, 10));
        return rows.filter(row => intent === "weekend"
            ? row.date_text >= today && weekend.includes(row.date_text)
            : row.date_text === today && (intent !== "tonight" || /^(?:18|19|2[0-9]):[0-5][0-9]$/.test(row.showtime)));
    };
    const renderGuide = (rows, today) => {
        const results = document.getElementById("schedule-results");
        results.replaceChildren();
        results.dataset.date = today;
        const groups = new Map();
        const link = (label, path) => {
            const node = document.createElement(path ? "a" : "span");
            node.textContent = label;
            path && node.setAttribute("href", path);
            return node;
        };
        rows.slice().sort((a, b) => (a.date_text + a.showtime + a.cinema_name)
            .localeCompare(b.date_text + b.showtime + b.cinema_name)).forEach(row => {
            const group = groups.get(row.date_text) || document.createElement("ul");
            !groups.has(row.date_text) && (() => {
                const heading = document.createElement("h3");
                heading.textContent = row.date_text;
                group.className = "times";
                results.append(heading, group);
                groups.set(row.date_text, group);
            })();
            const item = document.createElement("li");
            const filmPath = config.films[row.f];
            const cinemaPath = config.cinemas[row.cinema_name];
            item.append(row.showtime + " ",
                link(row.movie_title_jp || row.movie_title || "?", filmPath && "/film/" + filmPath + "/"),
                " — ", link(row.cinema_name, cinemaPath && "/cinema/" + cinemaPath + "/"));
            group.appendChild(item);
        });
        !rows.length && (results.textContent = today + " — No listed screenings / 上映情報はありません。");
    };
    const refreshGuide = () => {
        const results = document.getElementById("schedule-results");
        results.textContent = "Loading current listings / 最新の上映情報を読み込み中…";
        return fetch("/data/showtimes_slim.json", { cache: "no-cache" })
            .then(response => response.ok ? response.json() : Promise.reject(new Error("Listings unavailable")))
            .then(payload => {
                const today = guideDateText();
                const rows = payload.showings.map(row => ({ ...payload.films[row.f], ...row }));
                renderGuide(selectGuideShowings(rows, today, config.intent), today);
                const notice = document.querySelector(".meta");
                const collected = new Date(payload.scrape_status?.scraped_at || "");
                notice && (notice.textContent = Number.isNaN(collected.getTime())
                    ? "Collection time unavailable"
                    : "Listings collected: " + collected.toLocaleString("en-GB", { timeZone: "Asia/Tokyo" }) + " JST");
            })
            .catch(() => { results.textContent = "Current listings could not be loaded. Please check the cinema website / 最新の上映情報を取得できません。映画館の公式サイトをご確認ください。"; });
    };
    refreshGuide();
    document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refreshGuide());
    setInterval(() => document.getElementById("schedule-results").dataset.date !== guideDateText() && refreshGuide(), 60000);
})();
</script>'''.replace("__CONFIG__", config)


def render_schedule_page(title, description, slug, showings, films, film_slugs,
                         cinema_slugs, base_url):
    canonical = f"{base_url}/{slug}/"
    by_date = defaultdict(list)
    for showing in sorted(showings, key=lambda item: (
            item["date_text"], item["showtime"], item["cinema_name"])):
        by_date[showing["date_text"]].append(showing)

    parts = [
        head(title, clip_description(description), canonical, base_url),
        "<body>", '<div class="wrap">',
        f'<div class="crumb"><a href="{base_url}/">← Tokyo Cinema</a></div>',
        f"<h1>{e(title.split('｜', 1)[0])}</h1>",
        f'<p class="sub">{e(description)}</p>',
        "<h2>上映スケジュール / Showtimes</h2>",
        '<div id="schedule-results" aria-live="polite">',
    ]
    if not showings:
        parts.append("<p>現在予定されている上映はありません。</p>")
    for date_text, dated_showings in by_date.items():
        parts.append(f'<div class="group"><h3>{e(date_text)}</h3><ul class="times">')
        for showing in dated_showings:
            film = films.get(showing["f"], {})
            film_title = film.get("movie_title_jp") or film.get("movie_title") or "?"
            film_slug_value = film_slugs.get(showing["f"])
            cinema_slug_value = cinema_slugs.get(showing["cinema_name"])
            film_link = (f'<a href="{base_url}/film/{film_slug_value}/">{e(film_title)}</a>'
                         if film_slug_value else e(film_title))
            cinema_link = (f'<a href="{base_url}/cinema/{cinema_slug_value}/">'
                           f'{e(showing["cinema_name"])}</a>'
                           if cinema_slug_value else e(showing["cinema_name"]))
            parts.append(f'<li>{e(showing["showtime"])} {film_link} — {cinema_link}</li>')
        parts.append("</ul></div>")
    parts.append('</div><p class="foot">Schedules are updated daily. Confirm details with the cinema.</p>')
    parts.append(guide_refresh_script(slug, film_slugs, cinema_slugs))
    parts.append("</div></body></html>")
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# Index pre-render (inject into the existing SPA)
# --------------------------------------------------------------------------- #
def build_index(template: Path, films, built_cinemas, built_films,
                base_url, today) -> str:
    """built_cinemas/built_films map name/fid -> slug for pages that actually exist."""
    html_src = template.read_text(encoding="utf-8")

    # Fix asset/data paths for the new repo layout (data/ and /icons/ at root).
    html_src = html_src.replace("tokyo-cinema-scrapers/data/", "data/")
    html_src = html_src.replace("/tokyo-cinema-scrapers/icons/", "/icons/")
    html_src = html_src.replace("tokyo-cinema-scrapers/icons/", "icons/")

    # Crawler-visible fallback that browsers render only without JavaScript.
    rows = []
    rows.append("<p>JavaScript で絞り込み・検索ができます。"
                "以下は全上映の一覧です。</p>")
    rows.append('<h2>Cinemas / 映画館</h2><ul>')
    for cname in sorted(built_cinemas):
        rows.append(f'<li><a href="{base_url}/cinema/{built_cinemas[cname]}/">'
                    f'{e(cname)}</a></li>')
    rows.append("</ul>")
    rows.append('<h2>Films / 作品</h2><ul>')
    for fid in sorted(built_films, key=lambda k: films[k].get("movie_title_jp") or ""):
        title = films[fid].get("movie_title_jp") or films[fid].get("movie_title") or ""
        if title:
            rows.append(f'<li><a href="{base_url}/film/{built_films[fid]}/">'
                        f'{e(title)}</a></li>')
    rows.append("</ul>")
    seo_block = ('<noscript><div id="seo-prerender" data-prerender="1">'
                 + "\n".join(rows) + "</div></noscript>")

    anchor = 'id="film-results-list">'
    if anchor in html_src:
        html_src = html_src.replace(anchor, anchor + seo_block, 1)

    # Richer, bilingual head metadata + WebSite/ItemList JSON-LD.
    new_title = ("東京ミニシアター上映時間 | Tokyo Mini-Theater &amp; "
                 "Independent Cinema Showtimes")
    new_desc = ("東京のミニシアター・名画座・インディペンデント系映画館の上映スケジュールを"
                "毎日更新。A daily-updated bilingual guide to independent and "
                "mini-theater film showtimes across Tokyo.")
    html_src = re.sub(r"<title>.*?</title>", f"<title>{new_title}</title>",
                      html_src, count=1, flags=re.S)
    html_src = re.sub(r'<meta name="description" content=".*?">',
                      f'<meta name="description" content="{new_desc}">',
                      html_src, count=1, flags=re.S)
    html_src = re.sub(r'href="https://www\.leonelki\.com/tokyo-cinemas\.html"',
                      f'href="{base_url}/"', html_src)
    html_src = re.sub(r'content="https://www\.leonelki\.com/tokyo-cinemas\.html"',
                      f'content="{base_url}/"', html_src)

    site_ld = {"@context": "https://schema.org", "@type": "WebSite",
               "name": "Tokyo Cinema — cinematokyo", "url": base_url + "/",
               "inLanguage": ["ja", "en"]}
    cinema_ld = {"@context": "https://schema.org", "@type": "ItemList",
                 "name": "Tokyo independent cinemas",
                 "itemListElement": [
                     {"@type": "ListItem", "position": i + 1,
                      "url": f"{base_url}/cinema/{built_cinemas[c]}/", "name": c}
                     for i, c in enumerate(sorted(built_cinemas))]}
    head_ld = "\n" + jsonld(site_ld) + "\n" + jsonld(cinema_ld) + "\n</head>"
    html_src = html_src.replace("</head>", head_ld, 1)
    return html_src


# --------------------------------------------------------------------------- #
# Sitemap / robots
# --------------------------------------------------------------------------- #
def build_sitemap(base_url, built_cinemas, built_films, built_guides=()):
    """Only list pages that were actually generated (avoids 404s in the sitemap)."""
    urls = [f"{base_url}/"]
    urls += [f"{base_url}/cinema/{s}/" for s in sorted(set(built_cinemas.values()))]
    urls += [f"{base_url}/film/{s}/" for s in sorted(set(built_films.values()))]
    urls += [f"{base_url}/{slug}/" for slug in sorted(set(built_guides))]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        out.append(f"  <url><loc>{e(u)}</loc></url>")
    out.append("</urlset>")
    return "\n".join(out)


def build_robots(base_url):
    return f"User-agent: *\nAllow: /\n\nSitemap: {base_url}/sitemap.xml\n"


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default="tokyo/data/showtimes.json")
    ap.add_argument("--template", default="tokyo/site_template")
    ap.add_argument("--out", default="tokyo/site_build")
    ap.add_argument("--film-catalog-seed", type=Path,
                    help="Film metadata recovered from historical deployments.")
    ap.add_argument("--previous-film-catalog", type=Path,
                    help="Film catalog from the previous deployment, if available.")
    ap.add_argument("--base-url", default="https://cinematokyo.com")
    ap.add_argument("--domain", default="cinematokyo.com")
    ap.add_argument("--today", default=None,
                    help="Override 'today' (YYYY-MM-DD) for testing against fixed data.")
    args = ap.parse_args()

    base_url = args.base_url.rstrip("/")
    data_path = Path(args.data)
    template_dir = Path(args.template)
    template_source = (template_dir / "index.html").read_text(encoding="utf-8")
    scrape_status = load_status(data_path.with_name("scrape_status.json"))
    out = Path(args.out)

    raw_showings = json.loads(data_path.read_text(encoding="utf-8"))
    showings = canonicalize_listings(raw_showings)
    today = args.today or jst_today()
    print(f"Loaded {len(raw_showings)} showings; publishing {len(showings)} canonical rows; "
          f"today (JST) = {today}")

    films, cinemas = aggregate(showings)

    # Stable slug maps.
    cinema_slugs, taken_c = {}, set()
    for cname in sorted(cinemas):
        cinema_slugs[cname] = unique(cinema_slug(cname), taken_c, "cinema")
    film_catalog = load_film_catalog(args.film_catalog_seed, args.previous_film_catalog)
    taken_f = {entry["slug"] for entry in film_catalog.values()}
    active_films = {
        fid: film for fid, film in films.items()
        if any(showing["date_text"] >= today for showing in film["_showings"])
    }
    film_slugs = {}
    for fid in sorted(films):
        film = films[fid]
        previous = film_catalog.get(fid)
        slug = previous["slug"] if previous else unique(film_slug(fid, film), taken_f, "film")
        film_slugs[fid] = slug
        if fid not in active_films:
            continue
        film_catalog[fid] = {
            "slug": slug,
            "film": {field: film[field] for field in FILM_CATALOG_FIELDS if film.get(field)},
            "last_listed": max(showing["date_text"] for showing in film["_showings"]),
        }

    # Reset & prepare output tree.
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    (out / "cinema").mkdir()
    (out / "film").mkdir()

    # Static assets from the template dir.
    for name in ("manifest.webmanifest", "sw.js", "booking-clicks.js"):
        src = template_dir / name
        if src.exists():
            shutil.copy(src, out / name)
    if (template_dir / "icons").exists():
        shutil.copytree(template_dir / "icons", out / "icons")

    # Data feeds.
    (out / "data" / "showtimes.json").write_text(
        json.dumps(showings, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    slim = build_slim(showings, today)
    slim["scrape_status"] = scrape_status
    (out / "data" / "scrape_status.json").write_text(
        json.dumps(scrape_status, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "data" / "showtimes_slim.json").write_text(
        json.dumps(slim, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / "data" / "film_catalog.json").write_text(
        json.dumps(film_catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Slim: {len(slim['films'])} films, {len(slim['showings'])} showings")

    # Keep published film URLs after their screenings end.
    render_film_page.cinema_slugs = cinema_slugs  # share for cross-links
    for fid, entry in film_catalog.items():
        slug = entry["slug"]
        film = active_films.get(fid, {**entry["film"], "_showings": []})
        page = render_film_page(fid, film, slug, base_url, today, last_listed=entry["last_listed"])
        d = out / "film" / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(with_publication_details(page, template_source, scrape_status), encoding="utf-8")

    # Per-cinema pages (only cinemas with upcoming showings).
    built_cinemas = {}
    for cname, cin in cinemas.items():
        if not any(s["date_text"] >= today for s in cin["showings"]):
            continue
        slug = cinema_slugs[cname]
        page = render_cinema_page(cname, cin, slug, films, film_slugs, base_url, today)
        d = out / "cinema" / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(with_publication_details(page, template_source, scrape_status), encoding="utf-8")
        built_cinemas[cname] = slug

    all_showings = [
        {**showing, "cinema_name": cinema["name"]}
        for cinema in cinemas.values()
        for showing in cinema["showings"]
        if showing["date_text"] >= today
    ]
    weekend_dates = next_weekend_dates(today)
    guide_specs = {
        "today": (
            "今日の東京ミニシアター上映｜Tokyo cinema today",
            "今日見られる東京のミニシアター作品と上映時間。Tokyo independent cinema showtimes today.",
            [showing for showing in all_showings if showing["date_text"] == today],
        ),
        "tonight": (
            "今夜の東京ミニシアター上映｜Tokyo cinema tonight",
            "今夜18時以降に見られる東京のミニシアター作品と上映時間。Tokyo independent cinema tonight.",
            [showing for showing in all_showings
             if showing["date_text"] == today and is_evening_showtime(showing["showtime"])],
        ),
        "weekend": (
            "今週末の東京ミニシアター上映｜Tokyo cinema this weekend",
            "今週末に見られる東京のミニシアター作品と上映時間。Tokyo independent cinema this weekend.",
            [showing for showing in all_showings if showing["date_text"] in weekend_dates],
        ),
    }
    for slug, (title, description, selected_showings) in guide_specs.items():
        page = render_schedule_page(title, description, slug, selected_showings, films,
                                    film_slugs, cinema_slugs, base_url)
        guide_dir = out / slug
        guide_dir.mkdir()
        (guide_dir / "index.html").write_text(with_publication_details(page, template_source, scrape_status), encoding="utf-8")

    # Index (SPA + pre-render), sitemap, robots, CNAME — only reference built pages.
    index_html = build_index(template_dir / "index.html", films, built_cinemas,
                             {fid: film_slugs[fid] for fid in active_films}, base_url, today)
    (out / "index.html").write_text(index_html, encoding="utf-8")
    (out / "sitemap.xml").write_text(
        build_sitemap(base_url, built_cinemas,
                      {fid: entry["slug"] for fid, entry in film_catalog.items()}, guide_specs),
        encoding="utf-8")
    (out / "robots.txt").write_text(build_robots(base_url), encoding="utf-8")
    (out / "CNAME").write_text(args.domain + "\n", encoding="utf-8")

    print(f"Built: index + {len(built_cinemas)} cinema pages + "
          f"{len(film_catalog)} film pages ({len(active_films)} with showings) + "
          f"{len(guide_specs)} guide pages")
    print(f"Output: {out}")


if __name__ == "__main__":
    main()
