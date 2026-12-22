"""
athenee_francais_module.py — Scraper for Athénée Français Cultural Center (Tokyo)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from typing import List, Dict, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# --- Constants ---
CINEMA_NAME = "アテネ・フランセ文化センター"
BASE_URL = "https://athenee.net/culturalcenter/"
SCHEDULE_INDEX_URL = urljoin(BASE_URL, "schedule/schedule.html")

# --- Helper Functions ---

def _fetch_soup(url: str) -> Optional[BeautifulSoup]:
    """Fetches a URL and returns a BeautifulSoup object."""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        # Athénée Français site uses UTF-8 usually, but let's be safe
        response.encoding = response.apparent_encoding or 'utf-8'
        return BeautifulSoup(response.text, 'html.parser')
    except requests.RequestException as e:
        print(f"ERROR: [{CINEMA_NAME}] Could not fetch {url}: {e}", file=sys.stderr)
        return None

def _clean_text(text: str) -> str:
    """Normalizes whitespace."""
    if not text: return ""
    return " ".join(text.split())

def _extract_workshop_screenings(
    col_text: str, date_iso: str, url: str, default_start_time: Optional[str]
) -> List[Dict]:
    """Extract screenings listed under '上映作品：『…』' in single-column workshop tables."""
    if "上映作品" not in col_text:
        return []
    time_match = re.search(
        r"(\d{1,2})\s*[:：]\s*(\d{2})\s*(?:講座|上映)?開始", col_text
    )
    if time_match:
        time_str = f"{int(time_match.group(1)):02d}:{time_match.group(2)}"
    elif default_start_time:
        time_str = default_start_time
    else:
        return []

    after_label = re.split(r"上映作品\s*[：:]", col_text, maxsplit=1)[1]
    after_label = re.split(r">>>|※|写真集展示|トーク[：:]|シンポジウム[：:]", after_label, maxsplit=1)[0]

    items: List[Dict] = []
    matches = list(re.finditer(r"『([^『』]+)』", after_label))
    for idx, match in enumerate(matches):
        movie_title = _clean_text(match.group(1))
        if not movie_title:
            continue
        tail_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(after_label)
        tail = after_label[match.end():tail_end]
        year_m = re.search(r"\b(19\d{2}|20\d{2})\b", tail)
        runtime_m = re.search(r"(\d{2,3})\s*分", tail)
        items.append({
            "cinema_name": CINEMA_NAME,
            "movie_title": movie_title,
            "date_text": date_iso,
            "showtime": time_str,
            "detail_page_url": url,
            "director": "",
            "year": year_m.group(1) if year_m else "",
            "country": "",
            "runtime_min": runtime_m.group(1) if runtime_m else "",
            "synopsis": "",
            "movie_title_en": "",
        })
    return items


def _parse_program_page(url: str, year_context: int) -> List[Dict]:
    """Scrapes a specific program page for showtimes."""
    soup = _fetch_soup(url)
    if not soup: return []

    showings = []
    
    # Try to find the year in the page if context is shaky
    # Usually h2 has something like "2025年12月18日（木）―20日（土）"
    h2_text = ""
    h2_tag = soup.find('h2')
    if h2_tag:
        h2_text = _clean_text(h2_tag.get_text())
        year_match = re.search(r'(\d{4})年', h2_text)
        if year_match:
            year_context = int(year_match.group(1))

    page_text = _clean_text(soup.get_text(" ", strip=True))
    default_time_match = re.search(
        r"各回\s*(?:\d{1,2}\s*[:：]\s*\d{2}\s*開場\s*[／/]\s*)?(\d{1,2})\s*[:：]\s*(\d{2})\s*(?:講座|上映)?開始",
        page_text,
    )
    default_start_time = (
        f"{int(default_time_match.group(1)):02d}:{default_time_match.group(2)}"
        if default_time_match
        else None
    )

    # Find all date spans
    date_spans = soup.find_all('span', class_='date')
    for span in date_spans:
        date_text = _clean_text(span.get_text())
        span_year_match = re.search(r'(\d{4})年', date_text)
        span_year = int(span_year_match.group(1)) if span_year_match else year_context
        # Format: "12月18日（木）" (take the last match when a rescheduled date follows a crossed-out date)
        md_matches = list(re.finditer(r'(\d{1,2})月(\d{1,2})日', date_text))
        if not md_matches: continue
        m = md_matches[-1]
        
        month, day = int(m.group(1)), int(m.group(2))
        try:
            date_obj = datetime(span_year, month, day).date()
        except ValueError:
            continue

        # The schedule table usually follows the date span or its parent p
        table = span.find_next('table', class_='schedule')
        if not table:
            # Sometimes it's inside a p or after a br
            table = span.parent.find_next('table', class_='schedule')
            
        if table:
            rows = table.find_all('tr')
            for row in rows:
                cols = row.find_all('td')
                if len(cols) == 1:
                    col_text = _clean_text(cols[0].get_text(" ", strip=True))
                    showings.extend(
                        _extract_workshop_screenings(
                            col_text, date_obj.isoformat(), url, default_start_time
                        )
                    )
                    continue
                if len(cols) < 2: continue
                
                time_str = _clean_text(cols[0].get_text())
                # Validate time format HH:MM
                if not re.match(r'\d{1,2}:\d{2}', time_str):
                    continue
                
                # Title column
                title_col = cols[1]
                # Skip if it's a talk/lecture (usually contains 'トーク' or '対談')
                col_text = _clean_text(title_col.get_text())
                if re.search(r'トーク|対談|講演|講義|オンライントーク|シンポジウム', col_text):
                    continue
                
                # Title is often in span.futo or just text.
                # Double bills list multiple quoted titles (<span class="futo">『A』</span>+<span class="futo">『B』</span>),
                # while post-screening masterclasses use an unquoted <span class="futo"> after the quoted film title.
                futos = title_col.find_all('span', class_='futo')
                quoted_titles: List[str] = []
                for futo_tag in futos:
                    futo_text = _clean_text(futo_tag.get_text())
                    q_match = re.fullmatch(r'『([^『』]+)』', futo_text)
                    if q_match:
                        cleaned_q = _clean_text(q_match.group(1))
                        if cleaned_q:
                            quoted_titles.append(cleaned_q)

                if quoted_titles:
                    movie_titles = quoted_titles
                else:
                    if futos:
                        movie_title = _clean_text(futos[0].get_text())
                    else:
                        movie_title = col_text
                    # Strip brackets if present: 『タイトル』 -> タイトル
                    movie_title = re.sub(r'^『(.*?)』$', r'\1', movie_title)
                    movie_titles = [movie_title] if movie_title else []

                for movie_title in movie_titles:
                    showings.append({
                        "cinema_name": CINEMA_NAME,
                        "movie_title": movie_title,
                        "date_text": date_obj.isoformat(),
                        "showtime": time_str,
                        "detail_page_url": url,
                        "director": "",  # Optional enrichment
                        "year": "",
                        "country": "",
                        "runtime_min": "",
                        "synopsis": "",
                        "movie_title_en": ""
                    })

    return showings

QUARTER_PATTERNS = (
    "1月.2月.3月",
    "4月.5月.6月",
    "7月.8月.9月",
    "10月.11月.12月",
)


def _quarter_targets(today: date) -> List[tuple[int, str]]:
    """Return (year, label) pairs for the current quarter and the next quarter."""
    q_idx = (today.month - 1) // 3
    next_q_idx = (q_idx + 1) % 4
    next_year = today.year + (1 if q_idx == 3 else 0)
    return [
        (today.year, QUARTER_PATTERNS[q_idx]),
        (next_year, QUARTER_PATTERNS[next_q_idx]),
    ]


def _collect_all_showings(today: date) -> Optional[List[Dict]]:
    """Collect all parsed showings (past and future) from the current and next quarter indexes."""
    print(f"INFO: [{CINEMA_NAME}] Fetching index: {SCHEDULE_INDEX_URL}")
    soup = _fetch_soup(SCHEDULE_INDEX_URL)
    if not soup:
        return None

    all_showings: List[Dict] = []

    # Find links to quarterly schedules in div#year blocks.
    year_divs = soup.find_all('div', id='year')
    quarter_links: List[tuple[str, int]] = []
    seen_quarters: set[str] = set()

    for q_year, quarter_pattern in _quarter_targets(today):
        for ydiv in year_divs:
            h1 = ydiv.find('h1')
            if not h1:
                continue
            year_text = _clean_text(h1.get_text())
            if str(q_year) in year_text:
                for a in ydiv.find_all('a', href=True):
                    if quarter_pattern in _clean_text(a.get_text()):
                        q_url = urljoin(SCHEDULE_INDEX_URL, a['href'])
                        if q_url not in seen_quarters:
                            seen_quarters.add(q_url)
                            quarter_links.append((q_url, q_year))
                        break

    if not quarter_links and year_divs:
        first_a = year_divs[0].find('a', href=True)
        if first_a:
            fallback_year = today.year
            year_h1 = year_divs[0].find('h1')
            if year_h1:
                m = re.search(r'(\d{4})', year_h1.get_text())
                if m:
                    fallback_year = int(m.group(1))
            quarter_links.append((urljoin(SCHEDULE_INDEX_URL, first_a['href']), fallback_year))

    if not quarter_links:
        print(f"WARN: [{CINEMA_NAME}] No quarterly schedule link found.")
        return None

    # Map program_url -> quarter year context while preserving discovery order.
    program_links: Dict[str, int] = {}
    fetched_any_quarter = False

    for q_url, q_year in quarter_links:
        print(f"INFO: [{CINEMA_NAME}] Fetching quarter: {q_url}")
        q_soup = _fetch_soup(q_url)
        if not q_soup:
            continue
        fetched_any_quarter = True

        # Program pages are linked in div#headline div#article
        headline = q_soup.find('div', id='headline')
        if headline:
            articles = headline.find_all('div', id='article')
            for art in articles:
                a = art.find('a', href=re.compile(r'/program/'))
                if a:
                    p_url = urljoin(q_url, a['href'])
                    program_links.setdefault(p_url, q_year)

    if not fetched_any_quarter:
        return None

    # Also check the schedule.html page itself as it sometimes lists upcoming events
    articles_index = soup.find_all('div', id='article')
    for art in articles_index:
        a = art.find('a', href=re.compile(r'/program/'))
        if a:
            p_url = urljoin(SCHEDULE_INDEX_URL, a['href'])
            program_links.setdefault(p_url, today.year)

    for p_url, p_year in program_links.items():
        print(f"INFO: [{CINEMA_NAME}] Scoping program: {p_url}")
        showings = _parse_program_page(p_url, p_year)
        all_showings.extend(showings)

    return all_showings


def current_closure_reason(today: Optional[date] = None) -> Optional[str]:
    """Verify an empty Athénée Français programme window against the live schedule.

    Returns a reason only when the schedule index and quarter page are
    reachable, at least one recent historical screening parses (proving the
    markup hasn't drifted), zero upcoming screenings exist, and the latest
    listed screening is within the past 120 days.
    """
    jst = timezone(timedelta(hours=9))
    today_date = today or datetime.now(timezone.utc).astimezone(jst).date()
    today_iso = today_date.isoformat()

    all_showings = _collect_all_showings(today_date)
    if not all_showings:
        return None

    parsed_dates = [s.get("date_text") or "" for s in all_showings if s.get("date_text")]
    if not parsed_dates:
        return None

    latest_iso = max(parsed_dates)
    if latest_iso >= today_iso:
        return None

    try:
        latest_date = date.fromisoformat(latest_iso)
    except ValueError:
        return None
    if (today_date - latest_date).days > 120:
        return None

    return (
        "Official schedule lists no upcoming screenings "
        f"(latest listed: {latest_iso})."
    )


def scrape_athenee_francais() -> List[Dict]:
    """
    Main entry point for the Athénée Français scraper.
    """
    JST = timezone(timedelta(hours=9))
    today = datetime.now(timezone.utc).astimezone(JST).date()
    all_showings = _collect_all_showings(today)
    if not all_showings:
        return []

    # Keep showtimes from today onwards
    future_showings = [s for s in all_showings if s['date_text'] >= today.isoformat()]

    # Sort and deduplicate
    unique_showings = list({(s["date_text"], s["movie_title"], s["showtime"]): s for s in future_showings}.values())
    unique_showings.sort(key=lambda x: (x.get('date_text', ''), x.get('showtime', '')))

    print(f"INFO: [{CINEMA_NAME}] Collected {len(unique_showings)} unique showings.")
    return unique_showings

if __name__ == '__main__':
    # Test execution
    data = scrape_athenee_francais()
    print(json.dumps(data, ensure_ascii=False, indent=2))
