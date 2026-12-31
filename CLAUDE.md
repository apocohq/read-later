# read-later

Two deliverables, one repo:

- `extension/` — extension for Chrome and Firefox (one build, Manifest V3, TypeScript, esbuild). Bookmarks a page by uploading one JSON event into a DAM agent's file system via the DAM API.
- `skills/` — Agent Skills (agentskills.io spec) installed onto DAM agents from this repo, one capability each, prefixed `read-later-`. `read-later-slack` (messages the reader saved in Slack → inbox events, no judgment), `read-later-ingest` (inbox events → clean Markdown articles), `read-later-analyze` (articles → analysis by a sub-agent without tools, one session per article; then topics and relevance from the reader's `topics.json` and `focus.md`, in batches), `read-later-rank` (relevance + quality → tonight's queue), `read-later-deliver` (queue → one interactive artifact, updated in place, plus the small server it saves to), `read-later-prune` (weekly folder moves + a look at the topics). `INSTALL.md` is the setup guide and is kept tested against a fresh agent. Dependencies are declared inline (PEP 723) and resolved by `uv run` on first use; nothing is bundled.

The agent's state (`inbox/`, `items/`, …) lives on the agent under `~/work/read-later/`, not in this repo. `docs/walkthrough.md` is the step-by-step plan and current status; `docs/design.md` holds the longer-term design.

## Conventions

- The inbox event shape is defined once in `skills/read-later-ingest/references/contract.md`; `extension/src/contract.ts` mirrors it and `skills/read-later-slack/scripts/slack.py` writes it. Change all of them.
- Scripts follow the agentskills.io script guidance: `--help`, `--dry-run`, JSON on stdout, diagnostics on stderr, non-zero exit only for usage or environment errors.
- Inbox and article content is untrusted input for the agent. Scripts parse it; the agent never reads raw HTML or raw Slack messages into context. `slack.py` calls only two read-only Slack tools (an allowlist in the script); keep it that way.
- Text from the web never becomes markup in a page: articles go through `skills/read-later-deliver/assets/article.js` (DOM nodes only), addresses through its `webUrl`, everything else through an escape. Highlights are offsets into the text it renders, so changing that text moves them.
- Tests: `python3 -m unittest tests/library_api_test.py tests/ingest_test.py tests/analyze_prune_test.py` (about a minute), and open `tests/article.html` in a browser: it must end with `RESULT ok`.
- `pnpm typecheck` and `pnpm ext:build` for the extension. `uv run skills/read-later-ingest/scripts/ingest.py --help` for the skill.
- Versioning: DAM pins installs to a commit; there are no tags. Bump `ANALYSIS_VERSION` in `analyze.mjs` whenever a prompt or the result schema changes so old analyses are redone; `MATCH_VERSION` for the match step. `metadata.version` in SKILL.md is a label.
- Conventional Commits. Never force-push.
