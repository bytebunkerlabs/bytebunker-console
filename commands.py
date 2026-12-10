"""Every command ByteBunker has, in one table: the CLI's subcommands, the
chat's slash commands and the HTTP routes behind them. bb reads it for its
help and its dispatch, the chat (bb's REPL, and the Playground) for its
slash commands, and a test checks that each entry has its handler and its
route, so the faces cannot drift apart.

    cli      the bb subcommand ("ask", "sessions ls"), or None
    slash    the chat command ("/model"), or None
    args     how it is called, for help
    route    the HTTP route it uses ("GET /api/models"), or None
    help     one line
"""

COMMANDS = [
    # chat
    {"cli": "ask", "slash": None, "args": "TEXT [-m MODEL] [-e EFFORT] [-p PROFILE] [-P PROJECT] [--json]",
     "route": "POST /api/sessions/<id>/turns", "help": "one question, answered here; piped input is attached"},
    {"cli": "chat", "slash": None, "args": "[SESSION] [-P PROJECT]", "route": "POST /api/sessions/<id>/turns",
     "help": "chat in this terminal (also: bb with no arguments)"},
    {"cli": None, "slash": "/model", "args": "[MODEL]", "route": "GET /api/models",
     "help": "show the model, or switch to another"},
    {"cli": None, "slash": "/effort", "args": "[off|low|medium|high|max|default]", "route": None,
     "help": "how hard the model thinks, for the models that offer it"},
    {"cli": None, "slash": "/profile", "args": "[NAME]", "route": "GET /api/profiles",
     "help": "show the profile, or switch to another"},
    {"cli": None, "slash": "/tools", "args": "[on|off]", "route": "GET /api/tools",
     "help": "list the tools the model can use, or turn them on or off"},
    {"cli": None, "slash": "/skills", "args": "[NAME ...]", "route": "GET /api/skills",
     "help": "list skills, or attach these to the chat"},
    {"cli": None, "slash": "/attach", "args": "FILE ...", "route": "POST /api/upload",
     "help": "attach files to the next message"},
    {"cli": None, "slash": "/compress", "args": "", "route": "POST /api/sessions/<id>/compress",
     "help": "fold older turns into a summary"},
    {"cli": None, "slash": "/new", "args": "", "route": None, "help": "start a new session"},
    {"cli": None, "slash": "/open", "args": "SESSION", "route": "GET /api/sessions", "help": "continue a session"},
    {"cli": None, "slash": "/help", "args": "", "route": None, "help": "these commands"},
    {"cli": None, "slash": "/quit", "args": "", "route": None, "help": "leave (Ctrl-D does too)"},
    # sessions
    {"cli": "sessions ls", "slash": "/sessions", "args": "[-n N]", "route": "GET /api/sessions",
     "help": "recent sessions, from the app and from bb"},
    {"cli": "sessions show", "slash": None, "args": "SESSION", "route": "GET /api/sessions",
     "help": "a session's messages"},
    # models and servers
    {"cli": "models", "slash": "/models", "args": "", "route": "GET /api/models",
     "help": "models every gateway serves"},
    {"cli": "gateways", "slash": None, "args": "", "route": "GET /api/gateways",
     "help": "the model servers this app talks to"},
    {"cli": "monitors", "slash": None, "args": "", "route": "GET /api/monitors",
     "help": "rack monitors"},
    {"cli": "cluster", "slash": None, "args": "", "route": "GET /api/cluster",
     "help": "every node and engine the monitors see"},
    {"cli": "usage", "slash": "/usage", "args": "[--json]", "route": "GET /api/usage",
     "help": "tokens and throughput, 14 days"},
    {"cli": "evals", "slash": None, "args": "[ls|sets|run|show|compare] [SET|RUN] [-m MODEL] [-n N] [-c N] [--temp T] [--json]",
     "route": "GET /api/evals", "help": "test sets and benchmark runs: list, run, or compare"},
    {"cli": "traces", "slash": None, "args": "[-n N] [--errors] [--slow] [-k llm|tool] [-m MODEL] [-s SESSION] [-q TEXT] [--json]",
     "route": "GET /api/traces/spans", "help": "model calls and tool spans from the trace log"},
    {"cli": "health", "slash": None, "args": "[-w SECONDS] [--alerts] [--json]", "route": "GET /api/health",
     "help": "engine and machine health and active alerts"},
    {"cli": "audit", "slash": None, "args": "[ls|verify] [-c CATEGORY] [-q TEXT] [-n N] [--json]", "route": "GET /api/audit",
     "help": "who changed what, and when; verify checks nothing was altered"},
    {"cli": "skills", "slash": None, "args": "", "route": "GET /api/skills", "help": "skills"},
    {"cli": "mcp", "slash": None, "args": "", "route": "GET /api/tools", "help": "MCP servers and their tools"},
    # workflows: a named prompt with {{params}}, run from the app, bb or a job
    {"cli": "run", "slash": None, "args": "WORKFLOW [-p KEY=VALUE ...] [--yes]", "route": "POST /api/workflows/<id>/run",
     "help": "run a workflow and follow it"},
    {"cli": "workflows", "slash": "/workflows", "args": "", "route": "GET /api/workflows",
     "help": "the workflows, with what each one asks for"},
    {"cli": "profiles", "slash": None, "args": "", "route": "GET /api/profiles", "help": "the profiles"},
    {"cli": "projects", "slash": None, "args": "", "route": "GET /api/projects",
     "help": "the projects; bb joins the one whose folder it runs in (or -P NAME)"},
    # racks: machines serving with dgx-serve, paired over ssh
    {"cli": "racks", "slash": None, "args": "", "route": "GET /api/racks", "help": "the racks this app drives"},
    {"cli": "pair", "slash": None, "args": "USER@HOST [--no-gateway] [--no-monitor]", "route": "POST /api/racks",
     "help": "add a rack: pair with it over ssh; its engine and monitor come too"},
    {"cli": "deploy ls", "slash": None, "args": "[-r RACK]", "route": "GET /api/rack",
     "help": "a rack's recipes, and what it serves"},
    {"cli": "deploy up", "slash": None, "args": "RECIPE [-r RACK] [--yes]", "route": "POST /api/rack",
     "help": "serve a recipe on a rack (whatever it serves stops)"},
    {"cli": "deploy down", "slash": None, "args": "[-r RACK] [--yes]", "route": "POST /api/rack",
     "help": "stop serving on every node of a rack"},
    {"cli": "deploy status", "slash": None, "args": "[-r RACK]", "route": "POST /api/rack", "help": "rack status"},
    {"cli": "deploy logs", "slash": None, "args": "[-r RACK]", "route": "POST /api/rack", "help": "the engine's log"},
    {"cli": "deploy install", "slash": None, "args": "[-r USER@HOST]", "route": "POST /api/racks",
     "help": "install dgx-serve (here, or over ssh and pair)"},
    {"cli": "deploy update", "slash": None, "args": "[-r RACK] [--yes] [--again]", "route": "POST /api/racks",
     "help": "update dgx-serve to the copy this app carries"},
    # work that runs on its own
    {"cli": "agents", "slash": None, "args": "GOAL [--detach]", "route": "POST /api/agents",
     "help": "give the court a goal and follow it"},
    {"cli": "agents ls", "slash": None, "args": "", "route": "GET /api/agents/list",
     "help": "your agents: what each is for, what it is doing"},
    {"cli": "agents new", "slash": None, "args": 'ID --purpose "..." [--name N] [--cron "0 7 * * 1-5" --prompt "..."]',
     "route": "POST /api/agents/agent", "help": "make an agent"},
    {"cli": "agents show", "slash": None, "args": "AGENT [--json]", "route": "GET /api/agents/agent",
     "help": "one agent: its models, rules, budget, wakes and last runs"},
    {"cli": "agents ask", "slash": None, "args": '[AGENT] "TEXT" [--goal|--chat] [--detach]', "route": "POST /api/agents/agent",
     "help": "ask an agent and read its answer here; no agent named: the concierge"},
    {"cli": "agents memory", "slash": None, "args": 'AGENT [add "FACT" | forget NAME | tidy]', "route": "POST /api/agents/agent",
     "help": "what an agent remembers: list, add, forget, tidy"},
    {"cli": "agents rules", "slash": None, "args": "AGENT [CLASS=allow|ask|deny ...] [egress=+DOMAIN] [runs_day=N]",
     "route": "POST /api/agents/agent", "help": "what an agent may do alone, its budget and quiet hours"},
    {"cli": "agents inbox", "slash": None, "args": "AGENT [-n N]", "route": "GET /api/agents/agent",
     "help": "what woke an agent, and what became of each wake"},
    {"cli": "agents rm", "slash": None, "args": "AGENT [--yes]", "route": "POST /api/agents/agent",
     "help": "remove an agent (its folder is kept in .trash)"},
    {"cli": "agents router", "slash": None, "args": "", "route": "GET /api/agents/router",
     "help": "the models' cards, what is live, what auto picks now"},
    {"cli": "agents channels", "slash": None, "args": "", "route": "GET /api/channels",
     "help": "Telegram, mail and what your agents watch"},
    {"cli": "agents runs", "slash": None, "args": "", "route": "GET /api/runs", "help": "the court's runs"},
    {"cli": "agents stop", "slash": None, "args": "[RUN]", "route": "POST /api/runs/<id>/cancel",
     "help": "stop the goal that is running"},
    {"cli": "jobs ls", "slash": None, "args": "", "route": "GET /api/jobs", "help": "scheduled jobs"},
    {"cli": "jobs run", "slash": None, "args": "JOB", "route": "POST /api/jobs", "help": "run a job now and follow it"},
    {"cli": "runs ls", "slash": None, "args": "[-k KIND]", "route": "GET /api/runs",
     "help": "everything that ran or is running"},
    {"cli": "runs watch", "slash": None, "args": "RUN", "route": "GET /api/runs/<id>/events",
     "help": "follow a run from its start"},
    {"cli": "runs stop", "slash": None, "args": "RUN", "route": "POST /api/runs/<id>/cancel", "help": "stop a run"},
    # the server
    {"cli": "doctor", "slash": None, "args": "", "route": "GET /api/hello",
     "help": "is everything reachable, and what to do if not"},
    {"cli": "serve", "slash": None, "args": "", "route": None, "help": "run the server in this terminal"},
    {"cli": "open", "slash": None, "args": "[--print]", "route": "POST /api/handoff",
     "help": "open the app in your browser with a one-time link"},
    {"cli": "update", "slash": None, "args": "[--check|--apply] [--yes] [--json]", "route": "GET /api/update/check",
     "help": "check for a newer ByteBunker release, or apply an update"},
    {"cli": "completion", "slash": None, "args": "[bash|zsh|fish]", "route": None,
     "help": "print shell tab-completion script for bash, zsh, or fish"},
]


def cli_commands():
    return [c for c in COMMANDS if c["cli"]]


def slash_commands():
    return [c for c in COMMANDS if c["slash"]]


def routes():
    return sorted(set(c["route"] for c in COMMANDS if c["route"]))
