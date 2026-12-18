#!/usr/bin/env python3
import argparse
import html
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import feedparser
import requests

# Danh sách RSS nằm trong file feeds.txt (mỗi dòng 1 link).
# Nếu repo chưa có feeds.txt thì dùng danh sách mặc định dưới đây.
DEFAULT_FEEDS = [
    "https://vnexpress.net/rss/the-gioi.rss",
    "https://vnexpress.net/rss/tin-moi-nhat.rss",
    "https://vietnamnet.vn/rss/the-gioi.rss",
    "https://vietnamnet.vn/rss/chinh-tri.rss",
    "https://thanhnien.vn/rss/the-gioi.rss","https://politepaul.com/fd/TC3CJyVBcrmZ.xml",
    "https://politepaul.com/fd/KdCT0Y0dZ3Ry.xml",
    "https://politepaul.com/fd/1hk45fyirwgS.xml",
    "https://politepaul.com/fd/vdd8sTRo35Ph.xml",
    "https://politepaul.com/fd/yDcDGG8jz4DR.xml",
    "https://politepaul.com/fd/kaqPx4sNieSa.xml",
    "https://politepaul.com/fd/NDXGcw5uC47y.xml",
    "https://politepaul.com/fd/WDZxAkgxMBrU.xml",
    "https://politepaul.com/fd/SpN4iB2Gu95C.xml",
    "https://politepaul.com/fd/veEf5EbWEzK5.xml",
    "https://rss.app/feeds/8JiSxWVWzh9tUyIw.xml",
    "https://rss.app/feeds/AtG67D6SGZmJXhQZ.xml",
]
WEBHOOK_URL = ""  # Webhook lấy từ GitHub Secret WEBHOOK_URL
FORMAT = "discord"
INTERVAL = 0

IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.I)
IMG_ATTRS = ("data-src", "data-original", "data-lazy-src", "src")
IMG_URL_RE = re.compile(r"""https?://[^\s"'<>]+?\.(?:jpe?g|png|gif|webp)(?:\?[^\s"'<>]*)?""", re.I)
TAG_RE = re.compile(r"<[^>]+>")


def load_feeds() -> list:
    path = Path("feeds.txt")
    if path.exists():
        lines = [x.strip() for x in path.read_text(encoding="utf-8").splitlines()]
        feeds = [x for x in lines if x and not x.startswith("#")]
        if feeds:
            return feeds
    return DEFAULT_FEEDS


def load_seen(path: Path) -> set:
    if path.exists():
        try:
            return set(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return set()


def save_seen(path: Path, seen: set) -> None:
    path.write_text(json.dumps(list(seen)[-5000:]), encoding="utf-8")


def entry_id(entry) -> str:
    return entry.get("id") or entry.get("link") or entry.get("title", "")


def img_from_html(piece: str) -> str:
    """Lấy link ảnh từ thẻ <img> (kể cả ảnh tải chậm kiểu data-src)."""
    for tag in IMG_TAG_RE.findall(piece or ""):
        for name in IMG_ATTRS:
            m = re.search(rf"""\b{name}\s*=\s*["']([^"']+)["']""", tag, re.I)
            if m:
                url = html.unescape(m.group(1)).strip()
                if url and not url.startswith("data:"):
                    return url
    return ""


def find_image(entry) -> str:
    """Tìm ảnh của bài: media, enclosure, thẻ <img>, rồi link ảnh dạng chữ."""
    base = entry.get("link", "")
    for key in ("media_content", "media_thumbnail"):
        for m in entry.get(key, []) or []:
            url = m.get("url")
            kind = str(m.get("type", "")) + str(m.get("medium", ""))
            if url and "video" not in kind:
                return urljoin(base, url)
    for e in entry.get("enclosures", []) or []:
        if str(e.get("type", "")).startswith("image") and e.get("href"):
            return urljoin(base, e["href"])

    pieces = [entry.get("summary", "")]
    pieces += [c.get("value", "") for c in entry.get("content", []) or []]
    for piece in pieces:
        src = img_from_html(piece)
        if src:
            return urljoin(base, src)

    pieces.append(entry.get("title", ""))
    for piece in pieces:
        m = IMG_URL_RE.search(html.unescape(piece or ""))
        if m:
            return m.group(0)
    return ""


def clean_text(raw: str) -> str:
    """Bỏ thẻ HTML và link ảnh dạng chữ, giữ xuống dòng."""
    raw = re.sub(r"(?i)<br\s*/?>|</p>", "\n", raw or "")
    text = html.unescape(TAG_RE.sub("", raw))
    text = IMG_URL_RE.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def build_payload(entry, feed_title: str, fmt: str) -> dict:
    title = clean_text(entry.get("title", "")) or "(không có tiêu đề)"
    link = entry.get("link", "")
    image = find_image(entry)
    summary = clean_text(entry.get("summary", ""))[:500]
    if summary == title:
        summary = ""

    if fmt == "discord":
        embed = {
            "title": title[:256],
            "description": summary,
            "footer": {"text": feed_title},
        }
        if link:
            embed["url"] = link
        if image:
            embed["image"] = {"url": image}
        return {"embeds": [embed]}
    if fmt == "slack":
        return {"text": f"*{feed_title}*\n<{link}|{title}>"}
    return {
        "feed": feed_title,
        "title": title,
        "link": link,
        "summary": summary,
        "image": image,
        "published": entry.get("published", ""),
    }


def post(webhook: str, payload: dict) -> bool:
    try:
        r = requests.post(webhook, json=payload, timeout=15)
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After", 2)))
            r = requests.post(webhook, json=payload, timeout=15)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        code = e.response.status_code if e.response is not None else "không kết nối được"
        print(f"[lỗi] gửi webhook thất bại: {code}", file=sys.stderr)
        return False


def run_once(feeds, webhook, fmt, state_path, send_existing):
    first_run = not state_path.exists()
    seen = load_seen(state_path)
    sent = 0

    for url in feeds:
        try:
            resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            parsed = feedparser.parse(resp.content, sanitize_html=False)
        except requests.RequestException as e:
            print(f"[lỗi] {url}: {type(e).__name__}", file=sys.stderr)
            continue

        if parsed.bozo and not parsed.entries:
            print(f"[lỗi] không đọc được feed: {url}", file=sys.stderr)
            continue
        feed_title = parsed.feed.get("title", url)

        for entry in reversed(parsed.entries):
            eid = entry_id(entry)
            if not eid or eid in seen:
                continue
            if first_run and not send_existing:
                seen.add(eid)
                continue
            if post(webhook, build_payload(entry, feed_title, fmt)):
                seen.add(eid)
                sent += 1
                time.sleep(0.5)

    save_seen(state_path, seen)
    print(f"Đã gửi {sent} bài mới.")


def main():
    p = argparse.ArgumentParser(description="Gửi bài mới từ RSS tới webhook")
    p.add_argument("--feed", action="append")
    p.add_argument("--webhook", default=os.getenv("WEBHOOK_URL") or WEBHOOK_URL)
    p.add_argument("--format", choices=["generic", "discord", "slack"], default=FORMAT)
    p.add_argument("--state", default="seen.json")
    p.add_argument("--interval", type=int, default=INTERVAL)
    p.add_argument("--send-existing", action="store_true")
    args = p.parse_args()

    feeds = args.feed or load_feeds()
    if not feeds or not args.webhook:
        p.error("Thiếu feed hoặc webhook")

    state = Path(args.state)
    while True:
        run_once(feeds, args.webhook, args.format, state, args.send_existing)
        if args.interval <= 0:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
