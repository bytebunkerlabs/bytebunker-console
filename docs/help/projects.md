---
id: projects
title: Projects
screen: projects
order: 35
summary: Related chats and workflows together, with a folder and instructions
---
A project keeps related work in one place: its chats, from the app and from [bb](help:cli), and the workflows that belong to it. Each project has:

| Part | What it does |
|---|---|
| **Folder** | where bb works for it, and where a chat opened in a terminal starts. It is made when it is not there |
| **Instructions** | what every chat in it should know: the codebase, its conventions, what to avoid. They go ahead of each chat's own system prompt |
| **Profile** | what bb, workflows and jobs in it use when they name none. In the Playground, the panel's settings come first |
| **Pinned tool packs** | tool servers loaded in every turn of the project, by name. → [Tools (MCP)](help:mcp) |
| **Attached skills** | skills attached to every chat in it |
| **Lab scope** | the hosts its tools may reach. Empty means any. See below |

## Make one

On [Projects](#projects), press **New project**, then give it a name, a folder and its instructions. In the desktop app, **Choose…** picks the folder in the system's own dialog.

## Work in it

- **In the Playground:** pick the project next to the model. New chats start in it, and its instructions go with every turn. Picking another project for a chat that already has messages moves the chat there, or starts a new chat in it.
- **In a terminal:** run `bb` anywhere inside the project's folder and it joins the project. From anywhere else, name it:

```
bb -P Billing                       chat in the project
bb -P Billing "what does this do?"  one answer, in the project
bb projects                         every project; * marks the one this folder is in
```

- **Workflows:** a workflow can belong to a project: what it runs follows the project's instructions and is kept with its chats. → [Workflows](help:workflows)

## Continue in a terminal

**Open in terminal** on a project, or **Terminal** in the Playground, opens bb in a terminal window, in the project's folder. From the Playground it continues the chat open there, starting with its last question and answer. Each turn bb takes shows in the app too, in Sessions and in that chat.

::: mac
It opens in the app that opens `.command` files: Terminal, unless you chose another.
:::
::: windows
It opens in a PowerShell window.
:::
::: linux
A server reached from a browser cannot open a window on your screen, so it shows the command to run on the computer it runs on.
:::

## Lab scope

A project for work on a lab can name the hosts that work may touch: addresses (`127.0.0.1`), ranges (`192.168.50.0/24`), names (`files.lab.example`) and whole domains (`*.lab.example`). Before a tool call of the project runs, ByteBunker reads the hosts the call names. If one is outside the list, the call does not run, the model is told which host and why, and the [Audit log](#audit) keeps a line.

Where a host is read:

- a field that names one, such as a request's target host or a URL;
- a command line: its URLs, addresses and ranges, `host:port`, `user@host` given to ssh and its kin, `host:path` given to scp or rsync, the value of a flag like `--target` or `--host`, and the host names given to a network program such as curl or nmap, or to a command you wrapped as a tool. A program is found behind `sudo`, `env`, `docker exec`, `bash -c` and the like.

What is left alone, on purpose: the payload of a request. A test request has to carry other hosts in its headers or its parameters, and those are not where it goes.

> **Warning:** the scope is a guard against a mistake, not a wall. It reads what a call says. It does not follow a shell variable, a script the command runs, or a name that resolves somewhere else. What it cannot tell from other words it leaves alone rather than guess: a one-word host name in a command, as in `ping dc01`; a host whose name ends like a file's, as in `curl get.example.sh`, unless a scheme, a port or a path follows; and a two-part name right after a flag, as in `curl -s example.mobi`, unless it ends in `.com`, `.net`, `.org`, `.io`, `.local` or another ending as sure as those, because most such words are a flag's value: a user, an output file. Use an address, a URL, or a flag that names a host, such as `--target`.

## Keeping it tidy

On [Sessions](#sessions), show one project's chats, or those in none. Deleting a project keeps its chats, without a project, and leaves its folder alone.
