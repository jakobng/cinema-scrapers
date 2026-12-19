"""
shimotakaido_module.py — scraper for Shimotakaido Cinema (下高井戸シネマ)
- FIXED: Showtime extraction now strips "作品日替り" and other non-time text.
- FIXED: Ensures strictly HH:MM format for compatibility.
"""

from __future__ import annotations

import copy
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, date, timezone
from typing import Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Config / constants
# ---------------------------------------------------------------------------

CINEMA_NAME = "下高井戸シネマ"
BASE_URL = "https://shimotakaidocinema.com/"
SCHEDULE_PAGE_URL = urljoin(BASE_URL, "schedule/schedule.html")
JST = timezone(timedelta(hours=9))
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36"
    )
}
TIMEOUT = 20

# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def _today_jst() -> date:
    return datetime.now(JST).date()


def _fetch_soup(url: str) -> Optional[BeautifulSoup]:
    """Fetches a URL and returns a BeautifulSoup object."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding # Ensure correct encoding for JP text
        return BeautifulSoup(resp.content, "html.parser")
    except requests.RequestException as e:
        print(f"ERROR [{CINEMA_NAME}]: Could not fetch {url}: {e}", file=sys.stderr)
        return None

def _clean_text(text: str) -> str:
    """A helper to normalize whitespace."""
    return " ".join(text.strip().split())

def _parse_runtime(text: str) -> Optional[str]:
    """Parses '1h39' into '99' minutes."""
    if not text: return None
    hours, minutes = 0, 0
    if h_match := re.search(r"(\d+)h", text):
        hours = int(h_match.group(1))
    if m_match := re.search(r"(\d+)", text.split('h')[-1]):
        minutes = int(m_match.group(1))
    total_minutes = hours * 60 + minutes
    return str(total_minutes) if total_minutes > 0 else None


def _resolve_date(month: int, day: int, ref_today: date) -> Optional[date]:
    year = ref_today.year
    if month < ref_today.month and (ref_today.month - month) > 6:
        year += 1
    elif month > ref_today.month and (month - ref_today.month) > 6:
        year -= 1
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_box_title(title_tag) -> str:
    """Extract the film title from span.eiga-title, omitting <font> format badges."""
    cloned = copy.copy(title_tag)
    for font_tag in cloned.find_all("font"):
        font_tag.decompose()
    text = _clean_text(cloned.get_text(separator=" "))
    if text:
        return text
    return _clean_text(title_tag.get_text(separator=" "))


def _extract_box_details(box: BeautifulSoup) -> Dict[str, Optional[str]]:
    """Extract metadata and anchor URL from a film div.box."""
    anchor = box.find("a", id=True)
    anchor_id = anchor.get("id") if anchor else None
    box_url = f"{SCHEDULE_PAGE_URL}#{anchor_id}" if anchor_id else SCHEDULE_PAGE_URL

    details: Dict[str, Optional[str]] = {
        "director": None,
        "year": None,
        "runtime_min": None,
        "country": None,
        "synopsis": None,
        "detail_page_url": box_url,
    }

    stuff_el = box.select_one(".stuff")
    if stuff_el:
        stuff_text = _clean_text(stuff_el.get_text(separator=" "))
        year_match = re.search(r"(\d{4})年?", stuff_text)
        runtime_match = re.search(r"(\d+h\d*)", stuff_text)
        director_match = re.search(
            r"監督(?:[・･]脚本|[・･]編集)*[：:／]\s*(.+?)(?=\s*(?:出演|原作|脚本|撮影|音楽|（Ｃ）|\(C\)|$))",
            stuff_text,
        )

        if year_match:
            details["year"] = year_match.group(1)
        if runtime_match:
            details["runtime_min"] = _parse_runtime(runtime_match.group(1))
        if director_match:
            details["director"] = director_match.group(1).strip(" /")

        country_parts = stuff_text.split("/")
        if len(country_parts) > 1 and not (year_match and year_match.group(1) in country_parts[1]):
            details["country"] = country_parts[1].strip()

    note_el = box.select_one(".note")
    if note_el:
        details["synopsis"] = _clean_text(note_el.get_text(separator=" "))

    return details


def _extract_day_lines(day_el) -> List[str]:
    """Split a .day block into logical schedule lines, dropping <font> end-time notes."""
    cloned = copy.copy(day_el)
    for font_tag in cloned.find_all("font"):
        font_tag.decompose()
    for br in cloned.find_all("br"):
        br.replace_with("\n")
    return [line.strip() for line in cloned.get_text().splitlines() if line.strip()]


def _parse_dates_expr(date_expr: str, ref_today: date) -> List[date]:
    """Parse date expressions like '12/19(土)、21(月)、23(水・祝)' or '12/20(日)、22(火)~24(木)'."""
    cleaned = re.sub(r"\([^)]*\)", "", date_expr)
    cleaned = re.sub(r"(?<=\d)\s*[~〜～\-–ー]\s*(?=\d)", "~", cleaned)
    tokens = [tok for tok in re.split(r"[、,・\s]+", cleaned) if tok]

    parsed_dates: List[date] = []
    current_month: Optional[int] = None

    def _parse_md(part: str, fallback_month: Optional[int]) -> Optional[tuple[int, int]]:
        m_full = re.fullmatch(r"(\d{1,2})/(\d{1,2})", part)
        if m_full:
            return int(m_full.group(1)), int(m_full.group(2))
        m_day = re.fullmatch(r"(\d{1,2})", part)
        if m_day and fallback_month is not None:
            return fallback_month, int(m_day.group(1))
        return None

    for tok in tokens:
        if "~" in tok:
            left, right = tok.split("~", 1)
            start_md = _parse_md(left, current_month)
            if not start_md:
                continue
            current_month = start_md[0]
            end_md = _parse_md(right, current_month)
            if not end_md:
                continue
            current_month = end_md[0]
            start_dt = _resolve_date(start_md[0], start_md[1], ref_today)
            if not start_dt:
                continue
            end_year = start_dt.year if end_md[0] >= start_md[0] else start_dt.year + 1
            try:
                end_dt = date(end_year, end_md[0], end_md[1])
            except ValueError:
                continue
            cur = start_dt
            while cur <= end_dt:
                parsed_dates.append(cur)
                cur += timedelta(days=1)
        else:
            md = _parse_md(tok, current_month)
            if not md:
                continue
            current_month = md[0]
            dt_val = _resolve_date(md[0], md[1], ref_today)
            if dt_val:
                parsed_dates.append(dt_val)

    return parsed_dates


def _parse_schedule_line(line: str, ref_today: date) -> List[tuple[date, str]]:
    """Extract (date, HH:MM) pairs from one normalized schedule line."""
    text = unicodedata.normalize("NFKC", line)
    text = re.sub(r"[~〜～\-–]?\s*\(終[^)]*\)", "", text)

    matches = list(re.finditer(r"(\d{1,2}):(\d{2})", text))
    if not matches:
        return []

    results: List[tuple[date, str]] = []
    prev_end = 0
    last_dates: List[date] = []
    for match in matches:
        hour, minute = int(match.group(1)), int(match.group(2))
        if hour > 29 or minute > 59:
            prev_end = match.end()
            continue
        showtime = f"{hour:02d}:{minute:02d}"
        date_expr = text[prev_end : match.start()]
        prev_end = match.end()

        dates = _parse_dates_expr(date_expr, ref_today)
        if not dates:
            dates = last_dates
        else:
            last_dates = dates
        for d in dates:
            results.append((d, showtime))
    return results


def _scrape_from_boxes(soup: BeautifulSoup, ref_today: date) -> List[Dict]:
    """Parse per-film div.box blocks, which hold exact dates even for 作品日替り runs."""
    showings: List[Dict] = []
    for box in soup.select("div.box"):
        title_tag = box.select_one("span.eiga-title")
        if not title_tag:
            continue
        title = _extract_box_title(title_tag)
        if not title:
            continue

        day_els = box.select(".day")
        if not day_els:
            continue

        details = _extract_box_details(box)
        for day_el in day_els:
            for line in _extract_day_lines(day_el):
                for show_date, showtime in _parse_schedule_line(line, ref_today):
                    showings.append({
                        "cinema_name": CINEMA_NAME,
                        "movie_title": title,
                        "movie_title_en": "",
                        "date_text": show_date.isoformat(),
                        "showtime": showtime,
                        "director": details.get("director") or "",
                        "year": details.get("year") or "",
                        "country": details.get("country") or "",
                        "runtime_min": details.get("runtime_min") or "",
                        "synopsis": details.get("synopsis") or "",
                        "detail_page_url": details.get("detail_page_url") or SCHEDULE_PAGE_URL,
                        "cinema_site_url": BASE_URL,
                    })
    return showings

# ---------------------------------------------------------------------------
# Detail & Schedule Parsing (fallback overview table)
# ---------------------------------------------------------------------------

def _parse_all_details(soup: BeautifulSoup) -> Dict[str, Dict]:
    """Parses all movie detail blocks on the schedule page."""
    details_cache = {}

    for box in soup.select("div.box"):
        title_tag = box.select_one("span.eiga-title")
        if not title_tag:
            continue

        title = _extract_box_title(title_tag)
        if not title:
            continue

        details = _extract_box_details(box)
        details_cache[title] = details
        if " " in title:
            details_cache[title.split(" ")[0]] = details

    return details_cache

# ---------------------------------------------------------------------------
# Core Scraper
# ---------------------------------------------------------------------------

def _scrape_from_table_fallback(soup: BeautifulSoup, today: date) -> List[Dict]:
    """Fallback parser for table.sche-table when per-film boxes are unavailable."""
    details_cache = _parse_all_details(soup)
    table = soup.find("table", class_="sche-table")
    if not table:
        return []

    tbody = table.find("tbody") or table
    rows = tbody.find_all("tr")
    if not rows or len(rows) < 2:
        return []

    header_cells = rows[0].find_all("td", class_="sche-td-2")
    date_ranges = []
    for cell in header_cells:
        text = cell.get_text(strip=True)
        m = re.search(r"(\d{1,2})/(\d{1,2}).*?[-–~〜～]\s*(\d{1,2})/(\d{1,2})", text)
        if not m:
            continue
        m1, d1, m2, d2 = map(int, m.groups())
        start = _resolve_date(m1, d1, today)
        if not start:
            continue
        end_year = start.year if m2 >= m1 else start.year + 1
        try:
            end = date(end_year, m2, d2)
        except ValueError:
            continue
        date_ranges.append((start, end))

    all_showings: List[Dict] = []
    for tr in rows[1:]:
        cells = tr.find_all("td", class_="sche-td")
        for idx, cell in enumerate(cells):
            if idx >= len(date_ranges):
                break
            start_date, end_date = date_ranges[idx]

            link = cell.find("a")
            if not link:
                continue
            cell_text = _clean_text(link.get_text(separator=" "))
            # Never blindly expand daily-rotating/retrospective umbrellas or closures across a full week.
            if "作品日替り" in cell_text or "休館" in cell_text:
                continue
            row_url = urljoin(SCHEDULE_PAGE_URL, link.get("href", ""))

            text_parts = [s.strip() for s in link.stripped_strings]
            if len(text_parts) < 2:
                continue

            title = text_parts[0]
            time_match = None
            for part in reversed(text_parts):
                time_match = re.search(r"(\d{1,2}[:：]\d{2})", part)
                if time_match:
                    break
            if not time_match:
                continue

            clean_time = time_match.group(1).replace("：", ":")
            if len(clean_time) == 4:
                clean_time = "0" + clean_time

            details = {}
            for cache_title, detail_data in details_cache.items():
                if title in cache_title or cache_title in title:
                    details = detail_data
                    break

            current_date = start_date
            while current_date <= end_date:
                all_showings.append({
                    "cinema_name": CINEMA_NAME,
                    "movie_title": title,
                    "movie_title_en": "",
                    "date_text": current_date.isoformat(),
                    "showtime": clean_time,
                    "director": details.get("director") or "",
                    "year": details.get("year") or "",
                    "country": details.get("country") or "",
                    "runtime_min": details.get("runtime_min") or "",
                    "synopsis": details.get("synopsis") or "",
                    "detail_page_url": details.get("detail_page_url") or row_url or SCHEDULE_PAGE_URL,
                    "cinema_site_url": BASE_URL,
                })
                current_date += timedelta(days=1)

    return all_showings


def scrape_shimotakaido(max_days: int = 14) -> List[Dict[str, str]]:
    """Scrapes the Shimotakaido Cinema schedule page."""
    print(f"INFO [{CINEMA_NAME}]: Fetching schedule page: {SCHEDULE_PAGE_URL}")
    soup = _fetch_soup(SCHEDULE_PAGE_URL)
    if not soup:
        return []

    today = _today_jst()
    all_showings = _scrape_from_boxes(soup, today)
    if not all_showings:
        all_showings = _scrape_from_table_fallback(soup, today)

    cutoff_date = today + timedelta(days=max_days)
    future_showings = [
        s for s in all_showings
        if today <= date.fromisoformat(s["date_text"]) < cutoff_date
    ]

    unique = list({(s["date_text"], s["movie_title"], s["showtime"]): s for s in future_showings}.values())
    print(f"INFO [{CINEMA_NAME}]: Collected {len(unique)} unique showings within the {max_days}-day window.")
    return unique

# ---------------------------------------------------------------------------
# CLI Test Harness
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception: pass

    print(f"Testing {CINEMA_NAME} scraper…")
    shows = scrape_shimotakaido(max_days=14) 
    if not shows:
        print("No showings found — check warnings above.")
        sys.exit(1)

    shows.sort(key=lambda x: (x["date_text"], x["showtime"]))

    output_filename = "shimotakaido_showtimes.json"
    print(f"\nINFO: Writing {len(shows)} records to {output_filename}...")
    with open(output_filename, "w", encoding="utf-8") as f:
        json.dump(shows, f, ensure_ascii=False, indent=2)
    print(f"INFO: Successfully created {output_filename}.")
