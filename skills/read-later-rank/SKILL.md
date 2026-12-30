---
name: read-later-rank
description: Reweighs the reader's topic interests from their context, then ranks analyzed read-later items into tonight's queue (three picks for tonight, a few for next, the rest later) from topic weights and article scores. Use when asked what to read, to build or refresh the read-later queue, or after read-later-analyze has run.
compatibility: Python 3.11+, standard library only.
metadata:
  version: "0.2"
---

# Read Later · Rank

Turns analyzed items into a short queue. Relevance comes from the reader's **topic weights** in `~/work/read-later/topics.md`; quality comes from the article's `hardWon` and `grounded` scores. Arithmetic only, so it is cheap to rerun nightly and every placement is explainable.

## Available scripts

- **`scripts/rank.py`** — writes `queue.json` (order, buckets, priority, relevance, and an `attention` list of items whose fetch or analysis failed, plus the links the Slack sweep set aside; a link the reader has since saved from the browser drops off the list, and a fetch out of retries is marked `final`) into the state dir and prints a short text view. `--help` for flags, `--json` to print the JSON instead, `--summary` for counts and the top topic labels only (no titles).

## Run

From this skill's directory:

```bash
python3 scripts/rank.py ~/work/read-later
```

Per item: `relevance` = mean of the two highest topic weights among its topics (unweighted topics count 5); `quality` = mean of hard-won and grounded; `priority` = half of each, minus 1 for anything over 18 minutes (4140 words at 230 words per minute, or a long video or episode), plus 3 for must-read. Minutes are play time for a video or audio item and reading time for an article. Excluded: archived, unanalyzed, and news or announcements that the reader last saved (or put back in the queue) more than 90 days ago; the publication date does not count. The top three are **Read today**, the next four **Read next**, the rest **Later**. A `not-an-article` item (a product page, a listing) is always **Later**, unless it is must-read.

## Before ranking: reweigh the topics

The reader's interests are the weights in `~/work/read-later/topics.md` (`- agent-cost: 9`, 0-10, how much they care right now). This is the one place the reader's context enters the system, and it is your judgment, not a script's. Every run:

1. Read `~/work/read-later/context.md`. It says where the reader's context lives (which files or notes to read) or contains the line `NO CONTEXT AVAILABLE`. If the file is missing or carries that marker, skip reweighing entirely: leave the numbers as they are, say so in one line, and go straight to ranking.
2. Otherwise read the context sources it names. If `context.md` says how to fetch them (for example a `dam file get ... --stdout` command, because the files live on another agent), run that command as written, read-only, once per file; if it fails, say so in one line and skip reweighing. Then adjust weights: raise topics tied to what the reader is working on or deciding now, lower topics they have parked, and give a number to labels that have none. Change only what the context supports; a weight is a claim about the reader, not a guess. Do not ask the reader to grade thirty labels.
3. Never delete a label that items still carry; that is `read-later-prune`'s job.

Then run the script.

## After the run

Report: which weights you changed and why (one line each, or "no context, weights unchanged"), then the queue as the script printed it: the Read today picks with one line each and why the first ranked first, the Read next titles in one line each, and the count in Later. Do not open articles, do not re-summarize, do not override the order by hand.

## Rules

- `queue.json` is generated; fix the weights or the script, never the file.
- The scores in `item.json` are the analyzer's; rank does not rewrite them.
