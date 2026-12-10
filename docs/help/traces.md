---
id: traces
title: Traces
screen: traces
order: 122
summary: Every model call and tool run: what was sent, what came back, how long it took, and why one failed
---
[Traces](#traces) lists every call to a model and every tool run, newest first, whoever started it: the Playground, `bb`, a job, a workflow or an agent that works in the app. It reads the trace log, so it also shows the days before you first opened it. Find it under **Observe**, beside [Usage](#usage), [Health](#health) and the [Audit log](#audit).

Each line says when the call started, which model or tool it was, the chat it belongs to, and:

- **In / out**: tokens in the prompt and in the reply, as the engine counted them. For a tool, the characters it returned.
- **First token**: the wait before the reply started. A long one means the engine was reading a long prompt, or was busy with someone else.
- **Speed**: tokens a second once the reply was coming.
- **Took**: the whole call. 30 seconds or more is marked.

The dot is green when the call worked, red when it failed, amber when you pressed Stop.

## Finding the one you want

- **Errors** keeps the calls an engine refused and the tool runs that returned an error. The line carries the reason.
- **Slow** keeps the calls that took 30 seconds or more.
- **Model calls** and **Tool runs** keep one kind.
- The search box looks in model names, tool names, errors and gateways.
- The day list goes back to one day. **Older**, at the bottom, reads further back.

## Opening one

Click a line. Beside the list you get:

- **This turn**: every step of the turn the call was part of, drawn on one time line. A turn that felt slow shows where the time went: a long first token, a tool that hung, or many small steps. Click a step to open it.
- **Prompt**: every message exactly as the engine got it, the system prompt first, with the settings it was sent with and the tools it was offered. This is the place to see what a skill, a profile or a compression really put in front of the model.
- **Reply**: the thinking, the answer and any tool calls it made.
- **Call**, for a tool: its arguments and what it returned.
- **As logged**: the line of the trace log itself.
- **Open the chat** goes to the conversation, when it is still saved.

## Taking a trace elsewhere

**Copy as OpenTelemetry** puts the whole turn on the clipboard as an OpenTelemetry trace in OTLP JSON. Model calls, tool runs and the turn itself carry OpenInference's attribute names (`llm.input_messages`, `llm.token_count.prompt`, `tool.name` and the rest), so a tool that reads OpenTelemetry traces shows the messages and the token counts without any mapping. Nothing is sent anywhere: it is a copy, and you choose where it goes.

To send every model call and tool run to a collector of your own as it happens, set its address in `config.json`:

```
"observability": {"otlp_endpoint": "http://127.0.0.1:4318"}
```

ByteBunker posts each span to its `/v1/traces` in the same OTLP JSON, a few at a time and in the background, so a collector that is slow or down never holds a chat. Spans it could not deliver are counted and dropped, not kept for later. Leave the setting out and nothing is sent. → [Settings](help:settings)

## What is not here

- An agents goal that runs on a worker calls its models from the worker, so those calls are in the worker's own log. The goal itself is on [Agents](#agents).
- Changes to settings, access and tools are in the [Audit log](#audit).
- Nothing is removed from the trace log by the app. Deleting a chat does not delete its calls; see [Sessions](help:sessions).
