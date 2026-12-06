# One download: the app brings the rest

The owner's ask (2026-12-01): download the app, and everything else follows: dgx-serve on the machines that
serve, the agents harness on the machine that works, the evals. One download, one version, no hunting.

Today the app is one download, and what it drives is three more. dgx-serve is fetched from GitHub's main branch
at the moment you press Install, whatever main holds that day. The agents harness is copied from a checkout on
your own disk, which someone who only downloaded the app does not have. Installs that need an administrator
open a terminal each. Windows is a zip. The evals were a separate tool until 0.9.2 put the tests in the app.

## Steps

| Step | What | State |
|---|---|---|
| 1 | The app carries dgx-serve at its own version, installs from that copy, and updates paired machines | built, not released: it waits for one change in dgx-serve (below) |
| 2 | First open: **Set it all up** on this computer, ending on a model that answers and a first score | after 1 |
| 3 | Your other machines in the same flow, and one command for what needs an administrator | after 2 |
| 4 | The agents harness in the app | waits for decision 4 |
| 5 | A Windows installer | with signing, decision 6 |

## What a user sees

**First open.** A fresh install opens on **Set up ByteBunker**, with what it found: this computer ("Mac, Apple
M3 Max, 128 GB, about 96 GB for models"), and no model server yet. One button, **Set it all up**, and under it
what the button will do, in order:

1. Put dgx-serve on this computer, from the app itself.
2. Pick the best model that fits, and say its size. This is the one question it asks: "Download 5.2 GB and serve
   qwen3-8b?", with the list to choose another. Nothing that large is fetched unasked.
3. Serve it, and add it to the Playground.
4. Ask it the first ten maths tests, so the new model has a score beside its name.
5. Offer **Find my other machines**.

Each line ticks as it finishes, and a line that fails says why and what to do. Closing the app in the middle
loses nothing: it goes on from the line it was on. Someone who already has a model server presses **I have one**
and gets the Gateways form instead.

**Other machines.** Find lists what answers over your own ssh, as today. Each machine gets one button, **Set
up**: dgx-serve from the app, pairing, the model that fits, its gateway and its monitor. A machine that could be
the agents worker gets **Work here**. Both are one run with lines that tick.

**What needs an administrator.** Where a machine lacks something only an administrator can install (a container
runtime, the GPU toolkit, WSL2, bubblewrap), the app gathers all of it into one step with one prompt: the
system's own password dialog on a Mac, one elevation prompt on Windows, one command in one terminal on Linux or
over ssh. Today it is one terminal for each missing piece.

**Updates.** After the app updates itself, a machine whose dgx-serve is older than the app's copy says so on
Deploy: "dgx-serve 1.0.3 there, 1.0.5 here", with **Update** and, with several, **Update all**. The agents
worker says the same for the harness. Nothing on another machine changes without that press.

## How it works

- **A copy of dgx-serve in the app** (`vendor/dgx-serve/`, `rackcopy.py`). `scripts/vendor_dgx_serve.py <checkout>`
  writes it from a commit of it, never from the working folder: what a rack needs (rack, lib, py, monitor, gate,
  recipes, scripts) and not its tests, benches or docs, about half a megabyte, with `VENDOR.json` saying the version,
  the commit, when the commit was made and each file's hash. The script refuses a commit that is on no branch of the
  remote, and stops on a private address or name until someone has looked. A test fails when the copy and its hashes
  disagree, so it is never edited in place.
- **Install from the copy** (`racks.install_plan`). The install script asks for the copy by printing one line; the
  app answers on the script's standard input, here or over ssh, with the copy as one packed file. A few lines of
  Python on the machine check its hash before anything is written, then put every file beside its place and move
  them in. No download, so it works with no internet and gives every machine the version the app was tested with.
  A source checkout with no copy, or a source named by hand, downloads from GitHub as before.
- **Versions** (`racks.compare`). The Deploy card compares what a machine's `rack version --json` says with the
  app's copy: the same, older (**Update dgx-serve**), newer (update this app), a git checkout (left to `git pull`),
  or unknown. Two hashes have no order, so the commit's time decides older from newer. `POST /api/racks {action:
  update}` asks the machine again before it sends anything; a machine that cannot be asked is not updated, and the
  same and the newer are refused. The machine decides too: the unpacking reads the `VENDOR.json` it already has and
  refuses a copy older than that one, so an app that is itself behind never takes a machine back, whatever it was
  told. The update is the unpacking again, over what is there: files the newer copy no longer has are removed, and
  nothing else in the folder is touched (a site's settings, recipes of its own, what it is serving). It writes
  through no link, and a move that fails part way puts back what was there. The one case it cannot judge is a
  dgx-serve that names no commit (unpacked by hand): Update is offered, and says that it cannot tell.
- **A damaged copy is said.** An app whose own copy no longer matches `VENDOR.json` installs nothing and downloads
  nothing in its place: it says the copy is damaged and to install the app again.
- **One change in dgx-serve itself.** A copy has no `.git`, and today's `rack version` asks only git, so a machine
  installed from a copy cannot say which commit it is. The change: a copy reads the commit and its time from the
  `VENDOR.json` beside it, and `rack version --json` gains `commit_time` and `copy`. Until that is in dgx-serve and
  the app's copy is made again from it, step 1 stays out of a release.
- **Set it all up** (`POST /api/setup {action: auto}`, a server run like a deploy). Its lines are calls that
  exist: the local install, the fit verdicts from `rack recipes --json`, `rack up`, the local gateway, and an
  eval run of ten tests. The run keeps which line it is on in the data folder, each line can be done twice
  without harm, and the screen follows the run's events. The one question is an approval the run waits on.
- **One step for an administrator** (`admin.py`). What a machine lacks is already measured, each with its
  command. They are joined into one script and run once: `osascript` with administrator privileges on a Mac,
  an elevated PowerShell on Windows, `pkexec` on Linux when it is there and otherwise one terminal. Over ssh it
  stays a command you run there, since the app never holds a password, but one command and not several.
- **The harness** (step 4) travels the same way as dgx-serve: a copy with its hashes, sent to the worker by
  **Work here**. `server.harness_source()` looks in the app first, then at a checkout as now.
- **The Windows installer** (step 5): Inno Setup over the folder the build already makes, with a Start menu
  entry, `bb` on the PATH and an uninstaller; the zip stays for those who want it.

## Decisions for the owner

0. **Machines the app set up before this.** Until now Install cloned dgx-serve with git, so those machines hold a
   git checkout, and Update leaves every git checkout alone. Recommended: Update converts a checkout the app
   itself made, and only one that is plainly untouched (in `~/dgx-serve`, a shallow clone of the public repo, no
   changed files); any other is left to `git pull`. It removes a `.git` folder on a user's machine, so it waits
   for a yes.

1. **The harness's licence** (decision 4 of the 1.0 plan). Putting the harness in every download publishes
   it, so it needs terms first. Until then step 4 waits, and Agents keep needing a checkout. Recommended: settle
   it together with the app's own licence (decision 3), since they ship as one thing.
2. **Carry dgx-serve, or fetch it at the app's version?** Recommended: carry it. It is half a megabyte, works offline,
   and cannot differ from what was tested. The cost is one script run when dgx-serve changes.
3. **The first model download.** Recommended: always asked, once, with the size. Never silent.
4. **The quant tools** (teacher packs, distribution checks). Recommended: not in the app. They need numpy and
   the engines themselves, and are for making quants, not for running them. Evals shows their results later.
5. **Windows signing** (decision 6). The installer can ship unsigned first, with the SmartScreen step the zip
   has today; signing follows the certificate.

## Not in these steps

- Renting cloud GPUs, a model store, an Intel Mac build.
- Installing anything on another machine without a press there or here.
- Replacing dgx-serve's own `rack` commands: the app runs them, as now.

## Done when

- Step 1: with nothing to download from, Install on this computer and over the stand-in ssh both end in a working
  `rack`; a machine behind the app's copy is marked and Update brings it level; the packaged app's smoke test
  finds the copy whole; on this Mac for real, in a scratch home.
- Step 2: a browser journey from a fresh data folder: Set it all up, the one question, a model in the
  Playground, a score on Models; stopped halfway and started again, it goes on from its line.
- Step 3: a stand-in machine that lacks two things is set up with one command; Find, then Set up, adds its
  gateway and monitor.
- Steps 4 and 5: Work here on a machine with no checkout; an install and an uninstall on a clean Windows.
