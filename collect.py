#!/usr/bin/env python3
"""Collect public SOCKS5 proxies from Telegram channels via t.me/s preview.

No Telegram account / api_id needed (uses ``tgscraper``, which reads the public
web preview pages).  Outputs:

    socks5.txt     one ``socks5://host:port`` per line
    proxies.json   structured result (source, date, alive latency, counts)

Usage:
    python collect.py                # scrape + write files
    python collect.py --verify       # additionally TCP-check every candidate
    python collect.py --limit 50     # how many posts per channel (default 30)
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

IP = r"(?:\d{1,3}\.){3}\d{1,3}"
SCHEME_RE = re.compile(rf"socks5://({IP}):(\d{{2,5}})")
PLAIN_RE = re.compile(rf"(?<![\d.])({IP}):(\d{{2,5}})(?!\d)")
TG_SOCKS_RE = re.compile(rf"tg://socks\?server=({IP})(?:&amp;|&)port=(\d{{2,5}})")


def _ok(host: str, port: int) -> bool:
    if not 1 <= port <= 65535:
        return False
    return all(0 <= int(o) <= 255 for o in host.split("."))


def extract(text: str, links: list[str], mode: str) -> set[tuple[str, int]]:
    """Pull socks5 candidates out of one post.

    mode:
      ``mixed``        - only explicit socks5:// URLs and tg://socks deep links
      ``plain_socks5`` - channel posts bare ``ip:port`` lines that are all socks5
    """
    found: set[tuple[str, int]] = set()
    for m in SCHEME_RE.finditer(text or ""):
        host, port = m.group(1), int(m.group(2))
        if _ok(host, port):
            found.add((host, port))
    for blob in [text or "", *(links or [])]:
        for m in TG_SOCKS_RE.finditer(blob):
            host, port = m.group(1), int(m.group(2))
            if _ok(host, port):
                found.add((host, port))
    if mode == "plain_socks5":
        for m in PLAIN_RE.finditer(text or ""):
            host, port = m.group(1), int(m.group(2))
            if _ok(host, port):
                found.add((host, port))
    return found


def tcp_check(host: str, port: int, timeout: float = 3.0) -> int | None:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return round((time.perf_counter() - t0) * 1000)
    except OSError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=30, help="posts per channel (default 30)")
    ap.add_argument("--verify", action="store_true", help="TCP-check candidates and keep alive ones")
    ap.add_argument("--timeout", type=float, default=3.0, help="TCP check timeout seconds")
    ap.add_argument("--workers", type=int, default=64, help="TCP check concurrency")
    ap.add_argument("--config", default=str(HERE / "channels.json"))
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    channels = cfg["channels"]

    all_hits: dict[tuple[str, int], dict] = {}
    per_source: dict[str, int] = {}

    import tgscraper as tg

    for ch in channels:
        name, mode = ch["name"], ch.get("mode", "mixed")
        try:
            posts = tg.scrape(name, limit=args.limit)
        except Exception as exc:  # noqa: BLE001 - keep going on single channel failure
            print(f"[warn] {name}: {type(exc).__name__}: {exc}", file=__import__("sys").stderr)
            continue
        n = 0
        for post in posts:
            for host, port in extract(post.text or "", post.links or [], mode):
                key = (host, port)
                n += 1
                if key not in all_hits:
                    all_hits[key] = {
                        "host": host,
                        "port": port,
                        "socks5": f"socks5://{host}:{port}",
                        "source": name,
                        "source_date": post.date.isoformat() if post.date else None,
                        "post_url": getattr(post, "url", None),
                    }
        per_source[name] = n
        print(f"[ok] {name:20s} posts={len(posts):3d} hits={n:4d}")

    items = list(all_hits.values())

    if args.verify and items:
        print(f"[..] TCP verifying {len(items)} candidates ...")
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(tcp_check, it["host"], it["port"], args.timeout): it for it in items}
            alive = 0
            for fut, it in futs.items():
                latency = fut.result()
                it["alive"] = latency is not None
                it["latency_ms"] = latency
                alive += latency is not None
        print(f"[ok] alive {alive}/{len(items)}")
        items = [it for it in items if it.get("alive")]
        items.sort(key=lambda x: x["latency_ms"])
    else:
        items.sort(key=lambda x: (x["host"], x["port"]))

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = {
        "updated_at": now,
        "verified": bool(args.verify),
        "count": len(items),
        "sources": per_source,
        "proxies": items,
    }
    (HERE / "proxies.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    (HERE / "socks5.txt").write_text("\n".join(it["socks5"] for it in items) + ("\n" if items else ""), encoding="utf-8")
    print(f"[done] {len(items)} proxies -> socks5.txt / proxies.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
