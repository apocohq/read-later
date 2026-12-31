#!/usr/bin/env python3
"""
Render the read-later library page: assets/template.html, and its data from the state dir.

    python3 scripts/render.py STATE_DIR

Reads STATE_DIR/queue.json (order and buckets, from read-later-rank) and, for each
entry, items/<folder>/item.json (analysis, metadata) and highlights.json (the reader's
highlights, when any), adds the finished articles (status done, in items/ or done/) for
the Read shelf, and writes STATE_DIR/library.json. The template goes to
STATE_DIR/queue.html with assets/article.js (the article renderer) put into it; the page reads library.json as DAM page data, under the
name data/library.json, so both files are published in one call. The article text (content.md) is not in the page: the page loads it
from server.py (GET /items/<folder>/content, which calls article_text below) when the
reader opens an article, and in the background after it loads.
The template is the design; this script only supplies data. To restyle, edit the
template (or drop a copy at STATE_DIR/template.html, which wins).

Prints one JSON object: {"html": "<path>", "data": "<path>", "changed": true|false, "artifactId": "<id or null>", "replaces": "<id or null>", "items": N}.
The page is an interactive artifact, and only `dam artifact create --interactive` can make one. A deliver.json from before that
(an artifactId without "interactive": true) therefore yields artifactId null, so the agent creates a new
artifact, and "replaces" names the old one for the owner to delete.
`changed` is false when the data and the template are identical to the last *published* render,
so the agent can skip publishing a new artifact version. After a successful `dam artifact create` or
`dam artifact update` the agent runs `render.py --published <artifact id> STATE_DIR`, which records the id
and the published hash in deliver.json. A publish that failed is therefore retried on the next run,
and a publish that succeeded is not repeated.

Exit codes: 0 ran, 2 bad arguments, 3 STATE_DIR or queue.json missing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
BUCKETS = ("read_today", "read_next", "later")
READ_SHELF = 200  # finished articles on the page, newest first; the rest stay on the agent
WORDS_PER_MINUTE = 230  # same as read-later-rank
MAX_ARTICLE_WORDS = 12000  # keep one article well under the bridge's 1 MiB per response


def page(root: Path) -> tuple[Path, str]:
    """The page to publish and the template it comes from: STATE_DIR/template.html wins. article.js goes in where the template asks for it."""
    path = root / "template.html" if (root / "template.html").exists() else SKILL_DIR / "assets" / "template.html"
    return path, path.read_text().replace("/*ARTICLE_JS*/", (SKILL_DIR / "assets" / "article.js").read_text())


def template_hash(html: str) -> str:
    return hashlib.sha256(html.encode()).hexdigest()[:12]


def library(root: Path) -> dict:
    """What a library page shows: the queue in rank's order, the finished articles, what needs the reader's attention, and the topics."""
    path = root / "queue.json"
    queue = json.loads(path.read_text()) if path.exists() else {}
    known = topics(root)
    items = [entry(root, e, b) for b in BUCKETS for e in queue.get("buckets", {}).get(b, []) if live(root, e)]
    items += [entry(root, e, "later") for e in reopened(root, queue)]
    items += [entry(root, e, "read") for e in finished(root)]
    ids = {t["id"] for t in known}
    for i in items:
        i["topics"] = [t for t in i["topics"] if isinstance(t, str) and t in ids]  # a topic the reader dropped is no topic
    return {"generatedAt": queue.get("generatedAt"), "items": items,
            "attention": [a for a in queue.get("attention", []) if isinstance(a, dict) and a.get("url")],
            "topics": [{**t, "count": sum(t["id"] in i["topics"] for i in items if i["bucket"] != "read")} for t in known]}


def topics(root: Path) -> list[dict]:
    """The reader's topics, in their order. The host agent or the reader writes the file; nothing in it comes from a web page."""
    try:
        found = json.loads((root / "topics.json").read_text())["topics"]
        return [{"id": t["id"], "name": t["name"], "learning": t.get("learning") is True} for t in found]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def strip_frontmatter(md: str) -> str:
    if md.startswith("---\n"):
        end = md.find("\n---\n", 4)
        if end != -1:
            return md[end + 5 :]
    return md


def article_text(folder: Path) -> str:
    """The article as the reader shows it: content.md without front matter, cut at MAX_ARTICLE_WORDS. "" when there is none."""
    path = folder / "content.md"
    body = strip_frontmatter(path.read_text()) if path.exists() else ""
    words = body.split()
    if len(words) > MAX_ARTICLE_WORDS:
        body = " ".join(words[:MAX_ARTICLE_WORDS]) + "\n\n*Truncated for the library page; open the original for the rest.*"
    return body


def entry(root: Path, e: dict, bucket: str) -> dict:
    folder = root / e["item"]
    item = json.loads((folder / "item.json").read_text()) if (folder / "item.json").exists() else {}
    a = item.get("analysis") or {}
    match = item.get("match") if isinstance(item.get("match"), dict) else {}
    highlights, highlights_at = [], None
    if (folder / "highlights.json").exists():
        try:
            doc = json.loads((folder / "highlights.json").read_text())
            found = doc.get("highlights") if isinstance(doc, dict) else None
            if isinstance(found, list):
                highlights_at = doc.get("updatedAt")
                highlights = [h for h in found if isinstance(h, dict) and isinstance(h.get("id"), str) and isinstance(h.get("exact"), str)]
            else:
                print(f"warning: {folder.name}/highlights.json has no highlights list; ignored", file=sys.stderr)
        except (OSError, ValueError) as err:
            print(f"warning: {folder.name}/highlights.json unreadable: {err}", file=sys.stderr)
    return {
        "id": Path(e["item"]).name,
        "bucket": bucket,
        "title": e.get("title") or item.get("title") or e.get("url"),
        "url": e.get("url") or item.get("url"),
        "author": item.get("author"),
        "published": item.get("published"),
        "words": item.get("words"),
        "minutes": e.get("minutes"),
        "kind": item.get("kind"),
        "durationSeconds": item.get("durationSeconds"),
        "image": item.get("image") if item.get("kind") else None,  # cover art, media items only
        "transcript": bool(item.get("transcriptWords")),
        "mustRead": bool(item.get("mustRead")),
        "contentType": a.get("contentType"),
        "topics": match["topics"] if isinstance(match.get("topics"), list) else [],
        "by": a.get("by"),
        "about": a.get("about"),
        "ownProduct": a.get("ownProduct") is True,
        "tldr": a.get("tldr"),
        "keyClaims": a.get("keyClaims", []),
        "hardWon": a.get("hardWon"),
        "grounded": a.get("grounded"),
        "relevance": e.get("relevance"),
        "why": e.get("why") or "",
        "horizons": {h: match[h] for h in ("now", "next", "long") if isinstance(match.get(h), dict)},
        "priority": e.get("priority"),
        "notes": e.get("notes", []),
        "text": (folder / "content.md").exists(),  # the page loads it from the server
        "highlights": highlights,
        "highlightsAt": highlights_at,
        "via": via(item),
        **({"doneAt": item.get("doneAt")} if bucket == "read" else {}),
    }


def finished(root: Path) -> list[dict]:
    """Queue-like entries for the Read shelf: items the reader finished, from the pool and from done/ (where prune moves them)."""
    found = {}
    for pool in ("items", "done"):
        for p in (root / pool).glob("*/item.json"):
            try:
                item = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if item.get("status") != "done" or p.parent.name in found:
                continue
            found[p.parent.name] = (item.get("doneAt") or "", {"item": f"{pool}/{p.parent.name}", "minutes": minutes_of(item)})
    return [e for _, e in sorted(found.values(), key=lambda x: (x[0], x[1]["item"]), reverse=True)[:READ_SHELF]]


def reopened(root: Path, queue: dict) -> list[dict]:
    """Items the reader put back after rank wrote the queue: not in it, and not finished either. The next rank places them."""
    listed = {e.get("item") for b in queue.get("buckets", {}).values() for e in b}
    out = []
    for p in sorted((root / "items").glob("*/item.json")):
        try:
            item = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        name = f"items/{p.parent.name}"
        if name not in listed and item.get("status") == "analyzed" and str(item.get("reopenedAt") or "") > str(queue.get("generatedAt") or ""):
            out.append({"item": name, "minutes": minutes_of(item)})
    return out


def minutes_of(item: dict) -> int:
    return max(1, round(item["durationSeconds"] / 60 if item.get("durationSeconds") else (item.get("words") or 0) / WORDS_PER_MINUTE))


def live(root: Path, e: dict) -> bool:
    """False when the page finished, archived or deleted the item after rank wrote the queue."""
    path = root / e["item"] / "item.json"
    try:
        return json.loads(path.read_text()).get("status") not in ("done", "archived")
    except (OSError, ValueError):
        return False


def via(item: dict) -> dict | None:
    """Who shared the item and where, from the first capture that says so (Slack captures carry recommendedBy, sourceRef and the poster's words as note)."""
    for c in item.get("captures", []):
        if c.get("recommendedBy") or c.get("sourceRef"):
            return {"by": c.get("recommendedBy"), "ref": c.get("sourceRef"), "note": c.get("note")}
    return None


def record_published(root: Path, artifact_id: str) -> int:
    """After `dam artifact create` or `update` succeeded: remember the id and which render went out."""
    dpath = root / "deliver.json"
    state = json.loads(dpath.read_text()) if dpath.exists() else {}
    if not state.get("renderedHash"):
        print(f"error: {dpath} has no renderedHash; run render.py without --published first", file=sys.stderr)
        return 3
    state.update(artifactId=artifact_id, publishedHash=state["renderedHash"], interactive=True)
    dpath.write_text(json.dumps(state, indent=2) + "\n")
    print(json.dumps({"artifactId": artifact_id, "publishedHash": state["publishedHash"]}))
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="render.py", description="Render the read-later library page from the template and the state dir; report whether it changed.")
    ap.add_argument("state_dir", metavar="STATE_DIR")
    ap.add_argument("--published", metavar="ARTIFACT_ID", help="record that the last rendered page was published as this artifact; render nothing")
    args = ap.parse_args(argv)
    root = Path(args.state_dir).expanduser().resolve()
    if args.published:
        return record_published(root, args.published)
    qpath = root / "queue.json"
    if not qpath.exists():
        print(f"error: {qpath} missing. Run read-later-rank first.", file=sys.stderr)
        return 3
    template_path, template = page(root)
    data = {**library(root), "template": template_hash(template)}  # the server reports its own; a mismatch says republish
    items = data["items"]
    if "data/library.json" not in template or "t.label" in template:  # t.label: the topics before 2026-12-31
        print(f"error: {template_path} is a copy of an older template and does not fit the page data. Redo its changes on {SKILL_DIR / 'assets' / 'template.html'}", file=sys.stderr)
        return 2
    (root / "queue.html").write_text(template)
    (root / "library.json").write_text(json.dumps(data, ensure_ascii=False) + "\n")

    # hash the data without the timestamp, plus the template, so an unchanged queue is unchanged and a redesign republishes
    digest = hashlib.sha256((json.dumps({**data, "generatedAt": None}, sort_keys=True, ensure_ascii=False) + template).encode()).hexdigest()
    dpath = root / "deliver.json"
    state = json.loads(dpath.read_text()) if dpath.exists() else {}
    published = state.get("publishedHash") or state.get("contentHash")  # contentHash: written by older versions after a publish
    artifact_id = state.get("artifactId") if state.get("interactive") else None
    changed = published != digest or not artifact_id
    if state.pop("contentHash", None) and state.get("artifactId") and not state.get("publishedHash"):
        state["publishedHash"] = published  # migrate from the older scheme once
    state["renderedHash"] = digest
    dpath.write_text(json.dumps(state, indent=2) + "\n")
    print(json.dumps({"html": str(root / "queue.html"), "data": str(root / "library.json"), "changed": changed, "artifactId": artifact_id, "replaces": None if artifact_id else state.get("artifactId"), "items": len(items)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
