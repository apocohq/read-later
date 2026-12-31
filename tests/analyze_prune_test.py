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
elif a[:2] == ["file", "get"] and os.environ.get("FULL") and not (root / "woke").exists(): (root / "woke").write_text(""); print("error: agent could not start: it can't start yet.", file=sys.stderr); sys.exit(1)
elif a[:2] == ["file", "get"]: print(json.dumps({"permissions": {"deny": ["*"]}}))
elif a[0] == "run":
    prompt = sys.stdin.read(); (root / "prompt.txt").write_text(prompt)
    if os.environ.get("BROKEN"): print("PAGE TEXT", file=sys.stderr); sys.exit(1)
    p = root / "items/a/item.json"
    if os.environ.get("MEANWHILE"): p.write_text(json.dumps({**json.loads(p.read_text()), **json.loads(os.environ["MEANWHILE"])}))
    s = {"score": 5, "reason": "r"}
    if "# QUESTION" in prompt: text = "PAGE ANSWER"
    elif "You match saved" in prompt:
        with (root / "match.txt").open("a") as f: f.write(prompt + "\\n=====\\n")
        rows = [json.loads(l) for l in prompt.splitlines() if l.startswith('{"n":')]
        parts = [p for p in ("topics", "now", "next", "long") if f'"{p}":' in prompt.split("# RESULT")[1]]
        text = json.dumps({"items": [{"n": r["n"], **{p: ["evals"] if p == "topics" else {"score": {"now": 8, "next": 2, "long": 2}[p], "why": "for you"} for p in parts}} for r in rows]})
        if any(r["title"] == "CRASH" for r in rows): sys.exit(1)
        if any(r["title"] == "POISON" for r in rows): text = "I cannot"
    else:
        (root / "article.txt").write_text(prompt)
        text = json.dumps({"tldr": "t \\ud83d", "keyClaims": ["k"], "contentType": "article", "by": {"people": [{"name": "Ann", "affiliation": ""}], "publisher": "Acme"}, "about": {"companies": ["Acme"], "people": []}, "ownProduct": True, "hardWon": s, "grounded": s})
    print(json.dumps({"status": "done", "sessionId": "s", "text": text}))
'''


class Scripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); (self.root / "bin").mkdir()
        (self.root / "bin/dam").write_text(DAM); (self.root / "bin/dam").chmod(0o755)
        for n in ("a", "bad"): (self.root / "items" / n).mkdir(parents=True); (self.root / "items" / n / "content.md").write_text("body text")
        (self.root / "items/bad/item.json").write_text("")
        self.put({"url": "https://e.com", "title": "PAGE TITLE", "status": "extracted", "extractedAt": "1"})
        self.topics([{"id": "evals", "name": "Agent evals", "about": "how to measure"}, {"id": "cost", "name": "Cost"}])

    def tearDown(self): self.tmp.cleanup()
    def topics(self, found): (self.root / "topics.json").write_text(json.dumps({"topics": found}))
    def focus(self, **parts): (self.root / "focus.md").write_text("# Focus\n\n" + "\n\n".join(f"## {h}\n\n{t}" for h, t in ((k.replace("_", " "), v) for k, v in parts.items())) + "\n")
    def matches(self): return [m for m in (self.root / "match.txt").read_text().split("\n=====\n") if m] if (self.root / "match.txt").exists() else []
    def analyzed(self, name, **more):
        (self.root / name).mkdir(parents=True, exist_ok=True); (self.root / name / "content.md").write_text("x")
        (self.root / name / "item.json").write_text(json.dumps({"url": f"https://e.com/{name}", "title": name, "status": "analyzed", "analysis": {"version": "8", "at": "1", "tldr": "TLDR", "hardWon": {"score": 5}, "grounded": {"score": 5}}, **more}))
    def put(self, item): (self.root / "items/a/item.json").write_text(json.dumps(item))
    def item(self): return json.loads((self.root / "items/a/item.json").read_text())

    def analyze(self, *args, stdin="", **env):
        return subprocess.run(["node", str(SKILLS / "read-later-analyze/scripts/analyze.mjs"), *args, str(self.root)], capture_output=True, text=True, input=stdin,
                              env={**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "ROOT": str(self.root), "PLATFORM_AGENT_ID": "agent-me", **env})

    def prune(self, *args):
        return subprocess.run([sys.executable, str(SKILLS / "read-later-prune/scripts/prune.py"), *args, str(self.root)], capture_output=True, text=True)

    def test_analyze(self):
        out = self.analyze("--summary")
        self.assertEqual((json.loads(out.stdout), out.stderr), ({"analyzed": 1, "failed": 0, "left": 0, "matched": 1, "matchFailed": 0, "horizons": []}, ""))
        self.assertEqual((self.item()["status"], self.item()["analysis"]["by"]["publisher"]), ("analyzed", "Acme"))
        prompt = (self.root / "article.txt").read_text(); mark = next(l for l in prompt.split("\n") if len(l) == 16 and all(c in "0123456789abcdef" for c in l))
        self.assertEqual(prompt.count("\n" + mark + "\n"), 2)
        inside = prompt.split("\n" + mark + "\n")[1]; self.assertIn("PAGE TITLE", inside); self.assertIn("body text", inside)

    def test_a_click_during_the_session_stays(self):
        self.analyze(MEANWHILE='{"status": "done", "doneAt": "now"}')
        self.assertEqual((self.item()["status"], self.item()["doneAt"], self.item()["analysis"]["by"]["publisher"]), ("done", "now", "Acme"))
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
        self.assertEqual((json.loads(out.stdout)["unreadable"], json.loads(out.stdout)["topics"], out.stderr), (1, {"evals": 1}, "")); self.assertTrue(json.loads((self.root / "queue.json").read_text())["buckets"])

    def test_waits_for_room(self):
        out = self.analyze("--summary", FULL="1", READ_LATER_ROOM_WAIT_MS="10"); self.assertEqual(json.loads(out.stdout)["analyzed"], 1); self.assertIn("no room", (self.root / "analyze.log").read_text())

    def test_ask(self):
        out = self.analyze("--ask", "-", "--item", "a", stdin="why $(id)?\n")
        self.assertEqual(json.loads(out.stdout), {"item": "a", "untrusted": True, "truncated": False, "answer": "PAGE ANSWER"})
        self.assertIn("why $(id)?", (self.root / "prompt.txt").read_text())
        out = self.analyze("--ask", "why", "--item", "a", BROKEN="1"); self.assertEqual((out.returncode, out.stdout), (1, "")); self.assertNotIn("PAGE", out.stderr)
        self.assertEqual(self.analyze("--ask", "why", "--item", "../a").returncode, 2)

    def test_match_judges_only_what_changed(self):
        self.focus(Near_term="ship the pilot", Short_term="pick a platform", Long_term="lead the field")
        self.analyze()
        m = self.item()["match"]
        self.assertEqual((m["topics"], m["now"]["score"], m["next"]["why"], m["long"]["score"]), (["evals"], 8, "for you", 2))
        self.assertEqual(len(self.matches()), 1); self.analyze(); self.assertEqual(len(self.matches()), 1)  # nothing changed: nothing asked
        first = self.matches()[0]; mark = next(l for l in first.split("\n") if len(l) == 16 and all(c in "0123456789abcdef" for c in l))
        before, inside = first.split("\n" + mark + "\n")[:2]
        self.assertIn("ship the pilot", before); self.assertIn("evals: Agent evals. how to measure", before); self.assertIn("PAGE TITLE", inside); self.assertNotIn("PAGE TITLE", before)
        self.focus(Near_term="something else", Short_term="pick a platform", Long_term="lead the field"); self.analyze()
        last = self.matches()[-1]; self.assertEqual(len(self.matches()), 2); self.assertIn("something else", last); self.assertNotIn("pick a platform", last); self.assertNotIn("# TOPICS", last)
        self.topics([{"id": "evals", "name": "Agent evals", "learning": True}]); self.analyze()
        last = self.matches()[-1]; self.assertIn("Learning now: Agent evals.", last); self.assertIn("# TOPICS", last); self.assertNotIn("pick a platform", last)

    def test_match_batches_and_a_page_that_blocks_its_batch(self):
        (self.root / "items/a/item.json").unlink()
        for i in range(14): self.analyzed(f"items/n{i:02}")
        self.analyzed("items/n03", title="POISON"); self.analyzed("done/d", status="done"); self.analyzed("items/gone", status="archived")
        self.focus(Near_term="x")
        out = json.loads(self.analyze("--summary").stdout)
        self.assertEqual((out["analyzed"], out["matched"], out["matchFailed"]), (0, 14, 1))
        got = lambda n: json.loads((self.root / n / "item.json").read_text()).get("match") or {}
        self.assertEqual([got("done/d").get("topics"), "now" in got("done/d"), got("items/gone"), got("items/n03")], [["evals"], False, {}, {}])
        self.assertTrue(all("now" in got(f"items/n{i:02}") for i in range(14) if i != 3))

    def test_an_article_that_never_matches_costs_little_and_blocks_nobody(self):
        (self.root / "items/a/item.json").unlink(); self.focus(Near_term="x")
        for i in range(12): self.analyzed(f"items/n{i:02}")
        self.analyzed("items/n03", title="CRASH")
        got = lambda n: json.loads((self.root / "items" / n / "item.json").read_text()); done = lambda: sum("match" in got(f"n{i:02}") for i in range(12))
        self.analyze(); self.assertEqual(done(), 0)
        self.analyze(); self.assertEqual(done(), 9)  # four sessions of three
        self.analyze(); self.assertEqual((done(), got("n03")["matchError"]["tries"], "matchError" in got("n04")), (11, 1, False))
        self.analyze(); self.assertEqual(got("n03")["matchError"]["tries"], 1)  # nothing else worked: it may be the connection
        self.analyzed("items/p", title="POISON"); (self.root / "items/n03/item.json").unlink()
        for _ in range(3): self.analyze()
        n = len(self.matches()); self.analyze(); self.assertEqual((len(self.matches()), got("p")["matchError"]["tries"]), (n, 3))

    def test_a_horizon_that_left_the_brief_no_longer_counts(self):
        self.focus(near_term="x", Short_term="y"); out = json.loads(self.analyze("--summary").stdout); self.assertEqual(out["horizons"], ["now", "next"])  # any case
        self.focus(Short_term="y"); n = len(self.matches()); self.analyze()
        self.assertEqual((len(self.matches()), "now" in self.item()["match"], "next" in self.item()["match"]), (n, False, True))
        self.topics([{"id": "cost", "name": "Cost"}, {"id": "evals", "name": "Agent evals", "about": "how to measure"}]); self.analyze(); self.assertEqual(len(self.matches()), n)  # a new order

    def test_odd_matches_break_nothing(self):
        for i, odd in enumerate(("x", [1], {"topics": 3}, {"topics": [{}, "evals"], "now": 4}, {"topics": None, "now": {"score": "9"}})): self.analyzed(f"items/o{i}", match=odd)
        out = subprocess.run([sys.executable, str(SKILLS / "read-later-rank/scripts/rank.py"), "--summary", str(self.root)], capture_output=True, text=True)
        self.assertEqual((out.returncode, json.loads(out.stdout)["topics"]), (0, {"evals": 1}))
        sys.path.insert(0, str(SKILLS / "read-later-deliver/scripts")); import render
        self.assertEqual(sorted(i["topics"] for i in render.library(self.root)["items"])[-1], ["evals"])
        self.focus(Near_term="x"); self.analyze(); self.assertEqual(set(json.loads((self.root / "items/o0/item.json").read_text())["match"]), {"at", "topics", "topicsFor", "now"})

    def test_reader_files(self):
        (self.root / "topics.json").unlink(); self.analyze(); self.assertTrue(json.loads((self.root / "topics.json").read_text())["topics"])
        self.assertNotIn("now", self.item().get("match", {}))  # no focus.md: topics only
        for bad in ("nope", {"topics": [{"id": "A B", "name": "x"}]}, {"topics": [{"id": "a", "name": "x"}] * 2}, {"topics": [{"id": 2026, "name": "x"}]}, {"topics": [{"id": "none", "name": "x"}]}):
            (self.root / "topics.json").write_text(json.dumps(bad)); self.assertEqual(self.analyze().returncode, 3)
        self.topics([]); self.focus(Near_term="x"); self.assertEqual(self.analyze().returncode, 0)

    def test_rank_uses_the_best_horizon_and_the_mean(self):
        self.analyzed("items/long", match={"now": {"score": 0, "why": ""}, "next": {"score": 0, "why": ""}, "long": {"score": 9, "why": "big"}, "topics": ["evals", "dropped"]})
        self.analyzed("items/flat", match={"now": {"score": 4, "why": ""}, "next": {"score": 4, "why": ""}, "long": {"score": 4, "why": ""}})
        self.analyzed("items/new")
        out = subprocess.run([sys.executable, str(SKILLS / "read-later-rank/scripts/rank.py"), "--summary", str(self.root)], capture_output=True, text=True)
        self.assertEqual({k: json.loads(out.stdout)[k] for k in ("topics", "noTopic", "notMatched")}, {"topics": {"evals": 1}, "noTopic": 2, "notMatched": 1})
        rows = {e["item"][6:]: e for b in json.loads((self.root / "queue.json").read_text())["buckets"].values() for e in b}
        self.assertEqual([(rows[n]["relevance"], rows[n]["horizon"], rows[n]["why"]) for n in ("long", "flat", "new")], [(6.0, "long", "big"), (4.0, "now", ""), (3, None, "")])
        self.assertEqual(rows["long"]["topics"], ["evals"])

    def test_prune(self):
        self.analyzed("items/d", status="done")
        self.assertEqual(json.loads(self.prune("--summary", "--dry-run").stdout)["done"], 1); self.assertTrue((self.root / "items/d").exists())
        self.assertEqual(json.loads(self.prune("--summary").stdout), {"done": 1, "archive": 0, "remaining": 2, "dryRun": False}); self.assertTrue((self.root / "done/d").exists())


if __name__ == "__main__":
    unittest.main()
