"""python3 -m unittest tests/library_api_test.py -- the library API on a throwaway state dir, and the server around it."""
import json, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/read-later-deliver/scripts"
sys.path.insert(0, str(SCRIPTS))
import library_api as api  # noqa: E402


def make_state(root: Path) -> None:
    for pool, name, status in (("items", "a", "analyzed"), ("items", "b", "analyzed"), ("done", "c", "done"), ("archive", "z", "archived")):
        d = root / pool / name
        d.mkdir(parents=True)
        (d / "item.json").write_text(json.dumps({"url": f"https://e.com/{name}", "title": name.upper(), "status": status, "words": 460, "analysis": {"tldr": "t", "by": {"people": [], "publisher": "Acme"}, "ownProduct": True}, "match": {"topics": ["x", "dropped"], "now": {"score": 7, "why": "w"}}}))
        (d / "content.md").write_text(f'---\ntitle: "{name}"\n---\n\nbody {name}\n')
    (root / "topics.json").write_text(json.dumps({"topics": [{"id": "x", "name": "X ray", "about": "private", "learning": True}, {"id": "y", "name": "Y"}]}))
    (root / "queue.json").write_text(json.dumps({"generatedAt": "2026-01-01T00:00:00Z",
        "buckets": {"read_today": [{"item": "items/a", "minutes": 2}], "read_next": [], "later": [{"item": "items/b", "minutes": 2}]}, "attention": [{"url": "https://e.com/f"}, {"no": "url"}]}))


class Api(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); make_state(self.root)
        self.call = lambda *a: api.handle(self.root, *a)

    def tearDown(self):
        self.tmp.cleanup()

    def test_library_is_live(self):
        code, doc = self.call("GET", "/library")
        self.assertEqual((code, [(i["id"], i["bucket"]) for i in doc["items"]]), (200, [("a", "read_today"), ("b", "later"), ("c", "read")]))
        self.assertEqual(len(doc["attention"]), 1)
        self.assertEqual(doc["topics"], [{"id": "x", "name": "X ray", "learning": True, "count": 2}, {"id": "y", "name": "Y", "learning": False, "count": 0}])
        self.assertEqual([(i["topics"], i["by"]["publisher"], i["ownProduct"], i["horizons"]["now"]["score"]) for i in doc["items"]], [(["x"], "Acme", True, 7)] * 3)
        self.call("PATCH", "/items/a", {"status": "done"})
        self.assertEqual({i["id"]: i["bucket"] for i in self.call("GET", "/library")[1]["items"]}["a"], "read")

    def test_library_without_a_queue(self):
        (self.root / "queue.json").unlink()
        self.assertEqual([i["id"] for i in self.call("GET", "/library")[1]["items"]], ["c"])

    def test_content_and_paths(self):
        self.assertEqual(self.call("GET", "/items/a/content")[1]["markdown"].strip(), "body a")
        for bad in ("/items/../content", "/items/..%2f..%2fetc/content", "/items/%2e%2e/content", "/items/.hidden/content", "/items/nope/content"):
            self.assertIn(self.call("GET", bad)[0], (400, 404), bad)
        self.assertEqual(self.call("POST", "/items/a", {})[0], 405)
        self.assertEqual(self.call("GET", "/etc")[0], 404)

    def test_search(self):
        self.assertEqual(self.call("GET", "/search?q=BODY%20%20a")[1], {"items": ["a"]})
        self.assertEqual(self.call("GET", "/search?q=body")[1], {"items": ["a", "b", "c"]})
        for q in ("/search", "/search?q=", "/search?q=bo", "/search?q=nothing+here"):
            self.assertEqual(self.call("GET", q)[1], {"items": []})

    def test_status(self):
        self.assertEqual(self.call("PATCH", "/items/a", {"status": "x"})[0], 400)
        self.assertEqual(self.call("PATCH", "/items/a", [])[0], 400)
        self.assertEqual(self.call("PATCH", "/items/c", {"status": "unread"}), (200, {"item": "c", "status": "analyzed"}))
        self.assertTrue((self.root / "items/c/item.json").exists())
        self.assertEqual(self.call("PATCH", "/items/b", {"status": "archived"})[0], 200)
        self.assertEqual(self.call("PATCH", "/items/b", {"status": "done"})[0], 409)
        self.assertEqual([json.loads(l)["action"] for l in (self.root / "feedback.jsonl").read_text().splitlines()], ["reopen", "archive"])

    def test_highlights(self):
        good = {"id": "h1", "exact": "body", "start": 0, "color": "green", "evil": "<x>"}
        self.assertEqual(self.call("PUT", "/items/a/highlights", {"item": "a", "highlights": [good]})[0], 200)
        self.assertEqual(self.call("GET", "/library")[1]["items"][0]["highlights"], [{k: v for k, v in good.items() if k != "evil"}])
        for bad in ({}, {"highlights": [{"id": 1, "exact": "x"}]}, {"item": "b", "highlights": []}, None):
            self.assertEqual(self.call("PUT", "/items/a/highlights", bad)[0], 400)

    def test_highlights_from_two_pages(self):
        h = lambda i: {"id": i, "exact": "body"}
        put = lambda base, *ids: self.call("PUT", "/items/a/highlights", {"highlights": [h(i) for i in ids], "base": base})
        at = put(None, "h1")[1]["updatedAt"]
        self.assertEqual(self.call("GET", "/library")[1]["items"][0]["highlightsAt"], at)
        code, doc = put(None, "h2")
        self.assertEqual((code, [x["id"] for x in doc["highlights"]], doc["highlightsAt"]), (409, ["h1"], at))
        self.assertEqual(put(at, "h1", "h2")[0], 200)

    def test_half_an_emoji(self):
        self.assertEqual(self.call("PUT", "/items/a/highlights", {"highlights": [{"id": "h", "exact": "x", "prefix": "\udc00"}]})[0], 200)
        self.assertEqual([p.name for p in (self.root / "items/a").glob(".*")], [])

    def test_reopened_after_the_queue(self):
        self.call("PATCH", "/items/c", {"status": "unread"})  # in done/, not in queue.json
        self.assertEqual({i["id"]: i["bucket"] for i in self.call("GET", "/library")[1]["items"]}["c"], "later")

    def test_delete(self):
        self.assertEqual(self.call("DELETE", "/items/z")[0], 200)
        self.assertFalse((self.root / "archive/z").exists())
        self.assertEqual(self.call("DELETE", "/items/z")[0], 404)

    def test_server(self):
        port = 5561
        run = lambda: json.loads(subprocess.run([sys.executable, str(SCRIPTS / "server.py"), "--ensure", "--port", str(port), str(self.root)], capture_output=True, text=True).stdout)
        first = run()
        try:
            self.assertTrue(first["running"] and first["started"], first)
            self.assertFalse(run()["started"])
            def req(method, path, data=None):
                try:
                    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, method=method), timeout=5) as r: return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
            self.assertEqual(req("GET", "/health")[1]["app"], "read-later")
            self.assertEqual(set(req("GET", "/items")[1]["items"]), {"a", "b", "c"})
            self.assertEqual(req("PATCH", "/items/a", b"{nope")[0], 400)
            self.assertEqual(req("PATCH", "/items/a", b'{"status":"done"}')[0], 200)
        finally:
            import os, signal; os.kill(first["pid"], signal.SIGTERM); time.sleep(.3)

    def test_render(self):
        out = subprocess.run([sys.executable, str(SCRIPTS / "render.py"), str(self.root)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        html = (self.root / "queue.html").read_text()
        self.assertIn("const ReadLater", html); self.assertNotIn("/*ARTICLE_JS*/", html)
        self.assertEqual(json.loads((self.root / "library.json").read_text())["template"], self.call("GET", "/items")[1]["template"])


if __name__ == "__main__":
    unittest.main()
