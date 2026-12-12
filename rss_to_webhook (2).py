#!/usr/bin/env python3
"""
RSS -> Webhook
Đọc RSS feed và gửi các bài viết MỚI tới một webhook (HTTP POST).

Cài đặt:
    pip install feedparser requests

Ví dụ:
    python rss_to_webhook.py --feed https://example.com/rss --webhook https://hooks.example.com/abc
    python rss_to_webhook.py --feed URL1 --feed URL2 --webhook URL --format discord --interval 300

Có thể dùng biến môi trường: RSS_FEEDS (ngăn cách bằng dấu phẩy), WEBHOOK_URL.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import feedparser
import requests

# ================= CẤU HÌNH: SỬA Ở ĐÂY =================
# Danh sách RSS cần theo dõi (mỗi dòng 1 URL, nhớ có dấu phẩy cuối dòng)
FEEDS = [
    # --- RSS (đúng định dạng, dùng được ngay) ---
    "https://vnexpress.net/rss/the-gioi.rss",
    "https://vnexpress.net/rss/tin-moi-nhat.rss",
    "https://vietnamnet.vn/rss/the-gioi.rss",
    "https://vietnamnet.vn/rss/chinh-tri.rss",
    "https://thanhnien.vn/rss/the-gioi.rss",
    "https://politepaul.com/fd/TC3CJyVBcrmZ.xml",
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
    
    
    
    # --- Các trang bạn gửi: đây là trang web thường, KHÔNG phải RSS ---
    # Script sẽ báo lỗi nếu bỏ dấu # ở các dòng dưới. Cần tìm link RSS của từng trang.
    # "https://www.24h.com.vn/an-ninh-xa-hoi-c51.html",
    # "https://vnexpress.net/tag/an-ninh-mang-17953",
    # "https://baomoi.com/cnn-tag13974.epi",
    # "https://m.soha.vn/quoc-te.htm",
    # "https://www.24h.com.vn/cang-thang-nga-ukraine-c415e5688.html",
    # "https://www.24h.com.vn/cang-thang-my-iran-c415e5838.html",
    # "https://www.voatiengviet.com/author/reuters/iikmt",

WEBHOOK_URL = "https://discord.com/api/webhooks/1581336176487563474/tIJeYKwtMiOemJMBUbNmuW3b12kjXpfDnUSCuNyO6jEU39NXiBn58h1zzFBpidz02o7F"
FORMAT = "discord"  # generic | discord | slack
INTERVAL = 300      # kiểm tra lại mỗi 300 giây (0 = chạy 1 lần rồi dừng)
# ========================================================


def load_seen(path: Path) -> set:
    if path.exists():
        try:
            return set(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return set()


def save_seen(path: Path, seen: set) -> None:
    # Giữ tối đa 5000 ID gần nhất để file không phình to
    path.write_text(json.dumps(list(seen)[-5000:]), encoding="utf-8")


def entry_id(entry) -> str:
    return entry.get("id") or entry.get("link") or entry.get("title", "")


def build_payload(entry, feed_title: str, fmt: str) -> dict:
    title = entry.get("title", "(không có tiêu đề)")
    link = entry.get("link", "")
    summary = entry.get("summary", "")[:500]
    published = entry.get("published", "")

    if fmt == "discord":
        return {
            "embeds": [{
                "title": title[:256],
                "url": link,
                "description": summary,
                "footer": {"text": feed_title},
            }]
        }
    if fmt == "slack":
        return {"text": f"*{feed_title}*\n<{link}|{title}>"}
    # generic JSON
    return {
        "feed": feed_title,
        "title": title,
        "link": link,
        "summary": summary,
        "published": published,
    }


def post(webhook: str, payload: dict) -> bool:
    try:
        r = requests.post(webhook, json=payload, timeout=15)
        if r.status_code == 429:  # rate limit
            time.sleep(float(r.headers.get("Retry-After", 2)))
            r = requests.post(webhook, json=payload, timeout=15)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        print(f"[lỗi] gửi webhook thất bại: {e}", file=sys.stderr)
        return False


def run_once(feeds, webhook, fmt, state_path, send_existing):
    first_run = not state_path.exists()
    seen = load_seen(state_path)
    sent = 0

    for url in feeds:
        try:
            resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            parsed = feedparser.parse(resp.content)
        except requests.RequestException as e:
            print(f"[lỗi] {url}: {e}", file=sys.stderr)
            continue
            
        if parsed.bozo and not parsed.entries:
            print(f"[lỗi] không đọc được feed: {url}", file=sys.stderr)
            continue
        feed_title = parsed.feed.get("title", url)

        # cũ -> mới để gửi đúng thứ tự thời gian
        for entry in reversed(parsed.entries):
            eid = entry_id(entry)
            if not eid or eid in seen:
                continue
            # Lần chạy đầu: chỉ đánh dấu đã thấy, tránh spam bài cũ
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
    p.add_argument("--feed", action="append", help="URL RSS (dùng nhiều lần được)")
    p.add_argument("--webhook", default=os.getenv("WEBHOOK_URL") or WEBHOOK_URL, help="URL webhook")
    p.add_argument("--format", choices=["generic", "discord", "slack"], default=FORMAT)
    p.add_argument("--state", default="seen.json", help="File lưu bài đã gửi")
    p.add_argument("--interval", type=int, default=INTERVAL, help="Lặp lại mỗi N giây (0 = chạy 1 lần)")
    p.add_argument("--send-existing", action="store_true", help="Gửi cả bài đang có ở lần chạy đầu")
    args = p.parse_args()

    feeds = args.feed or FEEDS or [f for f in os.getenv("RSS_FEEDS", "").split(",") if f.strip()]
    if not feeds or not args.webhook:
        p.error("Cần ít nhất một --feed và một --webhook")

    state = Path(args.state)
    while True:
        run_once(feeds, args.webhook, args.format, state, args.send_existing)
        if args.interval <= 0:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
