"""
meguro_cinema_module.py — scraper for 目黒シネマ (Meguro Cinema)
- Final, polished version with complete data extraction and correct date filtering.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from itertools import accumulate
from typing import Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# --- Constants ---
CINEMA_NAME = "目黒シネマ"
BASE_URL = "http://www.okura-movie.co.jp/meguro_cinema/"
SCHEDULE_URL = urljoin(BASE_URL, "now_showing.html")
EIGA_THEATER_URL = "https://eiga.com/theater/13/130609/3069/"
JST = timezone(timedelta(hours=9))
CURRENT_YEAR = date.today().year
FETCH_ATTEMPTS = 3
FETCH_RETRY_DELAY = 2.0

# --- Helper Functions ---

def _today_jst() -> date:
    return datetime.now(JST).date()


def _fetch_soup(
    url: str,
    attempts: int = FETCH_ATTEMPTS,
    retry_delay: float = FETCH_RETRY_DELAY,
) -> Optional[BeautifulSoup]:
    """Fetches a URL and returns a BeautifulSoup object, handling Shift_JIS encoding with retries."""
    headers = {'User-Agent': 'Mozilla/5.0'}
    total_attempts = max(1, attempts)
    for attempt in range(total_attempts):
        try:
            response = requests.get(url, headers=headers, timeout=20)
            response.raise_for_status()
            response.encoding = 'shift_jis'
            return BeautifulSoup(response.text, 'html.parser')
        except requests.RequestException as e:
            print(
                f"ERROR: [{CINEMA_NAME}] Could not fetch {url} "
                f"(attempt {attempt + 1}/{total_attempts}): {e}",
                file=sys.stderr,
            )
            if attempt + 1 < total_attempts and retry_delay > 0:
                time.sleep(retry_delay * (attempt + 1))
    return None


def _fetch_eiga_soup(url: str) -> Optional[BeautifulSoup]:
    """Fetches the UTF-8 Eiga.com theater page used when okura-movie.co.jp is unreachable."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    }
    try:
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        return BeautifulSoup(response.content, "html.parser")
    except requests.RequestException as e:
        print(f"ERROR: [{CINEMA_NAME}] Could not fetch fallback {url}: {e}", file=sys.stderr)
        return None


def _normalize_hhmm(value: str) -> str:
    m = re.match(r"^\s*(\d{1,2})\s*:\s*(\d{2})\s*$", value)
    if not m:
        return value.strip()
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _scrape_from_eiga_com(max_days: int = 7) -> List[Dict]:
    """Fallback to Eiga.com when okura-movie.co.jp times out from CI."""
    print(f"INFO: [{CINEMA_NAME}] Falling back to Eiga.com: {EIGA_THEATER_URL}")
    soup = _fetch_eiga_soup(EIGA_THEATER_URL)
    if not soup:
        return []

    today = _today_jst()
    raw_rows: List[Dict] = []
    seen = set()
    range_pat = re.compile(r"(\d{1,2}:\d{2})\s*[~\u301c\uff5e\-–—]\s*(\d{1,2}:\d{2})")

    for section in soup.select('section[id^="m"]'):
        title_tag = section.select_one("h2.title-xlarge a") or section.find(["h2", "h3"])
        if not title_tag:
            continue
        movie_title = re.sub(r"\s+", " ", unicodedata.normalize("NFC", title_tag.get_text())).strip()
        if not movie_title:
            continue
        for cell in section.select("table.weekly-schedule td[data-date]"):
            date_key = (cell.get("data-date") or "").strip()
            if not re.match(r"^\d{8}$", date_key):
                continue
            try:
                day = date(int(date_key[:4]), int(date_key[4:6]), int(date_key[6:8]))
            except ValueError:
                continue
            if day < today:
                continue
            date_iso = day.isoformat()

            cell_times: List[str] = []
            for span in cell.find_all("span"):
                txt = span.get_text(strip=True)
                if re.match(r"^\d{1,2}:\d{2}$", txt):
                    t = _normalize_hhmm(txt)
                    if t not in cell_times:
                        cell_times.append(t)
            full_text = cell.get_text(" ", strip=True)
            range_ends = {_normalize_hhmm(end) for _, end in range_pat.findall(full_text)}
            for raw_t in re.findall(r"\b\d{1,2}:\d{2}\b", full_text):
                t = _normalize_hhmm(raw_t)
                if t in range_ends:
                    continue
                if t not in cell_times:
                    cell_times.append(t)

            for showtime in cell_times:
                key = (date_iso, movie_title, showtime)
                if key in seen:
                    continue
                seen.add(key)
                raw_rows.append({
                    "cinema_name":     CINEMA_NAME,
                    "cinema_site_url": BASE_URL,
                    "movie_title":     movie_title,
                    "movie_title_en":  "",
                    "date_text":       date_iso,
                    "showtime":        showtime,
                    "director":        "",
                    "year":            "",
                    "country":         "",
                    "runtime_min":     "",
                    "synopsis":        "",
                    "detail_page_url": SCHEDULE_URL,
                })

    allowed_dates = set(sorted({r["date_text"] for r in raw_rows})[:max_days])
    rows = [r for r in raw_rows if r["date_text"] in allowed_dates]
    rows.sort(key=lambda x: (x.get("date_text", ""), x.get("showtime", ""), x.get("movie_title", "")))
    print(f"INFO: [{CINEMA_NAME}] Collected {len(rows)} unique future showings from Eiga.com fallback.")
    return rows


def _parse_dates_from_text(text: str) -> List[date]:
    """Parses multiple date formats from a given string, handling Dec->Jan year rollover."""
    dates = []
    today = _today_jst()
    matches = re.findall(r'(\d{1,2})(?:月|/)(\d{1,2})(?:日)?', text)
    for month_str, day_str in matches:
        month, day_num = int(month_str), int(day_str)
        year = CURRENT_YEAR
        if CURRENT_YEAR == today.year:
            if today.month >= 11 and month <= 2:
                year = CURRENT_YEAR + 1
            elif today.month <= 2 and month >= 11:
                year = CURRENT_YEAR - 1
        try:
            d = date(year, month, day_num)
            if d not in dates:
                dates.append(d)
        except ValueError:
            continue
    return sorted(dates)


def _overnight_offsets(times):
    """A programme's early-morning rows belong to the following calendar day."""
    minutes = [int(value.split(":")[0]) * 60 + int(value.split(":")[1]) for value in times]
    return list(accumulate([0] + [int(before >= 18 * 60 and after < 6 * 60)
                                  for before, after in zip(minutes, minutes[1:])])) if times else []

# --- Main Scraping Logic ---

def scrape_meguro_cinema() -> List[Dict]:
    """
    Scrapes the Meguro Cinema schedule page.
    """
    print(f"INFO: [{CINEMA_NAME}] Fetching schedule page: {SCHEDULE_URL}")
    soup = _fetch_soup(SCHEDULE_URL)
    if not soup:
        return _scrape_from_eiga_com()

    all_showings = []

    # --- Pass 1: Build a cache of all movies and their details ---
    movie_details_cache = {}
    sakuhin_divs = soup.select("div#sakuhin_detail")

    for div in sakuhin_divs:
        linked_anchors = []
        for anchor in div.select("a[href]"):
            href = (anchor.get("href") or "").strip()
            if not href or href.startswith("#") or href.lower().startswith("javascript:"):
                continue
            linked_anchors.append((anchor, urljoin(SCHEDULE_URL, href)))
        program_text = div.get_text(separator='\n')
        titles_in_block = re.findall(r'『(.*?)』', program_text)

        for i, title_text in enumerate(titles_in_block):
            clean_title = title_text.replace('4Kリマスター', '').replace('4Kレストア版', '').strip()
            if not clean_title or clean_title in movie_details_cache:
                continue

            details = {
                "director": None,
                "synopsis": None,
                "year": None,
                "country": None,
                "runtime_min": None,
                "detail_page_url": SCHEDULE_URL,
            }

            try:
                title_pattern = re.escape(title_text)
                details_match = re.search(rf"{title_pattern}.*?\((\d{{4}}).*?/(.*?)/(\d+)分", program_text, flags=re.DOTALL)
                if details_match:
                    details["year"] = details_match.group(1)
                    details["country"] = re.sub(r'年?/', '', details_match.group(2).replace('合作','').strip(), 1)
                    details["runtime_min"] = details_match.group(3)
            except re.error:
                pass

            title_match_pattern = re.sub(r"\s+", "", clean_title)
            for anchor, absolute_href in linked_anchors:
                anchor_text = re.sub(r"\s+", "", anchor.get_text(" ", strip=True))
                image_tag = anchor.find('img')
                image_alt = re.sub(r"\s+", "", image_tag.get('alt', '')) if image_tag else ""
                if title_match_pattern and (
                    title_match_pattern in anchor_text
                    or (anchor_text and anchor_text in title_match_pattern)
                    or title_match_pattern in image_alt
                    or (image_alt and image_alt in title_match_pattern)
                ):
                    details["detail_page_url"] = absolute_href
                    break

            if details["detail_page_url"] == SCHEDULE_URL and i < len(linked_anchors):
                details["detail_page_url"] = linked_anchors[i][1]

            movie_details_cache[clean_title] = details

    print(f"INFO: [{CINEMA_NAME}] Successfully built cache with {len(movie_details_cache)} movies.")
    if not movie_details_cache:
        print(f"ERROR: [{CINEMA_NAME}] Movie cache is empty. Cannot proceed.")
        return []

    # --- Pass 2: Find all showtime tables and process them ---
    time_tables = soup.select("table.time_box")
    print(f"INFO: [{CINEMA_NAME}] Found {len(time_tables)} showtime tables to process.")

    for table in time_tables:
        parent_div = table.find_parent("div", id="timetable")
        if not parent_div: continue

        date_p = parent_div.find("p")
        if not date_p: continue

        show_dates = _parse_dates_from_text(date_p.get_text())
        if not show_dates: continue

        table_times = [match.group(1) for cell in table.select("td.time_type2")
                       if (match := re.search(r'\b(\d{1,2}:\d{2})\b', cell.get_text(strip=True)))]
        time_offsets = iter(_overnight_offsets(table_times))

        for row in table.find_all("tr"):
            title_cell = row.find("td", class_="time_title")
            raw_title_text = title_cell.get_text(strip=True).replace(' ','') if title_cell else ""
            found_title = next((cached_title for cached_title in movie_details_cache
                                if raw_title_text.startswith(cached_title.replace(' ',''))), None)
            details = movie_details_cache.get(found_title, {})

            for time_cell in row.find_all("td", class_="time_type2"):
                time_match = re.search(r'\b(\d{1,2}:\d{2})\b', time_cell.get_text(strip=True))
                if time_match:
                    showtime = time_match.group(1)
                    day_offset = next(time_offsets)
                    if not found_title: continue
                    for d in show_dates:
                        all_showings.append({
                            "cinema_name":     CINEMA_NAME,
                            "cinema_site_url": BASE_URL,
                            "movie_title":     found_title,
                            "movie_title_en":  "",
                            "date_text":       (d + timedelta(days=day_offset)).isoformat(),
                            "showtime":        showtime,
                            "director":        details.get("director") or "",
                            "year":            details.get("year") or "",
                            "country":         details.get("country") or "",
                            "runtime_min":     details.get("runtime_min") or "",
                            "synopsis":        details.get("synopsis") or "",
                            "detail_page_url": details.get("detail_page_url") or "",
                        })

    # --- FIX: Filter out past dates ---
    today = _today_jst()
    future_showings = [s for s in all_showings if date.fromisoformat(s['date_text']) >= today]

    unique_showings = list({(s["date_text"], s["movie_title"], s["showtime"]): s for s in future_showings}.values())
    unique_showings.sort(key=lambda x: (x.get('date_text', ''), x.get('showtime', '')))

    print(f"INFO: [{CINEMA_NAME}] Collected {len(unique_showings)} unique future showings.")
    return unique_showings


if __name__ == '__main__':
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

    print(f"Testing {CINEMA_NAME} scraper module...")
    showings = scrape_meguro_cinema()

    if showings:
        output_filename = "meguro_cinema_showtimes.json"
        print(f"\nINFO: Writing {len(showings)} records to {output_filename}...")
        with open(output_filename, "w", encoding="utf-8") as f:
            json.dump(showings, f, ensure_ascii=False, indent=2)
        print(f"INFO: Successfully created {output_filename}.")

        print("\n--- Sample of First Showing ---")
        from pprint import pprint
        pprint(showings[0])
    else:
        print(f"\nNo showings found by {CINEMA_NAME} scraper.")
