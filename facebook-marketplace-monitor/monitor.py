#!/usr/bin/env python3
"""
Facebook Marketplace Monitor

Usage:
  1. First run: python monitor.py --login
     Opens a real browser window. Log in to Facebook, then press Enter.
  2. Subsequent runs: python monitor.py
     Runs headless, checks for new listings, saves results, sends email.

Set up a cron job to run every few days:
  0 9 */3 * *  cd /path/to/script && python monitor.py >> monitor.log 2>&1
"""

import argparse
import json
import re
import smtplib
import sys
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

CONFIG_FILE = "config.json"
SEEN_FILE = "seen_listings.json"
BROWSER_DIR = "browser_profile"


# ---------------------------------------------------------------------------
# Config / state helpers
# ---------------------------------------------------------------------------

def load_config():
    path = Path(CONFIG_FILE)
    if not path.exists():
        print(f"Config file '{CONFIG_FILE}' not found.")
        print("Copy config.example.json to config.json and fill in your settings.")
        sys.exit(1)
    with open(path) as f:
        return json.load(f)


def load_seen() -> dict:
    path = Path(SEEN_FILE)
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return {}


def save_seen(seen: dict):
    with open(SEEN_FILE, "w") as f:
        json.dump(seen, f, indent=2)


# ---------------------------------------------------------------------------
# URL builder
# ---------------------------------------------------------------------------

# Facebook Marketplace condition param values
CONDITION_MAP = {
    "new": "new",
    "like_new": "used_like_new",
    "used_like_new": "used_like_new",
    "good": "used_good",
    "used_good": "used_good",
    "fair": "used_fair",
    "used_fair": "used_fair",
}


def build_search_url(search: dict) -> str:
    location = search.get("location", "")
    query = search.get("query", "").replace(" ", "+")
    params = [f"query={query}", "sortBy=creation_time_descend"]

    if "min_price" in search:
        params.append(f"minPrice={search['min_price']}")
    if "max_price" in search:
        params.append(f"maxPrice={search['max_price']}")
    if "radius" in search:
        params.append(f"radius={search['radius']}")
    for condition in search.get("condition", []):
        fb_condition = CONDITION_MAP.get(condition, condition)
        params.append(f"itemCondition={fb_condition}")

    return f"https://www.facebook.com/marketplace/{location}/search/?{'&'.join(params)}"


# ---------------------------------------------------------------------------
# Scraping
# ---------------------------------------------------------------------------

def scrape_listings(page, url: str) -> list[dict]:
    """Navigate to a Marketplace search URL and return a list of listing dicts."""
    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    page.wait_for_timeout(4000)

    # Scroll down to trigger lazy-loading of additional results
    for _ in range(4):
        page.keyboard.press("End")
        page.wait_for_timeout(2000)

    listings = []
    seen_ids: set[str] = set()

    for item in page.query_selector_all("a[href*='/marketplace/item/']"):
        href = item.get_attribute("href") or ""
        match = re.search(r"/marketplace/item/(\d+)/", href)
        if not match:
            continue

        item_id = match.group(1)
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        lines = [ln.strip() for ln in (item.inner_text() or "").split("\n") if ln.strip()]

        listing: dict = {
            "id": item_id,
            "url": f"https://www.facebook.com/marketplace/item/{item_id}/",
            "raw_text": lines,
        }

        # Best-effort extraction of price and title from the card text
        for line in lines:
            if re.match(r"^\$[\d,]+", line) or line.lower() == "free":
                listing.setdefault("price", line)
        # Title: first non-price line
        for line in lines:
            if not re.match(r"^\$[\d,]+", line) and line.lower() != "free":
                listing.setdefault("title", line)
                break

        listings.append(listing)

    return listings


# ---------------------------------------------------------------------------
# Output: save to file
# ---------------------------------------------------------------------------

def save_to_file(config: dict, flat_listings: list[dict]):
    output_file = config.get("output_file", "listings.json")
    existing: list = []
    path = Path(output_file)
    if path.exists():
        with open(path) as f:
            existing = json.load(f)

    for listing in flat_listings:
        listing.setdefault("found_at", datetime.now().isoformat())
    existing.extend(flat_listings)

    with open(output_file, "w") as f:
        json.dump(existing, f, indent=2)
    print(f"Saved {len(flat_listings)} new listing(s) to {output_file}")


# ---------------------------------------------------------------------------
# Output: email
# ---------------------------------------------------------------------------

def send_email(config: dict, new_by_search: dict[str, list]):
    email_cfg = config.get("email")
    if not email_cfg:
        return

    total = sum(len(v) for v in new_by_search.values())
    subject = f"Marketplace alert: {total} new listing(s)"

    lines = [f"Found {total} new listing(s) on {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"]
    for search_name, listings in new_by_search.items():
        lines.append(f"{'=' * 50}")
        lines.append(f"{search_name}  ({len(listings)} new)")
        lines.append(f"{'=' * 50}")
        for lst in listings:
            lines.append(f"\n  {lst.get('title', '(no title)')}")
            lines.append(f"  Price : {lst.get('price', 'N/A')}")
            lines.append(f"  Link  : {lst['url']}")
    body = "\n".join(lines)

    msg = MIMEMultipart()
    msg["Subject"] = subject
    msg["From"] = email_cfg["from"]
    msg["To"] = email_cfg["to"]
    msg.attach(MIMEText(body, "plain"))

    try:
        with smtplib.SMTP(email_cfg["smtp_server"], email_cfg.get("smtp_port", 587)) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(email_cfg["from"], email_cfg["password"])
            smtp.send_message(msg)
        print(f"Email sent to {email_cfg['to']}")
    except Exception as exc:
        print(f"Failed to send email: {exc}")


# ---------------------------------------------------------------------------
# Login flow (one-time setup)
# ---------------------------------------------------------------------------

def do_login(browser_dir: str):
    print("Opening browser for Facebook login...")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=browser_dir,
            headless=False,
            args=["--start-maximized"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.facebook.com/login")
        print("\nLog in to Facebook in the browser window that just opened.")
        print("After logging in successfully, come back here and press Enter.")
        input("\nPress Enter when you're logged in > ")
        ctx.close()
    print("\nLogin session saved to browser_profile/.")
    print("You can now run:  python monitor.py")


# ---------------------------------------------------------------------------
# Monitor flow
# ---------------------------------------------------------------------------

def do_monitor(config: dict, browser_dir: str):
    seen = load_seen()
    new_by_search: dict[str, list] = {}
    all_new: list[dict] = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=browser_dir,
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # Verify we're logged in
        try:
            page.goto("https://www.facebook.com/marketplace/", timeout=30_000)
            page.wait_for_timeout(3000)
        except PlaywrightTimeout:
            print("Timed out loading Facebook. Check your internet connection.")
            ctx.close()
            sys.exit(1)

        if "login" in page.url.lower() or page.query_selector("[name='email']"):
            print("Not logged in. Run:  python monitor.py --login")
            ctx.close()
            sys.exit(1)

        for search in config.get("searches", []):
            name = search.get("name") or search.get("query", "search")
            url = build_search_url(search)
            print(f"\nSearching: {name}")
            print(f"  URL: {url}")

            try:
                listings = scrape_listings(page, url)
            except PlaywrightTimeout:
                print(f"  Timed out — skipping.")
                continue
            except Exception as exc:
                print(f"  Error scraping '{name}': {exc}")
                continue

            print(f"  Found {len(listings)} listing(s) total")

            new_for_search = []
            for lst in listings:
                if lst["id"] not in seen:
                    new_for_search.append(lst)
                    seen[lst["id"]] = {
                        "title": lst.get("title"),
                        "price": lst.get("price"),
                        "url": lst["url"],
                        "found_at": datetime.now().isoformat(),
                        "search": name,
                    }

            print(f"  New: {len(new_for_search)}")
            if new_for_search:
                new_by_search[name] = new_for_search
                all_new.extend(new_for_search)

        ctx.close()

    save_seen(seen)

    if all_new:
        for lst in all_new:
            lst["found_at"] = datetime.now().isoformat()
        save_to_file(config, all_new)
        send_email(config, new_by_search)
        print(f"\nDone. {len(all_new)} new listing(s) found.")
    else:
        print("\nDone. No new listings.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Monitor Facebook Marketplace for new listings.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="Open a browser window to log in to Facebook (one-time setup).",
    )
    args = parser.parse_args()

    config = load_config()
    browser_dir = str(Path(__file__).parent / BROWSER_DIR)

    if args.login:
        do_login(browser_dir)
    else:
        do_monitor(config, browser_dir)


if __name__ == "__main__":
    main()
