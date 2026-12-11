---
id: health
title: Health
screen: health
order: 123
summary: What every engine and machine did over the last hour, day, week or month, and alerts when one stops, queues or fills up
---
[Cluster](#cluster) shows what your engines are doing now. [Health](#health) keeps it: once a minute the app writes down what each rack monitor reports, and keeps a month. Find it under **Cluster** in the sidebar, on the **Health & Alerts** card.

## The charts

Pick **1 hour**, **24 hours**, **7 days** or **30 days**. For each engine:

- **Speed**: tokens a second it wrote, on average and at its best.
- **Requests**: the most it ran at once, and the most that waited. A queue that keeps coming back means the engine is asked for more than it can do.
- **First token**: the usual wait before a reply starts, and the worst. A long wait is a long prompt being read, or a queue.
- **Context memory**: how full the engine's memory for conversations got. Near 100%, new requests wait or push others out.
- **Prefix cache**: how often the start of a prompt had already been read. Low numbers mean each turn re-reads the whole chat.

For each machine: GPU, memory and its fullest disk. The line at the top of a card says whether it answered every time it was looked at. A break in a chart's line is a time nothing was seen: the app was closed, or the monitor did not answer. The numbers beside a chart are of every sample in the window, so the highest is the true highest even over a month.

Health reads rack monitors. A model server added only as a gateway has no monitor and no charts, but its failing calls are still watched.

## Alerts

An alert fires when something has held for its time, and clears once it has stopped for two minutes. Time the app was closed, or the computer asleep, is not counted as held. An alert about a machine that is not seen just now, because its monitor is away, stays as it is: not seen is not mended.

- **An engine stops answering** on a machine that is serving a model. A model that is still loading is not an outage.
- **A machine or its monitor stops answering.** When the monitor itself is unreachable, the alert says so: what it watches is unseen, not known to be down.
- **Requests wait** in an engine's queue.
- **The context memory stays nearly full.**
- **A disk is nearly full.** This one fires at once.
- **Model calls fail**: several, and a large share of all calls, within a quarter of an hour. A call you stopped is not a failure.

A firing alert shows at the top of this screen, puts its count on **Cluster** in the sidebar, and is written to the [Audit log](#audit) when it fires and when it clears, with how long it lasted. **Alert rules**, at the bottom, switches each one on or off and sets its number.

## Being told away from the app

An alert shows in the app. To get a message on Telegram or by mail, give an [agent](#agents) a **rack** wake: it watches the same monitors, is woken when an engine or a machine goes down, and writes to you where it is connected. It can also be allowed to bring the model back. See [Agents](help:agents).

## What is kept

One small file a day in the app's data folder, removed after 30 days. Nothing leaves this computer.
