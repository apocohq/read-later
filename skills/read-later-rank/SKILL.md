---
name: read-later-rank
description: Ranks analyzed and matched read-later items into tonight's queue (three picks for tonight, a few for next, the rest later) from their relevance to the reader and their quality. Use when asked what to read, to build or refresh the read-later queue, or after read-later-analyze has run.
compatibility: Python 3.11+, standard library only.
metadata:
  version: "0.3"
---

# Read Later · Rank

Turns analyzed items into a short queue. Relevance comes from the three `match` scores that `read-later-analyze` gave (near, short and long term); quality comes from the article's `hardWon` and `grounded` scores. Arithmetic only, so it is cheap to rerun nightly and every placement is explainable.

## Available scripts

- **`scripts/rank.py`** — writes `queue.json` (order, buckets, priority, relevance, and an `attention` list of items whose fetch or analysis failed, plus the links the Slack sweep set aside; a link the reader has since saved from the browser drops off the list, and a fetch out of retries is marked `final`) into the state dir and prints a short text view. `--help` for flags, `--json` to print the JSON instead, `--summary` for counts only (no titles).

## Run

From this skill's directory:

```bash
python3 scripts/rank.py ~/work/read-later
```

Per item: `relevance` = the mean of its best horizon and the average of the horizons that were judged, so an article that matters for one horizon still comes up, and one that matters for several comes up first (3 when it was not matched yet); `quality` = mean of hard-won and grounded; `priority` = half of each, minus 1 for anything over 18 minutes (4140 words at 230 words per minute, or a long video or episode), plus 3 for must-read. Minutes are play time for a video or audio item and reading time for an article. Excluded: archived, unanalyzed, and news or announcements that the reader last saved (or put back in the queue) more than 90 days ago; the publication date does not count. The top three are **Read today**, the next four **Read next**, the rest **Later**. A `not-an-article` item (a product page, a listing) is always **Later**, unless it is must-read.

## After the run

Report: the queue as the script printed it: the Read today picks with one line each and why the first ranked first, the Read next titles in one line each, and the count in Later. Do not open articles, do not re-summarize, do not override the order by hand.

## Rules

- `queue.json` is generated; fix the brief (`focus.md`), the topics or the script, never the file.
- The scores in `item.json` are the analyzer's; rank does not rewrite them.
