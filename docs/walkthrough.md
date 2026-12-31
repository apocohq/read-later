# Walkthrough

What works today, what is next. One step at a time, each step tested before the next.

## Step 1 · Chrome extension → agent file system  ✅ works

```
 Chrome                          DAM api-server                 Agent pod
┌──────────────────────┐  HTTPS   ┌──────────────────┐  writes  ┌───────────────────────────┐
│ page + selection     │ ───────▶ │ files.upload     │ ───────▶ │ ~/work/read-later/inbox/  │
│ extension builds     │  API key │ checks key scope │  wakes   │   <id>.json               │
│ one inbox event      │          │ refuses overwrite│  pod     │ read by read-later-ingest │
└──────────────────────┘          └──────────────────┘          └───────────────────────────┘
```

**The call** (`extension/src/dam-client.ts`)

```
POST <host>/api/trpc/files.upload
Authorization: Bearer pk_…          # acts as the owner ("Me"), permission files:manage
{ agentId, path: "work/read-later/inbox/<id>.json", contentBase64, contentType: "application/json", overwrite: false }
```

**The file** (`extension/src/contract.ts`; the authoritative description is `skills/read-later-ingest/references/contract.md`)

```json
{
  "id": "2026-09-07T06-12-31-482Z-k3f9a",   // unique, time-sortable, also the filename
  "action": "capture",                      // "remove" = retract / archive, "done" = finished reading, "delete" = remove for good
  "source": "browser",
  "url": "https://…",                       // raw; the agent canonicalizes
  "title": "…",
  "selectedText": "…",                      // optional, what the user highlighted
  "html": "<html>…",                        // rendered DOM minus scripts and styles, so paywalled/JS pages work
  "note": "…",                              // optional
  "mustRead": false,
  "capturedAt": "2026-09-07T06:12:31.482Z"
}
```

Nothing flows back to the browser. The extension keeps its own local list of saved URLs (with a `done` flag for finished ones) for the icon state.

**Tested:** a bookmark in Chrome lands as a file in `~/work/read-later/inbox/` on the agent.

## Step 2 · Agent turns an inbox file into a clean article  ✅ works

The code ships as an **Agent Skill** (`skills/read-later-ingest/`), installed onto agents from this repo. No code to copy per agent and no bundled libraries: the script declares its dependencies inline (PEP 723) and `uv run` installs them on first use. uv is in the DAM agent image.

```
skills/read-later-ingest/
  SKILL.md                 when to use it, how to run it, the rules
  scripts/ingest.py       inbox → items   (uv run scripts/ingest.py ~/work/read-later)
  references/contract.md   inbox event, item.json, content.md shapes
```

What `ingest.py` does per inbox file, in order:

1. **Canonicalize + dedupe** — strip fragment, `www.`, tracking params. Same page twice = one item. `done` and `remove` events handled first (mark read / archive).
2. **Extract** — captured HTML → readability → Markdown with images and tables; title/author/date via trafilatura. Fallback: fetch the URL; a PDF response goes through PyMuPDF's layout analysis instead (headings, tables, no OCR, no images), with arXiv's abstract page for metadata. Fails visibly if nothing yields ≥ 80 words.
3. **Save** — `items/<time>-<slug>/item.json` + `content.md`, drop the html, delete the inbox file.

Tested locally on a real 211 KB capture: 2682 words extracted, duplicate capture merged into one item, remove handled, non-JSON file skipped, rerun is a no-op.

**Tested on the agent:** installed via `dam skill source add <repo url>` + `dam skill install <agent> --source <repo url> --name read-later-ingest`; bookmarks in Chrome became items with images, author and date; removes and duplicates accounted for; the agent reports the script output and stops.

## Step 3 · Analyze: TL;DR, category, topics, two scores  ✅ works

Skill `read-later-analyze`. Decided in the grilling of 2026-09-07:

- Analysis describes the **article only**, never the reader, so it runs once and never goes stale. Seven fields: `tldr` (2-4 sentences stating the claim), `keyClaims` (1-3), `contentType`, `category` (one shelf from a hand-edited list), `topics` (2-5 labels from a shared vocabulary, new ones coined only when the main subject has no match), `hardWon` and `grounded` (0-10 with a one-sentence reason, anchors at 0/5/10).
- The reader's interests live in **`~/work/read-later/topics.md`** as weights on topics. `context.md` only says where the agent should look to adjust them (or `NO CONTEXT AVAILABLE`). Categories and topics are orthogonal: shelf vs labels.
- *(Since 2026-12-29 the judgment runs on a permanent sub-agent, `read-later-analyst`, which holds one model connection and no tools; the script validates the result. DAM 0.3 removed Invocations.)* Originally: the judgment runs in an **ephemeral DAM Invocation** per article with the model connection only, spawned by `scripts/analyze.mjs` through the platform's `dam-invoke` SDK; the platform validates the result against a JSON Schema derived from the category list. Article text never enters the agent's session, and the evaluator has nothing to exfiltrate to.
- Rubric in `prompts/{tldr,categorize,score}.md`; a copy in `~/work/read-later/prompts/` overrides.

```
node scripts/analyze.mjs --connection ibm-litellm ~/work/read-later
```

## Step 4 · Rank: tonight's queue  ✅ works

Skill `read-later-rank`. First the agent reweighs `topics.md` from the reader's context (skipped when `context.md` is missing or says `NO CONTEXT AVAILABLE`), then `scripts/rank.py`, standard library only, no model. Per item: relevance = mean of the two highest topic weights among its topics; quality = mean of hard-won and grounded; priority = half of each, −1 for over 4000 words, +3 for must-read. Excludes done, archived, unanalyzed, and news last saved more than 90 days ago; not-an-article pages are always Later. Top three = Read today, next four = Read next, rest = Later. Writes `queue.json`. Changing a weight in `topics.md` and rerunning is the feedback loop; the daily reweigh does it from context, you can do it by hand or in chat.

Tested locally on the three test articles with a stub SDK: ingest → analyze (one injected failure, retried next run, coined topics appended to `topics.md`) → rank; raising `code-review` to 10 lifted the Fowler piece from third to second (its quality scores still keep it below the Uber piece).

**Tested on first-reader (2026-09-07):** a scheduled unattended run did ingest → analyze → rank end to end. Analyze spawned three Invocations in parallel, each with the model connection only; all three returned schema-valid results in about three minutes. Scores: Uber hard-won 9 / grounded 8, KubeStellar 8 / 7, Fowler 5 / 7, each with a reason that names evidence from the text. TL;DRs 70-76 words. Four topics coined (`open-source-maintenance`, `prompt-caching`, `context-engineering`, `pair-programming`) and appended to `topics.md`. Rank put Uber in Read today. The agent reported the script outputs and stopped.

Known gaps from that run: the analyzer put KubeStellar under `ai-and-agents` where the categorize prompt's "reader's angle" rule suggests `engineering`; all topic weights were still 5, so relevance did not separate the items yet.

## Step 5 · Deliver + prune + schedules  ✅ works

- `read-later-deliver`: the page is a **template** (`assets/template.html`: a Kindle-like shelf of book tiles per bucket, score bars under each, click opens a reader pane with TL;DR, claims, score reasons and the full article text) and `render.py` writes its data, from `queue.json` plus each item's `item.json`, to `library.json`, which is published beside the page as DAM page data. Self-contained HTML, no CDN; light and dark. The agent publishes it once with `create_artifact` and then `update_artifact`s the same artifact whenever the data hash changes (`deliver.json`). Unchanged → no new version. Private by default. The page cannot call the agent back (DAM's artifact bridge is planned, not built), so read/remove actions go through the extension. `queue.md` is gone; `queue.json` is the rank → deliver contract.
- Extension: new **Mark as read** menu → `action: "done"`; ingest sets status `done`. Un-bookmark stays `remove` → `archived`.
- `read-later-prune` (weekly): moves `done` → `done/`, `archived` → `archive/`; the agent then weighs new labels and merges duplicates in `topics.md`.
- Reweighing moved into `read-later-rank`, every run: read `context.md` (pointer to the reader's context, or `NO CONTEXT AVAILABLE` → skip), adjust weights, then rank.
- Schedules: `read-later-refresh` at 18:00 Prague (ingest → analyze → rank → deliver; named for what it does, the cadence can change), `read-later-prune` weekly. The old `daily` schedule is gone.
- `INSTALL.md` at the repo root: the whole setup for a new agent, from the CLI or by the agent itself (the platform MCP exposes `install_skill` and `create_schedule`).

**Tested on a fresh agent (2026-09-08):** `read-later-test` was created with the CLI and set up by following INSTALL.md step by step (model connection, network preset, five skills, `context.md` with `NO CONTEXT AVAILABLE`, the three test articles seeded into the inbox, both schedules). One scheduled run did ingest (3 extracted) → analyze (3 Invocations, scores 8/7, 8/7, 5/7, three topics coined) → rank (reweigh skipped on the marker, KubeStellar in Read today on the tie-break) → deliver (artifact `Read later` created, version 1, id stored in `deliver.json`). The agent reported and stopped. One correction to INSTALL.md came out of it: the CLI has no `--weekly`, the prune schedule uses `--daily 09:00 --weekdays SU`. Still open from this run: the analyzer put both the Uber and KubeStellar pieces under `ai-and-agents`; all weights are 5 until someone sets them.

**Text from the server (2026-11-01):** the page no longer carries the article text. It loads each article through the bridge from `GET /items/<folder>/content`, all of them in the background after it opens. On the live data the page went from 900 KB to 166 KB; all 41 articles render identically; with a 400 ms relay delay the first article opens 0.9 s after load and all text is searchable after 3.8 s. Outside the docked preview the reader shows TL;DR, claims and scores, and links the original.

**Library page verified (2026-09-08):** after the redesign, a refresh on the test agent published version 2 of the same artifact (67 KB, `text/html`, three articles with full text). The two refreshes after it reported `changed: false` and did not republish. A second design pass (segmented 0-10 bars with the value beside them, no topic line under tiles, no footnote, Tonight holds three picks) went out as version 3.

**Second rehearsal (2026-09-08, `read-later-test2`):** a brand-new agent set up by following INSTALL.md again, this time with only the doc's chat phrase, *"ingest, analyze, rank and deliver read later"*, as the run's instruction. It passed: 3 ingested, 3 analyzed, 3 ranked, artifact created (version 1), report and stop. The skills carry the run without a detailed prompt. Two findings: `dam skill source add` errors when the source is already registered (documented), and a temporary `--every 10m` trigger keeps running until deleted, each tick a short agent turn that ends in "unchanged" (a note for testers, not for INSTALL.md).

**Highlights verified on a temporary agent (2026-09-08):** `read-later-hl-test` was created fresh, the five skills copied from the `feat/highlights` branch, two captures seeded. One refresh turn (`claude -p` over SSH) did ingest → analyze → rank → deliver and created the artifact. A *Done reading* paste with two highlights produced from the published page (jsdom driving the template): the agent wrote `highlights.json` verbatim into the item folder and filed the `done` event through ingest. A *Copy for chat* paste on the unread KubeStellar item stored two highlights and left the status alone. Rank + deliver then published version 2 of the same artifact; loading that page in a fresh browser with no localStorage showed both highlights as synced marks, the note on hover. The done item left the queue as designed. Verified in a real browser afterwards (2026-09-09): the DAM viewer is an `about:srcdoc` frame with a null origin, so localStorage and `history.replaceState` throw. The page now guards both; highlights live in memory while the page is open and a warning says to copy them before leaving. Better storage support is a DAM change for the next iteration.

**Both install paths rehearsed on fresh agents (2026-09-09):** `rl-cli-test` was set up from the CLI by following INSTALL.md section B literally (five skills, `context.md` with the marker, two schedules). `rl-self-test` got the single chat line from section A pointing at the branch's INSTALL.md; with only its platform tools it installed the five skills onto itself at the same commit, created `inbox/`, wrote the marker `context.md` after finding no reader files, ran ingest once for the dependencies, created both schedules with the task texts verbatim (checked with `dam schedule get`), skipped the git step because `~/work` is not a repo, and reported what remained for the owner. One seeded bookmark and the "ingest, analyze, rank and deliver read later" phrase then produced a `Read later` artifact on each agent.

## Step 6 · Slack as a second producer  ✅ built, on guido

`read-later-slack`: `scripts/slack.py` searches `is:saved has:link` through the MCP server at `mcp.slack.com` (a script on the agent can call it directly; the gateway adds the token, verified 2026-09-09) and writes one inbox event per new link in a message the reader saved with Slack's **Save for later**. No judgment: saving is the explicit action. Unreachable links (logins, social) land in `slack/skipped.json` and rank lists them under *Needs attention*; deliver shows "shared by X in #channel" and the poster's words in the reader pane. The first version (PR #9) swept every shared link in every channel and DM and had the agent judge a numbered shortlist; a dry run on the real workspace gave 43 candidates from one week, and the live run captured 23 links, too many of them noise. Reduced to saved messages only the next day.

## Step 7 · Videos and podcasts  ✅ works

Bookmarking a YouTube video or a Spotify episode used to fail ingest (no 80 words of article) or pass with comment noise. Now `ingest.py` checks the page's Open Graph type before readability: `video.*` → `kind: "video"`, `music.*` (Spotify labels episodes `music.song`) → `kind: "audio"`; JSON-LD `VideoObject`/`PodcastEpisode` only when the page declares no type and no article. The item keeps what the page declares: title, the channel or show as `author`, date, `durationSeconds`, cover `image`, and the publisher's description as `content.md` (YouTube's full description comes from the player response the page embeds; the meta tag is truncated). No transcript, no per-site API, no change to the extension or the inbox event: the captured DOM already carries these tags, so Vimeo or Apple Podcasts pages work the same way.

Downstream: analyze knows the text is a description (`contentType` `video`/`podcast`, `ANALYSIS_VERSION` 3), rank takes minutes from the duration and applies the long penalty above 18 minutes for everything, the page shows `video · 19 min` instead of a word count. Spotify's `si`, `nd` and `dlsi` share parameters are stripped on canonicalization.

**Tested locally:** a headless-Chrome DOM of a YouTube video and of a Spotify episode, plus a fetched Wikipedia article, in one inbox: video (3Blue1Brown, 2017-10-05, 1120 s, 480-word description), podcast (Lex Fridman Podcast, 2026-02-12, 12318 s, 271 words), article via readability as before; rank and render carry kind and minutes through.

## Step 8 · Cheaper refreshes, better media items  ✅ built

A review on a fresh agent (2026-09-10/11) found where a refresh loses time and where video and podcast items fall short. Fixed:

- **uv bootstrap.** The image's lazy `uv` shim installs uv through mise, which verifies GitHub attestations via `tuf-repo-cdn.sigstore.dev`; outside the `trusted` preset that host is blocked and the shim loops for good (an ingest hung 25 minutes). INSTALL.md now lists the two hosts. The run command sets `UV_CACHE_DIR=~/work/.cache/uv`, because the default cache under `/tmp` is lost on every hibernation (measured: 199 s and 316 MB per wake). PyMuPDF moved out of the script's dependencies into `pdf_to_md.py`, a subprocess run on the first PDF only; agents without PDFs download about 30 MB instead of 316.
- **Analyze on a bad day.** After three Invocation failures in a row with no success, `analyze.mjs` stops spawning and prints `model connection unavailable`; the skill tells the agent to report that line and move on, not to diagnose the platform (guido once spent 51 minutes and 72 steps on exactly that). A version bump redoes old analyses only for the kinds it changed (`REDO_KINDS`), so a prompt tweak for audio items does not re-judge thirty articles.
- **Media descriptions.** Spotify's meta tags hold one run-on string; ingest now restores line breaks (sentence ends, chapter timestamps, ALL-CAPS headings, URLs glued to the next sentence), cuts the trailer blocks (sponsors, social, episode links) into `item.json.links`, and keeps chapter lines as hard breaks so the page shows them as lines. When the description links a transcript on the publisher's site, ingest fetches it into `transcript.md` and the analyzer judges that instead of the blurb. The cover image reaches the page: media tiles and the reader header show it.
- **Topics.** The categorize prompt caps coinage at one new label per article and forbids product, person and place names; four test items had coined twelve labels (`helix`, `vim`, `abraham-lincoln`).
- **YouTube.** `youtu.be/ID`, `m.youtube.com`, `shorts/ID`, `&t=`, `&list=` all canonicalize to `https://youtube.com/watch?v=ID`; the same rule in `slack.py`.

## Step 9 · A dedicated agent, context over the DAM CLI  ✅ works

Read-later moved off the personal assistant onto its own agent, `read-later` (agent-b7db0b522b8a10cc), created 2026-09-11. The reason: the library, the schedules and the untrusted page content no longer sit inside the assistant's workspace, and the assistant keeps doing its own work. The 42 items, `topics.md`, `feedback.jsonl` and the Slack ledger came over in a tar over SSH; `deliver.json` was dropped so the first deliver publishes its own artifact.

What is new is how the reweigh still knows the reader. `context.md` now names files on **another** agent and the command that fetches them:

    ~/.local/bin/dam file get guido work/USER.md --stdout

The agent has the DAM CLI under `~/.local` (only the home directory survives hibernation) and an API key in `DAM_TOKEN`, minted with `--scope agents:operate --agent <guido-id>`, so the key reads that one agent and nothing else. The key reaches the pod as a **Custom header credential** connection, whose environment-variable field sets `DAM_TOKEN`; an agent that already exists has no other way to gain an environment variable. `read-later-rank` gained one sentence: if `context.md` carries a fetch command, run it as written, read-only, and skip reweighing if it fails. INSTALL.md section E is the whole recipe.

Two things cost an hour and are written down so they do not again. File reads need `agents:operate`; `agents:read` is refused. And a freshly minted key was rejected for about a minute with "session expired", which reads like an expired login and is not: the CLI prints that for any 401 from the server, and the key validator is a plain database lookup with no cache, so the row was simply not visible yet.

## Step 10 · INSTALL.md rehearsed on two fresh agents  ✅ works

Both install paths were run again from the document alone on 2026-09-11, on two agents created for it (`rl-install-test` for section A, `rl-install-cli` for section B), with a script that mimics the extension: the same `files.upload` call with an API key, a real captured DOM per event.

- **Section A.** One chat line installed the six skills at `35de4fd`, made `~/work/read-later/inbox`, wrote the `NO CONTEXT AVAILABLE` marker, bootstrapped the Python packages, created both schedules with the task texts verbatim, and stopped without running the pipeline.
- **Section B.** The install loop, one `dam file put` and two `dam schedule create` calls, nothing else; the first refresh then paid the package download itself (about a minute).
- **The pipeline.** On both agents the phrase *pull saved slack messages, ingest, analyze, rank and deliver read later* ingested two captures, analyzed them, ranked and published the `Read later` artifact. With no Slack connection the script prints `error: Slack MCP answered 401 for initialize` and the agent carries on with the browser inbox, as the skill asks.
- **Extension actions.** A `done` event through the same upload path moved the article out of the queue on the next run; deliver updated the same artifact in place.
- **Section E, end to end.** `rl-install-test` was given the CLI under `~/.local`, a key bound to `rl-install-cli`, and a custom-header connection; its `context.md` named `work/USER.md` on that other agent. The reweigh fetched the file and moved the weights it named (`retrieval-augmented-generation` 5 → 9, `developer-productivity` 5 → 8).

**The split rehearsed (2026-09-11, `rl-install-owner`):** a fourth fresh agent got the line *"…INSTALL.md — my context lives on the agent rl-install-test"*. It installed the six skills, made the state dir, checked its grants (found `ibm-litellm`, wrote `analyze.json` itself, confirmed PyPI answers 200), installed the DAM CLI under `~/.local`, guessed the platform's external URL from the in-cluster name and verified it with `/api/health`, wrote the fetching `context.md`, warmed the packages, created both schedules — and then printed one paste-ready block for the human: the extension key with its own agent id filled in, the four section E commands, and the optional Slack grant. Running that block was all it took: the agent then read the other agent's files with `~/.local/bin/dam file get`. Two more notes came out of it: the key's `--agent` takes an id, never a name (the one blank the agent cannot fill), and the classifier refuses an unasked `.bashrc` edit, which costs nothing because every path is written in full.

The document was re-cut along one rule: **the agent does everything an agent can do, and the human does only what the platform allows no agent** — create the agent, grant a connection, change a network rule, restart the pod, register the skill source, mint an API key, load the extension in a browser. That list is now the preamble. The agent checks the grants itself and names what is missing instead of the owner guessing; it writes `analyze.json`; it asks for no folder, file, package or schedule; and when the reader's files live on another agent it installs the DAM CLI on itself and writes the fetching `context.md` in advance, so the owner's part shrinks to three commands the report hands them, ready to paste. Topic weights are no longer owner homework either: the reweigh sets them from the reader's context on every run.

Five corrections to INSTALL.md came out of the rehearsals: a web-fetch tool returns a *summary* of the raw URL, so section A now tells the agent to `curl` the file and read it from disk; the ingest skill's directory is named (`~/.claude/skills/read-later-ingest`), which cost the agent three tool calls of hunting; `dam file put` needs `--overwrite` the second time; the extension section says where to get the extension (clone, Node, pnpm) and how to mint its key from the CLI; and section E's custom-header connection, described as web-UI work, is one `dam connection connect custom-header` call. Two platform notes also went in: an `install_skill` call refused by the permission classifier passes on a retry, and `DAM_TOKEN` in the pod holds a `dummy-…` placeholder because the gateway substitutes the real key on the way out.

## Step 11 · The library page saves to the agent  ✅ works on a test agent

DAM shipped interactive artifacts: a private HTML artifact can call `platform.request`, which DAM relays to an HTTP server the agent runs on `127.0.0.1:5555`, and `platform.sendPrompt`, which sends a chat message. Deliver now publishes the page with `interactive: true` and runs `scripts/server.py`, a small standard-library server with five routes: `GET /health`, `GET /items`, `PUT /items/<folder>/highlights`, `PATCH /items/<folder>` (done or archived) and `DELETE /items/<folder>`. Highlights save as you make them; Done, Archive and Delete act at once. Where the bridge is missing or the server does not answer, the page says so, offers *Ask the agent to start it*, and falls back to the chat paste.

Decisions: plain CRUD on items, not inbox events, because the three changes are small and the page needs an answer; the server mirrors ingest's rules for them and logs the same `feedback.jsonl` lines. The server is started with `platform-keep`, and a `SessionStart` hook in `~/work/.claude/settings.json` runs `server.py --ensure` whenever a session starts (Guido's pattern), so a chat or a schedule tick brings it back after a restart; no extra schedule. A third schedule with a precheck every 30 minutes was planned and dropped for the hook. The page also compares the template hash it was rendered from with the one the server reports and, when they differ, asks the agent to republish it. Only create makes an artifact interactive, so the first deliver after the update publishes a new artifact; `render.py` reports the old id as `replaces`.

Tested on a temporary agent (2026-10-28): `--ensure` starts the server under `platform-keep` and it outlives the ssh session. The hook started the server at the start of a Claude Code schedule session, before the task ran, and the server outlived the session. On a Pi session the hook does nothing: the `default` template starts new agents on Pi, so INSTALL.md now checks the harness and the owner switches it (`dam agent update --harness claude-code`, CLI 0.2.24). A schedule precheck also worked on any harness (it started the server after `dam agent restart` without a model turn) and stays the fallback if the hook ever is not enough.

**The real bridge (2026-10-28, `rl-ia-test`):** a Claude Code schedule session ran the deliver skill, which published the page with `interactive: true` (private). Opened in the preview beside a chat with that agent, the page loaded `GET /items` through DAM's relay; a highlight saved to `highlights.json` and *Done reading* set the item to `done`, each with its `feedback.jsonl` line. With the server stopped, the page showed the banner; *Ask the agent to start it* put the prompt in the chat, the agent ran `--ensure`, and *Retry* went live again.

Tested locally: every route and bad input (path traversal, wrong item, bad status, archived → done refused); a version change stops the old server and starts the new one; a Playwright run of the page against the real server with a mock bridge (17 checks: live saving, Done, Archive, two-click Delete, reload hides what changed, the banner and the prompt button when the server is down, no banner without the bridge).

## Step 12 · Inside Guido  🚧 built, not live

The reader wants one agent, not two. Guido holds mail, Slack and GitHub, so the web must not reach it: ingest gets a second helper without any connection that fetches and parses (`--helper`), all scripts get `--summary` (counts and labels, no titles), questions about an article run on the toolless helper from the page and answer into the page, and the page renders articles as DOM nodes only (`article.js`). The old renderer let a crafted image link put a working event handler into the page.

Decisions: a page in Guido's own artifact, not a DAM App (an App runs on its own machine, cannot reach the agent's files, and is experimental) and not a second artifact. The helper never falls back to parsing on the parent. The fetch helper is not remade for each run, because only the owner can give a new one network access: a page that took it over could see later pages, but it holds no key and cannot reach the parent.

## Step 13 · The reader's topics and three horizons (2026-12-31)  🚧 built

The topic list had grown to 66 coined labels in 9 categories. About half had weight 10, so relevance separated nothing, and one category held 41 of 73 articles. Now:

- **Topics** are the reader's own short list (`topics.json`). The analyzer picks at most two and cannot coin any. Categories are gone.
- **Relevance** is judged for three horizons from a brief (`focus.md`): near term (days to this week), short term (to about three months) and long term, each with a one-line reason. `rank` takes the mean of the best horizon and the average.
- **Match is a step of its own**, on the analyses and in batches of twelve, so a new near term redoes one score for the whole pool in a few sessions.
- **Companies and people**: authors with the affiliation the page states, the publisher, the companies and people a piece is about, and a mark when a company writes about its own product.

## Where things stand

- Steps 1-10 work end to end. The live host is now `read-later`, with the two schedules at 18:00 Prague and Sundays 09:00; guido keeps the skills but both of its read-later schedules are disabled.
- Marking as read: *Done reading* in the library page, *Mark as read* in the extension, or tell the agent in chat.
- Highlights: the reader pane has a highlighter (toggle, select text, click a mark for a note or to remove it). In the preview beside the agent's chat they save to `highlights.json` as you make them (step 11). Elsewhere, *Copy for chat* or *Done reading* puts the file on the clipboard and you paste it to the agent.
- Open polish, all small: `first-reader` has a stray `context.md` and `index.json` from earlier versions, harmless.

## Next

1. Point the extension at `read-later` (new key bound to it) and use *Mark as read* for a week; check that `done/` fills and Tonight changes.
2. Compare what the reader finishes with the relevance it had, and tune `prompts/match.md`.
3. Finish step 11 on `read-later`: publish the interactive page, delete the old artifact, use it for a week.
4. Use Save for later in Slack for a week; tune the drop and skip lists in `slack.py` if noise gets through. Then the multi-user template; a name.

