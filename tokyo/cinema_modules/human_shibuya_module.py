from __future__ import annotations

"""
Scraper for ヒューマントラストシネマ渋谷
----------------------------------------------------------------
* Fetches the theatre’s public JSON schedule feed (https://ttcg.jp/data/human_shibuya.js)
* Follows each movie’s detail page once to pull richer metadata.
* Emits a list[dict] in the standard schema.
---
v3 Final:
* Handles multiple copyright symbol variations (© and ©︎) for year extraction.
* Correctly handles missing detail pages for special events.
"""

import datetime as dt
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

# ─────────────────────────── Constants ────────────────────────────
BASE_URL            = "https://ttcg.jp"
THEATER_CODE        = "human_shibuya"
CINEMA_NAME         = "ヒューマントラストシネマ渋谷"
SCHEDULE_URL        = f"{BASE_URL}/data/{THEATER_CODE}.js"
PURCHASABLE_URL     = f"{BASE_URL}/data/purchasable.js"
DETAIL_URL_TEMPLATE = f"{BASE_URL}/{THEATER_CODE}/movie/{{movie_id}}.html"

# single shared session with JP headers & theatre referer => avoids 403
SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0 Safari/537.36"
        ),
        "Accept-Language": "ja,en;q=0.8",
        "Referer": f"{BASE_URL}/{THEATER_CODE}/",
    }
)

# ─────────────────────── Helper functions ─────────────────────────

def _get(url: str) -> requests.Response:
    """HTTP GET that forces UTF‑8 decoding (site always UTF‑8)."""
    resp = SESSION.get(url, timeout=20)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return resp


def _clean_json_js_like(text: str) -> Any:
    text = text.strip().rstrip(";")
    if text.startswith(("var", "let", "const")) and "=" in text:
        text = text.split("=", 1)[1].strip()
    if text.startswith("window.") and "=" in text:
        text = text.split("=", 1)[1].strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    return json.loads(text)


def _fetch_json(url: str) -> Optional[Any]:
    try:
        return _clean_json_js_like(_get(url).text)
    except Exception as e:
        print(f"[ERROR] Fetch JSON {url}: {e}", file=sys.stderr)
        return None


def _zfill(num: Any) -> str:
    return str(num).zfill(2)


def _fmt_hm(h: Any, m: Any) -> str:
    return f"{_zfill(h)}:{_zfill(m)}" if h is not None and m is not None else ""


def _extract_schedule_payload(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, list):
        payload = next((x for x in payload if isinstance(x, dict)), {})
    if not isinstance(payload, dict):
        return {}

    if payload.get("dates") and payload.get("screens"):
        return payload

    for value in payload.values():
        if isinstance(value, dict) and value.get("dates") and value.get("screens"):
            return value

    return payload


def _get_screen_entries(
    screens: Dict[str, Any], movie_id: str, year: str, month: str, day: str
) -> List[Dict[str, Any]]:
    keys = [
        f"{movie_id}-{year}-{month}-{day}",
        f"{movie_id}-{year}-{_zfill(month)}-{_zfill(day)}",
        f"{movie_id}-{year}-{month}-{_zfill(day)}",
        f"{movie_id}-{year}-{_zfill(month)}-{day}",
    ]
    for key in keys:
        rows = screens.get(key, [])
        if isinstance(rows, list) and rows:
            return rows
    return []


def _extract_showtime_fields(time_obj: Dict[str, Any]) -> tuple[str, Optional[str]]:
    sh = time_obj.get("start_time_hour")
    sm = time_obj.get("start_time_minute")

    if sh is None or sm is None:
        start = str(time_obj.get("start_time") or time_obj.get("start") or "").strip()
        m = re.search(r"(\d{1,2}):(\d{2})", start)
        if m:
            sh, sm = m.group(1), m.group(2)

    if sh is None or sm is None:
        return "", None

    showtime = _fmt_hm(sh, sm)
    p_url = time_obj.get("url") if str(time_obj.get("url", "")).startswith("http") else None
    return showtime, p_url


def _normalize_screen_name(raw: str) -> str:
    return raw.translate(str.maketrans("１２３４", "1234"))

# ──────────────────── Detail-page scraping (cached) ───────────────
_detail_cache: Dict[str, Dict] = {}


_BOOKING_ANNOTATION = re.compile(r"[\[［][^\]］]*[\]］]\s*$")
_BRACKETED_EVENT_SUFFIX = re.compile(r"【[^】]*】\s*$")


def _base_title_corroborates(stripped: str, base_title: str) -> bool:
    """Return True if a TTCG base '00' detail-page title matches a feed variant title.

    TTCG's booking feed truncates event titles and converts katakana to half-width,
    e.g. 'ｴｳﾞｪﾚｯﾄ/ﾛｽﾄ[1223ｲﾍﾞﾝﾄ]' for 'エヴェレットの恋文／ロスト・コード' or
    'Y2K【VHSﾌﾟﾚﾐｱ先行上映会】' for 'Y2K'.
    """
    norm_base = unicodedata.normalize("NFKC", base_title or "").casefold().strip()
    norm_stripped = unicodedata.normalize("NFKC", stripped or "").casefold().strip()
    if not norm_base or not norm_stripped:
        return False

    candidate = _BRACKETED_EVENT_SUFFIX.sub("", norm_stripped).strip() or norm_stripped
    if candidate in norm_base:
        return True

    cand_parts = [part.strip() for part in candidate.split("/") if part.strip()]
    base_parts = [part.strip() for part in norm_base.split("/") if part.strip()]
    if len(cand_parts) >= 2 and len(cand_parts) == len(base_parts):
        if all(len(cp) >= 2 and cp in bp for cp, bp in zip(cand_parts, base_parts)):
            return True

    return False


def _strip_booking_annotation(title: str | None) -> tuple[str | None, bool]:
    """Drop the booking system's trailing "[0911イベント]" style annotation.

    Returned flag says whether anything was stripped, because a stripped title
    may also have been truncated and needs the repair below.
    """
    if not title:
        return title, False
    cleaned = _BOOKING_ANNOTATION.sub("", title).strip()
    return (cleaned or title), (cleaned != title.strip() and bool(cleaned))


def _repair_truncated_titles(rows: list[dict]) -> list[dict]:
    """Restore titles the booking system cut short before appending its annotation.

    TTCG shows an event title in a fixed-width field, so "私たちは、ちょうどいい。"
    arrives as "私たちは[0913しゃべれば]" and "361 WHITE AND BLACK【アンコール上映】"
    as "361[0911ｲﾍﾞﾝﾄ]" -- a different film record per date, none of which match TMDB.

    Once the annotation is gone the remainder is a prefix of the real title, which
    the same scrape almost always carries in full from a detail page that did load.
    Only rows whose annotation was actually stripped are repaired, so an ordinary
    short title can never be swallowed by a longer unrelated one.
    """
    full = {r["movie_title"] for r in rows if r.get("movie_title") and not r.get("_annotated")}
    for row in rows:
        if not row.pop("_annotated", False):
            continue
        stub = row.get("movie_title")
        if not stub:
            continue
        matches = [t for t in full if t != stub and t.startswith(stub)]
        if len(matches) == 1:
            row["movie_title"] = matches[0]
    return rows


def _scrape_detail_page(movie_id: str) -> Dict[str, Optional[str]]:
    if movie_id in _detail_cache:
        return _detail_cache[movie_id]

    url = DETAIL_URL_TEMPLATE.format(movie_id=movie_id)
    try:
        soup = BeautifulSoup(_get(url).text, "html.parser")
    except Exception as e:
        print(f"[WARN] detail page {url}: {e}", file=sys.stderr)
        _detail_cache[movie_id] = {}
        return {}

    jp_title = en_title = None
    h2 = soup.select_one("h2.movie-title")
    if h2:
        jp_title = h2.get_text("|", strip=True).split("|", 1)[0]
        sub = h2.select_one("span.sub")
        en_title = sub.get_text(strip=True) if sub else None

    runtime_min = country = None
    label = soup.select_one("p.schedule-nowShowing-label")
    if label:
        bs = label.select("b")
        for b in bs:
            txt = b.get_text(strip=True)
            if "分" in txt and txt[:-1].isdigit():
                runtime_min = txt[:-1]
        if bs:
            potential_country = bs[-1].get_text(strip=True)
            if "分" not in potential_country:
                country = potential_country

    director = None
    for dt_tag in soup.select("dl.movie-staff dt"):
        if "監督" in dt_tag.text:
            dd = dt_tag.find_next_sibling("dd")
            if dd:
                director = dd.get_text(" ", strip=True).lstrip("：:")
            break

    year = None
    # --- V3 CHANGE: Updated regex to handle © and ©︎ ---
    copyright_regex = re.compile(r"©︎?\s*(\d{4})")
    
    # Prioritized search
    copyright_tag = soup.select_one("p.title-copyright")
    if copyright_tag and (m := copyright_regex.search(copyright_tag.text)):
        year = m.group(1)
    # Fallback to searching the whole page
    elif (m := copyright_regex.search(soup.get_text(" ", strip=True))):
        year = m.group(1)

    synopsis_parts = [p.get_text(" ", strip=True) for p in soup.select("div.mod-imageText-a-text p, div.mod-field p")]
    synopsis = "\n".join(synopsis_parts) or None

    info = {
        "movie_title": jp_title,
        "movie_title_en": en_title,
        "director": director,
        "year": year,
        "country": country,
        "runtime_min": runtime_min,
        "synopsis": synopsis,
        "detail_page_url": url,
    }
    _detail_cache[movie_id] = info
    return info

# ─────────────────────── Main scraping ───────────────────────────

def scrape_human_shibuya(max_days: int = 7) -> List[Dict]:
    schedule_js = _extract_schedule_payload(_fetch_json(SCHEDULE_URL))
    purchasable_js = _fetch_json(PURCHASABLE_URL)
    if not schedule_js:
        return []

    dates = (
        schedule_js.get("dates")
        or schedule_js.get("date")
        or schedule_js.get("calendar")
        or []
    )[:max_days]
    movies_map = schedule_js.get("movies") or schedule_js.get("movie") or {}
    screens = schedule_js.get("screens") or schedule_js.get("screen") or {}
    purchasable_flag = bool(purchasable_js.get(THEATER_CODE)) if isinstance(purchasable_js, dict) else False

    result: List[Dict] = []

    for d in dates:
        if not isinstance(d, dict):
            continue

        y = str(d.get("date_year") or d.get("year") or "")
        m = str(d.get("date_month") or d.get("month") or "")
        day = str(d.get("date_day") or d.get("day") or "")
        if not y or not m or not day:
            continue

        iso_date = f"{y}-{_zfill(m)}-{_zfill(day)}"
        movie_ids = d.get("movie") or d.get("movies") or []

        for mid in map(str, movie_ids):
            for scr in _get_screen_entries(screens, mid, y, m, day):
                if not isinstance(scr, dict):
                    continue

                screen_name = _normalize_screen_name(scr.get("name", "スクリーン"))
                for t in scr.get("time", []):
                    if not isinstance(t, dict):
                        continue

                    showtime, parsed_purchase_url = _extract_showtime_fields(t)
                    if not showtime:
                        continue

                    p_url = parsed_purchase_url if purchasable_flag else None
                    meta = dict(_scrape_detail_page(mid))

                    if not meta.get("movie_title"):
                        mv = movies_map.get(mid) if isinstance(movies_map, dict) else None
                        if isinstance(mv, list):
                            mv = mv[0] if mv else {}
                        if isinstance(mv, dict):
                            # Reached only when the detail page 404s. The booking
                            # feed's name carries the "[0911イベント]" annotation and
                            # is truncated to fit the field, so clean it and mark it
                            # for the prefix repair below.
                            raw = mv.get("name") or mv.get("cname") or mv.get("title")
                            stripped, annotated = _strip_booking_annotation(raw)
                            # Event variants on TTCG use the same base movie_id with a
                            # non-"00" two-digit suffix (e.g. 1362501 -> 1362500).
                            # Reuse the base "00" detail page only when its title
                            # corroborates the stripped feed title.
                            adopted_base = False
                            if stripped and len(mid) >= 5 and mid.isdigit() and not mid.endswith("00"):
                                base_meta = _scrape_detail_page(mid[:-2] + "00")
                                base_title = base_meta.get("movie_title") or ""
                                if _base_title_corroborates(stripped, base_title):
                                    meta = dict(base_meta)
                                    adopted_base = True
                            if not adopted_base:
                                meta["movie_title"] = stripped
                                meta["_annotated"] = annotated

                    result.append(
                        {
                            "cinema_name": CINEMA_NAME,
                            "movie_title": meta.get("movie_title"),
                            "_annotated": meta.get("_annotated", False),
                            "date_text": iso_date,
                            "showtime": showtime,
                            "director": meta.get("director"),
                            "year": meta.get("year"),
                            "country": meta.get("country"),
                            "runtime_min": meta.get("runtime_min"),
                            "synopsis": meta.get("synopsis"),
                            "detail_page_url": meta.get("detail_page_url"),
                            "movie_title_en": meta.get("movie_title_en"),
                            "screen_name": screen_name,
                            "purchase_url": p_url,
                        }
                    )

    result = _repair_truncated_titles(result)
    unique = [dict(t) for t in {tuple(sorted(d.items())) for d in result}]
    return sorted(unique, key=lambda x: (x["date_text"], x["showtime"], x.get("movie_title") or ""))

if __name__ == "__main__":
    shows = scrape_human_shibuya()

    json_text = json.dumps(shows, ensure_ascii=False, indent=2)

    out_path = Path(__file__).with_suffix(".json")
    out_path.write_text(json_text, encoding="utf-8-sig")

    print(f"Saved {len(shows)} showings -> {out_path}")

