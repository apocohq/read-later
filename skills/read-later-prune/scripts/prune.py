#!/usr/bin/env python3
"""
Prune the read-later pool: move finished and dropped items out of items/.

    python3 scripts/prune.py [--dry-run] [--summary] STATE_DIR

Folders under STATE_DIR:
    items/     the live pool; rank reads only this
    done/      items the reader finished (status "done")
    archive/   items dropped: un-bookmarked (status "archived")

Unread items stay in the pool, however old and whatever they are; rank puts the weak ones last.

`--summary` prints only counts, as one JSON object, for an agent that must not read folder names made from web titles.

Moves whole item folders; never deletes anything. Appends one line per move to
feedback.jsonl. Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR not usable.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

def verdict(item: dict) -> tuple[str, str] | None:
    """Return (destination folder, reason) or None to keep."""
    status = item.get("status")
    if status == "done":
        return "done", "finished reading"
    if status == "archived":
        return "archive", "removed by the reader"
    return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="prune.py", description="Move finished items to done/ and dropped items to archive/. Never deletes.",
                                 epilog="Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR not usable.")
    ap.add_argument("state_dir", metavar="STATE_DIR")
    ap.add_argument("--dry-run", action="store_true", help="print what would move; move nothing")
    ap.add_argument("--summary", action="store_true", help="print only counts, as one JSON object")
    args = ap.parse_args(argv)
    root = Path(args.state_dir).expanduser().resolve()
    items = root / "items"
    if not items.is_dir():
        print(f"error: {root} has no items/ folder.", file=sys.stderr)
        return 3
    moved = {"done": 0, "archive": 0}
    for p in sorted(items.glob("*/item.json")):
        try:
            item = json.loads(p.read_text())
        except Exception as e:  # noqa: BLE001
            if not args.summary:
                print(f"skip unreadable {p}: {e}", file=sys.stderr)
            continue
        v = verdict(item)
        if not v:
            continue
        dest_name, reason = v
        folder = p.parent.name
        dest = root / dest_name / folder
        if not args.summary:
            print(f"{'would move' if args.dry_run else 'moved':10} items/{folder} -> {dest_name}/  ({reason})")
        if args.dry_run:
            moved[dest_name] += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(f"{folder}-{int(datetime.now().timestamp())}")
        shutil.move(str(p.parent), str(dest))
        moved[dest_name] += 1
        with (root / "feedback.jsonl").open("a") as f:
            f.write(json.dumps({"item": folder, "action": f"move:{dest_name}", "reason": reason, "at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}) + "\n")
    remaining = len(list(items.glob("*/item.json")))
    if args.summary:
        print(json.dumps({**moved, "remaining": remaining, "dryRun": args.dry_run}))
        return 0
    print(f"{'dry run: ' if args.dry_run else ''}done {moved['done']}, archived {moved['archive']}, {remaining} item(s) remain in items/", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
