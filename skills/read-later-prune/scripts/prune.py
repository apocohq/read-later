#!/usr/bin/env python3
"""
Prune the read-later pool: move finished and dropped items out of items/.

    python3 scripts/prune.py [--dry-run] [--summary] [--merge OLD=NEW ...] [--drop LABEL ...] STATE_DIR

Folders under STATE_DIR:
    items/     the live pool; rank reads only this
    done/      items the reader finished (status "done")
    archive/   items dropped: un-bookmarked (status "archived")

Unread items stay in the pool, however old and whatever they are; rank puts the weak ones last.

`--merge ci-cd=testing` replaces a topic label everywhere, `--drop foo` removes one: in topics.md and on every item in items/.
Only with these options is anything but folders changed. An item always keeps at least one topic.

`--summary` prints only counts, as one JSON object, for an agent that must not read folder names made from web titles.

Moves whole item folders; never deletes anything. Appends one line per move to
feedback.jsonl. Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR not usable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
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


LABEL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(text.encode("utf-8", "replace"))
    os.replace(tmp, path)


def relabel(root: Path, change: dict[str, str | None], dry_run: bool) -> int:
    """Replaces labels (or drops them, value None) in topics.md and on the items. Returns how many items changed."""
    changed = 0
    for p in sorted((root / "items").glob("*/item.json")):
        try:
            item = json.loads(p.read_text())
            old = item["analysis"]["topics"]
            new = list(dict.fromkeys(t for t in (change.get(t, t) for t in old) if t)) or old
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if new != old:
            changed += 1
            item["analysis"]["topics"] = new
            if not dry_run:
                write_text(p, json.dumps(item, indent=2, ensure_ascii=False) + "\n")
    path = root / "topics.md"
    if path.exists() and not dry_run:
        head, mark, topics = path.read_text().partition("\n# Topics")
        topics = "".join(line for line in topics.splitlines(keepends=True) if not ((m := re.match(r"- ([a-z0-9-]+)\s*(?::|$)", line)) and m.group(1) in change))
        write_text(path, head + mark + topics)
    return changed


def known_labels(root: Path) -> set[str]:
    try:
        return set(re.findall(r"^- ([a-z0-9-]+)\s*(?::|$)", (root / "topics.md").read_text().partition("\n# Topics")[2], re.M))
    except OSError:
        return set()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="prune.py", description="Move finished items to done/ and dropped items to archive/. Never deletes.",
                                 epilog="Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR not usable.")
    ap.add_argument("state_dir", metavar="STATE_DIR")
    ap.add_argument("--dry-run", action="store_true", help="print what would move; move nothing")
    ap.add_argument("--summary", action="store_true", help="print only counts, as one JSON object")
    ap.add_argument("--merge", metavar="OLD=NEW", action="append", default=[], help="replace topic OLD with the listed topic NEW, in topics.md and on the items")
    ap.add_argument("--drop", metavar="LABEL", action="append", default=[], help="remove a topic from topics.md and from the items")
    args = ap.parse_args(argv)
    change = {**dict((m.split("=", 1) if "=" in m else (m, "")) for m in args.merge), **{d: None for d in args.drop}}
    root = Path(args.state_dir).expanduser().resolve()
    items = root / "items"
    if not items.is_dir():
        print(f"error: {root} has no items/ folder.", file=sys.stderr)
        return 3
    known = known_labels(root)
    for old, new in change.items():
        if not LABEL.fullmatch(old) or old not in known or (new is not None and (new not in known or new in change)):
            print(f"error: {old!r}: --merge takes two topics from topics.md, OLD=NEW, and --drop one", file=sys.stderr)
            return 2
    relabeled = relabel(root, change, args.dry_run) if change else 0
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
        print(json.dumps({**moved, "remaining": remaining, "relabeled": relabeled, "dryRun": args.dry_run}))
        return 0
    if change:
        print(f"{relabeled} item(s) relabeled", file=sys.stderr)
    print(f"{'dry run: ' if args.dry_run else ''}done {moved['done']}, archived {moved['archive']}, {remaining} item(s) remain in items/", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
