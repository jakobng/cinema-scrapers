
"""
kino_cinema_module.py
Scraper for Kino Cinéma (Shinjuku & Tachikawa).
Scrapes today's schedule from the main page and fetches movie details.
"""

import re
import sys
import datetime
import unicodedata
from typing import List, Dict, Optional
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

# Constants
BASE_URL = "https://kinocinema.jp"
EIGALAND_BASE_URL = "https://eigaland.com"
LOCATIONS = {
    "shinjuku": "kino cinéma新宿",
    "tachikawa": "kino cinéma立川髙島屋S.C.館",
    "minatomirai": "kino cinéma横浜みなとみらい",
}
EIGALAND_CINEMA_IDS = {
    "shinjuku": "1001",
    "tachikawa": "644",
    "minatomirai": "636",
}
EIGA_THEATER_URLS = {
    "shinjuku": "https://eiga.com/theater/13/130201/3322/",
    "tachikawa": "https://eiga.com/theater/13/130802/3290/",
    "minatomirai": "https://eiga.com/theater/14/140102/3289/",
}
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

def fetch_soup(url: str) -> Optional[BeautifulSoup]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15, verify=False)
        resp.raise_for_status()
        return BeautifulSoup(resp.content, "html.parser")
    except Exception as e:
        print(f"ERROR [Kino Cinema]: Failed to fetch {url} - {e}", file=sys.stderr)
        return None

def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()

def parse_detail_page(url: str) -> Dict:
    """
    Fetches detail page to extract Director, Year, Runtime, Country.
    """
    soup = fetch_soup(url)
    details = {
        "director": None,
        "year": None,
        "country": None,
        "runtime_min": None,
        "original_title": None,
    }
    if not soup:
        return details

    # Runtime and Year (in main visual info)
    # <div class="detail-main-visual__date">2025/08公開</div>
    date_div = soup.select_one(".detail-main-visual__date")
    if date_div:
        date_text = clean_text(date_div.get_text())
        m = re.search(r"(\d{4})", date_text)
        if m:
            # Guard: ignore if followed by month or 'Release' (公開)
            suffix_check = date_text[m.end():]
            if not re.match(r"[/年]\d+月", suffix_check) and "公開" not in suffix_check:
                details["year"] = m.group(1)

    # <span class="detail-main-visual__time">175分</span>
    time_span = soup.select_one(".detail-main-visual__time")
    if time_span:
        time_text = clean_text(time_span.get_text())
        m = re.search(r"(\d+)", time_text)
        if m:
            details["runtime_min"] = m.group(1)

    # Director and others in .movie-info
    # <section class="movie-info">
    #   <h5 class="heading-tertiary">監督</h5><p>李 相日</p>
    info_section = soup.select_one(".movie-info")
    if info_section:
        current_header = None
        for child in info_section.children:
            if child.name == "h5":
                current_header = clean_text(child.get_text())
            elif child.name == "p" and current_header:
                content = clean_text(child.get_text())
                if "監督" in current_header:
                    details["director"] = content
                elif "原題" in current_header:
                    details["original_title"] = content
                elif "製作国" in current_header or "国" in current_header: # Guessing header name
                    # Only if header explicitly says Country.
                    # The sample didn't show country header, but if it appears:
                    if len(content) < 20: # Sanity check
                        details["country"] = content
                current_header = None # Reset

    return details

def _parse_eigaland_day_rows(
    soup: BeautifulSoup,
    cinema_name_jp: str,
    cinema_site_url: str,
    date_iso: str,
) -> List[Dict]:
    rows: List[Dict] = []
    seen = set()
    for row in soup.select("div.cv-row"):
        name_tag = row.select_one("a.cv-row-name")
        if not name_tag:
            continue
        movie_title = clean_text(name_tag.get_text())
        if not movie_title:
            continue
        for chip in row.select("a.cv-chip"):
            raw_time = clean_text(chip.get_text(" ", strip=True))
            match = re.match(r"(\d{1,2}):(\d{2})", raw_time)
            if not match:
                continue
            showtime = f"{int(match.group(1)):02d}:{match.group(2)}"
            href = (chip.get("href") or "").strip()
            purchase_url = href if href.startswith("https://app.eigaland.com/booking") else None
            key = (date_iso, showtime, movie_title)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "cinema_name": cinema_name_jp,
                "cinema_site_url": cinema_site_url,
                "movie_title": movie_title,
                "movie_title_en": None,
                "date_text": date_iso,
                "showtime": showtime,
                "screen_name": "",
                "director": None,
                "year": None,
                "country": None,
                "runtime_min": None,
                "detail_page_url": cinema_site_url,
                "purchase_url": purchase_url,
            })
    return rows


def scrape_location_eigaland(location_slug: str, cinema_name_jp: str, max_days: int = 7) -> List[Dict]:
    """Fallback to Eigaland's public Kino Cinema page when kinocinema.jp blocks CI IPs."""
    cinema_id = EIGALAND_CINEMA_IDS.get(location_slug)
    if not cinema_id:
        return []
    cinema_site_url = f"{BASE_URL}/{location_slug}/"
    base_page_url = f"{EIGALAND_BASE_URL}/cinema/{cinema_id}"
    print(f"INFO [Kino Cinema]: Falling back to Eigaland for {cinema_name_jp} ({base_page_url})")
    first_soup = fetch_soup(base_page_url)
    if not first_soup:
        return []

    date_pairs: List[tuple[str, str]] = []
    seen_dates = set()
    for anchor in first_soup.select("a.cv-date[href]"):
        href = anchor.get("href") or ""
        m = re.search(r"date=(\d{4})/(\d{2})/(\d{2})", href)
        if not m:
            continue
        date_iso = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        if date_iso not in seen_dates:
            seen_dates.add(date_iso)
            date_pairs.append((date_iso, urljoin(base_page_url, href)))
    if not date_pairs:
        date_pairs = [(datetime.date.today().isoformat(), base_page_url)]

    all_rows: List[Dict] = []
    for idx, (date_iso, day_url) in enumerate(date_pairs[:max_days]):
        day_soup = first_soup if idx == 0 else fetch_soup(day_url)
        if not day_soup:
            continue
        all_rows.extend(_parse_eigaland_day_rows(day_soup, cinema_name_jp, cinema_site_url, date_iso))
    return all_rows


def _normalize_hhmm(value: str) -> str:
    m = re.match(r"^\s*(\d{1,2})\s*:\s*(\d{2})\s*$", value)
    if not m:
        return value.strip()
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _extract_eiga_cell_times(cell) -> List[str]:
    times: List[str] = []
    for span in cell.find_all("span"):
        txt = clean_text(span.get_text())
        if re.match(r"^\d{1,2}:\d{2}$", txt):
            t = _normalize_hhmm(txt)
            if t not in times:
                times.append(t)
    full_text = cell.get_text(" ", strip=True)
    range_pat = re.compile(r"(\d{1,2}:\d{2})\s*[~\u301c\uff5e\-–—]\s*(\d{1,2}:\d{2})")
    range_ends = {_normalize_hhmm(end) for _, end in range_pat.findall(full_text)}
    for raw_t in re.findall(r"\b\d{1,2}:\d{2}\b", full_text):
        t = _normalize_hhmm(raw_t)
        if t in range_ends:
            continue
        if t not in times:
            times.append(t)
    return times


def _parse_eiga_weekly_rows(
    soup: BeautifulSoup,
    cinema_name_jp: str,
    cinema_site_url: str,
    max_days: int = 7,
) -> List[Dict]:
    today = datetime.date.today()
    raw_rows: List[Dict] = []
    seen = set()
    for section in soup.select('section[id^="m"]'):
        title_tag = section.select_one("h2.title-xlarge a") or section.find(["h2", "h3"])
        if not title_tag:
            continue
        movie_title = clean_text(title_tag.get_text())
        if not movie_title:
            continue
        for cell in section.select("table.weekly-schedule td[data-date]"):
            date_key = (cell.get("data-date") or "").strip()
            if not re.match(r"^\d{8}$", date_key):
                continue
            try:
                day = datetime.date(int(date_key[:4]), int(date_key[4:6]), int(date_key[6:8]))
            except ValueError:
                continue
            if day < today:
                continue
            date_iso = day.isoformat()
            for showtime in _extract_eiga_cell_times(cell):
                key = (date_iso, showtime, movie_title)
                if key in seen:
                    continue
                seen.add(key)
                raw_rows.append({
                    "cinema_name": cinema_name_jp,
                    "cinema_site_url": cinema_site_url,
                    "movie_title": movie_title,
                    "movie_title_en": None,
                    "date_text": date_iso,
                    "showtime": showtime,
                    "screen_name": "",
                    "director": None,
                    "year": None,
                    "country": None,
                    "runtime_min": None,
                    "detail_page_url": cinema_site_url,
                    "purchase_url": None,
                })
    allowed_dates = set(sorted({r["date_text"] for r in raw_rows})[:max_days])
    rows = [r for r in raw_rows if r["date_text"] in allowed_dates]
    rows.sort(key=lambda r: (r["date_text"], r["showtime"], r["movie_title"]))
    return rows


def scrape_location_eiga(location_slug: str, cinema_name_jp: str, max_days: int = 7) -> List[Dict]:
    """Fallback to Eiga.com when both kinocinema.jp and Eigaland block CI IPs."""
    eiga_url = EIGA_THEATER_URLS.get(location_slug)
    if not eiga_url:
        return []
    cinema_site_url = f"{BASE_URL}/{location_slug}/"
    print(f"INFO [Kino Cinema]: Falling back to Eiga.com for {cinema_name_jp} ({eiga_url})")
    soup = fetch_soup(eiga_url)
    if not soup:
        return []
    return _parse_eiga_weekly_rows(soup, cinema_name_jp, cinema_site_url, max_days=max_days)


def _scrape_location_fallbacks(location_slug: str, cinema_name_jp: str, max_days: int = 7) -> List[Dict]:
    rows = scrape_location_eigaland(location_slug, cinema_name_jp, max_days=max_days)
    if rows:
        return rows
    return scrape_location_eiga(location_slug, cinema_name_jp, max_days=max_days)


def scrape_location(location_slug: str, cinema_name_jp: str, max_days: int = 7) -> List[Dict]:
    url = f"{BASE_URL}/{location_slug}/"
    print(f"INFO [Kino Cinema]: Scraping {cinema_name_jp} ({url})")
    soup = fetch_soup(url)
    if not soup:
        return _scrape_location_fallbacks(location_slug, cinema_name_jp, max_days=max_days)

    # Get today's date
    today = datetime.date.today()
    date_text_iso = today.isoformat() # e.g. "2026-01-14"

    # Find the active schedule container
    # The HTML structure seems to have multiple .schedule__item but usually only the current day is populated in the initial HTML?
    # Actually, the user's snippet showed:
    # <div class="schedule__item"> ... content ... </div> (Implicitly active?)
    # or <div class="schedule__item -active">?
    # I'll look for ALL .schedule__item that contain .schedule__movie.
    
    schedule_items = soup.select(".schedule__item")
    
    # We need to figure out WHICH day corresponds to which item if there are multiple populated.
    # The day buttons have index.
    # <li class="schedule__day-btn -current"> matches the active item index?
    # Usually tabs work by index.
    # But if only one is populated (as I suspected from curl output), I can just scrape whatever I find.
    # However, to be safe, let's assume the FIRST populated item corresponds to the FIRST button (Today).
    
    # Let's find the first item with movies.
    target_item = None
    for item in schedule_items:
        if item.select(".schedule__movie"):
            target_item = item
            break
    
    if not target_item:
        print(f"WARN [Kino Cinema]: No schedule found on page for {location_slug}.")
        return _scrape_location_fallbacks(location_slug, cinema_name_jp, max_days=max_days)

    # Parse movies
    results = []
    
    # Cache detail pages to avoid refetching
    detail_cache = {}

    for movie_div in target_item.select(".schedule__movie"):
        title_tag = movie_div.select_one(".schedule__title a")
        if not title_tag:
            # Maybe title is just text?
            title_tag = movie_div.select_one(".schedule__title")
        
        if not title_tag:
            continue

        movie_title = clean_text(title_tag.get_text())
        detail_rel_url = title_tag.get("href") if title_tag.name == "a" else None
        
        # Parse screens and times
        # A movie can have multiple screens listed?
        # Structure: .schedule__movie > .schedule__screen > ul > li
        
        screens = movie_div.select(".schedule__screen")
        for screen_div in screens:
            screen_name_tag = screen_div.select_one(".schedule__screen-name")
            screen_name = clean_text(screen_name_tag.get_text()) if screen_name_tag else ""
            # e.g. "THEATER 1 294席" -> "THEATER 1"
            screen_name = re.sub(r"\s*\d+席.*", "", screen_name).strip()

            for li in screen_div.select("ul.schedule__time-selecter li"):
                # Times: <em class="schedule__start-time">12:20</em>
                start_time_tag = li.select_one(".schedule__start-time")
                if not start_time_tag:
                    continue
                
                showtime = clean_text(start_time_tag.get_text())
                if not re.match(r"\d{1,2}:\d{2}", showtime):
                    continue

                booking_link = li.select_one('a[href*="eigaland.com/booking"]')
                purchase_url = booking_link.get("href") if booking_link else None

                # Details
                details = {}
                if detail_rel_url:
                    full_detail_url = urljoin(BASE_URL, detail_rel_url)
                    if full_detail_url not in detail_cache:
                        print(f"INFO [Kino Cinema]: Fetching details for {movie_title}")
                        detail_cache[full_detail_url] = parse_detail_page(full_detail_url)
                    details = detail_cache[full_detail_url]
                
                results.append({
                    "cinema_name": cinema_name_jp,
                    "cinema_site_url": url,
                    "movie_title": movie_title,
                    "movie_title_en": details.get("original_title"),
                    "date_text": date_text_iso,
                    "showtime": showtime,
                    "screen_name": screen_name,
                    "director": details.get("director"),
                    "year": details.get("year"),
                    "country": details.get("country"),
                    "runtime_min": details.get("runtime_min"),
                    "detail_page_url": full_detail_url if detail_rel_url else url,
                    "purchase_url": purchase_url,
                })

    if not results:
        return _scrape_location_fallbacks(location_slug, cinema_name_jp, max_days=max_days)
    return results

def scrape_kino_cinema() -> List[Dict]:
    all_data = []
    for slug, name in LOCATIONS.items():
        all_data.extend(scrape_location(slug, name))
    return all_data

if __name__ == "__main__":
    data = scrape_kino_cinema()
    print(f"Found {len(data)} showings.")
    if data:
        print(data[0])
