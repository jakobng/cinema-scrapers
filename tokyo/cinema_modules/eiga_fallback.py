"""Shared Eiga.com weekly-schedule fallback for Tokyo cinema scrapers.

Used only when a cinema's official website is unreachable (e.g. CI runner IP
timeouts) so the dedicated module continues emitting clean rows with the
venue's canonical official site and detail URLs rather than failing with 0 rows.
"""
from __future__ import annotations

import re
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

import requests
from bs4 import BeautifulSoup

JST = timezone(timedelta(hours=9))
DEFAULT_TIMEOUT = 20
EIGA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}
_TIME_RANGE_RE = re.compile(r"(\d{1,2}:\d{2})\s*[~\u301c\uff5e\-–—]\s*(\d{1,2}:\d{2})")


def _today_jst() -> date:
    return datetime.now(JST).date()


def is_retryable_request_error(exc: requests.RequestException) -> bool:
    """Return False for HTTP 4xx client errors (like 404), True for network/5xx errors."""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return exc.response.status_code >= 500
    return True


def fetch_eiga_soup(url: str, *, timeout: int = DEFAULT_TIMEOUT) -> Optional[BeautifulSoup]:
    """Fetch an Eiga.com theater page as UTF-8 BeautifulSoup."""
    try:
        response = requests.get(url, headers=EIGA_HEADERS, timeout=timeout)
        response.raise_for_status()
        return BeautifulSoup(response.content, "html.parser")
    except requests.RequestException as exc:
        print(f"ERROR: [Eiga fallback] Could not fetch {url}: {exc}", file=sys.stderr)
        return None


def _normalize_hhmm(value: str) -> str:
    match = re.match(r"^\s*(\d{1,2})\s*:\s*(\d{2})\s*$", value)
    if not match:
        return value.strip()
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _extract_cell_times(cell) -> List[str]:
    times: List[str] = []
    for span in cell.find_all("span"):
        txt = span.get_text(strip=True)
        if re.match(r"^\d{1,2}:\d{2}$", txt):
            t = _normalize_hhmm(txt)
            if t not in times:
                times.append(t)

    full_text = cell.get_text(" ", strip=True)
    range_ends = {_normalize_hhmm(end) for _, end in _TIME_RANGE_RE.findall(full_text)}
    for raw_t in re.findall(r"\b\d{1,2}:\d{2}\b", full_text):
        t = _normalize_hhmm(raw_t)
        if t in range_ends:
            continue
        if t not in times:
            times.append(t)
    return times


def parse_eiga_weekly_rows(
    soup: BeautifulSoup,
    *,
    cinema_name: str,
    cinema_site_url: str,
    detail_page_url: Optional[str] = None,
    max_days: int = 7,
    today: Optional[date] = None,
) -> List[Dict]:
    """Parse an Eiga.com theater weekly-schedule page into standard showing dicts."""
    today_date = today or _today_jst()
    canonical_detail = detail_page_url or cinema_site_url
    raw_rows: List[Dict] = []
    seen = set()

    for section in soup.select('section[id^="m"]'):
        title_tag = section.select_one("h2.title-xlarge a") or section.find(["h2", "h3"])
        if not title_tag:
            continue
        movie_title = re.sub(
            r"\s+",
            " ",
            unicodedata.normalize("NFC", title_tag.get_text()),
        ).strip()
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
            if day < today_date:
                continue

            date_iso = day.isoformat()
            for showtime in _extract_cell_times(cell):
                key = (date_iso, showtime, movie_title)
                if key in seen:
                    continue
                seen.add(key)
                raw_rows.append({
                    "cinema_name": cinema_name,
                    "cinema_site_url": cinema_site_url,
                    "movie_title": movie_title,
                    "movie_title_en": None,
                    "date_text": date_iso,
                    "showtime": showtime,
                    "director": None,
                    "year": None,
                    "country": None,
                    "runtime_min": None,
                    "synopsis": None,
                    "detail_page_url": canonical_detail,
                    "purchase_url": None,
                })

    allowed_dates = set(sorted({r["date_text"] for r in raw_rows})[:max_days])
    rows = [r for r in raw_rows if r["date_text"] in allowed_dates]
    rows.sort(key=lambda r: (r["date_text"], r["showtime"], r["movie_title"]))
    return rows


def scrape_eiga_theater_fallback(
    eiga_url: str,
    *,
    cinema_name: str,
    cinema_site_url: str,
    detail_page_url: Optional[str] = None,
    max_days: int = 7,
    today: Optional[date] = None,
) -> List[Dict]:
    """Fetch and parse an Eiga.com theater weekly schedule as a CI fallback."""
    print(f"INFO: [{cinema_name}] Falling back to Eiga.com: {eiga_url}")
    soup = fetch_eiga_soup(eiga_url)
    if soup is None:
        return []
    rows = parse_eiga_weekly_rows(
        soup,
        cinema_name=cinema_name,
        cinema_site_url=cinema_site_url,
        detail_page_url=detail_page_url,
        max_days=max_days,
        today=today,
    )
    print(f"INFO: [{cinema_name}] Collected {len(rows)} unique future showings from Eiga.com fallback.")
    return rows
