---
id: mcp
title: Tools (MCP)
screen: mcp
order: 90
summary: Let the model read files, search, fetch pages or run commands
---
Tools come from MCP servers: small programs ByteBunker starts on this machine, or servers it reaches at an address. Add one from the catalog on [MCP](#mcp) (**Extensions** in the sidebar, then **MCP & CLI Tools**), by its command, by its address, or by wrapping a command you already use. Each server's tools appear in the Playground when tools are on.

A folder a server is given, such as the Filesystem server's root or the terminal's working directory, is created when it is not there yet. A Git server needs a repository that already exists. When a server cannot start, its row says why, in the server's own words.

## Before a tool runs

In [bb](help:cli), and in the Playground when chats run on the server ([Settings](#settings), **Chats**), what a tool says about itself decides whether it asks: a tool that only reads runs; anything that may change something asks first, with a card here or a prompt in the terminal. **Always allow** stops the asking for that tool. Change it per tool with [profile](help:profiles) rules.

## The terminal tool

The built-in terminal gives the model a shell on this machine (zsh or bash, PowerShell on Windows). Its commands run in a sandbox unless you give a chat more: the working folder is theirs to write, your installed tools work, the rest of your home folder and your keys are not there, and the network is off until you turn it on for that chat. → [What a chat's commands can reach](help:playground)

A new install of the desktop app starts with the terminal on; an install from before keeps it as you left it. **Disable** and **Enable** on its row turn it off and on, and its catalog card lets you pick the folder it starts in. There is one terminal; its card changes that one rather than adding another. Where tools ask, its commands ask first.

> **Warning:** a shell is a shell. Turn it on when you want the model to have one, and off when you do not.

## A server at an address

Some servers are not started by ByteBunker: they already run, on this computer or in your lab, and answer at an address. Under **Add custom tool or MCP server**, pick **HTTP / SSE URL** and give the address, for example `http://127.0.0.1:9876/`. ByteBunker connects to it directly, with nothing else to install. **Auto** tries the newer transport first and the older one after; pick one when you know which the server speaks. A token typed under **authorization** is sent with each request and is never shown again.

When the server restarts, or this computer sleeps and wakes, the link drops. The next call to one of its tools connects again by itself. If the server is still away, the call says so, and **Restart** on its row tries once more.

## A command as a tool

A command you already run in a terminal can be a tool without writing a server for it. Under **Add custom tool or MCP server**, pick **CLI / Docker tool**, and give the command: a program's name, or a `docker run` line. The model gets two tools from it:

| Tool | What it does |
|---|---|
| `run` | runs the command with the arguments the model gives, and returns what it printed and its exit code |
| `help` | runs it with `--help`, so the model can read its flags |

- The arguments are passed as words, never through a shell: a `;` or a `|` in them is a character, not a second command.
- It runs on this computer as you, **outside the sandbox**. It asks before each run, unless you tick **Read-only tool**. Tick that only for a command that cannot change anything.
- It runs in the **working folder** you give; one written without a root, such as `runs/today`, is inside the app's workspace folder, which is beside your data. With none, it runs in the workspace itself.
- A run is stopped after 100 seconds, or the limit the model asks for, up to 600, along with whatever it started. What it printed until then is returned. A command that ends and leaves something running, such as a server it started, answers when it ends, and what it left is left alone.
- A `docker run` line is stopped at its limit like any command, but the container it started may run on: give it `--rm` and a limit of its own.
- On Windows, a tool that is a `.cmd` or `.bat` file is run by the command interpreter, so an argument with one of `& | < > ^ % !` or a quote in it is refused.

## Many tools

Every tool's description goes to the model with each message, and a few dozen of them slow a local model down. So when more than a dozen tools are installed, a turn carries only what it is likely to need:

- the app's own tools: the terminal, and jobs (so "remind me every morning" always works);
- the tool packs pinned to this chat with the sliders button under the message box, or to its [project](help:projects);
- the tools a skill attached to the chat names;
- the packs this chat has already used;
- the packs the message seems to be about.

The rest wait behind one small tool, `bb__use_tools`, which lists them. The model calls it to load a pack and uses the pack's tools in its next step. **On-demand** on a server's row keeps that server behind the loader until it is asked for.

To send every tool with every message, as before, untick **smart tool routing** in [Settings](#settings) under **Chats**. To let a small model decide which packs a message needs, name it as the **decision** role there; it is asked once per turn, and when it does not answer the app decides as it does without it.

## Burp Suite

The **Burp Suite** catalog entry connects to Burp over its MCP Server extension, so the model can send HTTP/1.1 and HTTP/2 requests, open Repeater and Intruder tabs, read proxy history, list scanner issues and mint Collaborator payloads — for authorised testing only. First, inside Burp: install **MCP Server** from Extensions → BApp Store and enable it under Settings → MCP (it serves on `http://127.0.0.1:9876/` by default). Then add it here; ByteBunker speaks to it through a small stdio bridge (`mcp-remote`), or directly when Node is not installed. Burp must be running for the tools to appear.

To give the tools to [agents](help:agents) instead of only chat, share the `burp` server under [Access](help:court) and add the tools you want to a role (for example `burp__send_http1_request`). Agents reach it through the host, so a minion's sandbox stays without network.
