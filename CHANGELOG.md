# Changelog

What changed in each version of ByteBunker, newest first. After an update the
app opens on the new version's section, and Settings → What's new shows them all.

## Unreleased

On `main`, for the next version. The app does not show this part: at the
release its lines move under that version's heading.

### Fixed
- **MCP & CLI Tools: a server's buttons stay inside its card.** A server's
  row has six buttons since 0.9.2a, and at the size the app opens at the last
  of them, **Remove**, stood outside the card. The buttons now have a line of
  their own, which breaks inside the card where six do not fit, and the list
  of servers is as wide as the pane beside it, so all six fit in one line as
  the app first opens.

## 0.9.3 — 2026-12-13

**The same app as 0.9.2a, under a version that an older app can install.** An
app at 0.9.1 or older reads only the numbers in a version. It downloaded
0.9.2a and then stopped with "the new app says it is 0.9.2, not 0.9.2a:
nothing was changed". 0.9.3 has no letter, so **Update** installs it from
inside the app again. If you already have 0.9.2a, nothing else is different.

### New
- **ByteBunker as a model server for your other tools.** The app now answers
  the OpenAI API (`/v1/chat/completions`, `/v1/completions`, `/v1/embeddings`,
  `/v1/models`) and the Anthropic Messages API (`/v1/messages`) at its own
  address, so a coding tool, a script or an SDK on this computer can use the
  models ByteBunker reaches. Make a **client key** on Gateways first: it
  starts with `sk-bb-`, is shown once, and opens those routes only, never
  your chats, settings or tools. **Revoke** ends it at once. Ask for a model
  by name, for `auto`, or for a role such as `role:big`; a name that begins
  with `claude-` goes to your big model. Chat calls made this way show in
  Traces and count in Usage. A request that carries a PDF is refused with a
  message that says so: a local engine cannot read one.
- **Set up a computer in one go.** On a computer with no model server, the
  Playground offers **Serve a model on this computer**. It puts dgx-serve
  there from the app itself, downloads the model you pick, serves it,
  connects it and asks it ten maths questions as a first check. It suggests
  the smallest model that fits the computer's memory and disk, asks before
  any download, and says first when serving would stop a model the computer
  already serves. **Stop** ends it, a download included, and **Resume setup**
  picks it up where it stopped.
- **The app carries dgx-serve.** Install on Deploy, on this computer or on a
  machine over ssh, puts dgx-serve there from a copy inside the app, checked
  file by file: the same dgx-serve whatever the day, and no download. Deploy
  says how a machine's dgx-serve stands against the app's copy and offers
  **Update dgx-serve** when it is older; `bb deploy update` does the same.
  What is serving keeps serving. A dgx-serve that git keeps is left to
  `git pull`.
- **Edit, retry, fork and compare.** Under a message of yours, **edit** sends
  it again changed. Under an answer, **retry** asks again, with another model
  or effort if you like, and **fork** starts a new chat from there. When
  later messages would go, the app says how many and asks first; and if the
  new answer does not come, the chat goes back to what it was. **Compare**
  sends your next message to two models side by side, with **Keep this
  answer** to choose; until you do, both stay in the chat.
- **Tables in answers.** Answers draw Markdown tables with their alignment,
  headings, quotes, strikethrough and rules, as they stream, and an opened
  thinking or tool block stays open while the answer grows.
- **A model from Hugging Face.** On Deploy, type `org/model`: **Check fit**
  asks whether it fits the machine, **Pull weights** downloads it there, and
  **New recipe** writes a recipe for it. A serve in progress has **Stop**,
  and coming back to Deploy picks its log up again.
- **More in `bb`**: `bb evals`, `bb traces`, `bb health`, `bb update` and
  `bb completion` for bash, zsh and fish. The commands that list take
  `--json` and print one JSON value for scripts. The chat prompt keeps its
  history between sessions.
- **Evals, several at a time.** A run can ask 2, 4 or 8 tests in parallel,
  and at a temperature of its own.
- **Traces sent on as they happen.** With `observability.otlp_endpoint` in
  `config.json`, every model call and tool run is posted to an OpenTelemetry
  collector of yours, in the background.
- **The Court has its own tab** on Agents, with what it is doing now.
- **Old records can be removed by themselves.** `retention_days` in
  `config.json` removes run logs and traces older than that many days. It is
  off unless you set it, and never touches sessions or the audit log.
- **A tool server at an address.** A server that already runs, on this
  computer or in your lab, is added by its URL: ByteBunker speaks both HTTP
  transports of MCP itself, with nothing else to install. A link that drops
  (the server restarts, the computer sleeps) is connected again by the next
  call to one of its tools.
- **A command as a tool.** A program or a `docker run` line you already use
  becomes a tool by naming it. The model gives it arguments as words, never
  through a shell; it runs in the folder you set, or in the app's workspace;
  it asks before each run unless you mark it read-only; a run past its time
  limit is stopped, and what it printed is returned.
- **Many tools, a light prompt.** With more than a dozen tools installed, a
  turn carries the ones it is likely to need: the app's own (the terminal,
  jobs), those pinned to the chat or its project, those a skill names, those
  the chat already used, and those the message is about. The rest wait
  behind one loader tool the model can call. A new **decision** role lets a
  small model make that choice, once per turn. One switch in Settings sends
  every tool as before.
- **A lab scope for a project.** A project can name the hosts its tools may
  reach: addresses, ranges, names, whole domains. A call that names a host
  outside them does not run, and the audit log keeps a line. It reads the
  host a request is sent to and the hosts on a command line, not the payload
  of a request. It guards against a mistake; it is not a wall. A project
  can also pin tool packs and attach skills for every chat in it.
- **A picker in the message box**, behind the sliders button: pin a tool
  pack to the chat, attach a skill, or add a workflow to what you are typing.
- **A workflow on a schedule, from the workflow.** **Schedule…** opens a new
  job with the workflow picked and a box for each of its blanks. A blank
  left empty is refused when the job is saved, not on every run after.

### Safer
- **An attachment is a file, never a page of the app.** An uploaded HTML or
  SVG file is handed over as a download, and a file name cannot lead out of
  its folder. Files the app saves for you go to Downloads and never over a
  file that is there.
- **A sandboxed command never gets your whole home folder.** A terminal whose
  folder is your home folder, or a folder above it, runs its sandboxed
  commands in the app's workspace folder and says so. Pick a project folder,
  or Full access, to work elsewhere. In WSL, a sandboxed command no longer
  sees the Windows drives.
- **A command that runs past its time is ended with everything it started.**
  So is a deploy or a setup you stop.
- **Secrets stay out of sight.** The Tools screen shows that an MCP server's
  secret is set, never the secret; leave the field blank to keep it. The
  audit log hides credentials inside addresses and command flags.
- **In a Telegram group, only its owner is trusted.** Whoever wrote `/start`
  owns the group for that agent: only their messages count as yours, and only
  they can answer its questions or stop it. A group bound before this
  version works as before until someone writes `/start` in it.
- **What nobody vouches for cannot rewrite what you told an agent.** A mail,
  a feed or a stranger's message cannot replace or remove a fact you gave an
  agent, or start a goal, without your yes; and a fact that came from such a
  source says so when the agent recalls it.
- **The app's token goes to its own jobs tool only**, never to a plugin's
  server, and a plugin cannot point at files outside its own folder.
- **A request that is too large is refused** with a message, and a
  repository address that looks like an option is not handed to git. A git
  host's token is offered to that host only.
- Settings, keys and state files are private from the first byte written.

### Better
- **Nine places in the sidebar**, with your latest chats under Playground.
  A place with more than one screen shows them as cards across the top:
  Templates and Schedules under Automations, MCP & CLI Tools, Skills and
  Plugins under Extensions, and so on. Every place is in view in the
  smallest window, an alert shows on Cluster from any screen, and the jump
  list (Cmd-K or Ctrl-K) finds a screen by its new name and by its old one.
- **One button makes a new thing**, at the top right of its screen: a
  gateway, a job, a workflow, a skill, a test set. The form opens with the
  cursor in it, and pressing the button again keeps what you typed.
- **The app asks in its own dialogs**, not the browser's. Escape cancels, and
  a delete opens with Cancel in focus.
- **What you typed stays** when a send is refused, and the Playground's
  context meter counts again for chats that run on the server.
- **Engines are met half way.** An engine that refuses one sampling setting
  loses only that one. A gateway at an IPv6 address works. Tool calls from an
  engine that numbers them oddly, or not at all, are put together rightly.
  Usage counts the prompt of every step of a turn. After an engine restarts
  with another window, a size the app had learned for the old one waits.
- **A pinned model on a gateway that is down** is said to be missing, and the
  router no longer takes it for live because another gateway serves it.
- **Evals read more answers rightly**: a final answer in bold, a negative
  fraction, thin spaces in a number, thinking that the template opened, and
  code after a block of shell. Scores of runs made before this version can
  differ on such answers.
- **A page in the background rests**: it stops asking for the cluster and
  the models, and catches up when you come back.
- **Deploy opens faster on a machine over ssh**: its three questions are
  asked at once.
- `bb agents rm` asks, or wants `--yes` when nobody can answer. A prompt of
  `bb` goes to the terminal, not into a file you redirect to.

### Fixed
- A tab that reconnects after the app restarted starts over cleanly instead
  of missing what happened, and shows the access-link page when its link no
  longer works.
- Opening a workflow's session no longer carries Full access over from the
  chat before it.
- A mail reply to a message with long, folded headers is sent; a file that
  could not be read from a drop folder is tried again instead of skipped.
- A rack's own outage is acted on for that rack, not the first one.
- `install.sh` says which flag lacks its value, and its first check no longer
  needs the access token.
- The Mac release build no longer leaves a stray archive among the files it
  publishes.
- Deploy and Settings no longer show some of their cards twice when they
  are drawn twice at once: opened twice in a row while the app is slow to
  answer, or after a machine is removed.
- A step that says it is done has ended: asking for the next one at once no
  longer answers that the first is still running.
- A file sent under a name of nothing but dots is kept as `file` (on Windows
  it could not be saved), and the path of a copy in Downloads is written the
  Windows way there.

## 0.9.2a — 2026-12-13

The same app as 0.9.3, published a few hours before it. An app at 0.9.1 or
older could not install it from inside the app, because it does not read the
letter in the version. Everything listed under 0.9.3 was in 0.9.2a.

## 0.9.2 — 2026-12-02

### New
- **Traces.** A new screen lists every model call and tool run, newest first,
  whoever started it: the Playground, `bb`, a job, a workflow or an agent in
  the app. Each line shows the tokens in and out, the wait for the first
  token, the speed and how long it took, with **Errors** and **Slow** to find
  the ones that went wrong. Click one for the prompt exactly as the engine got
  it, the reply with its thinking and tool calls, and every step of its turn
  on one time line, so a slow turn shows where the time went. It reads the
  trace log the app has always kept, so your earlier days are there too.
- **Traces in the OpenTelemetry shape.** **Copy as OpenTelemetry** puts a turn
  on the clipboard as an OpenTelemetry trace with OpenInference's attribute
  names, the open conventions for model calls, tools and agents, so any tool
  that reads such traces shows the messages and token counts as they are.
  Nothing is sent anywhere.

- **Evals.** A new tab beside Models, Deploy and Gateways measures a model on
  a set of tests. Pick a set and one or more models and press **Start**: each
  test is asked through the same engine as a chat, scored, and kept. A run
  shows its pass rate with the range that rate is really in, every test with
  its answer and why it passed or failed, and **Open in Traces** for the call
  itself. **Compare with** holds two runs of a set side by side and keeps the
  tests where they differ. A run survives a reload, **Stop** ends it, and **Go
  on** picks it up without asking again what was scored.
- **Two test sets come with the app**: 200 maths word problems and 50 Python
  functions, each function checked by running it against many inputs in the
  sandbox. They are pinned subsets of GSM8K and HumanEval+.
- **Tests from your own chats.** Under an answer, **test** saves the question
  as a test, asked after the messages before it, with that answer as the good
  one. A set of yours is scored by a judge model with a rubric you write, or
  by what an answer must contain, an exact answer, a number, a pattern or
  valid JSON.

- **Health.** Cluster shows what your engines are doing now; **Health**, a new
  tab under Observe, keeps it. Once a minute the app writes down what each rack
  monitor reports and keeps a month: speed, requests running and waiting, the
  wait for the first token, how full the context memory is, prefix cache hits,
  and each machine's GPU, memory and fullest disk, charted over an hour, a
  day, a week or a month.
- **Alerts.** Six rules watch the same numbers: an engine that stops
  answering, a machine or its monitor that stops answering, requests that
  wait, a context memory that stays full, a full disk, and model calls that
  fail. A firing alert shows on Health, puts a dot on Observe from any
  screen, and is written to the Audit log when it fires and when it clears.
  Each rule can be switched off and its number changed. To be told on
  Telegram or by mail, give an agent a rack wake, as before.

- **Usage says how the calls went.** For each model over the last 14 days:
  its calls, how many failed, how many you stopped, how many were slow, and the
  usual wait for the first token and speed; and the tools that returned
  errors. **See the failed ones** opens them in Traces.

### Changed
- **Observe.** Usage, Traces, Health and the Audit log sit under one
  **Observe** entry in the sidebar, as tabs, the way Models and Tools do.
- **Models** has a fourth tab, Evals.

## 0.9.1 — 2026-11-30

### Changed
- **The Mac app is signed and notarized.** ByteBunker for Mac now carries a
  Developer ID signature and Apple's notarization, so macOS opens a download
  like any other app's: no right-click, no trip to Privacy & Security. A
  firewall app may ask about ByteBunker once more after this update, because
  its signature changed; after that its rules hold across updates. The Windows
  build is not signed yet.
- **The Master tab is the Court.** A goal for the court of workers is an ask
  of **Court**, a built-in agent at the top of the agents list. It runs as a
  goal on the Master tab did: with the court's own settings (the master, your
  roles' models, the court's roles and access, its time limit), no memory, no
  budget and no quiet hours. Its panel follows the goal, with **Wrap up** and
  **Stop**, and **What the court is doing**, under the list, shows the master
  and its workers while any goal runs, above the **Recent goals** with their
  logs. Only you start one: from the app, `bb agents ask court`, a Telegram
  chat you bind to it, or its schedule. A mail, a feed, a file or another agent
  never reaches it. It answers in the app or on Telegram. A goal the app was
  running when it stopped is not started again: it ends, and says so.
- **A goal on a schedule is a schedule of the Court.** The Jobs form makes
  chat jobs; give the Court a schedule in its Setup instead. A recurring goal
  the court's master files becomes one of the Court's schedules, and a chat
  job it files stays a chat job. Goal jobs made before keep running.
  `bb agents "goal"` still runs a goal with no agent around it.
- **The court runs on your roles.** Agents → Settings had three model pickers,
  for the master, the thinking roles and the minions, beside the roles in
  Settings that they fell back to. The pickers are gone: the master runs on
  **big**, the thinking roles on **thinking**, the minions on **fast**, and a
  role that names no model still leaves that part to the worker's own config.
  Agents → Settings shows what each would run on now. A persistent agent still
  picks its own models on its Setup tab.
- A pick you had made moves to its role when that role named no model yet.
  Where a pick and its role named different models the role stays as it is,
  and the app says so once among its warnings. A copy of your config file from
  before is kept beside the new one either way.
- A worker whose harness is too old to take a run's models is not handed your
  roles and keeps its own. Before, a pick reached such a worker through its
  environment. **Work here** updates the harness. Agents → Settings says when
  a worker keeps its own models: its harness is too old, or cannot be read.
  For a worker over ssh that nobody has asked yet it shows your roles and says
  that the worker has not answered.
- A goal is refused at the start when a role's model that it would be handed
  is not served anywhere. Before, only a model picked on the Agents screen was
  checked, and a role's was found out at the first call. A ticked minion engine
  that nobody serves no longer stops a goal on a worker that is never handed
  the engines.

### Removed
- **The Master tab** on Agents. Its goal, Wrap up and Stop are the Court's;
  the court's live view and the recent goals are on the Agents tab.
- **The older recipes on Deploy** (vLLM on a CUDA GPU, Ollama on Windows), with
  their **Register in litellm**. Deploy serves a model with dgx-serve.
- **The Prometheus fallback** for the Playground's "engine is busy" hint
  (`prometheus_url`). The hint reads your rack monitors.

### Fixed
- The court card on Agents → Settings stopped after the roles, with no Access
  and no Save, when `config.json` held the MCP servers shared with the court
  as an object of their settings, as an older version could write them. They
  are read as names, and the file is brought to a list of names.
- A job one agent's master filed was taken for another agent's job when both
  had the same name, prompt and schedule, so the second was never made.
- While a goal on the Master tab was followed, the Playground did not send:
  the two shared the flag that says a reply is streaming.
- `bb` left an empty folder named after its first word wherever it was run:
  `ask` after `bb ask ...`, `-m` after `bb -m ...`. The terminal tool made it
  when it was only being loaded. It makes its folder when it starts as a
  server, and nowhere else.
- With chats set to run in the tab, a tool call that had to ask first failed
  with an internal error.
- An agent's goal on a worker whose harness predates agents failed with an
  internal error instead of saying that the harness needs updating.
- The app did not start when `config.json` held its version as text, or when
  an older file sat in a folder the app could not write. It starts, and says
  what it could not save.
- A `roles` or `agents` entry in `config.json` that was edited by hand into
  something other than an object made the Agents screen fail with an internal
  error. Such an entry is ignored.
- With a gateway away, the Agents screen waited once for the minions' model
  and once more for every ticked engine it could not find. It waits once.
- A ticked minion engine written with a space around its name passed the
  check before a goal and was then left out of the engines. Both read the
  name the same way.

## 0.9.0 — 2026-11-25

### New
- **Agents that persist.** An agent is a name, a purpose, rules, a budget and
  a memory, kept as a folder on this computer. It wakes on an ask, a schedule,
  a chat, a mail, a feed, a dropped file or a change on the rack, does one run,
  and answers where the ask came from. Agents → **New agent**, or
  `bb agents new ops --purpose "..."`. The court is still there, on the Master
  tab, for a goal with no agent around it.
- **Memory, one fact per file.** An agent writes what is worth keeping with
  `remember(fact, type, source)` and drops it with `forget`; every fact names
  where it came from. The files are yours to read, edit and put under git. A
  nightly tidy merges duplicates and lists what was read from mail or the web.
- **A model router.** A role left on auto gets the live model that fits it
  best each time a run starts. When the model it wants is down, a chat ask
  settles for a smaller one and says so, a scheduled goal waits for a model
  that is loading, an agent that may asks to switch the rack, and anything
  else is kept and tried again. Agents → Models shows what it would pick now
  and why. `bb agents router`.
- **Telegram.** One bot, long polling, no port opened: a chat is bound to one
  agent, the answer comes back in the same chat, and an approval is a Yes and
  a No button there. The token lives in the app's vault. The bot speaks the
  Bot API as it is documented today, waits when Telegram says it is sending
  too fast, and says so on the Channels card when a second program listens
  for the same bot.
- **Mail, feeds, a drop folder, the rack.** A mail from a sender on an agent's
  list, a new item in an RSS or JSON feed, a GitHub notification, a CI run
  that did not pass, a file put in a folder, an engine that went down: each
  can wake an agent. All of them ask out on their own interval. Mail works
  with any mailbox that takes a password over IMAP, always encrypted, and a
  server whose certificate is not trusted is refused. A folder's name may
  have spaces or accents, only what arrived since the last look is asked for,
  and a mailbox the server rebuilt starts again from what is there.
- **Its own computer.** An agent has a home folder on the worker that outlives
  a run, and an egress list: the only domains its court may reach, through one
  proxy on the worker that refuses everything else, your own network included.
  A role's network flag opens that list, never the whole network, and the list
  starts empty: a new agent reaches nothing outside until you list domains
  (`*` is any public site). A role that can reach out never sees the home; it
  gets a downloads folder of its own there. With the browser image on the
  worker the court gets a browser role whose logins last between runs.
- **Ask anyone.** An ask to no agent goes to the concierge, which answers a
  short question itself or hands it to the agent whose purpose fits.
- **@mention in the Playground.** `@ops what served overnight?` is answered by
  that agent, in the chat.
- `bb agents ls | new | show | ask | memory | rules | inbox | rm | router |
  channels`. `bb agents ls` now lists your agents; the court's runs are
  `bb agents runs`.

### Safer
- **Rules outside the model.** Each agent has a policy per class of action:
  reading, writing and commands in its sandbox are allowed; a message to
  another channel, a mail, anything that changes what the rack serves ask
  first; spending is denied. An ask shows where the request came from, in the
  app and in bb, and ten minutes of silence is a no.
- **Mail, pages and files are data.** What arrives from outside reaches an
  agent marked as data from that source, beside your own prompt. A fact it
  remembers from such a run says so, and such a run always asks before
  anything outward.
- **Budgets.** Tokens a day, runs a day, minutes a run and quiet hours, per
  agent. One that reaches a cap stops and says so once.
- **A reply has an end.** One reply of an agent's turn is asked to stop at
  16,384 tokens: its thinking, its answer and any tool call it writes. (A
  model whose recipe says it needs more room to think gets that. An engine
  that refuses a request with the limit in it is asked again without it.)
  Where nobody is watching, in an agent's turn or a job, a reply that was
  all thinking is asked for once more with less thinking, when the model
  has a thinking level to turn down. That is a reply that ran to its limit
  with no answer, and thinking that went round in circles: the same block
  three times or more in a row, to the letter, over a page or more, which
  is stopped while it streams. If the second reply has no answer either, an
  agent's asker and a job's record say why. A small model can otherwise
  think for an hour and say nothing: one did, for ten minutes, until a
  person stopped it. An answer is never judged this way (it may be a
  thousand equal lines that were asked for), and a turn in the Playground
  is never stopped for you. Thinking that repeats itself with a number that
  counts up is not seen as circles; the reply's limit ends it.
- **A note never leaves by mail.** Why an agent waits, or that it stopped for
  the day, is said in the app and in its chat. It is never mailed, least of
  all to an address a mail named, and an answer by mail still asks first.
- **A fetch that reaches anywhere asks first.** In a chat turn, a tool that
  reaches outside this computer runs without asking only for an address on the
  agent's egress list. Any other address makes the call an outward action: it
  asks, naming the address, or is refused when the agent's rule says deny.
  "Always" on such a request puts the addresses it names on the agent's list,
  unless the run began with a mail, a feed or a file. An address on your own
  network cannot be listed, so it asks each time.
- **A tool that says nothing of itself counts as outward.** MCP reads a
  missing hint as "may reach outside", and so does an agent's rule now: such
  a tool asks under the outward rule, and never runs unasked in a run that
  began with a mail, a feed or a file. The app's own jobs server, which files
  and runs jobs as you, is never an agent's, and neither it nor the app's
  terminal is handed to an agent's court.
- **What nobody vouches for stays marked.** A run woken by a mail, a feed or
  a file keeps that mark on what it starts. "Always" on a request does not
  cover it: a message off the asking chat still asks. An answer from another
  agent comes back no more trusted than the ask was. A job it files starts
  switched off, with the reason on the Jobs screen and a note where the agent
  reports, so content that arrived from outside cannot become the agent's
  own schedule.
- **A message goes where the call said.** An agent that names a channel it
  does not have is told so. The message is not sent to its first channel
  instead, and nobody is asked about it.
- **An agent runs the tools it was given, and no other.** A model can name a
  tool it was never shown, and text it read can supply the name. A turn that
  was given a list of tools now runs those only.
- **Its rules hold in a goal as in a turn.** What the court's master does
  itself (keep a fact, ask another agent, file a job) goes through the
  agent's rules and the guard. An agent whose rules do not let it run
  commands and write files alone answers in one turn, since the court's
  workers do both without asking. An agent's goal gets the folders and MCP
  servers the agent was given, not the ones set for your own goals. At most
  five requests of one goal wait for you at a time, and they end with the goal.
- **Nothing a model writes can pass for the harness.** The harness signs
  every line it sends the app with a key made up for that run. A line that
  only looks like one, in an answer, a quoted page or a file's name, is text.
  A worker whose harness predates this cannot be given an agent's network
  list either, so an agent answers in one turn there until it is updated. A
  harness that takes the key and signs nothing (a copy updated in part) makes
  the goal fail and say so, not end as if it had gone well.
- **The address a tool will reach is the one that is checked.** A value
  counts as an address on the agent's list only when the whole value is one
  plainly written address: its scheme, its host, a path. Then what follows
  the last @ is the host. An address inside other text (a sentence, a page,
  code) is not read out of it, and one that two programs could read as two
  hosts is not guessed at: the call asks. So does a name in another script
  that an older program would map onto an ASCII one. Names such as
  `printer.local` are never public. In the sandbox, a host name with a
  hidden end no longer slips past the list.
- **A link in a watched folder or in an agent's home is not followed.** A
  link is not a file someone put there, and a link left in a home by one run
  is not mounted by the next.
- **What a request shows is what is sent.** An answer by mail leaves exactly
  as the request showed it, and a request cut short in the chat says how
  much more there is. A command is shown with everything else its call
  names, such as the host it runs on, and a fact with the name it is kept
  under.
- **Names from outside stay inside the data.** A file's name is told inside
  the block that marks its content as data. A sender's own words in front of
  the @ and a closing tag inside the content cannot step out of it, and a
  name the rack monitor sends ends at its first space.
- **Rules as they are now.** A rule changed while an agent works holds from
  its next action, for the app's tools as for its own, and "Always" on a
  request keeps what you changed while it waited. A rule by tool name is a
  pattern and the last line that matches wins, as in Settings, so "Always"
  wins over a pattern set before it. The rack's "only when nothing else
  runs" holds for a rule by name too.
- **A kept mail password goes only where it was typed for.** Another server,
  a first SMTP host, another port or a connection without TLS asks for the
  password again.
- **A hook for ByteBunker Guard.** Every tool call an agent makes and every
  reply it sends passes one function first. It allows everything until the
  guard is installed.

### Better
- **An agent's conversation is not read again on every message.** The date
  and time ride on each ask, and what an agent is told about itself no
  longer changes from one ask to the next, so an engine can keep what it has
  read. How much that saves is the engine's to say: GLM on the Sparks keeps
  a conversation in steps of 9,216 tokens, so a 24,000-token thread went
  from 15 s before the first word to 4, and a thread shorter than one step
  is read whole as before.
- **A turn that says nothing is a failure you hear about.** No text, only
  thinking, a tool loop that was stopped: the asker is told. An answer cut
  at the model's limit says so.
- **A llama.cpp engine says its own window.** The window a llama.cpp server
  was started with is read from its model list, as vLLM's is. Its refusal of
  a prompt that does not fit is understood as vLLM's is: the turn says the
  context is full, and the window is remembered for next time.
- **A second refusal is told in the server's words.** When a server refuses
  a request, is asked again without the extras it does not know, and refuses
  that too, the turn now says what the server said the second time. It used
  to say "HTTP Error 400: Bad Request".
- **A job that says nothing has failed.** A job whose last reply ran to its
  limit, or had been asked for a second time, and wrote nothing is recorded
  as failed, with the reason. It used to be recorded as done, with an empty
  result. A job whose tools did the work and whose last reply is empty is
  done, as before.
- **An answer Telegram did not take is sent again,** after one minute, then
  five, then fifteen, then twice an hour apart: the text as it was sent, a
  failure's own words included, and of a long answer only the parts that did
  not arrive. A very long answer is one message: the file, with its first
  lines as the caption. A chat that is slow to take it holds up nobody
  else's ask.
- **Your own ask goes first.** Then the rack, then the agent's schedule, then
  another agent, then what arrived from outside. A busy feed does not hold
  back the morning report.
- **A goal waits for a free slot** instead of failing, also when a goal of
  your own holds one.
- **A turn nobody waits for waits for a model that is loading,** and settles
  for a smaller one only when the big one is not coming.
- **A node that goes dark is reported,** also when its monitor went with it.
  Taking a monitor out of the app is not an outage, and a node that stays
  missing for a week is forgotten. An engine that goes down is brought back
  on the recipe that node was serving. A node keeps its own name in what the
  agent is told, underscores and spaces included.
- **Every item of a busy feed arrives,** ten a look, oldest first.
- **A drop folder with a long path wakes for every file.** What tells a wake
  from a repeat was cut at 200 characters, so the second file in a deep
  folder, or the second item of a feed with long addresses, was taken for the
  first again and woke nobody.
- **A mail that cannot be read is skipped,** and the ones after it arrive.
  One that was read and could not be handed to its agent is tried at the next
  looks, not lost.
- **An agent file edited by hand cannot keep the app from starting.**
- **A request on the phone reads as a sentence.** "Ops wants to remember",
  then the fact and its source. An agent's own actions showed their
  arguments as JSON.
- **The rack report knows one engine can span two nodes.** What an agent
  reads about the rack says since when a recipe has served and which nodes
  serve it together. The second node of a pair read as "serving nothing".
- **The router's card takes vision and thinking from what is served.** A
  model served with a reasoning parser counts as one that thinks, and the
  card on the Agents screen is read as fresh as a run's.
- **Two goals at once.** A goal's state on the worker is keyed by its run, so
  the one-goal lock is gone: two run side by side by default, and several
  agents at once.
- **Stop is immediate while a model is still reading the prompt.** A turn
  that had not received its first byte could not be stopped until it did.
- **Run now on a job that wakes an agent** does what the schedule would, the
  report on the agent's channel included.
- **Nothing waiting is lost to tidying.** An agent's inbox keeps every wake
  that has not ended, however many came after it. Finished runs are let go
  even while an older run is still going.
- **Nothing is kept for every wake.** The size the engine reported for a
  session's last prompt is remembered for the 256 newest sessions. It was
  kept for every wake an agent ever ran, a little memory each, for ever.
- **The audit log speaks plainly about agents.** A line reads "Made an
  agent", "Agent run, from telegram" or "Agent action: send_message, allowed
  once", and names the agent or the chat it is about. These lines showed
  the action's internal name, and a new agent's line did not say which.
- **A wake's instruction has room.** In an agent's Setup, what a wake should
  do has a line of its own under its schedule. It sat in a box too narrow
  to read. In the list, a schedule or a path moves to the next line whole.
- **A flood has a bound.** Past 200 waiting wakes, what a feed, a mailbox, a
  folder or the rack sends an agent is not kept until its inbox clears, and
  the inbox says so once. Your own asks are always taken.
- **An ask that waited for a model runs when one is back,** within seconds,
  not when its wait would have run out. An agent's next wake starts as the
  run before it ends, not up to two seconds later.
- **Names that travel.** An agent or a fact cannot take a name Windows keeps
  for a device (con, nul, aux and the like), so a data folder moves between a
  Mac, Linux and Windows.
- **Checked beyond the unit tests.** `tests/soak.py` runs three agents on
  their schedules and channels and passes when the console's memory, threads
  and open files stay flat and no secret is in what it wrote or said.
  `tests/real/` puts the mail channel in front of Dovecot and Postfix over
  TLS. CI runs both, and the suite on Linux.

### Fixed
- A request whose body had a field named target, ok or who lost its line in
  the audit log.
- `bb ask` no longer waits for ever when it is started with a socket as its
  standard input that never closes, as some schedulers and tools do. A pipe or
  a file is still read to its end.
- A worker's harness updated by hand is noticed within the hour, and at once
  by Test and Work here. Until now what it could do was asked once and kept.
- The first goal on a harness set up by hand no longer fails on the
  placeholder models in the worker's own config.
- A master on an engine with no reasoning parser no longer delivers its
  reasoning as part of the answer.

## 0.8.1 — 2026-11-02

### Better
- **A model that is loading shows as loading.** While a rack loads a model, the
  picker and the Models screen show it greyed out with the time so far ("loading,
  6 min so far"), and it becomes selectable by itself once it answers. One that
  could not start says so, and why. A big model takes minutes, and until now
  that looked the same as a broken connection. `bb models` says the same. This
  needs dgx-serve from 2026-11-02 or newer.

## 0.8.0 — 2026-10-21

### Safer
- **Only this app and bb reach its API.** Other accounts on the same
  computer could call ByteBunker on 127.0.0.1; now every API request needs
  the server's own token. The app's window and `bb` carry it by themselves. A
  browser tab gets it from a one-time link (two minutes, once): `bb open`.
  A tab left open across a restart asks for a new link instead of failing
  quietly. Commands a model runs in a chat never see the token.
- **Deploy refuses a rack's worker even when its head is not paired.**
  Find machines now reads what each machine serves: a head names its recipe
  ("serving glm53-flash-keys now"), and a worker, which runs its share of a
  model served from another machine, has no Deploy button. Deploying on a
  machine that serves something names what will stop.
- **Agents do not start on models nobody serves, even the worker's own.**
  A role left blank here, or a worker whose harness is too old to take the
  models picked here, falls back to the worker's config.yaml: those models are
  checked too, and a goal that would fail at its first call says so and how to
  fix it.

### Changed
- **Chats run on the server by default.** A turn keeps going when the tab
  closes, and the app and bb follow each other's turns live. Settings →
  Chats turns it off.
- **Settings in tabs**: General, Models & chats, Sandbox, Command line.
- **Gateways**: Add a gateway and Find engines open from two buttons.

### New
- **What a machine needs, installed from Deploy.** Find machines says what
  is missing (python3, git and curl; Docker on Linux; Apple's command line
  tools on a Mac), and **Install in a terminal** opens a terminal with the one
  line that installs it, where it can ask for your password. Deploy waits
  until it is there. Terminals open on macOS, Linux and Windows now, for the
  agents' installs too.
- **`bb open`**: the app in your browser, with a one-time link.

### Fixed
- Find machines never saw python3 (a probe key with a digit was dropped).

### Also in this release (from 0.7.3, which was not published)
- **Private skill + tool bundles from your own GitHub.** Add a plugin from a
  git URL, then **Sync from GitHub** on its card pulls new skills and MCP
  servers in place — it shows the remote and how many commits it is behind. In
  bb: `bb plugins add|sync|enable|disable|remove`. Enabling or syncing a bundle
  also copies its skills to the agent worker, so the court can attach them on
  the next run.
- **Connect a git host for private repos.** A private repo now opens a short
  *Connect* step — paste a read-only access token (any host: GitHub, GitLab,
  self-hosted) and it installs; SSH `git@` keeps working with no token. The
  token lives in a new owner-only `secrets.json`, never in `config.json`, logs
  or the audit trail, and reaches git through an env-fed helper, never the
  saved URL. A **Connected** line shows linked hosts; `bb git connect|ls|
  disconnect` mirrors it. A one-click "Connect with GitHub" sign-in is next.
- **Burp Suite in the tools catalog.** One-click add for Burp's MCP Server
  extension (HTTP/1.1 and HTTP/2 requests, Repeater, Intruder, proxy history,
  scanner issues, Collaborator), through a built-in stdio bridge. Share it
  under Access to let agents use it too, with their sandboxes still offline.

## 0.7.2 — 2026-10-13

### New
- **The answer, on top of the Agents screen.** What you asked, the master's
  answer from its workers' results (tables and links shown properly, a Copy
  button), how long it took, or how it ended without one.
- **Thinking, per role**, in Agents > Settings: how hard the master thinks
  while it plans and spawns (quick by default), and while it answers; the
  thinking roles; the minions.

### Faster
- **A simple question is three steps**: plan and spawn, one wait that brings
  back every worker's answer, the answer. Measured on GLM: 49 s, three rounds
  (before: 83 s to the first spawn, then four or more rounds).
- **The master plans with a quick think** and thinks fully once results come
  back.
- **No second check of an answer already checked** by the worker's own judge;
  the queen's review only for a deep, multi-source report.
- **A web task asked of a minion goes to an internet agent** instead of being
  refused.

## 0.7.1 — 2026-10-13

### Fixed
- **A goal does not start with a model nobody serves.** Each role's model (the
  master, the thinking roles, the minions, the minion engines) is checked
  first; a missing one stops the goal at once and says which and where to fix
  it, instead of every minion failing with "HTTP 404". Agents > Settings marks
  such a model "not served anywhere".
- **A model nobody serves is never sent to the first engine** by default.
- **The master stops spawning when its workers cannot reach their model**: two
  in a row and it is told it is the setup, not the task.

### New
- **The agents know today's date**, so "latest" means latest.
- **Minions with network can search the web** (no key needed), instead of
  guessing addresses.

## 0.7.0 — 2026-10-13

### New
- **Minions spread over several machines.** Agents → Settings → More engines
  for the minions: tick every model on your other machines (or the same model
  on a second one) and how many each runs at once. Each minion goes to the
  engine with the most free room and stays there; when an engine stops
  answering, its minions' calls move to another within about 20 seconds and
  they carry on. The master is told how many minions can run at once. Each
  minion shows the engine it ran on.

### Fixed
- **A goal never ends silently.** If the master fails, the goal ends with the
  reason; its answer is always kept; a goal without an answer says why.
- **A goal on this computer stops with the app** (quitting or an update's
  restart), instead of running on and losing its answer.
- **Minions keep time for their answer to be checked**: on a slow model a
  retry no longer comes back unchecked.

## 0.6.3 — 2026-10-13

### New
- **Audit log** (sidebar → App → Audit log, and `bb audit`): every change
  made in ByteBunker, who made it (the app, `bb`, a job) and whether it
  worked. Settings, a chat's access, every terminal command that ran outside
  the sandbox (and every one you refused), tool approvals, MCP servers,
  gateways, machines, deploys, agents goals, deletions and exports. Filter,
  search, click a line for everything it recorded. **Verify** shows whether
  any line was changed, removed or moved since it was written; **Export**
  saves a copy to Downloads. Keys and passwords are never written to it.
- **Stop serving** on the Models screen, beside each model a machine of
  yours serves.

### Fixed
- **Agents on this computer start.** A goal run on the Mac the app runs on
  stopped at once with "missing required key 'llm.base_url'": the agents
  read the app's own settings file in place of theirs.
- **Agents on this computer reach the models it serves.** A model served on
  this machine (127.0.0.1) was left out of a run's models, as it must be for
  a separate worker, so every helper's call was refused.
- The Agents help page no longer says a Mac needs podman: it uses Seatbelt.

## 0.6.2 — 2026-10-13

### New
- **Every terminal command a chat runs is sandboxed.** Next to Terminal in
  the Playground: 🟢 **Local** (every new chat: the project's folder, your
  installed tools, never your keys or the rest of your home folder, no
  network), 🟡 **Web** (the same, with network) or 🔴 **Full access** (no
  sandbox, this chat only, with a red bar). Change it any time; the next
  command uses it. A command that needs more asks: **Allow once**, **Allow
  every time in this chat** or **Don't allow**. bb takes `--web` and
  `--full-access`.
- **Sessions show a dot** for the most each chat ever had: green, amber, red.
- **Agents on a Mac with nothing to install**: Seatbelt, macOS's own
  sandbox. **Work here** installs what a machine is missing, and a line that
  needs your password opens in a terminal.
- **Wrap up**: the master answers now with what it has (Stop gives no
  answer). While it works, a progress line: round, minutes, workers done.
- **A quicker Sultan**: it plans first and spawns only the workers the plan
  needs, sees its time budget and wraps up by itself at 70%, and waits for
  workers without spending model rounds. Goals get an hour by default.
- **Windows**: Settings → Command sandbox → **Enable WSL2**, a restart, then
  **Finish setup**, and commands run sandboxed in WSL2. Until then each one
  asks.
- **Six Mac recipes**: gpt-oss-120b (128 GB), and for 48–64 GB Macs
  qwen3.6-35b-a3b, nemotron-3.5-lightning, glm-4.7-flash, gemma-4-31b and
  gemma-4-26b-a4b.

### Fixed
- **Check for updates works again.** The app looked for trusted certificates
  where the build machine keeps them, so it could not reach GitHub (0.6.0
  included: download this version once by hand, and updates work from here on).
- **A machine you deploy on shows on Cluster.** Deploying (and `rack up` itself)
  starts the machine's monitor and adds it: GPU, memory and what its engine
  served. Usage says it counts what went through ByteBunker.
- Work here's result stays on screen; it used to vanish with its error.
- The master's badge said "deciding" forever; it now says so only while a
  goal runs.
- "Agents are off" takes you to where you set them up.
- How agents run opens bytebunkerlabs.ai instead of a page inside the app.

The sandbox for agents, Wrap up and the quicker Sultan need the newer agents
harness: **Update** on your worker under Agents → Settings. Deploying starts
the monitor with dgx-serve from 2026-10-13.

## 0.6.0 — 2026-10-12

### New
- **Agents that read your data, and keep it home.** On Agents → Settings →
  the court, **Access** takes folders on the worker and the MCP servers you
  share with agents. Each role ticks what it reads: folders, read-only, at
  `/data/<name>`; MCP tools through a broker on the worker that allows only
  what you granted, read-only tools unless you allow changes, answers
  repeated calls once per run, and logs every call. The servers' keys never
  enter a sandbox.
- **A role holding data never has network.** The app refuses a court that
  gives one role both, and so does the harness.
- **The khazin**, keeper of the treasury: a role for data work, listed once
  it has access. Big jobs go in chunks to several at once; a khazin can
  script many tool calls in one step and keeps a progress file another can
  continue from.
- **A lighter sandbox.** On Linux and WSL2, each agent runs in bubblewrap:
  no image to build, ready in about a tenth of a second, with memory, CPU and
  process limits. **Work here** picks it where it works, podman or docker
  elsewhere.
- **Max tokens: Auto**, the new default, lets the model use what its window
  has left; or pin a number up to 1M, cut to what fits each time.
  Auto-compress follows the model's real window.
- **Install and restart.** The sidebar shows your version; click it to
  check. When a newer one is out it lights up, and one click downloads,
  checks, installs and restarts ByteBunker.
- **Rename a chat** on Sessions: the pencil, or double-click its name.
- `bb ask --max-tokens N|auto`.

### Changed
- The Playground's side panel stays open in any app window and remembers
  whether you closed it.
- Token counts read 8k, 128k, 1M.

Agents' data access and the bubblewrap sandbox need the newer agents
harness on the worker: **Work here** on the Agent plane brings it.

## 0.5.0 — 2026-10-12

### New
- **Deploy replaces Recipes.** Serve a model on this computer or on any
  machine you add. With nothing set up, Deploy opens on this computer and
  offers to install dgx-serve here; on another machine it installs over your
  own ssh, then pairs. Each recipe says whether it fits the machine.
- **Ask for a recipe.** Name a model, and your mail app opens a request to
  support@bytebunkerlabs.ai with the machine's details filled in.
- **Machines.** Find every computer your ssh reaches, on a button press:
  what it is, its GPU and memory, the recipes that suit it, and one-click
  deploy. A worker of a paired rack says so and is deployed through its head.
- **Choose where agents work.** Agents → Settings lists every machine found;
  **Work here** checks it, sends the agents, builds their sandbox and tests it.
  A Mac works too, inside podman's VM. With one machine, Agents says to use the
  Playground, Projects or bb instead.
- **Agents has two tabs.** Master shows the master agent, its runs and its
  workers; Settings holds everything you set up once.
- **The court is yours.** Name every role in your own words, turn roles off,
  add your own, and set limits; it travels with each run. Help has a page on
  the court, with names from a royal court to borrow.
- **Cmd-K (Ctrl-K).** Jump to any screen, guide or action by typing.
- **A tidier app.** Models, Deploy and Gateways share one sidebar entry, and
  MCP servers, Skills and Plugins another. Sampling and output controls fold
  under Advanced. Remove buttons look the same everywhere.
- **Help links to ByteBunker Labs**: the website, docs, blog and support.

### Fixed
- The app's ssh to a rack never rides a shared connection (a shared one could
  answer "rack: command not found").
- The real ByteBunker mark in the sidebar and as the page icon.
- "1 model", not "1 models"; the sidebar's bars say GPU, with memory on hover.

Needs dgx-serve from 2026-10-12 on machines you deploy to.

## 0.4.2 — 2026-10-10

### New
- **Add a rack.** On Recipes, give a machine that serves with dgx-serve as you
  reach it with ssh (`you@host`). ByteBunker asks it once with your own ssh;
  dgx-serve there adds this app's own key, allowed to run `rack` and nothing
  else, and says where its engine and monitor are. ByteBunker finds the
  address that answers from here and adds what you tick: the engine as a
  gateway (with its key), the monitor on Cluster (with its token). Nothing is
  copied by hand. If your ssh wants a password, it shows the one command to
  run on the machine.
- **More than one rack.** The rack card drives whichever you pick; Remove
  forgets one and takes this app's key back from it.
- **bb pair, bb racks, bb deploy.** `bb pair you@host` adds a rack from a
  terminal; `bb deploy ls | status | up | down | logs` drives one. `up` and
  `down` ask first, and in a script go ahead only with `--yes`.
- **A rack on the setup checklist**, and the network check asks your first
  rack (it ran an old checkout's rack net).

### Fixed
- **A deploy's stream ends when it does.** Streams from the server stayed
  open 15 seconds after a run finished.

Needs dgx-serve with `rack pair` (from 2026-10-10) on the machine you pair.

## 0.4.1 — 2026-10-10

### New
- **Projects.** Related work in one place: a project has a folder, instructions
  every chat in it follows, and a default profile. Pick one next to the model
  in the Playground; its chats, from the app and from bb, are kept together,
  and Sessions can show one project's chats. Its folder is made when it is not
  there.
- **bb joins the project of the folder it runs in.** `bb -P name` picks one
  from anywhere, and `bb projects` lists them, marking the one you are in.
- **Open in terminal.** Terminal in the Playground continues the chat in bb, in
  a terminal window in the project's folder, where the model can work on your
  files with your tools; bb starts by showing the chat's last question and
  answer. A project's card opens a new chat there.
- **Workflows can belong to a project** and follow its instructions.

### Fixed
- **A chat open in the app shows what bb added to it** in a terminal, instead
  of saving over it with the next turn sent from the app.
- **Options with no command in front work:** `bb -m model` and `bb -P name`
  start a chat, as `bb` alone does, instead of a usage error.

## 0.4.0 — 2026-10-10

### New
- **Update from the app.** Settings → Updates asks GitHub for a newer version
  only when you press the button, shows what it brings, and with one click
  downloads it, checks it against the checksum its release publishes, and
  restarts into it. The version you had is kept, and when anything goes wrong
  before the switch, the app you have stays exactly as it was.
- **What's new.** This list, in the app: under Settings, and right after an
  update.
- **Check when ByteBunker starts**, if you want it. It is off unless you turn
  it on: the app does not phone home on its own.

### Fixed
- **A tool server that will not start says why**, in its own words (for
  example "None of the specified directories are accessible") instead of
  "server closed its stdout".
- **Folders are made for you.** A Filesystem server's folder, the terminal's
  working folder and a SQLite database's folder are created when they are
  missing. A Git server still needs a real repository, and says so before
  anything starts.
- **One terminal.** Adding Terminal from the catalog turns the built-in one on,
  or moves its folder, instead of adding a second copy; a terminal that is off
  says what it is.
- **Restart on a tool server restarts it.** It did nothing before.
- **Catalog defaults fit your machine:** your own time zone, and no folders
  from somebody else's computer.

## 0.3.1 — 2026-10-10

### Fixed
- **Recipes works with rack 1.0:** each recipe's model and platforms, the one
  serving now, and Read recipe opens the real file, wherever your own recipes
  live.
- **rack's output reads as plain text** in the app (status, logs, deploys),
  without terminal colour codes.
- **A model behind a gateway route of another name** is marked as the one
  serving, and its context, tools and vision come from the rack.

## 0.3.0 — 2026-10-06

### New
- **bb: ByteBunker in a terminal.** Chat, one-off questions with piped input,
  sessions, agents, jobs, runs, workflows, profiles and a doctor, on the same
  server as the app. Its own tools work in the folder you run it in and ask
  before changing anything.
- **Work that outlives the window.** Chats, agent goals, deploys, installs and
  jobs run on the server: close the app and they go on; open it again and they
  are still there.
- **Workflows and profiles.** A named prompt with blanks to fill, run from the
  app, bb or a job; a profile sets the model, effort, tools and approvals.
- **Approvals.** A tool that may change something asks first, in the app or in
  the terminal.
- **Help in the app.** A guide for every screen behind its "?", and a checklist
  of what is set up and what is missing.
- **Roles.** Say "fast" or "big" instead of a model name; jobs, workflows and
  agents follow whatever the role points at.
- **Model facts from the rack.** The context window, tools, vision and thinking
  switch come from what dgx-serve says it serves.

### Changed
- **Sessions are one file each.** The old single file is migrated once, and the
  original is kept.
- **config.json is versioned** and migrated once; edits you make while the app
  runs are kept.
- **Nothing is loaded from the internet:** the fonts come with the app.

## 0.2.0 — 2026-10-05

### New
- **One Cluster screen** for every node and engine, fed by rack monitors: GPU,
  memory, engines, throughput, and decode-step latency, with the tokens per step
  that speculative decoding gets.

### Fixed
- **An agents worker that cannot be reached** shows as unreachable, not idle.
- **Headless mode stops cleanly** when the system stops it.

## 0.1.0 — 2026-10-03

### New
- **The desktop app** for macOS and Windows: the console in its own window, your
  data in one folder, one copy running at a time, and engines found on this
  computer, your tailnet or, if you allow it, your local network.
- **Several gateways at once:** models from every engine or router in one list,
  each request sent to the one that serves its model.
- **The MCP screen:** tool servers with their tools, environment, restart and
  remove, and a catalog of local servers to add in one click.
- **Jobs:** chats or agent goals on a schedule, with their run history.
- **The Playground:** attachments (images for models that see), and tool
  activity folded above the answer.
- **Settings:** your data folder, your name, rates, an update check and an
  export.
