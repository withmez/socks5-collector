#!/usr/bin/env python3
"""Collect public SOCKS5 / HTTP proxies from Telegram channels + HTTP lists.

Telegram part uses the t.me/s web preview (no Telegram account / api_id).
HTTP list part just downloads plain-text lists from GitHub raw URLs.

Outputs:
    socks5.txt   socks5://host:port (socks5://user:pass@host:port when auth given)
    http.txt     http://host:port
    proxies.txt  both, one URL per line
    proxies.json structured result (source, protocol, date, latency, counts)

Usage:
    python collect.py                # scrape + write files (no probing)
    python collect.py --verify       # probe every candidate: SOCKS5 handshake,
                                     # then HTTP CONNECT; keep what answered,
                                     # re-label protocol by what actually answered
    python collect.py --limit 50     # posts per channel (default 30)
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent

IP = r"(?:\d{1,3}\.){3}\d{1,3}"
# socks5://host:port  or  socks5://user:pass@host:port  (anything after the port, e.g. #tag, is ignored)
SCHEME_RE = re.compile(rf"socks5://(?:([^\s:/@]+):([^\s@/]+)@)?({IP}):(\d{{2,5}})")
PLAIN_RE = re.compile(rf"(?<![\d.])({IP}):(\d{{2,5}})(?!\d)")
TG_SOCKS_RE = re.compile(rf"tg://socks\?server=({IP})(?:&amp;|&)port=(\d{{2,5}})")
# one line of an http list:  [socks5://|socks4://|http://][user:pass@]ip:port
LINE_RE = re.compile(rf"^(?:(socks5|socks4|http)://)?(?:([^\s:@/]+):([^\s@/]+)@)?({IP}):(\d{{2,5}})$")

DEFAULT_PROTOCOL = {"mixed": "socks5", "plain_socks5": "socks5"}


def _ok(host: str, port: int) -> bool:
    if not 1 <= port <= 65535:
        return False
    return all(0 <= int(o) <= 255 for o in host.split("."))


def build_url(protocol: str, host: str, port: int, user: str | None = None, pwd: str | None = None) -> str:
    if user:
        return f"{protocol}://{user}:{pwd}@{host}:{port}"
    return f"{protocol}://{host}:{port}"


def extract(text: str, links: list[str], mode: str) -> list[tuple[str, int, str | None, str | None]]:
    """Pull socks5 candidates out of one post.

    Returns ``(host, port, username, password)`` tuples (auth fields are None
    for plain ``socks5://host:port`` / ``tg://socks`` entries).

    mode:
      ``mixed``        - only explicit socks5:// URLs and tg://socks deep links
      ``plain_socks5`` - channel posts bare ``ip:port`` lines that are all socks5
    """
    found: dict[tuple[str, int, str, str], tuple] = {}
    for m in SCHEME_RE.finditer(text or ""):
        user, pwd, host, port = m.group(1), m.group(2), m.group(3), int(m.group(4))
        if _ok(host, port):
            found[(host, port, user or "", pwd or "")] = (host, port, user, pwd)
    for blob in [text or "", *(links or [])]:
        for m in TG_SOCKS_RE.finditer(blob):
            host, port = m.group(1), int(m.group(2))
            if _ok(host, port):
                found[(host, port, "", "")] = (host, port, None, None)
    if mode == "plain_socks5":
        for m in PLAIN_RE.finditer(text or ""):
            host, port = m.group(1), int(m.group(2))
            if _ok(host, port):
                found[(host, port, "", "")] = (host, port, None, None)
    return list(found.values())


def parse_list(text: str, default_protocol: str = "http") -> list[tuple[str, str, int, str | None, str | None]]:
    """Parse a plain-text proxy list (one ``[scheme://][user:pass@]ip:port`` per line).

    Lines starting with ``#`` are comments.  ``socks4`` entries are skipped.
    Returns ``(protocol, host, port, username, password)`` tuples.
    """
    out: list[tuple[str, str, int, str | None, str | None]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        scheme, user, pwd, host, port = m.group(1), m.group(2), m.group(3), m.group(4), int(m.group(5))
        proto = scheme or default_protocol
        if proto == "socks4" or not _ok(host, port):
            continue
        out.append((proto, host, port, user, pwd))
    return out


def probe(host: str, port: int, timeout: float = 3.0) -> tuple[str | None, int | None]:
    """Find out what protocol a port actually speaks.

    Returns ``(protocol, latency_ms)`` where protocol is ``"socks5"`` or
    ``"http"``; ``(None, None)`` when the port is dead or answers neither.

    1. TCP connect, send SOCKS5 greeting (\\x05\\x01\\x00); a SOCKS5 server
       answers with \\x05\\x00 / \\x05\\x02 / \\x05\\xff -> protocol = socks5.
    2. On a fresh connection send ``CONNECT example.com:443 HTTP/1.1``; a
       plain HTTP proxy answers ``HTTP/1.x 200`` -> protocol = http.
    """
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            try:
                s.sendall(b"\x05\x01\x00")
                r = s.recv(2)
                if len(r) == 2 and r[0] == 0x05:
                    return "socks5", round((time.perf_counter() - t0) * 1000)
            except OSError:
                pass
    except OSError:
        return None, None

    t1 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(
                b"CONNECT example.com:443 HTTP/1.1\r\n"
                b"Host: example.com:443\r\n"
                b"Proxy-Connection: keep-alive\r\n\r\n"
            )
            r = s.recv(64)
            if r.startswith(b"HTTP/") and b" 200" in r.split(b"\r\n", 1)[0]:
                return "http", round((time.perf_counter() - t1) * 1000)
    except OSError:
        pass
    return None, None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=30, help="posts per channel (default 30)")
    ap.add_argument("--verify", action="store_true", help="probe every candidate (socks5 handshake / HTTP CONNECT)")
    ap.add_argument("--timeout", type=float, default=3.0, help="probe timeout seconds")
    ap.add_argument("--workers", type=int, default=128, help="probe concurrency")
    ap.add_argument("--config", default=str(HERE / "channels.json"))
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    channels = cfg.get("channels", [])
    lists = cfg.get("lists", [])
    stale_after = cfg.get("stale_after_hours", 48)

    all_hits: dict[tuple[str, int], dict] = {}
    per_source: dict[str, int] = {}
    channel_health: dict[str, dict] = {}

    def add(proto: str, host: str, port: int, user: str | None, pwd: str | None,
            source: str, when: str | None, post_url: str | None) -> None:
        key = (host, port)
        cur = all_hits.get(key)
        if cur is None:
            entry = {
                "host": host,
                "port": port,
                "protocol": proto,
                "url": build_url(proto, host, port, user, pwd),
                "source": source,
                "source_date": when,
                "post_url": post_url,
            }
            if user:
                entry["username"] = user
                entry["password"] = pwd
            all_hits[key] = entry
        elif not cur.get("username") and user:
            # upgrade an anonymous entry to the authenticated one
            cur["url"] = build_url(cur["protocol"], host, port, user, pwd)
            cur["username"] = user
            cur["password"] = pwd

    import tgscraper as tg
    now = datetime.now(timezone.utc)

    for ch in channels:
        name, mode = ch["name"], ch.get("mode", "mixed")
        limit = ch.get("limit", args.limit)
        proto = DEFAULT_PROTOCOL.get(mode, "socks5")
        try:
            posts = tg.scrape(name, limit=limit)
        except Exception as exc:  # noqa: BLE001 - keep going on single channel failure
            print(f"[warn] {name}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        last = max((p.date for p in posts if p.date), default=None)
        age_h = (now - last).total_seconds() / 3600 if last else None
        channel_health[name] = {
            "posts": len(posts),
            "last_post": last.isoformat() if last else None,
            "age_hours": round(age_h, 1) if age_h is not None else None,
            "stale": bool(age_h is not None and age_h > stale_after),
            "hits": 0,
        }
        if channel_health[name]["stale"]:
            print(f"[stale] {name:20s} last post {last.isoformat()} ({age_h:.1f}h ago > {stale_after}h) -> skipped")
            per_source[name] = 0
            continue
        n = 0
        for post in posts:
            for host, port, user, pwd in extract(post.text or "", post.links or [], mode):
                n += 1
                add(proto, host, port, user, pwd, name,
                    post.date.isoformat() if post.date else None, getattr(post, "url", None))
        per_source[name] = n
        channel_health[name]["hits"] = n
        print(f"[ok] {name:20s} posts={len(posts):3d} hits={n:5d} last={last.strftime('%m-%d %H:%MZ') if last else '?'}")

    for lst in lists:
        name = lst["name"]
        default_proto = lst.get("protocol", "http")
        try:
            with urlopen(lst["url"], timeout=30) as resp:
                text = resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] {name}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        rows = parse_list(text, default_proto)
        for proto, host, port, user, pwd in rows:
            add(proto, host, port, user, pwd, name, None, lst["url"])
        per_source[name] = len(rows)
        print(f"[ok] {name:20s} lines={len(rows):5d}")

    items = list(all_hits.values())

    if args.verify and items:
        print(f"[..] probing {len(items)} candidates (socks5 handshake / HTTP CONNECT) ...")
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(probe, it["host"], it["port"], args.timeout): it for it in items}
            alive = 0
            for fut, it in futs.items():
                proto, latency = fut.result()
                it["alive"] = proto is not None
                it["latency_ms"] = latency
                if proto:
                    if proto != it["protocol"]:
                        it["protocol"] = proto
                        it["url"] = build_url(proto, it["host"], it["port"], it.get("username"), it.get("password"))
                    alive += 1
        print(f"[ok] alive {alive}/{len(items)}")
        items = [it for it in items if it.get("alive")]
        items.sort(key=lambda x: x["latency_ms"])
    else:
        items.sort(key=lambda x: (x["protocol"], x["host"], x["port"]))

    by_proto: dict[str, int] = {}
    for it in items:
        by_proto[it["protocol"]] = by_proto.get(it["protocol"], 0) + 1

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = {
        "updated_at": now,
        "verified": bool(args.verify),
        "count": len(items),
        "by_protocol": by_proto,
        "sources": per_source,
        "channel_health": channel_health,
        "proxies": items,
    }
    (HERE / "proxies.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    socks5 = [it["url"] for it in items if it["protocol"] == "socks5"]
    http = [it["url"] for it in items if it["protocol"] == "http"]
    (HERE / "socks5.txt").write_text("\n".join(socks5) + ("\n" if socks5 else ""), encoding="utf-8")
    (HERE / "http.txt").write_text("\n".join(http) + ("\n" if http else ""), encoding="utf-8")
    (HERE / "proxies.txt").write_text("\n".join(it["url"] for it in items) + ("\n" if items else ""), encoding="utf-8")

    print(f"[done] {len(items)} proxies ({by_proto}) -> socks5.txt / http.txt / proxies.txt / proxies.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
