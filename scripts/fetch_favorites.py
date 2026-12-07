#!/usr/bin/env python3
"""Fetch Douyin favorites via official douyin-open-cli (serial pagination, zero external deps)."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def resolve_cli(explicit_cli: str | None) -> str:
    if explicit_cli:
        return explicit_cli
    found = shutil.which("douyin-open-cli")
    if found:
        return found
    candidates = [Path.home() / ".local/bin/douyin-open-cli"]
    if sys.platform == "win32":
        found = shutil.which("douyin-open-cli.exe")
        if found:
            return found
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidates.insert(0, Path(local_app_data) / "douyin-open-cli/bin/douyin-open-cli.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError("douyin-open-cli not found. Install the official CLI or pass --cli.")


def normalize_item(raw_item: dict) -> dict:
    info = raw_item.get("ItemInfo") or {}
    base = info.get("BaseInfo") or {}
    share = info.get("ShareInfo") or {}
    vid = str(base.get("Id") or "").strip()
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


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read JSON from {path}: {exc}") from exc


def output_digest(items: list[dict]) -> str:
    data = json.dumps(items, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_sync(output: Path, state: Path | None, rebuild: bool):
    output_exists = output.exists()
    items = read_json(output) if output_exists else []
    if not isinstance(items, list) or any(
        not isinstance(item, dict)
        or type(item.get("id")) not in (str, int)
        or not str(item["id"]).strip()
        for item in items
    ):
        raise ValueError(f"Invalid raw favorites array or item ID in {output}")
    ids = {str(item["id"]) for item in items}
    if state is None or not state.exists() or rebuild:
        return items, ids, 0, set()

    try:
        data = read_json(state)
        if not isinstance(data, dict) or not output_exists:
            raise ValueError("state requires its matching raw output")
        seen = data.get("seen_ids")
        if not isinstance(seen, list) or any(type(vid) not in (str, int) for vid in seen):
            raise ValueError("invalid seen_ids")
        if {str(vid) for vid in seen} != ids or data.get("seen_count", len(ids)) != len(ids):
            raise ValueError("state IDs differ from raw output IDs")
        if "version" not in data and "output_sha256" not in data:
            return items, ids, 0, set()  # Legacy state had no cursor or digest.
        if data.get("version") != 1 or data.get("output_sha256") != output_digest(items):
            raise ValueError("state digest differs from raw output")
        status = data.get("status")
        cursor = data.get("next_cursor")
        visited = data.get("visited_cursors")
        if (
            status not in ("complete", "partial", "cursor_stalled")
            or type(cursor) is not int or cursor < 0
            or not isinstance(visited, list)
            or any(type(value) is not int or value < 0 for value in visited)
            or cursor in visited
            or (status == "complete" and (cursor != 0 or visited))
        ):
            raise ValueError("invalid pagination checkpoint")
        return items, ids, cursor, set(visited)
    except ValueError as exc:
        raise ValueError(f"Invalid sync state {state}: {exc}. Use --rebuild-state with valid raw output to restart from the beginning.") from exc


def fetch_page(cli: str, page_size: int, cursor: int):
    command = [cli, "user", "favorites", "--count", str(page_size)]
    if cursor:
        command += ["--max-time", str(cursor)]
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode:
        raise ValueError(f"CLI error ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
    payload = json.loads(proc.stdout)
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise ValueError("CLI response did not report success")
    outer = payload.get("data")
    inner = outer.get("data") if isinstance(outer, dict) else None
    if not isinstance(inner, dict) or "HasMore" not in inner:
        raise ValueError("CLI response is missing pagination data")
    items = inner.get("Items")
    if items is None:
        items = []
    has_more = inner["HasMore"]
    if not isinstance(items, list) or type(has_more) not in (bool, int) or has_more not in (0, 1):
        raise ValueError("CLI response has invalid Items or HasMore")
    normalized = [normalize_item(raw) for raw in items]
    if any(not item["id"] for item in normalized):
        raise ValueError("CLI response contains a favorite without an ID")
    next_cursor = inner.get("Cursor")
    if isinstance(next_cursor, str) and re.fullmatch(r"[0-9]+", next_cursor):
        next_cursor = int(next_cursor)
    return normalized, bool(has_more), next_cursor


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Douyin favorites via douyin-open-cli.")
    parser.add_argument("--limit", type=int, default=100, help="Max distinct new items per run (default: 100)")
    parser.add_argument("--page-size", type=int, default=30, help="Per-page count 1-30 (default: 30)")
    parser.add_argument("--output", required=True, type=Path, help="Output normalized JSON file path")
    parser.add_argument("--state", type=Path, help="Optional checkpoint for incremental sync")
    parser.add_argument("--rebuild-state", action="store_true", help="Rebuild checkpoint from valid raw output and start at the first page")
    parser.add_argument("--cli", help="Explicit path to douyin-open-cli binary")
    parser.add_argument("--delay", type=float, default=0.4, help="Delay seconds between pages")
    args = parser.parse_args()
    if args.limit < 1 or not 1 <= args.page_size <= 30 or not 0 <= args.delay < float("inf"):
        parser.error("--limit must be positive, --page-size must be 1–30, and --delay must be finite and nonnegative")
    if args.rebuild_state and (args.state is None or not args.output.is_file()):
        parser.error("--rebuild-state requires --state and an existing, valid --output")

    try:
        output = args.output.resolve()
        state = args.state.resolve() if args.state else None
        if state is not None and (
            state == output or (state.exists() and output.exists() and state.samefile(output))
        ):
            raise ValueError("--state and --output must point to different files")
        existing, seen, cursor, visited = load_sync(output, state, args.rebuild_state)
        cli = resolve_cli(args.cli)
        new_items: list[dict] = []
        while True:
            count = min(args.page_size, args.limit - len(new_items))
            items, has_more, next_cursor = fetch_page(cli, count, cursor)
            for item in items:
                if item["id"] in seen:
                    continue
                if len(new_items) == args.limit:
                    break  # Replay this page if the API exceeded the requested count.
                seen.add(item["id"])
                new_items.append(item)
            else:
                if not has_more:
                    status, cursor = "complete", 0
                    visited.clear()
                    break
                if (type(next_cursor) is not int or next_cursor <= 0
                        or next_cursor == cursor or next_cursor in visited):
                    status = "cursor_stalled"
                    break
                visited.add(cursor)
                cursor = next_cursor
                if len(new_items) < args.limit:
                    time.sleep(args.delay)
                    continue
            status = "partial"
            break

        # Legacy outputs may contain duplicates. Keep the first copy in its original position.
        existing_by_id = {}
        for item in existing:
            existing_by_id.setdefault(str(item["id"]), item)
        merged = new_items + list(existing_by_id.values())
        atomic_write_json(output, merged)
        if state is not None:
            atomic_write_json(state, {
                "version": 1,
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
                "seen_count": len(seen),
                "seen_ids": sorted(seen),
                "output_sha256": output_digest(merged),
                "status": status,
                "next_cursor": cursor,
                "visited_cursors": sorted(visited),
            })
    except (OSError, ValueError, TypeError, AttributeError, OverflowError, RuntimeError) as exc:
        print(f"Fetch failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({
        "ok": True, "status": status, "new_count": len(new_items),
        "total_count": len(merged), "output": str(args.output),
        "state": str(args.state) if args.state else None,
        "next_cursor": None if status == "complete" else cursor,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
