---
id: usage
title: Usage
screen: usage
order: 120
summary: Tokens, throughput and what the same work would cost on a paid API
---
Usage counts every turn on this machine: the Playground's, bb's, jobs' and workflows', and the agents' (asked from the worker, which may take a moment; until then the screen says so).

The dollar figure is what the same tokens would have cost at the rates in [Settings](#settings). You did not spend it.

**How the calls went** reads the trace log for the last 14 days. For each model: its calls, how many failed, how many you stopped, how many took 30 seconds or more, and the usual wait for the first token and the usual speed. Under it, the tools that returned errors. **See the failed ones** opens them in [Traces](#traces).
