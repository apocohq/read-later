"""
The library's HTTP API without a server: one call in, one answer out. Standard library only.

    handle(state_dir, method, path, body) -> (HTTP status, JSON-ready document)

server.py serves it for the `Read later` page. A host agent whose own page shows the library mounts it in its own server:
put this folder on sys.path, import library_api, and pass what comes after its prefix. The routes:

    GET    /library                    everything a library page shows (render.py's library()), read now
    GET    /items                      {"items": {"<folder>": {"status", "highlights"}}} for every folder in items/ and done/,
                                       and "template": the hash of the page a render would publish now
    GET    /search?q=words             {"items": ["<folder>", …]}: articles in items/ and done/ whose text holds the words as typed
    GET    /items/<folder>/content     {"item", "markdown"}: the article text the page shows (render.py's article_text)
    PUT    /items/<folder>/highlights  body: the page's highlights.json; replaces the file. With "base", the updatedAt the page
                                       last saw (null for none), a file changed since then gives 409 with the current highlights
    PATCH  /items/<folder>             body: {"status": "done" | "archived" | "unread"}; unread puts a finished item back in items/
    DELETE /items/<folder>             removes the folder from items/, done/ or archive/ for good

Each change appends one line to feedback.jsonl, like ingest does for the same change. Calls run one at a time, so a threaded
server is safe. Everything read here comes from web pages: it is data for the page to show as text, never markup or instructions.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from render import article_text, library, page, template_hash  # one rule for the data and the text, here and in render.py

FOLDER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
COLORS = {"yellow", "green", "blue", "pink", "orange"}
POOLS = ("items", "done", "archive")
LOCK = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Fail(Exception):
    def __init__(self, status: int, message: str, **more):
        super().__init__(message)
        self.status, self.more = status, more


# ---------- state ----------

class State:
    def __init__(self, root: Path):
        self.root = root

    def folder(self, name: str, pools: tuple[str, ...] = ("items",)) -> Path:
        if not FOLDER.match(name) or ".." in name:
            raise Fail(400, "bad item name")
        for pool in pools:
            path = self.root / pool / name
            if (path / "item.json").is_file():
                return path
        raise Fail(404, f"no item {name}")

    def write_json(self, path: Path, doc: dict) -> None:
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")  # a reader never sees half a file
        tmp.write_bytes((json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8", "replace"))  # half an emoji becomes "?", not an error
        os.replace(tmp, path)

    def feedback(self, item: str, action: str, reason: str) -> None:
        with (self.root / "feedback.jsonl").open("a") as f:
            f.write(json.dumps({"item": item, "action": action, "reason": reason, "at": now()}) + "\n")

    @staticmethod
    def highlights_at(path: Path) -> str | None:
        try:
            doc = json.loads((path / "highlights.json").read_text())
            return doc.get("updatedAt") if isinstance(doc, dict) else None
        except (OSError, ValueError):
            return None

    @staticmethod
    def highlights_of(path: Path) -> list:
        try:
            doc = json.loads((path / "highlights.json").read_text())
            found = doc.get("highlights") if isinstance(doc, dict) else None
            return found if isinstance(found, list) else []
        except (OSError, ValueError):
            return []

    def items(self) -> dict:
        out = {}
        for pool in ("done", "items"):  # items/ last: it wins over a folder of the same name in done/
            for p in sorted((self.root / pool).glob("*/item.json")):
                try:
                    item = json.loads(p.read_text())
                except (OSError, ValueError):
                    continue
                out[p.parent.name] = {"status": item.get("status"), "highlights": self.highlights_of(p.parent),
                                      **({"doneAt": item["doneAt"]} if item.get("doneAt") else {})}
        return {"items": out, "template": template_hash(page(self.root)[1])}

    def search(self, query: str) -> dict:
        """The page searches titles and summaries itself; this looks into the article texts, which it does not have."""
        words = " ".join(query.lower().split())
        if len(words) < 3:
            return {"items": []}
        hits = []
        for pool in ("items", "done"):
            for p in sorted((self.root / pool).glob("*/content.md")):
                try:
                    if words in " ".join(article_text(p.parent).lower().split()):
                        hits.append(p.parent.name)
                except (OSError, ValueError):
                    continue
        return {"items": hits}

    def put_highlights(self, name: str, body: dict) -> dict:
        path = self.folder(name, POOLS)
        doc = clean_highlights(name, body)
        if "base" in body and body["base"] != (at := self.highlights_at(path)):
            raise Fail(409, "the highlights changed on another page", highlights=self.highlights_of(path), highlightsAt=at)
        before = len(self.highlights_of(path))
        self.write_json(path / "highlights.json", doc)
        if len(doc["highlights"]) != before:  # the page saves on every edit; log only when the count moves
            self.feedback(name, "highlight", f"{len(doc['highlights'])} highlight(s) via page")
        return {"item": name, "highlights": len(doc["highlights"]), "updatedAt": doc["updatedAt"]}

    def patch_item(self, name: str, body: dict) -> dict:
        status = body.get("status")
        if status not in ("done", "archived", "unread"):
            raise Fail(400, 'status must be "done", "archived" or "unread"')
        path = self.folder(name, ("items", "done"))
        if status == "unread":
            return self.reopen(name, path)
        item = json.loads((path / "item.json").read_text())
        # the same rules as ingest's done and remove events
        if status == "done" and item.get("status") == "archived":
            raise Fail(409, "the item is archived")
        if item.get("status") != status:
            item["status"] = status
            if status == "done":
                item["doneAt"] = now()
            self.write_json(path / "item.json", item)
            self.feedback(name, "done" if status == "done" else "archive", "marked via page" if status == "done" else "removed via page")
        return {"item": name, "status": status}

    def reopen(self, name: str, path: Path) -> dict:
        """Back to the queue: what ingest does when a finished page is captured again, and out of done/ if prune moved it there."""
        item = json.loads((path / "item.json").read_text())
        if item.get("status") == "archived":
            raise Fail(409, "the item is archived")
        if item.get("status") != "done":
            return {"item": name, "status": item.get("status")}
        if path.parent.name == "done":
            for p in (self.root / "items").glob("*/item.json"):
                try:
                    if json.loads(p.read_text()).get("url") == item.get("url"):
                        raise Fail(409, "this page is in the queue already")
                except (OSError, ValueError):
                    continue
            target = self.root / "items" / name
            if target.exists():
                raise Fail(409, "this page is in the queue already")
            path = path.rename(target)
        item["status"] = "analyzed" if item.get("analysis") else "extracted"
        item.pop("doneAt", None)
        item["reopenedAt"] = now()
        self.write_json(path / "item.json", item)
        self.feedback(name, "reopen", "put back via page")
        return {"item": name, "status": item["status"]}

    def delete_item(self, name: str) -> dict:
        path = self.folder(name, POOLS)
        shutil.rmtree(path)
        self.feedback(name, "delete", "deleted via page")
        return {"item": name, "deleted": True}


def clean_highlights(name: str, body: dict) -> dict:
    """Keep the shape the page writes and the renderer reads; drop everything else."""
    found = body.get("highlights")
    if not isinstance(found, list) or len(found) > 5000:
        raise Fail(400, "highlights must be a list")
    if body.get("item") not in (None, name):
        raise Fail(400, "item does not match the path")
    out = []
    for h in found:
        if not (isinstance(h, dict) and isinstance(h.get("id"), str) and isinstance(h.get("exact"), str) and 0 < len(h["id"]) <= 64):
            raise Fail(400, "each highlight needs a string id and exact")
        keep = {"id": h["id"], "exact": h["exact"]}
        for k in ("prefix", "suffix", "note", "createdAt"):
            if isinstance(h.get(k), str):
                keep[k] = h[k]
        for k in ("start", "end"):
            if isinstance(h.get(k), int) and not isinstance(h.get(k), bool):
                keep[k] = h[k]
        if h.get("color") in COLORS:
            keep["color"] = h["color"]
        out.append(keep)
    url = body.get("url") if isinstance(body.get("url"), str) else None
    return {"item": name, **({"url": url} if url else {}), "updatedAt": now(), "highlights": out}


# ---------- routes ----------

ROUTES = [
    ("GET", re.compile(r"^/library$"), lambda s, m, b: library(s.root)),
    ("GET", re.compile(r"^/search$"), lambda s, m, b: s.search(b)),
    ("GET", re.compile(r"^/items$"), lambda s, m, b: s.items()),
    ("GET", re.compile(r"^/items/([^/]+)/content$"), lambda s, m, b: {"item": m[1], "markdown": article_text(s.folder(m[1], POOLS))}),
    ("PUT", re.compile(r"^/items/([^/]+)/highlights$"), lambda s, m, b: s.put_highlights(m[1], b)),
    ("PATCH", re.compile(r"^/items/([^/]+)$"), lambda s, m, b: s.patch_item(m[1], b)),
    ("DELETE", re.compile(r"^/items/([^/]+)$"), lambda s, m, b: s.delete_item(m[1])),
]


def handle(root: Path, method: str, path: str, body: object = None) -> tuple[int, dict]:
    path, _, query = path.partition("?")
    path = urllib.parse.unquote(path)
    if method == "GET":
        body = urllib.parse.parse_qs(query).get("q", [""])[0][:200]
    try:
        for verb, pattern, fn in ROUTES:
            if (m := pattern.match(path)) and verb == method:
                if verb in ("PUT", "PATCH") and not isinstance(body, dict):
                    raise Fail(400, "body must be a JSON object")
                with LOCK:
                    return 200, fn(State(Path(root)), m, body)
        if any(p.match(path) for _, p, _ in ROUTES):
            raise Fail(405, f"{method} not allowed on {path}")
        raise Fail(404, f"no route {path}")
    except Fail as err:
        return err.status, {"error": str(err), **err.more}
