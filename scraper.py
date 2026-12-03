import argparse
import html
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

IEEE_URL = "https://ieeexplore.ieee.org/recentlypublished/conferences"
BASE_URL = "https://ieeexplore.ieee.org"
STATE_FILE = Path("seen_conferences.json")
IST = timezone(timedelta(hours=5, minutes=30))
TELEGRAM_MAX_LEN = 3900


def load_seen(path: Path = STATE_FILE) -> set[str]:
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return set(str(x) for x in data)
    except Exception as exc:
        print(f"[warn] Could not read {path}: {exc}", file=sys.stderr)
    return set()


def save_seen(urls: set[str], path: Path = STATE_FILE, limit: int = 1000) -> None:
    trimmed = sorted(urls)[-limit:]
    path.write_text(json.dumps(trimmed, indent=2), encoding="utf-8")


def parse_keywords(raw: str) -> list[str]:
    return [kw.strip().lower() for kw in raw.split(",") if kw.strip()]


def filter_conferences(
    items: list[dict[str, str]], keywords: list[str]
) -> list[dict[str, str]]:
    if not keywords:
        return items
    matched = []
    for item in items:
        haystack = f"{item.get('title', '')} {item.get('date', '')}".lower()
        if any(kw in haystack for kw in keywords):
            matched.append(item)
    return matched


def _extract_from_json_payload(payload: Any) -> list[dict[str, str]]:
    """Fallback extractor if IEEE returns conference items in a REST JSON payload."""
    found: list[dict[str, str]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            title = (
                node.get("publicationTitle")
                or node.get("title")
                or node.get("conferenceTitle")
            )
            link = (
                node.get("publicationLink")
                or node.get("htmlLink")
                or node.get("conhomeUrl")
            )
            pub_num = node.get("publicationNumber") or node.get("punumber")
            if title and (link or pub_num):
                url = (
                    urljoin(BASE_URL, str(link))
                    if link
                    else f"{BASE_URL}/xpl/conhome/{pub_num}/proceeding"
                )
                date_str = str(
                    node.get("insertDate")
                    or node.get("publicationDate")
                    or node.get("date")
                    or ""
                ).strip()
                found.append(
                    {"title": str(title).strip(), "url": url, "date": date_str}
                )
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for el in node:
                walk(el)

    walk(payload)
    return found


def fetch_recent_conferences(timeout_ms: int = 45000) -> list[dict[str, str]]:
    api_items: list[dict[str, str]] = []
    dom_items: list[dict[str, str]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 900},
            locale="en-US",
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        page = context.new_page()

        def handle_response(response) -> None:
            try:
                if (
                    "/rest/" in response.url
                    and response.status == 200
                    and "application/json" in response.headers.get("content-type", "")
                ):
                    data = response.json()
                    extracted = _extract_from_json_payload(data)
                    if extracted:
                        api_items.extend(extracted)
            except Exception:
                pass

        page.on("response", handle_response)

        try:
            page.goto(IEEE_URL, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_selector(
                    "div.recently-published-item a.title, a[href*='/xpl/conhome/'], a[href*='/xpl/mostRecentIssue.jsp']",
                    timeout=20000,
                )
            except PlaywrightTimeoutError:
                page.wait_for_timeout(6000)

            dom_items = page.evaluate(
                """() => {
                    const results = [];
                    const seen = new Set();

                    const addItem = (title, href, dateText) => {
                        const cleanTitle = (title || '').replace(/\\s+/g, ' ').trim();
                        if (!cleanTitle || !href) return;
                        const absUrl = new URL(href, window.location.origin).href;
                        if (seen.has(absUrl)) return;
                        seen.add(absUrl);
                        results.push({
                            title: cleanTitle,
                            url: absUrl,
                            date: (dateText || '').replace(/\\s+/g, ' ').trim()
                        });
                    };

                    // Primary selector on IEEE Xplore recently published conferences page
                    document.querySelectorAll('div.recently-published-item').forEach(card => {
                        const a = card.querySelector('a.title, h2 a, h3 a, a[href*="/xpl/"]');
                        if (!a) return;
                        const dateEl = card.querySelector('.date, .pub-date, .description, time, span');
                        addItem(a.textContent, a.getAttribute('href'), dateEl ? dateEl.textContent : '');
                    });

                    // Fallback selectors if card class changes
                    if (results.length === 0) {
                        document.querySelectorAll('a[href*="/xpl/conhome/"], a[href*="/xpl/mostRecentIssue.jsp"]').forEach(a => {
                            const parent = a.closest('li, div, article');
                            const dateEl = parent ? parent.querySelector('time, .date') : null;
                            addItem(a.textContent, a.getAttribute('href'), dateEl ? dateEl.textContent : '');
                        });
                    }
                    return results;
                }"""
            )
        finally:
            browser.close()

    # Prefer DOM order; fall back to intercepted REST JSON if DOM was empty
    raw_items = dom_items if dom_items else api_items

    deduped: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for item in raw_items:
        url = item.get("url", "").strip()
        title = item.get("title", "").strip()
        if not url or not title or url in seen_urls:
            continue
        seen_urls.add(url)
        deduped.append(
            {"title": title, "url": url, "date": item.get("date", "").strip()}
        )
    return deduped


def format_messages(
    items: list[dict[str, str]],
    today_label: str,
    total_found: int,
    keywords: list[str],
) -> list[str]:
    header_parts = [f"<b>IEEE Xplore — Recently Published Conferences ({html.escape(today_label)})</b>"]
    if keywords:
        header_parts.append(f"<i>Filter: {html.escape(', '.join(keywords))}</i>")
    header_parts.append(f"Showing {len(items)} of {total_found} listed.")
    header = "\n".join(header_parts) + "\n\n"

    if not items:
        return [header + "No newly added conferences found today."]

    chunks: list[str] = []
    current = header

    for idx, item in enumerate(items, start=1):
        title = html.escape(item["title"])
        url = html.escape(item["url"], quote=True)
        date_suffix = f" ({html.escape(item['date'])})" if item.get("date") else ""
        line = f'{idx}. <a href="{url}">{title}</a>{date_suffix}\n'

        if len(current) + len(line) > TELEGRAM_MAX_LEN:
            chunks.append(current.rstrip())
            current = line
        else:
            current += line

    if current.strip():
        chunks.append(current.rstrip())
    return chunks


def send_telegram_messages(bot_token: str, chat_id: str, messages: list[str]) -> None:
    endpoint = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    for idx, text in enumerate(messages, start=1):
        resp = requests.post(
            endpoint,
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=20,
        )
        if not resp.ok:
            raise RuntimeError(
                f"Telegram API error on part {idx}/{len(messages)} "
                f"(HTTP {resp.status_code}): {resp.text}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape recently published IEEE Xplore conferences and notify via Telegram."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print formatted digest to stdout instead of sending to Telegram.",
    )
    args = parser.parse_args()

    keywords = parse_keywords(os.getenv("KEYWORDS", ""))
    max_items = int(os.getenv("MAX_ITEMS", "25"))
    send_all = os.getenv("SEND_ALL", "false").lower() in {"1", "true", "yes"}
    today_label = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")

    conferences = fetch_recent_conferences()
    if not conferences:
        print(
            "[warn] No conferences extracted from IEEE Xplore. The page layout or bot protection may have changed.",
            file=sys.stderr,
        )

    filtered = filter_conferences(conferences, keywords)
    seen = load_seen()

    if send_all or not seen:
        to_send = filtered[:max_items]
    else:
        to_send = [c for c in filtered if c["url"] not in seen][:max_items]

    messages = format_messages(
        items=to_send,
        today_label=today_label,
        total_found=len(filtered),
        keywords=keywords,
    )

    if args.dry_run:
        for part in messages:
            print(part)
            print("=" * 40)
    else:
        bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not bot_token or not chat_id:
            print(
                "[error] TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set.",
                file=sys.stderr,
            )
            return 1
        send_telegram_messages(bot_token, chat_id, messages)
        print(f"[ok] Sent {len(messages)} Telegram message(s) with {len(to_send)} conference(s).")

    if conferences:
        seen.update(c["url"] for c in conferences)
        save_seen(seen)

    return 0


if __name__ == "__main__":
    sys.exit(main())
