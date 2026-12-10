---
id: gateways
title: Connect a model server
screen: gateways
order: 20
summary: Add an engine or a gateway by address, or let ByteBunker find them
---
A gateway is any server that answers the OpenAI chat API: an engine dgx-serve runs (vLLM, llama.cpp), or a router in front of several. ByteBunker merges the models of every gateway into one list and sends each request to the gateway that serves its model.

A machine that serves with dgx-serve comes in by itself when you pair it: **Add a machine** on [Deploy](#recipes) adds its engine as a gateway, with its key. → [Serve a model](help:recipes)

## Find them

Press **Find engines** on the [Gateways](#gateways) screen. ByteBunker looks on this machine, on your tailnet's own devices, and, if you allow it, on your local network.

> **Note:** on a Mac, the first search asks for **Local Network** access. Allow it, or nothing on your network can be found or reached.

## Add one by address

An address and a port is enough: `192.0.2.10:8000` becomes `http://192.0.2.10:8000/v1`. If the server needs a key, paste it in the key field; it is stored in `config.json` on this machine (readable only by you).

To check a server from a terminal first:

```
curl -s http://192.0.2.10:8000/v1/models
```

A list of models means it works. `401` means it needs a key.

## Models served twice

When two gateways list the same model (an engine and a router in front of it), the first one wins the plain name and the other is listed as `model@gateway`. Pick that one to pin a request to it.

## Use ByteBunker from other tools

ByteBunker answers as a model server too, so a coding tool, a script or an SDK on this computer can use the models it reaches. At its own address it speaks both common shapes:

- the OpenAI API: `/v1/chat/completions`, `/v1/completions`, `/v1/embeddings` and `/v1/models`
- the Anthropic Messages API: `/v1/messages` and `/v1/messages/count_tokens`

**Make a client key first.** On the [Gateways](#gateways) screen, under **Local API gateway for external tools**, type a label and press **Create client key**. The key starts with `sk-bb-` and is shown once, so copy it then; ByteBunker keeps only its fingerprint. A client key opens the `/v1` routes and nothing else: it cannot read your chats, change a setting, run a tool or reach any other part of the app. **Revoke** ends it at once.

The card shows the two lines to give a tool, with this app's address filled in:

```
OPENAI_BASE_URL=http://127.0.0.1:PORT/v1
OPENAI_API_KEY=sk-bb-...
```

```
ANTHROPIC_BASE_URL=http://127.0.0.1:PORT
ANTHROPIC_API_KEY=sk-bb-...
```

> **Note:** the desktop app takes a free port each time it starts, so that address changes. For a tool that keeps one address, give the app a port of its own: set `port` in `config.json` and start it again. → [Settings](help:settings)

**Which model answers.** Name a model as the [Models](#models) screen lists it, or let ByteBunker pick:

- `auto` is the model your chats use.
- `role:big`, `role:fast`, `role:thinking` and `role:vision` are the models you named for those roles. → [Settings](help:settings)
- A name that begins with `claude-` is answered by your **big** model, or by **fast** when the name has `haiku` in it, so a tool that insists on such a name still works.

Chat calls made this way are in [Traces](#traces) and count in [Usage](#usage), like your own.

What a local engine cannot take is refused, not dropped: a request that carries a PDF gets an error that says so.

## Serving a model of your own

dgx-serve deploys models on a DGX Spark, an NVIDIA Linux box, a Windows PC with WSL2, or a Mac, and gives you the address to add here. → [Serve a model](help:recipes)
