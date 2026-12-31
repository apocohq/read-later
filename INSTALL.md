# Installing read-later on a DAM agent

One agent, six skills, one browser extension, two schedules, one start-up hook, and optionally Slack. The short way is section A: the agent installs all of it on itself and hands you a list of the few things an agent cannot do. Section B is the same work by hand, from the CLI. Section C is the extension, section D Slack, section E the reader's context when it lives on another agent.

**What only a human can do**, because the platform gives no agent the power: create the agent, grant it a connection, let it make sub-agents, change its network rules, restart it, register the skill source, mint an API key, choose the harness the agent's sessions run on, load the extension in a browser, and turn on *Interactive artifacts* in their own DAM settings. That is the whole list. Everything else — skills, folders, the context file, dependencies, schedules, the start-up hook, the DAM CLI on the agent — the agent does for itself, and it tells you exactly which of the above it still needs.

## 0. Before either way (owner, once)

A handful of commands, and the only ones that are always yours. The agent checks each grant and names what is missing in its report, so you can also start at section A and come back here.

- **A model connection.** Find its id with `dam connection list --providers`, then `dam connection grant <agent> --connection <model-connection>`.
- **Permission to make its helper.** Analysis runs on a sub-agent, `read-later-analyst`, that the agent makes for itself: it holds one model connection and no tools, and its model calls count toward the agent's spend. A new agent may not make sub-agents, so turn that on: `dam connection scope DAM --agent <agent> --switch-on create-sub-agents` (or on the agent's Connections page: DAM → *Create and delete sub-agents*). You can turn it off again when the helper exists.
- **Network access** for the first-run package downloads (PyPI) and for fetching pages the browser could not capture: `dam network apply-preset <agent> --preset all --yes`. The `trusted` preset also works, but then bookmarks that arrive without HTML fail unless their host is allowed; PDFs (arXiv papers, reports) are always fetched by the agent, so their hosts must be reachable. With `trusted`, add two hosts the image's `uv` bootstrap needs after every wake, or `uv run` hangs: `dam network create <agent> --host tuf-repo-cdn.sigstore.dev --yes` and `dam network create <agent> --host mise-versions.jdx.dev --yes`.
- **The Slack connection**, if you want to save links from Slack: `dam connection grant <agent> --connection slack`. It must be *your* Slack connection (`dam connection templates` → Slack, log in as yourself): the script reads *your* saved messages. It only reads (two tools, allowlisted in the script). Without the grant the refresh skips this step. See section D.
- A fresh agent, if you need one: `dam agent create <agent> --provider <model connection>`, then switch its sessions to Claude Code (the command in [Start-up hook](#start-up-hook)).
- **The skill source**, once per DAM account: `dam skill source add https://github.com/apocohq/read-later` ("already registered" means it is done).
- **Interactive artifacts**, once per person who reads the library: in the DAM web UI open Settings → About and click the version line; the *Experimental features* tab appears. Turn on *Interactive artifacts*. Without it the library page still shows everything, but highlights, Done, Archive and Delete go to the agent as chat pastes instead of saving at once. An admin can turn it on for everyone (`features.interactive-artifacts: on` in the Helm values).

If the reader's context files live on a **different** agent, one more thing is yours: the key that reaches it, its connection and one network rule (section [E](#e-context-from-another-agent)). The agent prepares everything else for that, including installing the DAM CLI on itself, and its report tells you the three commands to run.

## A. Let the agent install itself

Paste one line into the agent's chat:

> Install read-later on yourself as described in https://raw.githubusercontent.com/apocohq/read-later/main/INSTALL.md

If you already know that the files about you live on another agent, add its name: *…INSTALL.md — my context lives on the agent `guido`*. The agent then prepares section E as far as an agent can.

The agent reads this file and does the steps below with its shell and the `dam` CLI, which the image has. Where a step needs a human, it says so in the report instead of stopping.

### Agent steps

If you are the agent reading this, do these in order and report at the end. Do not skip to running the pipeline. **Do as much as you can yourself**: ask the owner only for the things on the list in the preamble — a connection, the sub-agent switch, a network rule, a restart, the skill source, an API key, the browser. Never ask the owner to make a folder, write a file, install a package or create a schedule; do those.

1. **Read this file, not a summary.** Fetch the raw Markdown of the address you were given and read it from disk (`curl -sS <that URL> -o /tmp/INSTALL.md`, then open the file). A web-fetch tool answers with a summary and loses the steps.
2. **Check what the owner must have granted**, so the report can be exact. A model connection: `dam connection list "$PLATFORM_AGENT_ID"` names a PROVIDER for each one — one is enough; if you hold several, write the name of one into `~/work/read-later/analyze.json` as `{"connection": "<name>"}` yourself. The sub-agent switch: `dam connection scope DAM --agent "$PLATFORM_AGENT_ID" --json` lists `create-sub-agents`; if it does not, or refuses you, put the command from section 0 in your report. Network: `curl -sS -o /dev/null -w '%{http_code}\n' https://pypi.org/simple/` answers 200 when the preset is applied. Slack is optional; `read-later-slack` reports its own 401 if it was not granted. Note what is missing and carry on with the rest.
3. **Skills.** Run `dam skill source list` and find the source whose git URL is `https://github.com/apocohq/read-later`. If it is missing, put `dam skill source add https://github.com/apocohq/read-later` at the top of the owner list in your report and stop after the report; without the source you can install nothing. Otherwise run `dam skill install "$PLATFORM_AGENT_ID" --source https://github.com/apocohq/read-later --name <skill>` for each of `read-later-slack`, `read-later-ingest`, `read-later-analyze`, `read-later-rank`, `read-later-deliver`, `read-later-prune`. Installing an already installed skill updates it to the source's HEAD; that is fine. A call the permission classifier refuses is not a real failure: repeat it once.
4. **State dir.** `mkdir -p ~/work/read-later/inbox`. Everything read-later writes lives under `~/work/read-later/`.
5. **Reader context.** Write `~/work/read-later/context.md` yourself, in one of the three shapes in [Reader context](#reader-context):
   - You hold files about the person you work for (a USER.md, memory notes, current projects): list them, one path per line with a few words on what each holds.
   - Those files live on **another agent**, named by the owner or known to you: write the third shape, naming that agent and its files, and do the agent half of section [E](#e-context-from-another-agent) now — install the DAM CLI under `~/.local` and point it at the platform. Then put the owner's three commands (network rule, key, connection, restart) in your report. The file is correct in advance; it starts working the moment the owner runs them.
   - You know nothing about the reader and the owner named no agent: write the single line `NO CONTEXT AVAILABLE`, and say in the report that one sentence about the reader, or the name of an agent that holds their files, is all you need to do better.
6. **Dependencies.** From the ingest skill's directory (`~/.claude/skills/read-later-ingest`) run `UV_CACHE_DIR=~/work/.cache/uv uv run scripts/ingest.py ~/work/read-later` once. The inbox is empty, so it only downloads the Python packages (about 30 MB; PyMuPDF for PDFs, another 250 MB, comes with the first PDF) and prints `done: 0 extracted, 0 failed`. If it prints `mise` lines and hangs, stop and tell the owner the two network rules from section 0 are missing.
7. **Schedules.** Run `dam schedule create "$PLATFORM_AGENT_ID"` twice (flags as in section [B](#b-from-the-cli)) with the exact names, tasks and times from [Schedules](#schedules). Use the owner's timezone if you know it, otherwise `Europe/Prague`. Fresh session each tick. If a schedule with the same name already exists, leave it.
8. **Start-up hook.** Merge the hook from [Start-up hook](#start-up-hook) into `~/work/.claude/settings.json` (make the file if it is missing; keep any other keys and hooks there). Then start the library page's server once: run the hook's command without the redirect; it prints `"running": true`. The hook is a Claude Code hook, so check `~/.platform/session-defaults.json`: if `chat`, `channel` or `scheduled` names another harness, put the switch command from [Start-up hook](#start-up-hook) in your report, filled in.
9. **Git.** If `~/work` is a git repository, make sure `.gitignore` covers `read-later/inbox/`, `read-later/items/`, `read-later/done/`, `read-later/archive/` and `read-later/server.log`; keep `topics.json`, `focus.md`, `context.md` and `feedback.jsonl` versioned.
10. **Report and stop.** Two short lists. First, what you did, in one line each. Second, **what is left for the owner**, as commands they can paste, and nothing else — typically only:

   ```sh
   dam auth token create --name read-later-ext --scope files:manage agents:read
   ```

   Also give the owner your own agent id, from `$PLATFORM_MCP_URL` (`…/api/agents/<id>/mcp`), so they can pick you in the extension. Then: turning on *Interactive artifacts* (section 0), building the extension in their browser (section C), any missing grant you found in step 2, the harness switch from step 8 if it was needed, and the three section E commands if you prepared that. Do not ask them for a folder, a file, a package or a schedule: those are yours, and you did them. Do not run analyze, rank or deliver now; there is nothing to process, and the first refresh does it. Topic weights need no owner either: the reweigh sets them from the reader's context on every run, and the owner can overrule any weight in `topics.md` whenever they like.

### On an agent that already does other work

read-later can live on an agent with mail, chat or code access, but then nothing from the web may reach that agent's own model or shell. Two things change:

- Make the fetch helper and name it: `{"helper": "<agent>-library-fetcher"}` in `~/work/read-later/ingest.json`, and a free name for the analysis helper, `{"helper": "<agent>-library-analyst", "connection": "<name>"}`, in `analyze.json`. The first ingest, also with an empty inbox, makes the fetch helper and stops with the owner's one command (`dam network apply-preset <helper id> --preset all --yes`); run it, then ingest again.
- In the schedule tasks, run ingest with `--helper <agent>-library-fetcher --summary` (the flag, so that a lost `ingest.json` can never mean "parse here"), and analyze, rank and prune with `--summary`, so the agent sees counts only.

If that agent has an interactive artifact of its own, serve the library from it (`read-later-deliver`, Server) instead of running `server.py`: DAM relays only one port.

## B. From the CLI

The same steps, run from a machine where the DAM CLI is logged in.

```sh
for s in slack ingest analyze rank deliver prune; do
  dam skill install <agent> --source https://github.com/apocohq/read-later --name read-later-$s
done
dam skill list <agent>                                              # six skills, same commit
```

Re-run the install loop to update. Skills are installed at the source's current HEAD. The six must appear under **Installed skills**; if they show as *standalone*, the account lost the source registration and you need `dam skill source add` again before reinstalling.

Write the reader context (see [Reader context](#reader-context)) and upload it:

```sh
dam file put <agent> ./context.md work/read-later/context.md      # add --overwrite to replace it later
```

Then make the inbox and warm the Python packages, by asking the agent (DAM 0.3 has no `dam ssh`):

```sh
dam run <agent> -p 'Run exactly this and report its output: mkdir -p ~/work/read-later/inbox && cd ~/.claude/skills/read-later-ingest && UV_CACHE_DIR=~/work/.cache/uv uv run scripts/ingest.py ~/work/read-later'
```

The first bookmark from the extension would make `inbox/` anyway, and the first ingest would download the packages (about a minute of that refresh) — but `read-later-slack` refuses to run without `inbox/` (`error: … has no inbox/ folder`), so a Slack-only setup needs the `mkdir`. Everything else the skills make themselves.

Create the two schedules with the tasks from [Schedules](#schedules), add the [start-up hook](#start-up-hook) to `~/work/.claude/settings.json` on the agent, and start the page's server once:

```sh
dam schedule create <agent> --name read-later-refresh --daily 18:00 --timezone Europe/Prague --session-mode fresh --task '<refresh task>'
dam schedule create <agent> --name read-later-prune --daily 09:00 --weekdays SU --timezone Europe/Prague --session-mode fresh --task '<prune task>'
dam run <agent> -p 'Run exactly this and report its output: cd ~/.claude/skills/read-later-deliver && python3 scripts/server.py --ensure ~/work/read-later'
```

## C. Browser extension (owner)

1. Create an API key in the DAM web UI (Settings → API keys, *Acts as* **Me**) or from an up-to-date CLI:

   ```sh
   dam auth token create --name read-later-ext --scope files:manage agents:read
   ```

   `files:manage` uploads; `agents:read` only lets the options page list your agents, and you can leave it out and paste the agent id by hand. The `pk_…` value is printed once, on stderr. Do not add `--agent`: such a key acts as that agent, and DAM refuses its uploads with `An agent may never use "files:manage" there`. The key therefore reaches the files of every agent you own; `extension/README.md` says how to keep it safe.
2. Get the extension and build it. It is not in the browser stores, so you need the repo, Node 20+ and pnpm:

   ```sh
   git clone https://github.com/apocohq/read-later && cd read-later
   pnpm install && pnpm ext:build        # writes extension/dist
   ```

   Then in Chrome `chrome://extensions` → Developer mode → Load unpacked → `extension/dist` (Arc: `arc://extensions`). In Firefox or Zen the build must be signed first; `extension/README.md` has the steps and the rest.
3. Open the extension's options: DAM host (`https://…`), the API key, pick the agent. Leave the repo folder at `work/read-later`. Click **Send a test file**; a file should appear under `work/read-later/inbox/` (`dam file list <agent> work/read-later/inbox`).

Using it: click the bookmark icon to save a page; right-click for **Read later (must read)**, **Mark as read**, or **Remove from Read Later**. Alt+Shift+R saves, Alt+Shift+M saves as must read. A PDF open in the browser works the same way; the agent downloads and converts it during the refresh.

## D. Slack (owner, optional)

With the Slack connection granted (section 0) and `read-later-slack` installed, the daily refresh pulls your saved Slack messages before ingest. Nothing to configure.

Using it:

- **Save for later** on any Slack message with a link (the bookmark icon in the message menu, on desktop or mobile). The next refresh captures every link in that message, like a click on the extension. Nothing else in Slack is read.
- Links behind a login (Google Docs, Box, internal GitHub) and social posts cannot be fetched by the agent. The library page lists them under **Needs attention**; open them and save from the browser if you want them.
- Unsaving in Slack changes nothing. Remove items in the library or with the extension.
- Slack rate-limits search, so the step can take a minute; the script waits and retries.
- Without the grant the script prints `error: Slack MCP answered 401 for initialize` and the refresh carries on with the browser inbox. That line in a run report means the connection is missing, nothing worse.

By hand, in the agent's chat: *pull my saved slack messages into read later*. Then *ingest, analyze, rank and deliver read later* as usual, or the whole line from [First run by hand](#first-run-by-hand).

What the agent never does: post, react, draft or schedule anything in Slack as part of this. The script refuses every Slack tool except search and reading its own profile.

## E. Context from another agent

Use this when read-later runs on its own agent but the files about the reader live on another one (below: `guido`). The read-later agent gets the DAM CLI and an API key that can only read `guido`; the nightly refresh fetches the files with it. Nothing on `guido` changes.

The work splits in two, and the agent does its half without being asked when it knows the other agent's name (section A, step 5).

**The agent's half** — it runs these on itself, over its own shell:

```sh
npm install -g --prefix ~/.local @dam-agents/cli
~/.local/bin/dam config set server <platform-url>
~/.local/bin/dam --version
printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >> ~/.bashrc     # convenience only
```

Install under `~/.local`, not globally: only the home directory survives hibernation. The `PATH` line is a convenience and a permission classifier may refuse it as an unasked change to a shell profile; that is harmless, because everything here uses the full path `~/.local/bin/dam`. `<platform-url>` is the external address the owner's own CLI uses. It is not in the pod — `API_SERVER_URL` and `PLATFORM_MCP_URL` are in-cluster names — and the key works only against the external host. Try to find it before you ask: a candidate built from the cluster namespace in those names is worth one probe, and `curl -sS -o /dev/null -w '%{http_code}' <candidate>/api/health` answering 200 confirms it. Only if no candidate answers, do the rest and put `~/.local/bin/dam config set server <your platform URL>` in the owner's command list. Then write `context.md` in the third shape from [Reader context](#reader-context), with the full path `~/.local/bin/dam` in the fetch command, because the agent's own shell does not always read `.bashrc`. Both are done before the key exists; the file simply starts working when it does.

**Your half** — three commands an agent cannot run. The agent's report should already carry them, filled in.

1. **Network.** The CLI talks to the platform, whose host is not in any preset: `dam network create <agent> --host <platform-host> --yes` (the host part of the URL in `dam auth status`).
2. **API key**, bound to the context agent only. File reads need `agents:operate` (`agents:read` is refused with "Requires agents:operate"); the `--agent` binding keeps the key blind to every other agent:

   ```sh
   dam auth token create --name read-later-context --scope agents:operate --agent <guido-agent-id>
   ```

   `--agent` takes the id, not the name (a name is refused with "does not exist or is not owned by you"); `dam agent list` prints both. The agent cannot see another agent's id, so this is the one blank in its report you fill in.

   The token is printed once on stderr. Never write it into a file under `~/work`.

   The agent reads it from `DAM_TOKEN`. An agent that already exists takes new environment variables only from a connection, so make a **Custom header credential**. From the CLI, in one line:

   ```sh
   dam connection connect custom-header --name read-later-context \
     --host <platform-host> --header-name Authorization \
     --value-format 'Bearer {value}' --value <the pk_… key> --env-name DAM_TOKEN
   ```

   Or in the web UI (Connection catalogue → Custom Headers → Add Custom header credential):

   | field | value |
   |---|---|
   | Name | `read-later-context` |
   | Host | the platform host, e.g. `dam-dev.apps.dam-cl.fmaas.res.ibm.com` |
   | Header name | `Authorization` |
   | Value format | `Bearer {value}` |
   | Secret value | the API key |
   | Environment variable | `DAM_TOKEN` |

   Host is mandatory, although the form does not mark it. The connection does two things: it puts the key in `DAM_TOKEN`, and it rewrites the `Authorization` header on calls to that host. The rewrite is safe, because the agent's own platform traffic uses an in-cluster address, and the CLI sends the same key anyway.

   Then grant it and restart: `dam connection grant <agent> --connection read-later-context` and `dam agent restart <agent>`. `DAM_SERVER` is not needed, because the agent's half wrote the server into `~/.config/dam/config.toml`.
3. **Check** from inside the agent: `ssh dam-<agent> '~/.local/bin/dam file get guido work/USER.md --stdout | head -3'`. "Not logged in" means `DAM_TOKEN` is not in the environment; a network approval in your inbox means step 1 is missing. A fresh key can be rejected with "DAM_TOKEN was rejected" for the first minute after minting; wait and retry before you suspect the key. `DAM_TOKEN` inside the pod holds a placeholder, not the key (`echo $DAM_TOKEN` prints `dummy-…`): the gateway swaps the real key into the `Authorization` header on the way out. That is normal, and it is why the key works only against that host.
Or leave the check to the agent: *check that you can read my files on `guido`* after the restart, and it reports the first lines or the error. If the agent never did its half (it was installed before you knew about the other agent), tell it *my context lives on the agent `guido`; set up your side of section E of the install guide* and it does the rest.

Moving an existing library to the new agent: `ssh dam-guido 'tar czf - -C ~/work read-later' > backup.tgz`, then `ssh dam-<agent> 'tar xzf - -C ~/work' < backup.tgz`. Delete `deliver.json` on the new agent so the first deliver creates its own artifact; keep `analyze.json` (the model connection name) and `slack/state.json` (links already seen). Disable the two schedules on the old agent, then point the extension at the new one (section C).

## Reader context

`~/work/read-later/context.md` tells the nightly refresh where the reader's interests live. Three shapes.

An agent that knows the reader (a personal assistant with memory files):

```markdown
# Reader context
Read these before writing focus.md:
- ~/work/USER.md (role, focus, preferences)
- ~/work/projects/README.md (what is live now)
```

An agent that knows nothing about the reader:

```markdown
NO CONTEXT AVAILABLE
```

An agent that reads the context from **another agent** (a dedicated read-later agent next to your personal assistant; setup in section [E](#e-context-from-another-agent)):

```markdown
# Reader context
Read these before writing focus.md. They live on the agent `guido`, not here.
Fetch each one with the DAM CLI (read-only; the key comes from `DAM_TOKEN` in the environment):

    ~/.local/bin/dam file get guido <path> --stdout

- work/USER.md (role, focus, preferences)
- work/MEMORY.md (durable facts, open threads)
- work/projects/README.md (what is live now)

If the CLI fails (no token, no network), say so in one line and keep focus.md as it is.
```

List files, not folders: `dam file get` fetches one file per call.

With the marker, the agent leaves `~/work/read-later/focus.md` alone: the reader writes it by hand or tells the agent "I work on X now". Without that file articles get topics but no relevance, and quality alone orders the queue.

## Schedules

Two schedules, fresh session each tick. The refresh at 18:00 means everything saved during the day is in that evening's queue; move the hour to your reading time.

| name | when | task |
|---|---|---|
| `read-later-refresh` | daily 18:00 | `Read-later refresh. State dir ~/work/read-later. Use the installed skills in this order, and only these: read-later-slack (run its script; skip the skill if it reports no Slack connection), read-later-ingest (with UV_CACHE_DIR=~/work/.cache/uv), read-later-analyze (update focus.md from context.md first), read-later-rank, read-later-deliver. Report each script output briefly and the artifact link. Do not open articles.` |
| `read-later-prune` | Sundays 09:00 | `Read-later weekly prune. State dir ~/work/read-later. Use skill read-later-prune: run its script, then check the topics as the skill describes. Report what moved and what you suggest.` |

## Start-up hook

The library page saves through a small server on the agent (`127.0.0.1:5555`). Nothing on the platform starts it after a restart or hibernation, so every session the agent starts — a chat, a schedule tick — starts it first. In `~/work/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [
      { "hooks": [ { "type": "command", "timeout": 60,
        "command": "python3 ~/.claude/skills/read-later-deliver/scripts/server.py --ensure ~/work/read-later >/dev/null 2>&1; exit 0" } ] }
    ]
  }
}
```

It runs only in **Claude Code** sessions; other harnesses ignore it. A new agent may start its sessions on another harness (`~/.platform/session-defaults.json` says which). The owner switches all three kinds with CLI 0.2.24 or later (or on the agent's Providers page):

```sh
for k in chat channel scheduled; do dam agent update <agent> --harness claude-code --model <provider>/<model id> --kind $k; done
```

The hook does nothing when the server already runs, restarts it when the skill was updated, and never stops a session from starting. Between a restart and the next session the page says it cannot reach the server and offers a button that asks the agent to start it. The hook sits in the work folder, not in `~/.claude/settings.json`, because the platform writes that file too.

## Check the install

Ask the agent: *check your read-later install and tell me anything that is missing*. It can see all of it — its skills, its schedules, its state dir, its connections — and it fixes what it can before answering.

The same from the CLI, if you want to see for yourself:

```sh
dam skill list <agent>                     # six read-later-* skills, under Installed skills
dam schedule list <agent>                  # read-later-refresh and read-later-prune, enabled
dam file list <agent> work/read-later      # inbox/ and context.md at least
```

Then save one page with the extension and confirm the event arrived: `dam file list <agent> work/read-later/inbox`. The upload wakes a hibernated agent, so the first one can take up to two minutes.

## First run by hand

Once a few pages are saved, in the agent's chat:

> pull saved slack messages, ingest, analyze, rank and deliver read later

Expected: the Slack step reports how many saved links it captured; ingest reports what it extracted; analyze makes its helper on the first run, writes the brief (or says no context), opens one session per item, matches the items to you and prints the scores; rank prints the queue; deliver publishes the `Read later` artifact and replies with its link. Each analysis takes about ten seconds to a minute, three at a time.

Then put your own ten to fifteen topics into `~/work/read-later/topics.json` (or tell the agent), and ask it to analyze, rank and deliver again. Only the topics are judged again.

## What a good state looks like

```
~/work/read-later/
  inbox/            empty after each run
  slack/            state.json (last run, URLs seen), skipped.json (links behind logins, listed on the page)
  items/            one folder per live article: item.json (with analysis), content.md, highlights.json when you highlighted
  done/  archive/   moved there by prune
  topics.json       your topics
  focus.md          what matters to you in the near, short and long term
  context.md        pointer to the reader's context, or NO CONTEXT AVAILABLE
  queue.json        the current order and buckets (from rank)
  queue.html        the library page deliver publishes
  library.json      its data, published with it as page data
  deliver.json      artifact id + last published hash
  server.log        the library page's server
  feedback.jsonl    every archive, done, highlight change and move
```

Check on things with `dam file list <agent> work/read-later` and `dam file get <agent> work/read-later/queue.json --stdout`. A run's transcript is at `.claude/projects/-home-agent-work/<session>.jsonl`; `dam session list <agent>` gives the ids.

## Notes

- The library page is an interactive artifact: it stays private and cannot be shared, and it saves to the agent only in the preview beside the chat with this agent. Anywhere else (the artifact library) it still shows everything and falls back to chat pastes.
- Everything the skills write is under `~/work/read-later/`. Removing the skills and that folder removes read-later.
