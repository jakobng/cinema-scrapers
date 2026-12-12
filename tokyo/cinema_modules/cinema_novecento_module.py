from __future__ import annotations

import re
import sys
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# Checked 2026-09-08: this module returns nothing because there is nothing to
# return, not because it is broken. The Yokohama venue closed on 2026-08-31 and
# is moving to Tsurukawa, Machida, with a reopening announced for 2026-10-31
# (news item dated 2026.04.28 on cinema1900.wixsite.com/home).
#
# Evidence, so the next person does not repeat the sweep:
#   * All 133 day sub-categories under the 10 month cbids return HTTP 404 and
#     the string 該当する商品がありません.
#   * sitemap.xml lists 60 ?pid= URLs; 57 return 404 with
#     現在、この商品は扱っておりません。 -- those 57 are exactly the old ticket range.
#   * The 3 surviving products are supporters-club memberships, not screenings.
#   * The official site's schedule page still shows 2026年8月22日〜8月30日, and
#     that schedule is a BITMAP (a Wix gallery of JPGs), not markup.
#
# Do not write a speculative parser against the old M/D H時M分「Title」 product
# shape -- it no longer exists anywhere and could not be tested. When Tsurukawa
# opens, re-check the shop layout from scratch; it may not be shop-pro at all.
BASE_URL = "https://cinema1900.shop-pro.jp/"
CINEMA_NAME = "シネマ・ノヴェチェント"


def clean_text(text: str) -> str:
    """Normalize whitespace."""
    return re.sub(r"\s+", " ", text).strip()


def fetch_soup(url: str, encoding: str = "euc-jp") -> Optional[BeautifulSoup]:
    """Fetch a URL and return a BeautifulSoup object, or None on error."""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        resp.encoding = encoding
        return BeautifulSoup(resp.text, "html.parser")
    except requests.RequestException as e:
        print(f"ERROR: [{CINEMA_NAME}] Could not fetch {url}: {e}", file=sys.stderr)
        return None


_NON_FILM_EVENT_RE = re.compile(
    r"(?:トークショー|トークイベント|サイン会|撮影会|新年会|忘年会|懇親会|呑み会)"
)
_TICKET_TIER_SUFFIX_RE = re.compile(
    r"(?:[\s　]*(?:新年会込|忘年会込|懇親会込|補助席|立ち見))+$"
)


def parse_item_title(title: str, year: Optional[int] = None) -> Optional[Dict]:
    """
    Parse title like '1/21 13時45分〜「帰ってきたあぶない刑事」応援上映'
    or '12/19 9時〜「超塑性変形」'.
    Returns {date_iso, time, movie_title} or None.
    """
    # Regex to match M/D H時M分 or on-the-hour M/D H時
    match = re.search(r"(\d{1,2})/(\d{1,2})\s+(\d{1,2})時(?:(\d{1,2})分)?", title)
    if not match:
        return None

    month, day, hour, minute = match.groups()
    minute = minute or "00"

    # Extract movie title - usually inside 「」/『』 or after the time
    title_match = re.search(r"[「『](.*?)[」』]", title)
    if title_match:
        movie_title = title_match.group(1).strip()
    else:
        # Fallback: take everything after the time part
        movie_title = re.sub(
            r"^\d{1,2}/\d{1,2}\s+\d{1,2}時(?:\d{1,2}分)?[〜~]?", "", title
        ).strip()
        # Skip standalone talk-show / party ticket SKUs that do not name a film.
        if _NON_FILM_EVENT_RE.search(movie_title) and "上映" not in movie_title:
            return None
        movie_title = _TICKET_TIER_SUFFIX_RE.sub("", movie_title).strip()

    if not movie_title:
        return None

    if year is None:
        now = datetime.now()
        current_year = now.year
        # Handle year wrap
        if int(month) < now.month and now.month > 10:
            resolved_year = current_year + 1
        else:
            resolved_year = current_year
    else:
        resolved_year = year

    date_iso = f"{resolved_year}-{int(month):02d}-{int(day):02d}"
    time_str = f"{int(hour):02d}:{int(minute):02d}"

    return {
        "date_iso": date_iso,
        "time": time_str,
        "movie_title": movie_title,
    }


def scrape_category(cbid: str, year: Optional[int] = None) -> List[Dict]:
    """Scrape all items in a category (month)."""
    showings = []
    page = 1
    while True:
        url = f"{BASE_URL}?mode=cate&cbid={cbid}&csid=0&page={page}"
        soup = fetch_soup(url)
        if not soup:
            break
            
        # Items are usually in div.product_item or similar
        items = soup.select(".product_item")
        if not items:
            break
            
        for item in items:
            name_tag = item.select_one(".name a")
            if not name_tag:
                continue
                
            raw_title = clean_text(name_tag.get_text())
            detail_url = urljoin(BASE_URL, name_tag.get("href", ""))
            
            # Check if SOLD OUT
            sold_out = "SOLD OUT" in item.get_text()
            
            parsed = parse_item_title(raw_title, year=year)
            if parsed:
                showings.append({
                    "cinema_name": CINEMA_NAME,
                    "movie_title": parsed["movie_title"],
                    "movie_title_en": None,
                    "director": None,
                    "year": None,
                    "country": None,
                    "runtime_min": None,
                    "date_text": parsed["date_iso"],
                    "showtime": parsed["time"],
                    "detail_page_url": detail_url,
                    "purchase_url": detail_url if not sold_out else None,
                })
        
        # Check for next page
        next_link = soup.find("a", string=re.compile(r"次へ"))
        if not next_link:
            break
            
        page += 1
        if page > 10: # safety
            break
            
    return showings


def scrape_cinema_novecento() -> List[Dict]:
    """
    Scrape Cinema Novecento showings from shop-pro.
    """
    # 1. Get Category IDs from home page
    soup = fetch_soup(BASE_URL)
    if not soup:
        return []
        
    category_options = soup.select("select[name='cid'] option")
    relevant_categories: List[tuple[str, int]] = []
    
    now = datetime.now()
    current_year = now.year
    current_month = now.month
    
    # Months to look for: current and next
    months_to_look = [
        (current_year, current_month),
        (current_year if current_month < 12 else current_year + 1, (current_month % 12) + 1)
    ]
    
    month_patterns = [(f"{y}年{m}月上映", y) for y, m in months_to_look]
    
    for opt in category_options:
        text = opt.get_text().strip()
        val = opt.get("value", "")
        if not val or "," not in val:
            continue
            
        cbid = val.split(",")[0]
        
        # Match "2026年1月上映" etc.
        for pattern, cat_year in month_patterns:
            if pattern in text:
                relevant_categories.append((cbid, cat_year))
                break
            
    all_showings = []
    for cbid, cat_year in relevant_categories:
        all_showings.extend(scrape_category(cbid, year=cat_year))
        
    # Deduplicate by (movie_title, date_text, showtime), preferring a purchasable ticket SKU.
    by_key: Dict[tuple[str, str, str], int] = {}
    unique_showings: List[Dict] = []
    for s in all_showings:
        key = (s["movie_title"], s["date_text"], s["showtime"])
        if key not in by_key:
            by_key[key] = len(unique_showings)
            unique_showings.append(s)
        elif not unique_showings[by_key[key]].get("purchase_url") and s.get("purchase_url"):
            unique_showings[by_key[key]] = s
            
    return unique_showings


if __name__ == "__main__":
    data = scrape_cinema_novecento()
    print(f"{len(data)} showings found")
    for d in data[:10]:
        print(f"{d['date_text']} {d['showtime']} - {d['movie_title']}")
