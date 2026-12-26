from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE_ORIGIN = "https://culture.institutfrancais.jp"
# Restrict the listing at source.  The unscoped cinema feed also contains
# events in Fukuoka, Kyoto, Yokohama, and other Institut francais venues.
BASE_URL = f"{BASE_ORIGIN}/event?taxonomy=cinema&host=tokyo"
PAST_EVENTS_URL = f"{BASE_ORIGIN}/event?host=tokyo&taxonomy=cinema&status=status02"
EVENT_API_URL = f"{BASE_ORIGIN}/wp-json/wp/v2/event"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
}
TOKYO_HOST_ID = 39
CINEMA_TAXONOMY_ID = 20
CINEMA_NAME = "アンスティチュ・フランセ東京"
CACHE_PATH = Path(__file__).resolve().parents[1] / "data" / "institut_francais_cache.json"
EVENT_URL_RE = re.compile(r"/event/[^/?#]+")
DATE_TIME_RE = re.compile(
    r"(?:(?P<year>20\d{2})\s*年\s*)?"
    r"(?P<month>\d{1,2})\s*(?:月|[./])\s*"
    r"(?P<day>\d{1,2})\s*(?:日)?"
    r"(?:\s*[（(][^）)]*[）)])?"
    r"[^\d]{0,20}"
    r"(?P<hour>\d{1,2})\s*[:：]\s*(?P<minute>\d{2}|[oO]0)"
)
TIME_SIGNAL_RE = re.compile(
    r"(?:\d{1,2}\s*[:：]\s*(?:\d{2}|[oO]0))|(?<!\d)(?:[01]?\d|2[0-3])\s*時(?!間|代|期)"
)
EVENT_BOX_START_DATE_RE = re.compile(
    r"(20\d{2})\s*(?:年|[./])\s*(\d{1,2})\s*(?:月|[./])\s*(\d{1,2})\s*(?:日)?"
)


def clean_text(text: str) -> str:
    """Normalize whitespace."""
    return re.sub(r"\s+", " ", text).strip()


def fetch_soup(url: str) -> Optional[BeautifulSoup]:
    """Fetch a URL and return a BeautifulSoup object, or None on error."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "html.parser")
    except requests.RequestException as e:
        print(f"ERROR: [{CINEMA_NAME}] Could not fetch {url}: {e}", file=sys.stderr)
        return None


def fetch_event_records() -> List[Dict]:
    """Fetch Tokyo cinema events from the site's public WordPress API."""
    try:
        resp = requests.get(
            EVENT_API_URL,
            params={
                "event-host": TOKYO_HOST_ID,
                "event-taxonomy": CINEMA_TAXONOMY_ID,
                "per_page": 100,
                "orderby": "date",
                "order": "desc",
                "_fields": "link,title,content,_eventorganiser_schedule_start_start",
            },
            headers=HEADERS,
            timeout=20,
        )
        resp.raise_for_status()
        records = resp.json()
        return records if isinstance(records, list) else []
    except (requests.RequestException, ValueError) as e:
        print(f"ERROR: [{CINEMA_NAME}] Could not fetch event API: {e}", file=sys.stderr)
        return []


def _read_event_cache(today_iso: str) -> List[Dict]:
    """Keep published future screenings available when XServer blocks CI hosts."""
    try:
        cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(cached, list):
        return []
    rows = [row for row in cached if row.get("date_text", "") >= today_iso]
    if rows:
        print(
            f"INFO: [{CINEMA_NAME}] Using {len(rows)} cached future showings; "
            "the live host was unavailable"
        )
    return rows


def _write_event_cache(rows: List[Dict]) -> None:
    """Refresh the tracked fallback after a successful live scrape."""
    if not rows:
        return
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as e:
        print(f"WARNING: [{CINEMA_NAME}] Could not refresh fallback cache: {e}")


def _event_year(text: str) -> int:
    """Return the event year printed on the page, falling back to this year."""
    match = re.search(r"(20\d{2})\s*年\s*\d{1,2}\s*月", text or "")
    return int(match.group(1)) if match else datetime.now().year


def _date_time_matches(
    text: str, reference_year: Optional[int] = None
) -> List[tuple[str, str]]:
    """Parse the date formats currently used by Institut francais event pages."""
    results: List[tuple[str, str]] = []
    current = datetime.now()
    for match in DATE_TIME_RE.finditer(text or ""):
        parts = match.groupdict()
        month = int(parts["month"])
        day = int(parts["day"])
        hour = int(parts["hour"])
        minute = int(parts["minute"].lower().replace("o", "0"))
        if parts["year"]:
            year = int(parts["year"])
        elif reference_year is not None:
            year = reference_year
        elif month < current.month and current.month > 10:
            year = current.year + 1
        else:
            year = current.year

        try:
            date_value = datetime(year, month, day)
        except ValueError:
            continue
        if hour > 23 or minute > 59:
            continue
        results.append((date_value.date().isoformat(), f"{hour:02d}:{minute:02d}"))
    return results


def parse_peatix_link_text(
    text: str, reference_year: Optional[int] = None
) -> Optional[tuple[str, str]]:
    """
    Parse text like '1月16日(金) 16:00'
    Returns (date_iso, time_str)
    """
    matches = _date_time_matches(text, reference_year=reference_year)
    return matches[0] if matches else None


def _extract_event_title(soup: BeautifulSoup, fallback_title: str) -> str:
    if fallback_title and len(fallback_title) > 2:
        return fallback_title
    for selector in ("h1", ".title-main", ".entry-title", "h2"):
        title_tag = soup.select_one(selector)
        if title_tag:
            title_text = clean_text(title_tag.get_text())
            if title_text:
                return title_text
    return fallback_title


def _page_mentions_tokyo(soup: BeautifulSoup) -> bool:
    """Check the structured venue field, avoiding the site's global footer text."""
    for wrap in soup.select(".event-box .wrap"):
        label = wrap.select_one(".title-box")
        if not label or clean_text(label.get_text()) not in {"場所", "会場"}:
            continue
        venue = wrap.select_one(".text-box")
        venue_text = clean_text(venue.get_text()) if venue else ""
        return any(marker in venue_text for marker in ("東京日仏学院", "エスパス・イマージュ"))
    # The source listing is already host-filtered, so events without a venue
    # field are safer to keep than to silently discard.
    return True


def _extract_datetimes_from_text(
    text: str, reference_year: Optional[int] = None
) -> List[tuple[str, str]]:
    return _date_time_matches(text, reference_year=reference_year)


def _is_schedule_heading(text: str) -> bool:
    normalized = clean_text(text).strip("：: 　")
    return not normalized or normalized in {"上映日時", "上映時間", "日時", "スケジュール"}


def _screening_title(node, event_title: str) -> str:
    """Find the film or programme heading associated with a showtime node."""
    container = node.find_parent("div", class_="text-box")
    h3_fallback = ""
    for heading in node.find_all_previous(["h2", "h3"]):
        if container is not None and heading.find_parent("div", class_="text-box") is not container:
            continue
        heading_text = clean_text(heading.get_text())
        if _is_schedule_heading(heading_text):
            continue
        if heading.name == "h2":
            if "プログラム" in heading_text and event_title:
                return f"{event_title} — {heading_text}"
            return heading_text
        if not h3_fallback:
            h3_fallback = heading_text
    return h3_fallback or event_title


def _listing(
    *,
    title: str,
    date_iso: str,
    time_str: str,
    detail_url: str,
    event_title: str,
    purchase_url: Optional[str],
) -> Dict:
    return {
        "cinema_name": CINEMA_NAME,
        "movie_title": title,
        "movie_title_en": None,
        "director": None,
        "year": None,
        "country": None,
        "runtime_min": None,
        "date_text": date_iso,
        "showtime": time_str,
        "detail_page_url": detail_url,
        "program_title": event_title,
        "purchase_url": purchase_url,
    }


def scrape_event_page(
    url: str,
    event_title: str,
    soup: Optional[BeautifulSoup] = None,
    reference_year: Optional[int] = None,
) -> List[Dict]:
    """
    Extract specific screenings from an event detail page.
    """
    results = []
    soup = soup or fetch_soup(url)
    if not soup:
        return results

    page_text = soup.get_text(" ", strip=True)
    if not _page_mentions_tokyo(soup):
        return results

    event_title = _extract_event_title(soup, event_title)
    reference_year = reference_year or _event_year(page_text)
    seen = set()

    # Specific screenings are often in 'text-box' or 'detail-box'
    # and usually linked to Peatix.
    peatix_links = soup.find_all("a", href=lambda h: h and "peatix.com" in h)
    
    for link in peatix_links:
        link_text = clean_text(link.get_text())
        parsed = parse_peatix_link_text(link_text, reference_year=reference_year)
        if not parsed:
            continue
        
        date_iso, time_str = parsed
        
        movie_title = _screening_title(link, event_title)
        key = (date_iso, time_str, movie_title)
        if key not in seen:
            seen.add(key)
            results.append(
                _listing(
                    title=movie_title,
                    date_iso=date_iso,
                    time_str=time_str,
                    detail_url=url,
                    event_title=event_title,
                    purchase_url=link["href"],
                )
            )

    # Some programmes publish their schedule before individual Peatix tickets
    # go on sale. Parse dated paragraphs as well, but skip Peatix paragraphs
    # already handled above.
    schedule_nodes = soup.select(".detail-box p, .detail-box li")
    # WordPress REST returns the post body fragment without the theme's
    # outer .detail-box wrapper.
    if not schedule_nodes:
        schedule_nodes = soup.select("p, li")
    for node in schedule_nodes:
        if node.find("a", href=lambda h: h and "peatix.com" in h):
            continue
        node_text = clean_text(node.get_text(" ", strip=True))
        for date_iso, time_str in _extract_datetimes_from_text(
            node_text, reference_year=reference_year
        ):
            movie_title = _screening_title(node, event_title)
            key = (date_iso, time_str, movie_title)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                _listing(
                    title=movie_title,
                    date_iso=date_iso,
                    time_str=time_str,
                    detail_url=url,
                    event_title=event_title,
                    purchase_url=None,
                )
            )

    return results


def _archive_card_dates(text: str) -> List[date]:
    """Parse dates like '2026/12/08' or '2026/11/27 - 12/06' from archive cards."""
    dates: List[date] = []
    for m in re.finditer(
        r"(20\d{2})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})"
        r"(?:\s*[-–—〜～]\s*(?:(20\d{2})\s*/\s*)?(\d{1,2})\s*/\s*(\d{1,2}))?",
        text or "",
    ):
        y1, m1, d1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            start = date(y1, m1, d1)
            dates.append(start)
        except ValueError:
            continue
        if m.group(5) and m.group(6):
            m2, d2 = int(m.group(5)), int(m.group(6))
            y2 = int(m.group(4)) if m.group(4) else (y1 + 1 if m2 < m1 else y1)
            try:
                dates.append(date(y2, m2, d2))
            except ValueError:
                pass
    return dates


def _unscheduled_upcoming_start_date(card, today_date: date) -> Optional[date]:
    """Return a future start date iff an upcoming card is an advance teaser with no showtimes.

    Fails closed (returns None) whenever the detail page is unreachable, lacks the
    expected .detail-box/.event-box structure, has already started, or contains any
    showtime/clock-hour text, individual Peatix event link, or PDF schedule link.
    """
    event_url = card.get("href")
    if not event_url:
        link_tag = card.select_one("a[href]")
        event_url = link_tag.get("href") if link_tag else None
    if not event_url:
        return None
    event_url = urljoin(BASE_ORIGIN, event_url)
    if urlparse(event_url).netloc != urlparse(BASE_ORIGIN).netloc:
        return None
    if not EVENT_URL_RE.search(urlparse(event_url).path):
        return None

    detail_soup = fetch_soup(event_url)
    if detail_soup is None:
        return None
    detail_box = detail_soup.select_one(".detail-box")
    if detail_box is None or not detail_soup.select(".event-box .wrap"):
        return None
    if not _page_mentions_tokyo(detail_soup):
        return None

    start_date: Optional[date] = None
    for wrap in detail_soup.select(".event-box .wrap"):
        label = wrap.select_one(".title-box")
        if not label or clean_text(label.get_text()) not in {"日程", "日時", "会期", "開催日"}:
            continue
        text_box = wrap.select_one(".text-box")
        schedule_text = clean_text(text_box.get_text(" ", strip=True)) if text_box else ""
        match = EVENT_BOX_START_DATE_RE.search(schedule_text)
        if match:
            try:
                start_date = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            except ValueError:
                return None
            break

    if start_date is None or start_date <= today_date:
        return None

    detail_text = clean_text(detail_box.get_text(" ", strip=True))
    if TIME_SIGNAL_RE.search(detail_text):
        return None

    for link in detail_box.select("a[href]"):
        href = (link.get("href") or "").strip().lower()
        if "peatix.com/event/" in href:
            return None
        if urlparse(href).path.endswith(".pdf"):
            return None

    if scrape_event_page(event_url, "", soup=detail_soup):
        return None

    return start_date


def _html_archive_closure_reason(today_date: date) -> Optional[str]:
    """Fallback empty-programme check when XServer blocks /wp-json/ from CI."""
    upcoming_soup = fetch_soup(BASE_URL)
    if upcoming_soup is None:
        return None

    upcoming_text = clean_text(upcoming_soup.get_text(" ", strip=True))
    if "東京日仏学院" not in upcoming_text or "映画" not in upcoming_text:
        return None

    upcoming_cards = upcoming_soup.select(".article-item")
    upcoming_starts: List[date] = []
    if upcoming_cards:
        for card in upcoming_cards:
            start = _unscheduled_upcoming_start_date(card, today_date)
            if start is None:
                return None
            upcoming_starts.append(start)
    elif not upcoming_soup.select_one(".no-result") and "見つかりませんでした" not in upcoming_text:
        return None

    past_soup = fetch_soup(PAST_EVENTS_URL)
    if past_soup is None:
        return None

    parsed_dates: List[date] = []
    for card in past_soup.select(".article-item"):
        card_text = clean_text(card.get_text(" ", strip=True))
        if not any(marker in card_text for marker in ("東京日仏学院", "エスパス・イマージュ")):
            continue
        parsed_dates.extend(_archive_card_dates(card_text))

    if not parsed_dates:
        return None

    latest_date = max(parsed_dates)
    if latest_date >= today_date or (today_date - latest_date).days > 90:
        return None

    if upcoming_starts:
        next_start = min(upcoming_starts)
        return (
            "Official Tokyo cinema archive lists only advance programme(s) "
            f"starting {next_start.isoformat()} with no screening times published yet "
            f"(latest listed: {latest_date.isoformat()})."
        )

    return (
        "Official Tokyo cinema archive lists no upcoming screenings "
        f"(latest listed: {latest_date.isoformat()})."
    )


def current_closure_reason(today: Optional[date] = None) -> Optional[str]:
    """Verify an empty Tokyo cinema programme window via the live WP API or archive HTML.

    Returns a reason only when the API (or, if blocked on CI, the official
    HTML archive) is reachable, contains no future scheduled Tokyo cinema
    event, parses at least one recent historical screening (proving the markup
    hasn't drifted), and the latest parsed screening is within the past 90
    days. Any ambiguity returns None so real outages or parser breakages stay
    WARNING.
    """
    today_date = today or datetime.now().date()
    today_iso = today_date.isoformat()

    api_records = fetch_event_records()
    if not api_records:
        return _html_archive_closure_reason(today_date)

    for record in api_records:
        event_start = str(record.get("_eventorganiser_schedule_start_start") or "")
        start_match = re.match(r"(20\d{2}-\d{2}-\d{2})", event_start)
        if start_match and start_match.group(1) >= today_iso:
            return None

    parsed_dates: List[str] = []
    for record in api_records[:10]:
        event_url = record.get("link") or ""
        title_html = (record.get("title") or {}).get("rendered") or ""
        content_html = (record.get("content") or {}).get("rendered") or ""
        if not event_url or not content_html:
            continue
        event_title = clean_text(BeautifulSoup(title_html, "html.parser").get_text(" ", strip=True))
        content_soup = BeautifulSoup(content_html, "html.parser")
        event_start = str(record.get("_eventorganiser_schedule_start_start") or "")
        start_year_match = re.match(r"(20\d{2})", event_start)
        reference_year = int(start_year_match.group(1)) if start_year_match else None
        for row in scrape_event_page(
            event_url,
            event_title,
            soup=content_soup,
            reference_year=reference_year,
        ):
            d = row.get("date_text") or ""
            if d:
                parsed_dates.append(d)

    if not parsed_dates:
        return None

    latest_iso = max(parsed_dates)
    if latest_iso >= today_iso:
        return None

    try:
        latest_date = date.fromisoformat(latest_iso)
    except ValueError:
        return None
    if (today_date - latest_date).days > 90:
        return None

    return (
        "Official WordPress cinema feed lists no upcoming Tokyo screenings "
        f"(latest listed: {latest_iso})."
    )


def scrape_institut_francais() -> List[Dict]:
    """
    Scrape Institut Français Tokyo screenings.
    """
    results: List[Dict] = []
    today_iso = datetime.now().date().isoformat()

    # The archive page is cached differently by region and returned no event
    # cards to GitHub Actions in September 2026.  The public WordPress endpoint
    # exposes the same posts and rendered content without that cache layer, so
    # use it first and retain the archive HTML as a fallback.
    api_records = fetch_event_records()
    if api_records:
        for record in api_records:
            event_url = record.get("link") or ""
            title_html = (record.get("title") or {}).get("rendered") or ""
            content_html = (record.get("content") or {}).get("rendered") or ""
            if not event_url or not content_html:
                continue
            title_soup = BeautifulSoup(title_html, "html.parser")
            event_title = clean_text(title_soup.get_text(" ", strip=True))
            content_soup = BeautifulSoup(content_html, "html.parser")
            event_start = str(record.get("_eventorganiser_schedule_start_start") or "")
            start_year_match = re.match(r"(20\d{2})", event_start)
            reference_year = int(start_year_match.group(1)) if start_year_match else None
            for row in scrape_event_page(
                event_url,
                event_title,
                soup=content_soup,
                reference_year=reference_year,
            ):
                if row.get("date_text", "") >= today_iso:
                    results.append(row)
        if results:
            _write_event_cache(results)
            return results

    soup = fetch_soup(BASE_URL)
    if soup is None:
        return _read_event_cache(today_iso)

    events: Dict[str, str] = {}

    # Primary: article items (older markup)
    for article in soup.select(".article-item"):
        event_url = article.get("href")
        if not event_url:
            link_tag = article.select_one("a[href]")
            event_url = link_tag.get("href") if link_tag else None
        if not event_url:
            continue
        event_url = urljoin(BASE_ORIGIN, event_url)
        if urlparse(event_url).netloc != urlparse(BASE_ORIGIN).netloc:
            continue
        if not EVENT_URL_RE.search(urlparse(event_url).path):
            continue
        title_tag = article.select_one(".title-main, .title, h3, h2")
        event_title = clean_text(title_tag.get_text()) if title_tag else ""
        events[event_url] = event_title

    # Fallback: any /event/ links on the page
    if not events:
        for link in soup.select("a[href]"):
            href = link.get("href") or ""
            if not EVENT_URL_RE.search(href):
                continue
            event_url = urljoin(BASE_ORIGIN, href)
            title = clean_text(link.get_text())
            if not title:
                continue
            events.setdefault(event_url, title)

    for event_url, event_title in events.items():
        event_results = scrape_event_page(event_url, event_title)
        results.extend(
            row for row in event_results if row.get("date_text", "") >= today_iso
        )
    if results:
        _write_event_cache(results)
        return results
    return _read_event_cache(today_iso)


if __name__ == "__main__":
    data = scrape_institut_francais()
    print(f"{len(data)} showings found")
    for d in data[:5]:
        print(d)
