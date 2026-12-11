# ByteBunker Console

**[Interactive demo →](https://blog.bytebunkerlabs.ai/demo/console/)** — the real
interface replaying a real session: streaming replies, a tool call, both nodes'
utilization moving together.

A playground console for a model you host yourself. Streaming chat with reasoning
and tool calls, MCP servers you manage from the UI, live cluster telemetry, and a
usage ledger — in one file of standard-library Python and one page of vanilla
JavaScript. No build step, no dependencies, no account.

It talks to anything that speaks the OpenAI chat API: vLLM, llama.cpp's server,
LiteLLM, Ollama.

---

## Desktop app (macOS and Windows)

The console also ships as a standalone app: download it, open it, and it finds
the model servers it can reach. No Python, no config file to write.

| Platform | Download | Install |
|---|---|---|
| macOS 11+, Apple silicon | `ByteBunker-<version>-mac-arm64.dmg` | open the DMG, drag ByteBunker to Applications |
| Windows 10/11, x64 | `ByteBunker-<version>-win-x64.zip` | unzip anywhere, run `ByteBunker\ByteBunker.exe` |

Builds come from the **desktop** workflow (Actions tab: run it, or push a `v*`
tag, which attaches both files to a draft release). A release's Mac app is
signed with a Developer ID and notarized by Apple, so it opens like any other
app. A build run from the Actions tab is not: the first time, right-click it
and choose Open, or on macOS 15 and later allow it in System Settings →
Privacy & Security. The Windows build is not code-signed yet: choose "More
info" then "Run anyway" in SmartScreen.

**First run.** The Playground says no engine is connected and offers **Find
engines**, which looks on this machine, on hosts of gateways you already have,
on your Tailscale tailnet (if Tailscale is installed) and, if you tick it,
across your local network. It recognises litellm, vLLM, Ollama, LM Studio and
llama.cpp on their usual ports. Click Add on what it finds, or add any
OpenAI-compatible endpoint by `host:port` on the **Gateways** screen. On a Mac
the first search can come back empty while macOS asks for Local Network
permission: allow it and search again.

**Several gateways at once.** Every gateway's models are merged into one
picker, and each request goes to the gateway that serves the model. When two
gateways serve the same name (litellm and the engine behind it, say), the
first one keeps the plain name and the other appears as `model@gateway`.
Usage shows tokens per gateway; the Gateways screen shows what each vLLM or
Ollama engine is doing right now.

**Where your data lives** (never inside the app; Settings has an Open folder
button): `~/Library/Application Support/ByteBunker` on macOS,
`%APPDATA%\ByteBunker` on Windows, `~/.config/bytebunker` on Linux. Set
`BYTEBUNKER_HOME` to use another folder.

**Headless.** `ByteBunker --headless --port 8765` (on Windows
`ByteBunker-cli.exe --headless --port 8765`) serves the console without a
window, for a Mac mini or a server; the classic install below does the same
from source.

**Agents** run on a separate worker host as before; the Agents screen has a
"connect a worker" form that checks the harness, the container runtime and
the launcher over ssh before enabling them. Scheduled jobs run while the app
is open.

**Building it yourself.** macOS: `uv venv desktop/.venv --python 3.12 && uv
pip install --python desktop/.venv/bin/python pywebview pyinstaller` then
`desktop/build-mac.sh`. Windows: `pip install pywebview pyinstaller` then
`./desktop/build-win.ps1`. `python desktop/app.py` runs it from source;
`--smoke-gui out.json` opens the window, checks what rendered and quits;
`desktop/ci_smoke.py` tests a running build over HTTP.

Not yet: an Intel Mac build, and on Windows code signing and the built-in
terminal tool.

## Install

One command, no sudo, no pip: installs the console as a background service
(launchd on macOS, systemd user unit on Linux) and writes `config.json`.
Python 3.9 or newer.

```
curl -fsSL https://raw.githubusercontent.com/bytebunkerlabs/bytebunker-console/main/install.sh | bash -s -- \
  --upstream http://<model-server>:8000/v1 --key <key>     # optional: the Gateways screen can find it instead
```

Agents run on a separate worker, connected from the Agents screen; they are
never installed on the console's machine.

Then open http://127.0.0.1:8765. See `docs/ARCHITECTURE.md` for how the console,
the harness, the gateway and the engines fit, `docs/RUNBOOK.md` to reproduce the
whole deployment command by command, and `docs/OPERATIONS.md` for the operator's
handbook (services, config, debugging, extension).

### From this checkout

Requires **Python 3.9+** and nothing else. macOS and most Linux ship it already —
check with `python3 --version`.

```bash
git clone https://github.com/bytebunkerlabs/bytebunker-console.git
cd bytebunker-console
cp config.json.example config.json
```

Point it at your model servers in `config.json`, or leave the list empty and
add them on the **Gateways** screen (or let **Find engines** discover them):

```json
{
  "bind": "127.0.0.1",
  "port": 8765,
  "gateways": [
    {"name": "litellm", "url": "http://127.0.0.1:4000/v1", "key": "sk-..."},
    {"name": "ollama", "url": "http://127.0.0.1:11434/v1"}
  ]
}
```

A config written before gateways existed (`upstream_url` and `upstream_key`)
keeps working: on start it becomes one gateway named `upstream`.

Run it:

```bash
python3 server.py
```

Open **http://127.0.0.1:8765**. If the upstream is serving a model it appears in
the picker and you can start typing.

### No model server yet?

Any of these gives you an endpoint to point at:

```bash
# vLLM (NVIDIA GPU)
vllm serve Qwen/Qwen3-8B --host 127.0.0.1 --port 8000

# llama.cpp (CPU or Apple Silicon)
llama-server -hf unsloth/Qwen3-8B-GGUF --port 8000

# Ollama — Find engines picks it up on port 11434
ollama serve
```

---

## The command line: `bb`

`bb` is ByteBunker in a terminal, on the same server as the app: what you
ask in a terminal shows up in the app's Sessions as it happens, with the
same models, tools, skills, profiles, trace log and usage. Install it from
Settings, **Install command-line tool** (it writes `bb` and `bytebunker` to
`~/.local/bin`; on Windows, `%LOCALAPPDATA%\ByteBunker\bin`), or run
`python3 bb.py` from a checkout. It starts the server if none is running.

```
bb                                  chat here; /help for the slash commands
bb "what does this error mean?"     one answer; the question is the arguments
git diff | bb "review this"         piped input is attached to the question
bb ask -p Fast -e off "…"           a profile (Default, Fast, Deep, yours), an effort level
bb ask --json "…"                   the answer as JSON, for scripts
bb sessions ls                      recent sessions, the app's and bb's
bb agents ls | new | show | ask     your agents; bb agents ask ops "…" prints the answer
bb agents "goal"                    give the court a goal and follow it; bb agents stop
bb jobs ls · bb jobs run JOB        scheduled jobs; run one now and follow it
bb runs ls · bb runs watch RUN      everything that ran or runs; attach to any of it
bb models · gateways · cluster · usage · skills · mcp
bb doctor                           what is reachable, and what to do if not
```

Ctrl-C stops the turn on the server and keeps what came. Exit codes: 0 ok,
1 the model or a run failed, 2 usage, 3 cancelled, 4 an approval was needed
and nobody could answer, 5 no server.

## Cluster: every node from one rack monitor

The **Cluster** screen draws every machine as a rack unit: a faceplate (what
the box is, uptime, where the numbers come from), four meters (GPU with
clocks and throttle reasons, memory with what GPU processes hold, every CPU
core, power and temperatures), each inference engine it serves (tokens per
second, queue, KV cache, time to first token, prefix-cache hits), its network
links by kind (fabric, LAN, tailnet), its disk and its containers. The
sidebar keeps one bar per node.

The numbers come from **rack monitors**: a small read-only service from
[dgx-spark-serve](https://github.com/bytebunkerlabs/dgx-spark-serve/blob/main/docs/11-monitor.md)
(`monitor/rackmon.py`, one file of standard-library Python). On a rack's head
node:

```bash
rack monitor up        # runs it on every node; prints the endpoint
rack monitor token     # prints the token
```

Then **Cluster › Monitors**: paste the endpoint and the token, or
`http://rack:TOKEN@host:9177` as one string, or press **Find on this
network**. The console checks it is a monitor and that the token works
before saving, fetches `/v1/cluster` server-side (the token never reaches the
browser), and merges any number of monitors into one view. A machine without
rack runs the same file bare: `python3 rackmon.py serve` with
`MONITOR_TOKEN_FILE` set.

```json
"monitors": [
  { "name": "rack", "url": "http://spark-1:9177", "token": "…", "enabled": true }
]
```

The agents worker's own GPU and model, read over ssh by the agents poll, is
drawn as one more unit. The Playground's "engine is busy" hint (when a stream
goes quiet while a tool call buffers) reads the same monitors.

---

## Serve a model

The **Deploy** screen serves a model with dgx-serve: on this computer, or on
any machine you add as you reach it with ssh (a DGX Spark, a Linux box with an
NVIDIA GPU, a Windows PC through WSL2, an Apple Silicon Mac). Pick the machine,
then a recipe that fits it. **Read** shows what a recipe runs and **Serve**
starts it with the log streamed beside it. On this computer the engine becomes
a gateway by itself once the model answers; a machine you add offers its engine
as a gateway and its monitor for Cluster. `bb deploy` and `bb pair` do the same
from a terminal. Details: Docs, *Serve a model*.

## Skills and plugins

Skills can be created in the UI (**Skills → ＋ New skill**): the form writes
`<name>/SKILL.md` into the first configured skills dir and mirrors it to the
agent worker, so the master can attach it on the next run. Plugins can be
added from a git URL or a local folder, created empty (with MCP servers), and
removed (**Plugins → ＋ Add plugin**).


A **skill** is a markdown instruction pack — `<name>/SKILL.md` (or `<name>.md`)
with frontmatter (`name`, `description`, optional `whenToUse`, `tools`,
`network`, `model`) and a body. It is the same format the agent harness uses,
so one directory feeds both: point `skills_dirs` at the harness's `skills/`.
The console ships a `skills/` folder and reads any dir in `skills_dirs` plus the
skills inside enabled plugins.

On the **Skills** screen you see the catalog and can read each pack's
instructions. Attach one and its body is prepended to the system prompt for
your chats, shown as a chip above the composer; the trace log captures the full
prompt, so a skilled turn is recorded exactly as the model saw it. Editing a
skill file takes effect on the next send — bodies are reread from disk, never
cached.

A **plugin** is a folder under `plugins/` (or a dir in `plugins_dirs`) that
bundles skills and MCP servers behind one switch. Enable it on the **Plugins**
screen: its skills join the catalog and its MCP servers join the tool host.
Manifest and layout are in `plugins/README.md`; the Claude Code plugin shape
(`.claude-plugin/plugin.json` + `.mcp.json`) is understood too.

## Agents that persist

An agent is a name, a purpose, rules, a budget and a memory, kept as a folder
in `data/agents/<id>/`: `agent.json`, `memory/` (one fact per file, each with
its source, plus a `MEMORY.md` index), `inbox.jsonl` (what woke it and what
became of each wake) and `runs/`. Three small modules sit between whatever
wakes an agent and the runs the console already had:

| module | what it does |
|---|---|
| `agentstore.py` | the agent folder and memory format; this server is its only writer |
| `dispatch.py` | one thread: inbox lines into runs (one per agent), runs into replies; the agent's own tools, each through its rules |
| `router.py` | a pure function: which live model fits each role now, and what to do when none does (wait, degrade, ask for a rack switch, park) |
| `rules.py` | classes of action with allow, ask or deny per agent; quiet hours; budgets; the label on untrusted input; the guard hook |
| `channels/` | what wakes an agent from outside, all of it pulled: `telegram.py` (long polling), `mail.py` (IMAP), `pollers.py` (feeds, GitHub, CI), `folder.py` (a drop folder), `rack.py` (what the monitors say changed) |

```
bb agents new ops --purpose "Keeps the rack serving. Reports what changed."
bb agents ask ops "what served overnight?"
bb agents memory ops        bb agents rules ops        bb agents router
```

A short ask is one chat turn on the server's runner, with the agent's memory
in its system prompt and its tools (`remember`, `forget`, `ask_agent`,
`rack_status`, `rack_switch`, `start_goal`, ...) answered by the dispatcher. A
bigger one is a goal for the court below, started with the agent's identity
and memory in the run spec; the master keeps a fact by printing one
`BB_MEMORY {json}` line, the way it files a job with `BB_JOB`. Nothing listens
on a port: the API stays loopback-only behind its token, and every channel
asks out. Help → Agents, Rules and approvals, Channels and wakes.

Beside the unit tests (`python3 -m unittest discover -s tests`), two checks
say what those cannot. `python3 tests/soak.py --minutes 30` runs three agents
on their schedules and channels against stand-ins and passes when the
console's memory, threads and open files stay flat and none of its secrets is
in anything it wrote or said. `tests/real/mail_setup.sh` and
`tests/real/mail_check.py` put the mail channel in front of real servers
(Dovecot and Postfix, over TLS) on a throwaway Ubuntu machine. CI runs both
on every push.

## Agents (the harness)

The **Agents** screen launches your agent harness (`bytebunker-agents`) on a
goal (an ask of the built-in **Court**, or an agent's own) and streams the
master's progress, while the console itself runs no agent code. This follows the separation NVIDIA's agentic-safety guidance calls for —
three planes, each on its own host:

- **Model plane** — the Sparks. Serve the LLM only.
- **Control plane** — this console, on the console host. Launches goals, watches, holds
  the kill switch.
- **Agent plane** — a *dedicated worker host* (not a Spark, not the console).
  Runs the harness and Docker, so a slave gets `--network none` and reaches the
  model only through the harness's unix-socket proxy.

Point the console at that host with the `agents` config block. It is **disabled
by default and inert until you set it** — the launcher refuses to run without
`agents.enabled` and `agents.dir`. Set `agents.ssh` to the worker host; leaving
it empty runs the harness locally on the console host with **no isolation** (dev only,
and the screen says so). Each run is written to the trace log, so agent goals
feed the same training export as chats.

**Watching a run.** The Court's panel streams the master's narration live
(launched unbuffered), and *What the court is doing* shows every running
slave's steps, tool calls and verifier verdicts as they happen — slaves write
their events to their task dir on the worker and the console tails them.
Every finished run is stored; click one under *Recent goals* to reopen its log.

**Stopping a run.** Stop reaches the worker: the harness
runs in its own process group and is terminated when the console drops the
connection, and any slave container it leaves behind is swept. A run that is
silent for minutes still notices a gone client thanks to SSE keepalives.

**After changing slave code** in the harness (anything under `src/` or
`docker/`), rebuild the image on the worker — slaves run from the image, not
the checkout: `podman build -f docker/Dockerfile.slave -t bytebunker-slave:latest .`

> **Why a separate host.** An agent that is compromised or goes wrong should
> not sit next to the model weights, the GPUs, or the LiteLLM key (the Sparks),
> nor next to the console that watches it. A dedicated worker box keeps the
> blast radius contained and keeps monitoring independent of the host running
> the agents.

## MCP tools

Give the model the ability to read files, search a repo, fetch a URL — anything
with an [MCP](https://modelcontextprotocol.io/) server behind it.

Add one on the **MCP** screen: a catalog of local stdio servers (Playwright, filesystem, fetch, git, memory, sequential thinking, time, SQLite, GitHub, Brave Search, Context7, Puppeteer, PostgreSQL, Slack, Prometheus, a test server, the built-in terminal) with one-click add, a streamed local install, environment editing, and a custom-server form. The params panel keeps a compact list with per-chat enable/disable.

```json
{
  "mcp_servers": {
    "fs": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/Users/you/workspace"],
      "enabled": true
    },
    "git":   { "command": "uvx", "args": ["mcp-server-git", "--repository", "/Users/you/repo"] },
    "fetch": { "command": "uvx", "args": ["mcp-server-fetch"] },
    "terminal": { "command": "python3", "args": ["mcp_terminal.py", "~/rack"] }
  }
}
```

Needs `npx` (Node) or `uvx` (uv) on PATH depending on the server; `~` in an
argument is expanded. Tools appear as `server__tool` so two servers can share a
name. The Playground then runs an agent loop — the model requests a call, the
console executes it, the result feeds back — and every call renders inline with
its arguments and result as it runs. **Tool hops** in the panel (default 40) is
how many calls the model may chain in one turn before it pauses; send
`continue` to let it carry on. A model that makes the identical call three times
in a row is stopped early. Stop always works.

**A server at an address, and a command as a tool.** A server that already
runs is added by its URL, `{"url": "http://127.0.0.1:9876/", "transport": "auto"}`
(`sse` or `http` to name the transport): the console speaks MCP over HTTP itself,
with no Node, and connects again by itself after the link drops. A command you
already use becomes a tool from the MCP screen (**CLI / Docker tool**): the
model passes it arguments as words, never through a shell. With more than a
dozen tools installed, a turn carries the ones it is likely to need and one
loader tool for the rest; `"tool_routing": "all"` sends every tool as before.

**Terminal.** `mcp_terminal.py` ships with the console: one tool, `run`, that
executes a shell command on the host and returns exit code, stdout and stderr.
The working directory follows the model's `cd`s from call to call; the argument
is where it starts. Commands are killed after 60 s (the model can ask for up to
600) and long output is elided in the middle. Add it with the **terminal** preset.

> **Trust boundary.** An MCP server is a local process with exactly the access its
> arguments grant. The filesystem server can write anywhere under the roots you
> pass it, and the terminal server is a shell running as you — files, keys,
> network, everything. The console does not sandbox that. Enable the terminal
> because you want the model to have one, and switch it off (one click in the
> panel) when you don't.

---

## Run it in the background

**macOS (launchd)** — survives reboots, restarts on crash:

```bash
mkdir -p ~/Library/LaunchAgents
cat > ~/Library/LaunchAgents/ai.bytebunker.console.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>ai.bytebunker.console</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string><string>$PWD/server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$PWD</string>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$PWD/data/console.log</string>
  <key>StandardErrorPath</key><string>$PWD/data/console.log</string>
</dict></plist>
PLIST
launchctl load ~/Library/LaunchAgents/ai.bytebunker.console.plist
```

**Linux (systemd user unit):**

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/bb-console.service <<UNIT
[Unit]
Description=ByteBunker Console
[Service]
ExecStart=/usr/bin/python3 $PWD/server.py
WorkingDirectory=$PWD
Restart=always
[Install]
WantedBy=default.target
UNIT
systemctl --user enable --now bb-console
```

### Reaching it from another machine

The console has **no authentication** and refuses to bind anything but loopback —
that is the security model, not an oversight. To use it from a laptop, forward the
port over SSH:

```bash
ssh -N -L 8765:127.0.0.1:8765 you@the-host
```

Then open `http://127.0.0.1:8765` on the laptop. An overlay network (Tailscale,
WireGuard) works the same way.

---

## Configuration reference

| key | default | what it does |
|---|---|---|
| `bind` | `127.0.0.1` | loopback only; anything else refuses to start |
| `port` | `8765` | |
| `gateways` | *(from `upstream_url`)* | list of `{name, url, key, enabled, kind}`: every OpenAI-compatible endpoint; models are merged and routed by name, `model@gateway` pins one |
| `upstream_url` / `upstream_key` | — | legacy single upstream; becomes the gateway `upstream`, and is kept in sync with the first enabled gateway |
| `uploads_dir` | `data/uploads` | where attachments are saved; put it under a tool's root to let tools read them |
| `monitors` | *(empty)* | list of `{name, url, token, enabled}`: rack monitors the Cluster screen reads (add them from Cluster › Monitors) |
| `mcp_servers` | *(empty)* | `command`, `args`, `env`, `enabled`; or `url`, `transport`, `headers` for a server at an address |
| `frontier_rates_per_mtok` | 3 / 15 | used for the "not spent" figure on Usage |
| `skills_dirs` | *(empty)* | extra directories of skill packs; point one at the agent harness's `skills/` to share them |
| `plugins_dirs` | *(empty)* | extra directories of plugins (beyond the repo's `plugins/`) |
| `agents` | *(disabled)* | harness launcher: `enabled`, `ssh` (worker host; `""` = local, not isolated), `dir` (harness checkout), `python`, `script`; `parallel_goals` (2): goals at once on the worker |
| `agents_parallel` | `3` | how many persistent agents run at once |
| `channels` | *(empty)* | `mail.accounts`: `{name: {host, user, folder, smtp_host}}`; passwords and the Telegram bot token live in `secrets.json`, never here |
| `model_capabilities` | *(built-in table)* | per-model overrides keyed by a substring of the model id: `ctx` (the window the engine *serves*, `--max-model-len`), `tools`, `effort`, `ctk`, `strip_reasoning` |

State lives in `data/`: `sessions/` (one file per conversation plus an
index), `runs/` (each run's event log), `usage.jsonl`, `traces/` and
`archive/`, plain files on the host, all gitignored. An older `sessions.json`
is split into `sessions/` on first start and kept as
`sessions.json.migrated-<time>`.

---

## Long conversations

The window is shared between the prompt and the answer, and vLLM refuses a
request that asks for more than fits rather than trimming it. The console
keeps you inside it three ways:

- **Max tokens is clamped per request** to what the window has left. The prompt
  size is estimated, then calibrated against the engine's own count of the
  previous prompt. If the engine still says no, its error names the real
  window; the console remembers that figure for the session and backs off
  below the reported floor (vLLM's "at least N input tokens" is where its
  tokenizer *stopped*, not the prompt's length).
- **Auto-compress** (on by default, in the panel under *Context*): when the
  prompt nears the limit, the model writes a dense summary of the older turns
  and that summary takes their place. The last two exchanges stay verbatim,
  so the chat carries on for as long as you want.
- **`/compress`** typed into the chat does the same on demand.

Nothing is thrown away. Every compression files the original messages —
reasoning, tool calls and results included — under `data/archive/` as JSON
plus a readable `.md` transcript, and the marker in the transcript links to
it. If the served window ever changes, set `ctx` in `model_capabilities`.

---

## The trace log, and training data

Everything the console does is written down, append-only, under
`data/traces/` — one JSONL file per day, yesterday's gzipped, never pruned by
the console:

- every model request, with the exact payload the engine saw (system prompt,
  tools, sampling) and the response assembled from the stream: text,
  reasoning, tool calls, finish reason, token usage, time to first token, or
  the error;
- every tool run — arguments, result, exit status, duration — which for the
  terminal server means every command the model typed;
- every rating (**good** / **bad** under an answer), every compression
  archive, and the full record of any session deleted or aged out of the
  Sessions screen, so pruning the UI never loses the conversation.

**Export** (Sessions → *Export all* / *Export good turns*, or
`GET /api/export`) turns all of that — plus sessions and archives from before
the log existed — into one JSONL example per turn in the chat format most
fine-tuning stacks accept: `{"messages": [...], "tools": [...], "model",
"meta"}`, with `reasoning_content` on assistant turns and OpenAI-shape
`tool_calls`. Multi-hop tool turns come out as one trajectory. Query
parameters: `from`/`to` (dates), `model` (substring), `rated=up|any`,
`purpose=chat|compress`, `errors=1` to include failed turns, `redact=0` to
skip the heuristic pass that blanks things shaped like keys and passwords
(terminal output ends up in here — leave it on unless you have checked).

The server's own log lives at `data/console.log` when started with the
launchd recipe above, so it survives a reboot.

---

## Traces and Evals

**Traces** (under Traces & Usage) reads the trace log as a list of every model call
and tool run: tokens in and out, the wait for the first token, the speed and
how long it took, with **Errors** and **Slow** to find the ones that went
wrong. Open one for the prompt exactly as the engine got it, the reply, and
every step of its turn on one time line. **Copy as OpenTelemetry** gives the
turn as an OTLP JSON trace with OpenInference's attribute names, for any tool
that reads one; nothing is sent anywhere.

**Evals** (under Models) measures a model on a set of tests and keeps every
score. Two sets ship with the app, pinned subsets of public data: 200 maths
word problems from GSM8K (MIT) and 50 Python functions from HumanEval+
(Apache-2.0), each function checked by running it in the sandbox. Your own
sets come from your chats: **test** under an answer saves the question, the
messages before it and that answer. A set is scored by a number, an exact
answer, what it must contain, a pattern, valid JSON, running the code, or a
judge model with a rubric you write. Runs survive a reload, stop and go on,
and two runs of a set compare test by test. `scripts/evalsets.py` rebuilds the
shipped sets and proves every code task in the sandbox.

The plan for both, and what comes next (health history, alerts, a goal's time
line), is in [docs/PLAN-EVALS.md](docs/PLAN-EVALS.md).

## What's real, and what isn't yet

Everything on screen is streamed from the upstream, measured on the wire, or read
from this server's own ledger. Screens without a backend say so rather than render
a plausible number — see [ROADMAP.md](ROADMAP.md) for what's coming (agents,
schedules) and what is deliberately still an empty state.

## Layout

```
server.py     HTTP server: static files, streaming chat proxy, sessions,
              usage ledger, MCP admin
traces.py     the trace log, and its reading as spans for the Traces screen
evals.py      test sets, scoring and the record of eval runs
evalsets/     the two test sets that ship with the app
rackcopy.py   the copy of dgx-serve the app carries: checked, packed, sent on install
vendor/       that copy (vendor/dgx-serve), written by scripts/vendor_dgx_serve.py
mcp.py        MCP host — stdio JSON-RPC clients, tool discovery and calls
public/       index.html · console.css · console.js   (no build step)
config.json   yours, gitignored; config.json.example is the template
data/         sessions and usage, created on first run
```

## Background

Built for a two-node DGX Spark cluster; the write-up is
[Building a local console](https://blog.bytebunkerlabs.ai/posts/building-a-local-console/).
The serving side it talks to is
[dgx-spark-serve](https://github.com/bytebunkerlabs/dgx-spark-serve).
