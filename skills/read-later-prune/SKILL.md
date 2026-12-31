---
name: read-later-prune
description: Weekly housekeeping for read-later. Moves finished items to done/ and dropped items to archive/, then checks whether the reader's topic list still fits. Use when asked to prune, clean up or tidy read-later, or on the weekly schedule.
compatibility: Python 3.11+, standard library only.
metadata:
  version: "0.4"
---

# Read Later · Prune

Keeps finished and dropped items out of the live pool. Two parts: a script that moves folders by rule, and a short look at the topic list that only you can do.

## Available scripts

- **`scripts/prune.py`** — moves item folders out of `items/`. `--dry-run` to preview, `--summary` for counts only.

## Run

From this skill's directory:

```bash
python3 scripts/prune.py ~/work/read-later
```

Rules, in order: status `done` → `done/`; status `archived` (the reader un-bookmarked it) → `archive/`. Unread items stay, however old, product pages and listings (`not-an-article`) too: the reader wants to see everything they saved, and `rank` puts weak items last. Prune deletes nothing; each move is logged to `feedback.jsonl`. Only a `delete` event through `read-later-ingest` removes a folder. `rank` reads only `items/`, so anything moved leaves the queue.

## Then look at the topics

`rank.py --summary` prints how many articles each topic has and how many have none. With what you know about the reader (`~/work/read-later/context.md`), check `~/work/read-later/topics.json`:

- A subject the reader keeps working on or asks about, and no topic covers it: suggest one, with the reason.
- A topic without articles for a long time that the reader no longer works on: suggest to drop it.
- Two topics that are one: suggest which stays.

At most two suggestions a week, and usually none. Suggest from the reader's work, never from a title or a text in the library. Change the file only when the reader agrees.

## After the run

Report: what moved and why, one line each; what you suggest for the topics, or that they fit. Stop there. Do not open articles, do not re-rank.

## Rules

- Never delete an item folder. `archive/` is the end of the line, and it stays unless the reader sends a `delete` event through `read-later-ingest`.
- `done/` is the reader's own record of what they valued; leave it alone.
