#!/usr/bin/env python3
"""Fetch Douyin favorites via official douyin-open-cli (serial pagination, zero external deps)."""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time


def resolve_cli(explicit_cli: str | None) -> str:
    if explicit_cli:
        return explicit_cli
    found = shutil.which("douyin-open-cli")
    if found:
        return found
    fallback = os.path.expanduser("~/.local/bin/douyin-open-cli")
    if os.path.exists(fallback):
        return fallback
    raise FileNotFoundError(
        "douyin-open-cli not found in PATH or ~/.local/bin/douyin-open-cli. "
        "Please install the official Douyin Open CLI first."
    )


def normalize_item(raw_item: dict) -> dict:
    info = raw_item.get("ItemInfo") or {}
    base = info.get("BaseInfo") or {}
    share = info.get("ShareInfo") or {}
    vid = str(base.get("Id", "")).strip()
    title = (base.get("ItemTitle") or "").strip()
    desc = (base.get("Desc") or "").strip()
    ct = base.get("CreateTime") or 0
    date_str = datetime.datetime.fromtimestamp(ct).strftime("%Y-%m-%d") if ct else ""
    url = (share.get("Url") or "").split("?")[0]
    mtype = "图文" if ("/note/" in url or "/slides/" in url) else "视频"
    tags = re.findall(r"#([^\s#@]+)", desc)
    return {
        "id": vid,
        "date": date_str,
        "create_time": ct,
        "type": mtype,
        "title": title,
        "desc": desc,
        "tags": tags[:8],
        "url": url,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Douyin favorites via douyin-open-cli.")
    parser.add_argument("--limit", type=int, default=100, help="Max items to fetch (default: 100)")
    parser.add_argument("--page-size", type=int, default=30, help="Per-page count 1-30 (default: 30)")
    parser.add_argument("--output", required=True, help="Output normalized JSON file path")
    parser.add_argument("--state", help="Optional state file for incremental sync (tracks seen IDs)")
    parser.add_argument("--cli", help="Explicit path to douyin-open-cli binary")
    parser.add_argument("--delay", type=float, default=0.4, help="Delay seconds between pages")
    args = parser.parse_args()

    cli = resolve_cli(args.cli)
    page_size = max(1, min(30, args.page_size))

    seen_ids: set[str] = set()
    existing_items: list[dict] = []
    if args.state and os.path.exists(args.state):
        with open(args.state, "r", encoding="utf-8") as f:
            state_data = json.load(f)
            seen_ids = set(state_data.get("seen_ids") or [])
    if os.path.exists(args.output):
        try:
            with open(args.output, "r", encoding="utf-8") as f:
                existing_items = json.load(f)
                for it in existing_items:
                    if it.get("id"):
                        seen_ids.add(str(it["id"]))
        except Exception:
            existing_items = []

    new_items: list[dict] = []
    batch_ids: set[str] = set()
    max_time = 0
    page = 0
    max_pages = max(1, (args.limit // 15) + 4)
    hit_existing = False

    while len(new_items) < args.limit and page < max_pages:
        page += 1
        cmd = [cli, "user", "favorites", "--count", str(page_size)]
        if max_time > 0:
            cmd += ["--max-time", str(max_time)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(f"[page {page}] CLI error: {proc.stderr or proc.stdout}\n")
            return proc.returncode
        payload = json.loads(proc.stdout)
        if not payload.get("ok"):
            sys.stderr.write(f"[page {page}] API returned ok=false: {proc.stdout[:500]}\n")
            return 1

        inner = (payload.get("data") or {}).get("data") or {}
        items = inner.get("Items") or []
        cursor = inner.get("Cursor") or 0
        has_more = bool(inner.get("HasMore"))

        for raw in items:
            norm = normalize_item(raw)
            vid = norm["id"]
            if not vid or vid in batch_ids:
                continue
            if args.state and vid in seen_ids:
                hit_existing = True
                continue
            batch_ids.add(vid)
            new_items.append(norm)
            if len(new_items) >= args.limit:
                break

        sys.stderr.write(
            f"[page {page}] fetched={len(items)} new_total={len(new_items)} has_more={has_more}\n"
        )
        if hit_existing or not has_more or not cursor or cursor == max_time:
            break
        max_time = cursor
        time.sleep(args.delay)

    merged = new_items + [it for it in existing_items if str(it.get("id")) not in batch_ids]
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    if args.state:
        os.makedirs(os.path.dirname(os.path.abspath(args.state)), exist_ok=True)
        all_seen = sorted(seen_ids | batch_ids)
        with open(args.state, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
                    "seen_count": len(all_seen),
                    "seen_ids": all_seen,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )

    print(json.dumps({"ok": True, "new_count": len(new_items), "total_count": len(merged), "output": args.output}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
