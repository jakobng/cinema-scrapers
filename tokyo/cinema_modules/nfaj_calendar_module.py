"""
nfaj_calendar_module.py — scraper for 国立映画アーカイブ (National Film Archive of Japan)
- Updated 2026-01 for new calendar page structure (row-based tables)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# --- Constants ---
CINEMA_NAME = "国立映画アーカイブ"
CALENDAR_URL = "https://www.nfaj.go.jp/calendar/"
BASE_URL = "https://www.nfaj.go.jp/"

# --- Helper Functions ---

def _fetch_soup(url: str) -> Optional[BeautifulSoup]:
    """Fetches a URL and returns a BeautifulSoup object."""
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        response.encoding = 'utf-8'
        return BeautifulSoup(response.text, 'html.parser')
    except requests.RequestException as e:
        print(f"ERROR: [{CINEMA_NAME}] Could not fetch {url}: {e}", file=sys.stderr)
        return None

def _clean_text(element) -> str:
    """Extracts and normalizes whitespace from a BeautifulSoup Tag."""
    if not element: return ""
    return " ".join(element.get_text(strip=True).split())

def _parse_detail_page(detail_url: str, detail_cache: dict) -> dict:
    """Scrapes a movie detail page for rich information."""
    if detail_url in detail_cache:
        return detail_cache[detail_url]

    print(f"INFO: Scraping detail page: {detail_url}")
    soup = _fetch_soup(detail_url)
    if not soup:
        detail_cache[detail_url] = {}
        return {}

    details = {
        "movie_title": None, "director": None, "year": None,
        "country": None, "synopsis": None, "runtime_min": None
    }

    # Extract title from h1
    if title_h1 := soup.find('h1'):
        title_text = _clean_text(title_h1)
        # Remove English title if present (keep only Japanese)
        if title_text:
            parts = title_text.split()
            japanese_title = ""
            for part in parts:
                # Stop when we hit a mostly-Latin alphabet word
                if re.search(r'[a-zA-Z]{3,}', part):
                    break
                japanese_title += part + " "
            details['movie_title'] = japanese_title.strip() if japanese_title else title_text

    # Find main content area
    main_content = soup.find('main') or soup.find('article') or soup.body
    if main_content:
        # Look for synopsis (main paragraph text)
        paragraphs = main_content.find_all('p')
        for p in paragraphs:
            text = _clean_text(p)
            # "1966-67（監）スタン・ブラッケージ" or "1928（米: MGM）（監・脚・原）キング・ヴィダー（脚）…"
            year_dir_match = re.search(r'(\d{4})(?:-\d{2,4})?\s*(?:（[^）監]*）\s*)?(?:（監[^）]*）|監督：)([^（）\n]+)', text)
            if year_dir_match:
                details['year'] = year_dir_match.group(1)
                details['director'] = year_dir_match.group(2).strip()

            # If this paragraph has substantial content, use as synopsis
            if len(text) > 50 and not details['synopsis']:
                # Remove the year/director line if it's part of this paragraph
                synopsis_text = re.sub(r'\d{4}(?:-\d{2,4})?\s*(?:（監）|監督：)[^）\n]+', '', text)
                details['synopsis'] = synopsis_text.strip()

        # Look for runtime in format "64分"
        full_text = main_content.get_text()
        runtime_match = re.search(r'(\d+)分', full_text)
        if runtime_match:
            details['runtime_min'] = runtime_match.group(1)

    detail_cache[detail_url] = details
    return details

# --- Main Scraping Logic ---

def _calendar_month(soup: BeautifulSoup) -> Optional[tuple[int, int]]:
    """(year, month) from the page heading, e.g. "2026年 12月"."""
    for heading in soup.find_all('h2'):
        if match := re.search(r'(20\d{2})年\s*(\d{1,2})月', _clean_text(heading)):
            return int(match.group(1)), int(match.group(2))
    return None


def _iter_grid_rows(table):
    """Yield (row, [(column, td)]) with columns corrected for colspan and rowspan.

    Column 0 is the first day; venue labels are <th> and are not counted. A 休館日
    cell spans every row, so later rows contain fewer <td> than there are days.
    """
    occupied: Dict[int, int] = {}
    for row in table.find_all('tr'):
        cells = []
        still_occupied = {col: left - 1 for col, left in occupied.items() if left > 1}
        column = 0
        for td in row.find_all('td', recursive=False):
            while column in occupied:
                column += 1
            cells.append((column, td))
            for _ in range(int(td.get('colspan', 1))):
                if int(td.get('rowspan', 1)) > 1:
                    still_occupied[column] = int(td['rowspan']) - 1
                column += 1
        occupied = still_occupied
        yield row, cells


def _parse_calendar(soup: BeautifulSoup) -> List[tuple]:
    """(date, showtime, title, detail URL) for each OZU screening on one month's page."""
    calendar_month = _calendar_month(soup)
    if not calendar_month:
        print(f"ERROR: [{CINEMA_NAME}] Calendar page has no year/month heading", file=sys.stderr)
        return []
    year, month = calendar_month

    screenings = []
    for table in soup.find_all('table'):
        header_row = table.find('tr', class_='num')
        if not header_row:
            continue
        days = []
        for cell in header_row.find_all('th')[1:]:  # first th is the venue column
            match = re.search(r'(\d+)日\([月火水木金土日]', _clean_text(cell))
            days.append(int(match.group(1)) if match else None)

        ozu_rows_left = 0
        for row, cells in _iter_grid_rows(table):
            if venue := row.find('th', scope='row'):
                ozu_rows_left = int(venue.get('rowspan', 1)) if 'OZU' in _clean_text(venue) else 0
            if ozu_rows_left <= 0:
                continue
            ozu_rows_left -= 1

            for column, cell in cells:
                if column >= len(days) or not days[column]:
                    continue
                for time_tag in cell.find_all('time'):
                    link = time_tag.find_next_sibling('a', href=re.compile(r'/program/'))
                    if not link or re.search(r'トーク|talk|講演|ギャラリー', _clean_text(link), re.I):
                        continue
                    screenings.append((
                        datetime(year, month, days[column]).date(),
                        time_tag.get('datetime', time_tag.get_text(strip=True)),
                        _clean_text(link),
                        urljoin(BASE_URL, link['href']),
                    ))
    return screenings


def scrape_nfaj_calendar() -> List[Dict]:
    """
    Scrapes this month's and next month's NFAJ calendars for 長瀬記念ホール OZU.
    """
    today = datetime.now().date()
    next_month = (today.replace(day=1) + timedelta(days=32)).strftime('%Y-%m')
    all_showings = []
    detail_cache = {}

    for url in (CALENDAR_URL, f"{CALENDAR_URL}{next_month}"):
        print(f"INFO: [{CINEMA_NAME}] Fetching calendar: {url}")
        soup = _fetch_soup(url)
        if not soup:
            continue
        for date_obj, showtime, title, detail_page_url in _parse_calendar(soup):
            if date_obj < today:
                continue
            details = _parse_detail_page(detail_page_url, detail_cache)
            title = title or details.get("movie_title")
            if not title:
                continue
            all_showings.append({
                "cinema_name": CINEMA_NAME,
                "movie_title": title,
                "date_text": date_obj.isoformat(),
                "showtime": showtime,
                "director": details.get("director"),
                "year": details.get("year"),
                "country": details.get("country"),
                "runtime_min": details.get("runtime_min"),
                "synopsis": details.get("synopsis"),
                "detail_page_url": detail_page_url,
                "screen_name": "長瀬記念ホール OZU",
            })

    # Deduplicate and sort
    unique_showings = list({(s["date_text"], s["movie_title"], s["showtime"]): s for s in all_showings}.values())
    unique_showings.sort(key=lambda x: (x.get('date_text', ''), x.get('showtime', '')))

    print(f"INFO: [{CINEMA_NAME}] Collected {len(unique_showings)} unique showings.")
    return unique_showings

if __name__ == '__main__':
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

    showings = scrape_nfaj_calendar()

    if showings:
        output_filename = "nfaj_showtimes.json"
        print(f"\nINFO: Writing {len(showings)} records to {output_filename}...")
        with open(output_filename, "w", encoding="utf-8") as f:
            json.dump(showings, f, ensure_ascii=False, indent=2)
        print(f"INFO: Successfully created {output_filename}.")

        print("\n--- Sample of First Showing ---")
        from pprint import pprint
        pprint(showings[0])
    else:
        print(f"\nNo showings found by {CINEMA_NAME} scraper.")
