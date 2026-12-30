---
name: read-later-deliver
description: Publishes the read-later queue as one interactive artifact in the DAM artifact library, updating the same artifact each time the queue changes, and runs the small server the page saves highlights, Done, Archive and Delete to. Use after read-later-rank, when asked to publish or show the reading queue, on the daily schedule, when asked to start the read-later server, or when the reader pastes a "Read later highlights" JSON (highlights.json) or says they are done reading.
compatibility: DAM agent with the dam CLI 0.3 or later, the platform's own DAM connection (its "Make and share artifacts" switch on) and interactive artifacts (the reader turns on Interactive artifacts in DAM's settings). Python 3.11+, standard library only.
metadata:
  version: "0.5"
---

# Read Later · Deliver

Publishes the reader's library as one self-contained page in the artifact library: a shelf of book-like tiles (Tonight, Next, Later), each with its scores as bars. A tile carries category, topic and publisher in that order at the top, so the same fact sits at the same height on every tile, and a monochrome mark of the publisher (GitHub, YouTube, X, Spotify, Substack, Medium, LinkedIn, Hacker News, papers) or of the medium in the top right corner. Above the shelves, **Needs attention** lists what the reader must handle themselves, with one **Open all** button that opens every link in a tab: the fix is always to open the page and save it again with the extension; a click opens the TL;DR, claims, scores (reasons on click) and the full article text, with a highlighter. Below them, **Read** holds the finished articles (newest first, at most 200), closed until the reader opens it or searches; **Back to queue** in the reader puts one back. One artifact, one link, a new version each time the data changes. Nothing is published when nothing changed.

The page is `assets/template.html` (design). Its data is `library.json`, which `scripts/render.py` writes from `queue.json` and the items' `item.json` and `highlights.json`, and which is published with the page as DAM page data (`data/library.json`). The article text (`content.md`) is not in the page, which keeps it small: the page loads each article from the server below, all of them in the background after it opens, so opening one is instant and search covers the text; a finished article loads when it is opened, and search covers its title, TL;DR, topics and highlights. Where the page cannot reach the server (the library preview, a shared link, the server down), the reader shows the TL;DR, claims and scores, and links the original. To restyle for one reader, copy the template to `~/work/read-later/template.html` and edit; the copy wins.

## Highlights

In the reader pane the reader turns the highlighter on (pen icon in the sticky header, with five colors), selects text, and gets a mark; clicking a mark adds a note, changes its color or removes it. The list of highlights sits below the article. The header also has **Done reading** (it moves to the Read shelf; there the button is **Back to queue**, in live mode only), **Archive** (it leaves the queue, the folder stays) and **Delete** (the folder goes, for good; it asks for a second click).

The page has two modes:

- **Live**, in the preview beside the chat with this agent, when the [server](#server) answers. Every highlight edit saves to `items/<folder>/highlights.json` half a second later; Done, Back to queue, Archive and Delete change the item at once and the tile moves or leaves. On load the page asks the server for the current state, so items finished since the last publish show under Read, removed ones are hidden and highlights from other browsers show. **Refresh** in the header sends the nightly refresh task to this chat; run it as the schedule would. When the template on the agent is newer than the one the page was rendered from (the skill was updated), the page says it is out of date and offers **Ask the agent to republish it**.
- **Chat paste**, anywhere else (the artifact library), or when the server does not answer. The page says so and offers **Retry** and **Ask the agent to start it**, which sends a prompt to this chat. Highlights live in the browser until **Copy for chat** or **Done reading** puts `highlights.json` on the clipboard, and Archive and Delete copy a one-line request. The reader pastes it into chat; see below.

### When the reader asks you to start the server

Run `python3 scripts/server.py --ensure ~/work/read-later` from this skill's directory and reply with one line: running, or the error and what it needs. See [Server](#server).

### When the reader says the page is out of date

Run this skill as usual (render, then update the artifact). The template changed, so the render reports `changed: true`. Reply with the link.

### When the reader pastes highlights

The paste reads "Read later highlights, replace `items/<folder>/highlights.json` with this file:" followed by one JSON object with `item`, `url`, `updatedAt` and `highlights`. Do exactly that, nothing more:

1. Check that `~/work/read-later/items/<item>/` exists. If prune already moved it, use `~/work/read-later/done/<item>/`. If neither exists, say so and stop.
2. Write the JSON verbatim to `highlights.json` in that folder, replacing the previous file. Do not edit, reorder or summarize it; the page produced it and reads it back.
3. Append one line to `~/work/read-later/feedback.jsonl`: `{"item": "<folder>", "action": "highlight", "reason": "<n> highlight(s) via paste", "at": "<now, ISO>"}`.
4. Reply with one line: how many highlights the file holds, e.g. "saved 4 highlights". They show in the library page after the next deliver. Do not inspect, dedupe or comment on the highlights themselves.

If the paste is "Read later, archive this article: <url>" (the page's **Archive** button; older pages say "remove this article from my list"), file a `remove` event the way `read-later-ingest` describes for chat and run its script; the item is archived and leaves the queue at the next deliver. If the paste is "Read later, delete this article for good: <url>" (the **Delete** button), file a `delete` event the same way; the script removes the item folder, including highlights. Do not delete anything by hand.

If the paste starts with "Read later, done reading, mark it as read: <url>", also mark the item read the way `read-later-ingest` describes for chat: one `done` event into the inbox, then run its script. Highlights first, then done.

## Available scripts

- **`scripts/render.py`** — writes `queue.html` and `library.json` and prints `{"html", "data", "changed", "artifactId", "replaces", "items"}`. It records the data's hash in `deliver.json`, so `changed` is false when nothing in the queue, the items or their highlights changed since the last publish. It leaves out of the queue shelves items that are done or archived, or whose folder is gone, since rank wrote the queue, and adds the finished ones from `items/` and `done/` as the Read shelf.
- **`scripts/server.py`** — the page's server; see [Server](#server).

## Run

From this skill's directory:

```bash
python3 scripts/render.py ~/work/read-later
```

Then, based on the printed JSON:

- `changed: false` → say "queue unchanged, artifact not republished" and stop.
- `changed: true` and `artifactId: null` → first publish: `dam artifact create ~/work/read-later/queue.html --title "Read later" --icon 📚 --type html --interactive --data "data/library.json=$HOME/work/read-later/library.json" --json`. It is private; never pass `--public`. Keep the `id` it prints; the reader's link depends on it. Only create can make an artifact interactive, so when `replaces` names an older artifact id, this is a new artifact with a new link: tell the reader once that they can delete the old `Read later` artifact (`replaces`).
- `changed: true` and an `artifactId` → `dam artifact update <artifactId> ~/work/read-later/queue.html --data "data/library.json=$HOME/work/read-later/library.json" --json`. Same link, new version.
- After a successful create or update, run `python3 scripts/render.py --published <artifact id> ~/work/read-later`. That records the id and marks this render as published; without it the next run publishes again. If the publish failed (non-zero exit), do not run it: report the error line, and the next run retries.
- Then, whatever `changed` said, run `python3 scripts/server.py --ensure ~/work/read-later`. It does nothing when the server already runs.

Do not read `queue.html` or `library.json` into your context; they are generated, and the CLI sends the files itself. Always send both in the same call. DAM checks the page's script at publish: if it refuses the page ("This interactive page was not published"), report the lines it names; that is a fault in the template, not something to fix on the agent. A warning that the page calls your server while it opens is expected. Call plain `dam`, the one in the agent image; an old copy under `~/.local/bin` has no `artifact` command. When `dam` says `DAM_TOKEN was rejected`, check `echo $DAM_TOKEN` (a placeholder, not a secret): it must name the platform's DAM connection, and another granted connection that also sets `DAM_TOKEN` hides it. Report that; only the owner can revoke it. Never create a second artifact for the queue: if the update fails because the artifact is gone, say so and ask before creating a new one.

## Server

`scripts/server.py` is a small HTTP server (standard library) on `127.0.0.1:5555`, the one port DAM relays the page's `platform.request` calls to. DAM lets only this agent's own interactive artifact reach it, and the server checks every input. It reads and writes only inside the state dir:

| call | does |
|---|---|
| `GET /health` | version and pid |
| `GET /items` | status and highlights of every folder in `items/` and `done/`, and the hash of the current template |
| `GET /items/<folder>/content` | the article text the reader shows (`content.md` without front matter, cut at 12,000 words) |
| `PUT /items/<folder>/highlights` | replaces `highlights.json` with the page's file (only the known fields are kept) |
| `PATCH /items/<folder>` `{"status": "done" \| "archived"}` | the same change as ingest's `done` and `remove` events |
| `PATCH /items/<folder>` `{"status": "unread"}` | puts a finished item back in the queue, out of `done/` if prune moved it |
| `DELETE /items/<folder>` | removes the folder from `items/`, `done/` or `archive/`, like a `delete` event |

The rules behind these calls are in `scripts/library_api.py`. An agent that already serves an interactive artifact of its own can mount them there instead of running `server.py`: `library_api.handle(state_dir, method, path, body)` returns `(status, document)`. It adds `GET /library` (every article with its analysis, bucket and highlights, the data for a page) and `GET /search?q=`. `PUT …/highlights` with `"base"` (the `highlightsAt` the page last saw) answers 409 with the current highlights when another page saved first.

**Article text becomes page content only through `assets/article.js`** (`render.py` puts it into the template at `/*ARTICLE_JS*/`). It builds DOM nodes and never markup, so text from a web page cannot run code in a page that can change items and prompt you. A custom `template.html` must use it too.

Each change appends a line to `feedback.jsonl` (`via page`); highlights only when their count changes.

`python3 scripts/server.py --ensure ~/work/read-later` starts it in the background unless the current version already answers, and prints `{"running": true, ...}`. After a skill update it stops the old version and starts the new one. It starts the server with `platform-keep`, so DAM lists it in the Processes panel and keeps it running; the log is `~/work/read-later/server.log`. A `SessionStart` hook in `~/work/.claude/settings.json` runs `--ensure` whenever a session starts, so a chat or a schedule tick brings the server back after a restart (INSTALL.md, Start-up hook).

When the server will not start: read the end of `server.log`. "cannot listen on 127.0.0.1:5555" means another program has the port: find it (`ss -ltnp | grep 5555` or `lsof -i :5555`), and stop it only if it is an older read-later server; otherwise report it. Any other error: report it with the last log lines. Never bind another address or port; DAM relays only to this one.

## After the run

Reply with the internal link as a markdown link (`[Read later](platform://artifacts/<id>)`) so the chat shows a preview chip, plus one line: the Read today title. Nothing else. Do not paste the queue into the chat and do not open articles.

## Rules

- `queue.html`, `library.json` and `deliver.json` are generated; fix the template, the renderer or the ranking, never the files.
- Marking something read, archiving or deleting it happens in the live page, through the Chrome extension ("Mark as read", "Archive in Read Later", "Delete from Read Later"), by telling the agent, or by pasting the page's **Done reading**, **Archive** or **Delete** message into chat.
- `highlights.json` is written only by the server (from the page) or from a paste, verbatim. Never compose or edit one yourself.
- Do not edit `server.py`'s routes to do more for the page; it is the whole surface the page can reach.
