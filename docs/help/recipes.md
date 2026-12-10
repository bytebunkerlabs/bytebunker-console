---
id: recipes
title: Serve a model
screen: recipes
order: 140
summary: Serve a model on this computer, or on any machine you add, with dgx-serve
---
dgx-serve runs models on your machines: a DGX Spark (one, or several in tensor parallel), a Linux box with an NVIDIA GPU, a Windows PC through WSL2, or an Apple Silicon Mac. On [Deploy](#recipes) you pick the machine, then a recipe.

## On this computer

With no machine added, [Deploy](#recipes) opens on **This computer**. The first time, press **Install dgx-serve on this computer**: it puts dgx-serve into `~/dgx-serve`, adds the `rack` command and checks what serving here needs. The app carries its own copy of dgx-serve, the one this version was tested with, so the install needs no download and works with no internet. If something is missing (Apple's command line tools on a Mac, for example), it says what to run.

Then pick a recipe and press **Serve**. When the model answers, ByteBunker adds it as the [gateway](help:gateways) "this computer" by itself, so it shows in the Playground.

> **Note:** on Windows, dgx-serve runs inside WSL2 (Ubuntu 24.04) with the GPU passed through. Install WSL2 first: `wsl --install -d Ubuntu-24.04` in an administrator PowerShell.

## Add a machine

Press **Add a machine** and give it as you reach it with ssh: `you@host`, or a host from your `~/.ssh/config`. For a cluster, give the head. For a Windows PC, give its WSL2 Ubuntu.

ByteBunker asks it once, with your own ssh. dgx-serve there adds this app's own ssh key, allowed to run `rack` and nothing else (no shell, no forwarding), and says where its engine and its monitor are. Tick what to add:

- **Chat with what it serves:** its engine becomes a [gateway](help:gateways), with its key.
- **Show it on Cluster:** its [monitor](help:cluster), with its token.

If dgx-serve is not on that machine yet, ByteBunker offers **Install dgx-serve** there: the same install as on this computer, over your own ssh, then the pairing. The copy is sent over that ssh connection and checked on the machine before anything is written.

> **Note:** if your ssh to the machine asks for a password, ByteBunker cannot type it. It shows one command to run on the machine (it adds the app's key); run it there, then pair again.

## Keeping dgx-serve up to date

After ByteBunker updates itself, a machine may hold an older dgx-serve than the copy the app now carries. Its card on [Deploy](#recipes) says so, with **Update dgx-serve**. The update goes over your own ssh and replaces dgx-serve's own files only:

- What the machine serves keeps running.
- Its settings and any recipes of your own stay as they are.
- Nothing changes on a machine until you press the button for it.

Two cases have no button:

- **A git checkout.** Update never writes over a folder that git keeps. Update it there with `git pull`. A machine set up by ByteBunker 0.9.2 or earlier is one of these: those versions installed dgx-serve with git.
- **A newer dgx-serve than this app carries.** Another computer with a newer ByteBunker updated it. Update this app.

The machine checks for itself as well: it refuses a copy older than the one it holds, whatever this app was told.

> **Note:** a dgx-serve that does not say which commit it is, one unpacked by hand for example, also gets the button. ByteBunker cannot tell whether it is older or newer, and says so before it goes ahead.

## Serve and stop

Each recipe shows its download size and whether it fits the machine. Recipes for other kinds of machines are folded below. **Read** shows what a recipe runs; **Serve** starts it, and whatever the machine served before stops. **Stop serving** stops it on every node. A deploy goes on when you leave the screen; **Status** and **Logs** show where it is.

From a terminal:

```
bb deploy install           dgx-serve on this computer (--rack you@host: on that machine)
bb deploy update            bring it to the copy this app carries (it asks first; --again repairs the same one)
bb pair you@host            add a machine
bb deploy ls                its recipes; * marks what it serves
bb deploy up qwen3-8b       serve one (it asks first; --yes skips that)
bb deploy logs              the engine's log
```

## A model from Hugging Face

Under the recipes, type a Hugging Face model as `org/model`. **Check fit** asks dgx-serve whether it would fit that machine, and in which size. **Pull weights** downloads it there, with the log on the right and **Stop** to end it. **New recipe**, on this computer and on a machine you reach with your own ssh, writes a recipe for it that you can then read, change and serve.

## A model with no recipe

Type the model's name or Hugging Face link next to **Ask for a recipe**. It opens your mail app with a message to support@bytebunkerlabs.ai, filled in with the model and your machine. Nothing is sent until you send it.

## Remove a machine

**Remove** forgets the machine and takes this app's key back from it. What it serves keeps running. You choose whether the gateway and the monitor pairing added go too.
