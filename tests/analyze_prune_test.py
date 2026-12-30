"""python3 -m unittest tests/analyze_prune_test.py -- analyze.mjs with a stand-in `dam`, and prune.py. Needs node."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills"
DAM = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
a = sys.argv[1:]; root = Path(os.environ["ROOT"])
if a[:2] == ["agent", "list"]: print(json.dumps([{"id": "agent-h", "name": "read-later-analyst", "parentId": "agent-me"}]))
elif a[:2] == ["agent", "get"]: print(json.dumps({"models": {"defaults": {"chat": {"model": "m/x"}}}}))
elif a[:2] == ["connection", "list"]: print(json.dumps([{"id": "c1", "name": "model", "provider": {"alias": "m"}}]))
elif a[:2] == ["file", "get"]: print(json.dumps({"permissions": {"deny": ["*"]}}))
elif a[0] == "run":
    prompt = sys.stdin.read(); (root / "prompt.txt").write_text(prompt)
    if os.environ.get("BROKEN"): print("PAGE TEXT", file=sys.stderr); sys.exit(1)
    p = root / "items/a/item.json"
    if os.environ.get("MEANWHILE"): p.write_text(json.dumps({**json.loads(p.read_text()), **json.loads(os.environ["MEANWHILE"])}))
    s = {"score": 5, "reason": "r"}
    print(json.dumps({"status": "done", "sessionId": "s", "text": "PAGE ANSWER" if "# QUESTION" in prompt else json.dumps({"tldr": "t \\ud83d", "keyClaims": ["k"], "contentType": "article", "category": "news", "topics": ["llm", "a-very-long-label-he-made", "brand-new"], "hardWon": s, "grounded": s})}))
'''


class Scripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); (self.root / "bin").mkdir()
        (self.root / "bin/dam").write_text(DAM); (self.root / "bin/dam").chmod(0o755)
        for n in ("a", "bad"): (self.root / "items" / n).mkdir(parents=True); (self.root / "items" / n / "content.md").write_text("body text")
        (self.root / "items/bad/item.json").write_text("")
        self.put({"url": "https://e.com", "title": "PAGE TITLE", "status": "extracted", "extractedAt": "1"})
        (self.root / "topics.md").write_text("# Categories\n\n- news\n- llm\n\n# Topics\n\n- llm: 9\n- ai: 3\n- foo\n- a-very-long-label-he-made\n")

    def tearDown(self): self.tmp.cleanup()
    def put(self, item): (self.root / "items/a/item.json").write_text(json.dumps(item))
    def item(self): return json.loads((self.root / "items/a/item.json").read_text())

    def analyze(self, *args, stdin="", **env):
        return subprocess.run(["node", str(SKILLS / "read-later-analyze/scripts/analyze.mjs"), *args, str(self.root)], capture_output=True, text=True, input=stdin,
                              env={**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "ROOT": str(self.root), "PLATFORM_AGENT_ID": "agent-me", **env})

    def prune(self, *args):
        return subprocess.run([sys.executable, str(SKILLS / "read-later-prune/scripts/prune.py"), *args, str(self.root)], capture_output=True, text=True)

    def test_analyze(self):
        out = self.analyze("--summary")
        self.assertEqual((json.loads(out.stdout), out.stderr), ({"analyzed": 1, "failed": 0, "left": 0, "newTopics": 1}, ""))
        self.assertEqual((self.item()["status"], self.item()["analysis"]["category"]), ("analyzed", "news"))
        prompt = (self.root / "prompt.txt").read_text(); mark = next(l for l in prompt.split("\n") if len(l) == 16 and all(c in "0123456789abcdef" for c in l))
        self.assertEqual(prompt.count("\n" + mark + "\n"), 2)
        inside = prompt.split("\n" + mark + "\n")[1]; self.assertIn("PAGE TITLE", inside); self.assertIn("body text", inside)

    def test_a_click_during_the_session_stays(self):
        self.analyze(MEANWHILE='{"status": "done", "doneAt": "now"}')
        self.assertEqual((self.item()["status"], self.item()["doneAt"], self.item()["analysis"]["category"]), ("done", "now", "news"))
        self.put({"url": "https://e.com", "status": "extracted", "extractedAt": "1"})
        self.analyze(MEANWHILE='{"extractedAt": "2"}')
        self.assertNotIn("analysis", self.item())  # the text changed: this analysis is of the old one

    def test_summary_repeats_nothing_from_the_page(self):
        out = self.analyze("--summary", BROKEN="1")
        self.assertEqual(json.loads(out.stdout)["failed"], 1); self.assertNotIn("PAGE", out.stdout + out.stderr)
        out = self.analyze("--summary", "--dry-run"); self.assertNotIn("PAGE", out.stdout + out.stderr)

    def test_half_an_emoji_breaks_nothing(self):
        self.analyze(); self.assertEqual(self.item()["analysis"]["tldr"], "t \ufffd")
        doc = self.item(); doc["analysis"]["tldr"] = "\ud83d"; self.put(doc)
        out = subprocess.run([sys.executable, str(SKILLS / "read-later-rank/scripts/rank.py"), "--summary", str(self.root)], capture_output=True, text=True)
        self.assertEqual((json.loads(out.stdout)["unreadable"], json.loads(out.stdout)["topics"], out.stderr), (1, ["llm", "brand-new"], "")); self.assertTrue(json.loads((self.root / "queue.json").read_text())["buckets"])

    def test_ask(self):
        out = self.analyze("--ask", "-", "--item", "a", stdin="why $(id)?\n")
        self.assertEqual(json.loads(out.stdout), {"item": "a", "untrusted": True, "truncated": False, "answer": "PAGE ANSWER"})
        self.assertIn("why $(id)?", (self.root / "prompt.txt").read_text())
        out = self.analyze("--ask", "why", "--item", "a", BROKEN="1"); self.assertEqual((out.returncode, out.stdout), (1, "")); self.assertNotIn("PAGE", out.stderr)
        self.assertEqual(self.analyze("--ask", "why", "--item", "../a").returncode, 2)

    def test_prune_labels(self):
        self.put({"status": "analyzed", "analysis": {"topics": ["ai", "llm", "foo"]}})
        before = (self.root / "topics.md").read_text()
        self.assertEqual(json.loads(self.prune("--summary", "--dry-run", "--merge", "ai=llm").stdout)["relabeled"], 1); self.assertEqual((self.root / "topics.md").read_text(), before)
        self.assertEqual(json.loads(self.prune("--summary", "--merge", "ai=llm", "--drop", "foo").stdout), {"done": 0, "archive": 0, "remaining": 2, "relabeled": 1, "dryRun": False})
        self.assertEqual(self.item()["analysis"]["topics"], ["llm"])
        self.assertEqual((self.root / "topics.md").read_text(), "# Categories\n\n- news\n- llm\n\n# Topics\n\n- llm: 9\n- a-very-long-label-he-made\n")
        for bad in (["--merge", "llm"], ["--merge", "llm=nope"], ["--merge", "llm=llm"], ["--drop", "news"]): self.assertEqual(self.prune(*bad).returncode, 2)


if __name__ == "__main__":
    unittest.main()
