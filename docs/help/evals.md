---
id: evals
title: Evals
screen: evals
order: 27
summary: Measure a model on a set of tests, keep every score, and compare a new model, quant or profile with the last one
---
[Evals](#evals) asks a model every test of a set, scores each answer and keeps the result. Use it to choose between two models, to check a smaller quant against the bigger one, or to see what a change to a profile did. Find it under **Models**, beside Deploy and Gateways.

## A run

1. Pick a **test set**.
2. Pick one or more **models**. Each is one run, and they take turns, because they share the engine with your chats.
3. **How many**: every test, or the first 10 to 100 for a quick look.
4. **Asked with**: the profile whose settings, system prompt and skills the model gets, as in a chat. Tools are off unless the set turns them on.
5. **Concurrency**: one test at a time, or 2, 4 or 8 in parallel when the engine has the room. The verdicts are the same; the run is shorter.
6. **Temperature**: the profile's own, or a fixed one. 0.0 makes a model answer the same way each time, as far as its engine allows.
7. **Start**.

A run goes through the same engine as a chat, so it measures what you use. It keeps going when you leave the screen or reload. **Stop** ends it at once, and the answer in hand is not scored. **Go on** picks it up where it stopped, without asking again what already has its verdict. A run cut short because the app closed can go on the same way.

When the engine fails on three tests in a row, the run stops and says so: an engine that is down is not a model that failed its tests. Bring the model back and press **Go on**. In a parallel run, "in a row" still means three neighbouring tests of the set, not three that happened to finish together.

## Reading a score

- The big number is the share of scored tests that passed.
- The two numbers beside it are the range the true pass rate is in, 19 times in 20. With 10 tests that range is wide. Two runs whose ranges overlap may be no different.
- **Not scored** tests are counted apart, in red: the engine failed, the judge gave no verdict, or code could not be run here. They are never a pass and never a fail, and they are not in the score. **Ask the not scored again** puts those tests, and only those, to the model once more.

Open a run to see every test: the question, what was expected, the answer and why it passed or failed. **Open in Traces** shows the call itself, with the prompt exactly as the engine got it. **Compare with** holds the run against another run of the same set and **Changed** keeps the tests where the two differ, which is where a new model or quant is better or worse.

## How an answer is scored

- **A number**: the number after `Final answer:`. `1,234`, `$18`, `1/2` and `1.5e3` are read as the numbers they are, and `2 + 3 = 5` comes to 5. With no such line, the last line that speaks of an answer is read, unless the set is strict.
- **Exactly** and **contains**: the text, whitespace and case aside.
- **A pattern**: a regular expression found in the answer.
- **A pattern** is tried apart from the app, for five seconds at most, so one that never ends cannot hold anything up.
- **JSON**: the answer is valid JSON and holds the keys and values the test names. When a test asks only for valid JSON, the answer must be JSON, alone or in a code block.
- **Running the code**: the function in the answer is called with the test's inputs, and what it returns is compared with what is expected. The two happen in two separate sandboxed processes: the model's code never sees an expected value and cannot decide its own verdict. On a Mac its sandbox has no network, cannot start or become another program, cannot see what else is running, and cannot read your home folder or even tell whether a file is there. It can read the system's libraries and the Python it runs on, and write only in a folder that is removed afterwards. It may use a gigabyte of memory, 64 MB of disk and the test's time, no more. On Linux the sandbox is bubblewrap: no network, your home folder and the app's own files out of reach, the rest of the disk readable. This needs Python 3 on a Mac or on Linux. Arguments and results must be data (numbers, text, lists, dicts and the like): a test that hands the function another function cannot be checked this way. Where code cannot be run safely the tests are not scored, and nothing from a model is run.
- **A judge model**: a model you choose reads the question, the answer, one good answer when the test has one, and what a passing answer must do. It answers pass or fail with a reason. An answer that tries to speak to the judge is still only an answer, and a reply with two verdicts in it counts as none. Use your strongest model as the judge, and not the one being tested when you can. A judge is another model's opinion: read a few of its reasons before you trust the score.

## Test sets

Two come with the app and are never changed:

- **Maths word problems**: 200 problems with one right number each, from GSM8K.
- **Python functions**: 50 functions to complete, each checked against many inputs, from HumanEval+.

They tell you a model can still count and code. They do not tell you it is good at your work. For that, make **your own**:

- Under any answer in a chat, press **test**. The question becomes a test, asked after the messages that came before it, and the answer becomes the good answer a judge compares with. Or say what a right answer must contain.
- On **Test sets**, **New test set** and **Add the test** take them by hand.

Twenty tests from your real work say more about which model to serve than two hundred from a benchmark.

## What is kept

Every run is one line in the app's data folder, with the set's version, the model and the counts, and every answer beside it. A set you change is a new version: the run says so, and a comparison across versions warns you. **Delete** removes a run's answers and takes it off the list.

The calls an eval makes are in [Traces](#traces) and count in [Usage](#usage), like any other. [Models](#models) shows each model's newest score on every set it ran; click one to open the run.
