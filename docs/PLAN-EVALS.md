# Observe and Evals: see what the models did, and measure them

The owner's ask (2026-12-01): evals and observability in the app, with traces in the open standard's shape.
The app already records most of the raw material. The trace log keeps every model call and tool run. The usage
ledger keeps tokens and speed. The Cluster screen reads each engine's own numbers. What was missing is a way to
look at one call, a memory longer than fifteen minutes, alerts, and any eval at all.

The standard is OpenInference: the OpenTelemetry conventions for model calls, tools and agents. The app writes
its own log, as before, and reads it out under the standard's names. No library is added: the names are plain
strings and the ids are plain hex.

## Steps

| Step | What | State |
|---|---|---|
| 1 | **Traces**: the trace log as a screen, and as OpenTelemetry traces | built in 0.9.2 |
| 2 | **Evals**: test sets, scoring, runs and a ledger | built in 0.9.2 |
| 3 | **Health**: engine numbers kept for 30 days, alerts, and how the calls went on Usage | built in 0.9.2 |
| 4 | **Agents and the rest**: a goal's time line, a run after every Deploy, results from the quant tools | after 3 |

## What a user sees

**Observe** in the sidebar holds Usage, Traces, the Audit log and, from step 3, Health.

**Traces** lists every model call and tool run, newest first: when it started, the model or tool, the chat,
tokens in and out, the wait for the first token, the speed and the time it took. **Errors** and **Slow** keep the
ones that went wrong. A click opens the prompt exactly as the engine got it, the reply with its thinking and tool
calls, and every step of the turn on one time line. **Copy as OpenTelemetry** gives the turn as a trace.

**Evals** is a tab beside Models, Deploy and Gateways.

- **Test sets.** Two small ones ship with the app: 200 grade-school maths problems and 50 Python functions with
  their tests. Your own come from your chats: **test** under any answer saves the question, the messages before it
  and that answer as the good one. A test is a prompt and how to score the answer.
- **Scoring.** An exact or numeric answer. A pattern. Valid JSON, with the fields you name. Code that passes its
  tests in the app's sandbox. For open answers, a judge model with a rubric you can read and edit. A judge can also
  compare two models' answers to the same test, without knowing which is which.
- **A run** is a test set, one or more models and a profile. It goes through the same engine as a chat, tools
  included, so it measures what you use. It shows progress as it goes, survives a reload, can be stopped, and a
  stopped run picks up where it left off.
- **Results.** The score with its error bars, every test with the answer and the verdict, and the tokens, first
  token and speed of each. A failed test opens its call in Traces. Two runs side by side show which tests changed.
- **Triggers.** A test set can run by itself after a Deploy or a model switch, and on a schedule from Jobs. The
  Models screen then shows each model's latest score beside it.

**Health** keeps what Cluster shows for 30 days: requests running and waiting, memory for context in use, the wait
for the first token, speed, and how often a prompt's start was already read. Alerts say when an engine stops
answering, when a machine or its monitor does, when requests wait for minutes, when the context memory stays
full, when a disk fills, and when model calls fail. An alert shows on Health, puts a dot on Observe from any
screen, and is written to the Audit log when it fires and when it clears. To be told on Telegram or by mail, an
agent with a rack wake watches the same monitors, as before. Usage gains how the calls went: per model the calls
that failed, were stopped or were slow, and the tools that fail most. The share of answers marked bad comes later.

## How it works

- **Spans from the log** (`traces.py`). A chat line is an LLM span, a tool line a TOOL span, a turn a CHAIN span
  above them. `TraceLog.rows(day)` reads a day once into rows: one summary per line, with the byte the line starts
  at. A past day's rows are kept beside the log in `traces/index/`; today's are kept in memory and only the lines
  added since the last look are read. `span(day, id)` reads one line back by its byte. The log itself is never
  rewritten. A tool line carries an id of its own from 0.9.2; an older one gets a stable id from its contents.
- **The standard's names.** `traces.openinference(line)` gives the span: `openinference.span.kind`,
  `llm.model_name`, `llm.invocation_parameters`, numbered `llm.input_messages` and `llm.output_messages` with
  thinking as a `reasoning` part, `llm.tools`, `llm.token_count.*`, `tool.name`, `input.value`, `output.value`,
  `session.id`, `metadata`. `traces.otlp(spans)` writes OTLP JSON. The trace id comes from the turn's id, the span
  id is the line's id.
- **API.** `GET /api/traces/spans` lists with filters and a cursor. `GET /api/traces/span` returns one line, its
  turn, and with `otel=1` the turn as a trace. Each new line publishes a `traces` event, so the screen updates.
- **Evals** (`evals.py`, step 2). A test set is a folder under `data/evals/sets/` with `set.json` and
  `items.jsonl`. The two that ship are read from the app itself and are never edited. A run is a server run in the
  run registry, as a job is: it asks the runner for each item with `ephemeral` on, so no chat is saved, and tags
  the call so Traces can find it. Scorers are plain functions. Code is run as two sandboxed processes: one holds
  the test's checks, the other the model's function, and only arguments and results cross between them, so the
  code never sees an expected value and cannot decide its own verdict. Its sandbox is stricter than a chat's: no
  network, no other program, your home folder out of reach. A pattern is tried in a process of the app's own, so
  one that never ends can be stopped. The judge is one more model call with the rubric, the question and the
  answer between marks, asked for one verdict in JSON; two verdicts in a reply count as none.
  Results append to `data/evals/ledger.jsonl`, one line per run with the set's hash, the model, the profile and the
  per-item verdicts, so a score can always be traced to what produced it. The score's interval is Wilson's.
- **Health** (`health.py`, step 3). A sampler on the app's ticker reads what Cluster already fetches, once a
  minute, into `data/health/<day>.jsonl`: one line a machine and one line an engine. A day's file is zipped when
  the day ends and removed after 30 days; nothing is thinned, since a month of minutes is a few megabytes. A chart
  is the window in 180 points: a point is the mean of its samples, or the worst for what is watched for its worst.
  The six rules are a fixed list with their numbers in config `alerts`. A rule fires when it has held for its time
  and clears after two samples without it; each change is a line in `alerts.jsonl`, an audit entry and a `health`
  event. Names a monitor sends are kept as names, as the rack watcher keeps them.
- **A goal's time line** (step 4). A worker's harness already reports each model call, tool call and helper it
  starts as an event of the run. The same time line Traces draws for a turn is drawn from those events.
- **Sending traces out** (step 4, off unless switched on). Settings takes the address of an OpenTelemetry
  collector. The app then posts each finished turn there as OTLP JSON. Nothing leaves the computer otherwise.

## Not in these steps

- The quant-loss tools (teacher packs, distribution checks) stay a separate tool. They need numpy and the engine
  itself, and the app keeps to the standard library. Step 4 only shows their results.
- A hosted dashboard. Everything is on this computer.
- Calls an agents goal makes from a worker are not in this computer's trace log. Step 4 shows them from the
  goal's own events.

## Done when

- Step 1: unit tests for the rows, the cursor, the kept index, one line read back, and the standard's names; an API
  test through a real turn with a tool call; a browser journey that lists, filters, opens, copies a trace and sees
  a new call land. Done.
- Step 2: the two sets score a scripted fake engine exactly; a stopped run resumes without asking twice; a judge
  that answers badly is scored as an error, not a pass; code that computes nothing does not pass; a browser journey
  from **test** under an answer to a result. Done.
- Step 3: a stand-in monitor drives each alert on and off; a restart keeps what was firing; an old day is zipped
  and a day past a month goes; a browser journey from an engine going down to the alert clearing. Done.
- Step 4: a fake harness run draws as a time line; a Deploy starts the chosen set; a stand-in collector receives a
  turn in OTLP JSON only when the setting is on.
