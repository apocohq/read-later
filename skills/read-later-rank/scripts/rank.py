#!/usr/bin/env python3
"""
Rank analyzed read-later items into tonight's queue. Deterministic; no model.

    python3 scripts/rank.py [--json] [--today N] [--next N] STATE_DIR

Inputs (all under STATE_DIR):
    items/*/item.json   items with `analysis` and `match` (from read-later-analyze)
    topics.json         the reader's topics, for the counts

Scoring, per item, all on a 0-10 scale:
    relevance = (best + mean) / 2 of the horizons that were judged (near, short and long term); 3 when none was.
                So an article that matters for one horizon counts, and one that matters for several counts more.
    quality   = (hardWon + grounded) / 2
    priority  = 0.5 * relevance + 0.5 * quality
                - 1 if it takes over 18 minutes (4140 words at 230 wpm, or a long video or episode); the exact value, not the rounded minutes
                + 3 if mustRead
    excluded: archived or done items, items without analysis,
              news/announcements last saved (or put back in the queue) more than 90 days ago.
              The publication date does not count: the reader chose to save the page.

Buckets: the top 3 are "Read today", the next 4 "Read next", the rest "Later".
A `not-an-article` item (a product page, a listing) is always "Later", unless the reader marked it mustRead.
Also lists what needs the reader's attention: items whose article could not be fetched
(`status: failed`), items whose analysis keeps failing (`analysisError`, no analysis yet) and the links
the Slack sweep set aside. A link the reader has since saved from the browser drops off the list, and a
fetch that used up its retries is marked `final`, so the page can say "save it again" instead of "retrying".
Writes STATE_DIR/queue.json (the order, buckets and attention list read-later-deliver renders) and prints a short text view.
Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR not usable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_RELEVANCE = 3  # not judged: about what an ordinary article gets, so it does not pass the judged ones
HORIZONS = {"now": "near term", "next": "short term", "long": "long term"}  # nearest first: it wins a tie
LONG_READ_MINUTES = 18  # 4140 words at 230 wpm; compared exactly, not rounded
WORDS_PER_MINUTE = 230
NEWS_MAX_AGE_DAYS = 90  # since the reader last saved it
WEIGHTS = {"relevance": 0.5, "quality": 0.5}
RETRY_MAX = 3  # ingest.py stops fetching after this many attempts
NOISE_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|source$|si$|nd$|dlsi$)")
SITE_PARAMS = {"youtube.com": {"t", "start", "feature", "pp", "app"}, "x.com": {"t", "s"}, "twitter.com": {"t", "s"}}  # as in ingest.py


def load_topics(path: Path) -> list[str]:
    try:
        return [t["id"] for t in json.loads(path.read_text())["topics"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def topics_of(item: dict, known: list[str]) -> list[str]:
    match = item.get("match")
    found = match.get("topics") if isinstance(match, dict) else None
    return [t for t in found if t in known] if isinstance(found, list) else []


def relevance_of(item: dict) -> tuple[float, str | None, str]:
    """The relevance, the horizon that made most of it, and the reason given for that horizon."""
    match = item.get("match") if isinstance(item.get("match"), dict) else {}
    judged = {h: match[h] for h in HORIZONS if isinstance(match.get(h), dict) and isinstance(match[h].get("score"), int)}
    if not judged:
        return DEFAULT_RELEVANCE, None, ""
    scores = [m["score"] for m in judged.values()]
    best = max(judged, key=lambda h: judged[h]["score"])
    return (max(scores) + sum(scores) / len(scores)) / 2, best, str(judged[best].get("why") or "")


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def last_saved(item: dict) -> date | None:
    """The day the reader last asked for this page: the newest capture, or when they put it back in the queue."""
    days = [d for d in map(parse_date, [item.get("reopenedAt"), *(c.get("at") for c in item.get("captures", []))]) if d]
    return max(days, default=None)


def score(item: dict, today: date) -> tuple[float, dict] | None:
    a = item.get("analysis")
    if not a or item.get("status") in ("archived", "done"):
        return None
    if not isinstance(a.get("hardWon"), dict) or not isinstance(a.get("grounded"), dict):
        return None  # analysis from an older version; read-later-analyze will redo it
    if a.get("contentType") in ("news", "announcement"):
        saved = last_saved(item)
        if saved and (today - saved).days > NEWS_MAX_AGE_DAYS:
            return None
    relevance, horizon, why = relevance_of(item)
    quality = (a["hardWon"]["score"] + a["grounded"]["score"]) / 2
    priority = WEIGHTS["relevance"] * relevance + WEIGHTS["quality"] * quality
    notes = []
    if exact_minutes(item) > LONG_READ_MINUTES:
        priority -= 1
        notes.append("long read" if not item.get("kind") else f"long {item['kind']}")
    if item.get("mustRead"):
        priority += 3
        notes.append("must read")
    return priority, {"relevance": round(relevance, 1), "quality": round(quality, 1), "horizon": horizon, "why": why, "notes": notes}


def later_only(e: dict) -> bool:
    return e["analysis"].get("contentType") == "not-an-article" and "must read" not in e["notes"]


def same_page(url: str) -> str:
    """A loose key for "the reader already has this one". ingest.py owns the real canonical form;
    this only has to match a Slack link against an item the reader saved from the browser."""
    p = urlsplit((url or "").strip())
    host = (p.hostname or "").removeprefix("www.")
    path = p.path.rstrip("/") or "/"
    pairs = parse_qsl(p.query, keep_blank_values=True)
    if host == "youtu.be":
        host, path, pairs = "youtube.com", "/watch", [("v", path.lstrip("/"))] + [kv for kv in pairs if kv[0] != "v"]
    elif host in ("m.youtube.com", "music.youtube.com"):
        host = "youtube.com"
    drop = SITE_PARAMS.get(host, set()) | ({"list", "index"} if host == "youtube.com" and path == "/watch" else set())
    query = sorted((k, v) for k, v in pairs if not NOISE_PARAMS.match(k) and k not in drop)
    return urlunsplit(("", host, path, urlencode(query), "")).lstrip("/")


def attention(folder: str, item: dict) -> dict | None:
    """Why the reader should look at this item themselves, or None. Rendered at the top of the library page."""
    if item.get("status") in ("archived", "done"):
        return None
    base = {"item": f"items/{folder}", "title": item.get("title") or item.get("url"), "url": item.get("url")}
    if item.get("status") == "failed":
        attempts = item.get("attempts", 1)
        return {**base, "kind": "fetch", "reason": item.get("failure") or "could not extract the article", "attempts": attempts,
                "final": attempts >= RETRY_MAX, "at": item.get("failedAt") or item.get("extractedAt")}
    if isinstance(item.get("captureFailed"), dict):
        return {**base, "kind": "fetch", "reason": item["captureFailed"].get("message") or "could not read the new capture", "final": True, "at": item["captureFailed"].get("at")}
    if not item.get("analysis") and isinstance(item.get("analysisError"), dict):
        return {**base, "kind": "analysis", "reason": item["analysisError"].get("message") or "analysis failed", "at": item["analysisError"].get("at")}
    return None


def slack_skipped(root: Path) -> list[dict]:
    """Links the Slack sweep set aside (login walls, social posts): the reader can save them from the browser."""
    try:
        rows = json.loads((root / "slack" / "skipped.json").read_text())
    except (OSError, ValueError):
        return []
    return [{"item": None, "title": s.get("title") or s["url"], "url": s["url"], "kind": "slack", "reason": s.get("reason") or "cannot fetch",
             "by": s.get("by"), "sourceRef": s.get("permalink"), "at": s.get("at")} for s in rows if isinstance(s, dict) and s.get("url")]


def exact_minutes(item: dict) -> float:
    """Play time for a video or audio item, reading time for an article."""
    if item.get("durationSeconds"):
        return item["durationSeconds"] / 60
    return (item.get("words") or 0) / WORDS_PER_MINUTE


def minutes(item: dict) -> int:
    return max(1, round(exact_minutes(item)))


def render_md(buckets: dict[str, list[dict]], today: date, needs: list[dict] | None = None) -> str:
    out = [f"# Read later · {today.isoformat()}", ""]
    if needs:
        out += ["## Needs attention", ""] + [f"- [{n['title']}]({n['url']}) · {n['kind']}: {n['reason']}" for n in needs] + [""]
    for name, title in (("read_today", "Read today"), ("read_next", "Read next"), ("later", "Later")):
        entries = buckets[name]
        out += [f"## {title}", ""]
        if not entries:
            out += ["_Nothing._", ""]
            continue
        for e in entries:
            a = e["analysis"]
            out.append(f"**[{e['title']}]({e['url']})** · {e['minutes']} min{' · ' + ', '.join(e['topics']) if e['topics'] else ''}")
            out.append(f"{a['tldr']}")
            if e["why"]:
                out.append(f"For you ({HORIZONS.get(e['horizon'], 'no horizon')}): {e['why']}")
            why = f"relevance {e['relevance']} · hard-won {a['hardWon']['score']} · grounded {a['grounded']['score']}"
            if e["notes"]:
                why += " · " + ", ".join(e["notes"])
            out.append(f"_{why}_")
            out.append("")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="rank.py", description="Rank analyzed read-later items into tonight's queue (deterministic, no model).",
                                 epilog="Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR not usable.")
    ap.add_argument("state_dir", metavar="STATE_DIR")
    ap.add_argument("--today", type=int, default=3, help="items in Read today (default 3)")
    ap.add_argument("--next", dest="next_", type=int, default=4, help="items in Read next (default 4)")
    ap.add_argument("--json", action="store_true", help="print queue.json to stdout instead of the text view")
    ap.add_argument("--summary", action="store_true", help="print only counts, as one JSON object: no titles or text from the web")
    args = ap.parse_args(argv)
    root = Path(args.state_dir).expanduser().resolve()
    if not (root / "items").is_dir():
        print(f"error: {root} has no items/ folder. Run read-later-ingest and read-later-analyze first.", file=sys.stderr)
        return 3

    known = load_topics(root / "topics.json")
    today = datetime.now(timezone.utc).date()
    ranked, skipped, unreadable, needs, have = [], 0, 0, [], set()
    for p in sorted((root / "items").glob("*/item.json")):
        try:
            item = json.loads(p.read_text())
        except (OSError, ValueError):
            unreadable += 1
            if not args.summary:  # the folder name is made from a title
                print(f"skip unreadable items/{p.parent.name}/item.json", file=sys.stderr)
            continue
        if item.get("status") != "failed":
            have.add(same_page(item.get("url")))  # the reader has the page itself; nothing to look at
        if att := attention(p.parent.name, item):
            needs.append(att)
        s = score(item, today)
        if s is None:
            skipped += 1
            continue
        priority, detail = s
        ranked.append({"item": f"items/{p.parent.name}", "title": item.get("title"), "url": item["url"], "priority": round(priority, 2),
                       "minutes": minutes(item), "analysis": item["analysis"], "topics": topics_of(item, known), **detail})
    needs += slack_skipped(root)
    # Only a Slack row can be resolved this way: the reader saved the page from the browser, so it is an item now.
    # A row about an item of our own (failed fetch, failed analysis) names that item and must stay.
    dropped = len(needs)
    needs = [n for n in needs if n.get("kind") != "slack" or same_page(n["url"]) not in have]
    dropped -= len(needs)
    ranked.sort(key=lambda e: (-e["priority"], e["item"]))
    top = [e for e in ranked if not later_only(e)][: args.today + args.next_]
    buckets = {"read_today": top[: args.today], "read_next": top[args.today :], "later": [e for e in ranked if e not in top]}

    counts = {t: n for t in known if (n := sum(t in e["topics"] for e in ranked))}
    queue = {"generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"), "weights": WEIGHTS,
             "buckets": {k: [{kk: vv for kk, vv in e.items() if kk != "analysis"} | {"tldr": e["analysis"]["tldr"]} for e in v] for k, v in buckets.items()},
             "attention": needs}
    tmp = root / ".queue.json.tmp"  # whole or not at all; half an emoji, which UTF-8 cannot hold, becomes "?"
    tmp.write_bytes((json.dumps(queue, indent=2, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
    os.replace(tmp, root / "queue.json")
    if args.summary:
        print(json.dumps({**{k: len(v) for k, v in buckets.items()}, "skipped": skipped, "unreadable": unreadable, "attention": len(needs), "topics": counts, "noTopic": sum(not e["topics"] for e in ranked), "notMatched": sum(e["horizon"] is None for e in ranked)}))
        return 0
    print(json.dumps(queue, indent=2, ensure_ascii=False) if args.json else render_md(buckets, today, needs))
    print(f"ranked {len(ranked)} item(s), skipped {skipped} (unanalyzed or outdated analysis, done, archived or stale news), "
          f"{len(needs)} need attention" + (f" ({dropped} already saved)" if dropped else ""), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
