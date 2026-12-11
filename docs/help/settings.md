---
id: settings
title: Settings and your data
screen: settings
order: 130
summary: Where everything lives, updates and what's new, editing config.json by hand, roles
---
## Your data

Everything ByteBunker keeps is in one folder, shown at the top of [Settings](#settings): `config.json`, sessions, the trace log, usage, attachments, skills you made. **Export everything** writes it as JSONL.

## Editing config.json by hand

You can. ByteBunker picks up an edit made while it runs before its next change, so its save never undoes yours. If a file does not parse, it is never overwritten unseen: it is kept beside the new one (`config.json.replaced-…` or `.unreadable-…`), and a banner says so. An older config is upgraded once on start, with the original kept as `config.json.before-v2-…`.

## Updates and what's new

In the desktop app, **Check for updates** asks GitHub whether a newer version is published, and only when you press it (or at start, if you tick **Check for a newer version when ByteBunker starts**). When there is one, you see what it brings, and **Update** does the rest: it downloads the new version, checks it against the checksum its release publishes, quits, puts the new version in place of the old one and opens it. The version you had is kept in the `updates` folder beside your data. If anything goes wrong before the switch, nothing changes and the app says why; if the switch itself fails, the old version opens again and a banner says what happened.

ByteBunker replaces itself only where it is allowed to write. Installed by another user (in Applications, for example), it says so, and the release page has the download.

**What's new** lists every version's changes, newest first. After an update the app opens on a banner that leads to them.

## Roles

Name the model for each kind of work once: **big** (the strongest), **fast** (quick, for small steps), **vision** (reads images), **thinking** (reasons first). A fifth, **decision**, is optional: a small quick model that picks which tool packs a message needs when many are installed. → [Tools (MCP)](help:mcp) Anywhere a model goes (a profile, a workflow, a job, `bb -m`), write `role:fast` instead of a model's name. When the model behind a role changes, change it here; everything that uses the role follows. A turn whose role names nothing, or a model no gateway serves right now, stops before it starts and says which.

The court uses three of them: its master runs on **big**, its thinking roles on **thinking**, its minions on **fast**. A role that names no model leaves that part of the court to the worker's own config, as does a worker whose harness is too old to be handed your roles. A persistent agent picks its models itself, on its Setup tab. → [The court](help:court)

## Also here

- **Profiles**: named turn settings. → [Profiles](help:profiles)
- **Chats**: the Playground's turns run on the server; turn it off to run them in the tab. → [The Playground](help:playground). **Smart tool routing** is here too: with many tools installed, a turn carries the ones it is likely to need. → [Tools (MCP)](help:mcp)
- **Command line**: install bb, and keep the server running in the background. → [bb](help:cli)
