"""Make the two test sets that ship with the app (evalsets/) from pinned public data.

    python3 scripts/evalsets.py <suites dir> <humanevalplus test.jsonl>

<suites dir> holds math-gsm8k/v0 and code-humanevalplus/v0 (items.jsonl and manifest.json each): the pinned
subsets our quant tools use. <humanevalplus test.jsonl> is the dataset file they were cut from, for each task's
canonical solution.

maths    every problem of the maths subset: the question, and the number it comes to.
python   tasks of the code subset whose checks are small enough to carry. HumanEval+ compares results with
         numpy; a task here is kept with the checks alone, and evals.py's own comparison stands in, so a test
         needs nothing installed. Every kept task is proven the way an answer is scored (evals.run_python_test:
         the checks in one sandboxed process, the function in another) before it counts: its canonical solution
         must pass and an empty function must fail. A task that fails either is left out and named in set.json.

The data's licences (MIT for GSM8K, Apache-2.0 for HumanEval+) and revisions are written into each set.json.
"""
import gzip
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import evals  # noqa: E402

OUT = os.path.join(ROOT, "evalsets")
PY_TASKS = 50
PY_TEST_MAX = 60000        # characters of checks a carried task may have


def read(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def write_set(name, meta, items, gz=False):
    folder = os.path.join(OUT, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "set.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1, ensure_ascii=False)
        f.write("\n")
    text = "".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items)
    path = os.path.join(folder, "items.jsonl" + (".gz" if gz else ""))
    if gz:
        with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:   # the same bytes every build
            f.write(text.encode("utf-8"))
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    print("%s: %d tests, %.0f kB" % (name, len(items), os.path.getsize(path) / 1000))


def maths(suites):
    src = os.path.join(suites, "math-gsm8k", "v0")
    man = json.load(open(os.path.join(src, "manifest.json")))
    items = [{"id": it["id"], "prompt": it["question"], "expect": it["answer"]} for it in read(os.path.join(src, "items.jsonl"))]
    write_set("maths", {
        "name": "Maths word problems",
        "about": "%d grade-school word problems with one right number each. Scored strictly: the answer must end "
                 "with the line Final answer: and the number." % len(items),
        "instruction": man["instruction"], "scorer": {"type": "number", "strict": True},
        "source": {"name": "GSM8K (test split)", "license": man["source"]["license"], "repo": man["source"]["repo"],
                   "revision": man["source"]["revision"], "picked": "%d of %d, seed %d" % (len(items), man["source"]["rows"], man["seed"])},
    }, items)


def own_checks(test):
    """A HumanEval+ test without its numpy header: what follows the `assertion` helper (a reference function when
    the task has one, then `check`). None when what is left still needs numpy."""
    at = test.find("def assertion(")
    if at < 0:
        return None
    lines = test[at:].split("\n")
    for i, line in enumerate(lines[1:], 1):
        if line and not line[0].isspace():              # the first top-level line after the helper
            rest = "\n".join(lines[i:])
            return rest if "def check(" in rest and "np." not in rest and "numpy" not in rest else None
    return None


def python(suites, canon_path):
    src = os.path.join(suites, "code-humanevalplus", "v0")
    man = json.load(open(os.path.join(src, "manifest.json")))
    canon = {r["task_id"]: r["canonical_solution"] for r in read(canon_path)}
    broken = evals.python_usable()
    if broken:
        sys.exit("the tasks cannot be proven here: %s" % broken)
    kept, left_out = [], {}
    for it in read(os.path.join(src, "items.jsonl")):
        if len(kept) == PY_TASKS:
            break
        test = own_checks(it["test"])
        if test is None:
            left_out[it["id"]] = "its checks use numpy themselves"
            continue
        task = {"id": it["id"], "prompt": it["prompt"], "entry_point": it["entry_point"], "test": test}
        if len(task["test"]) > PY_TEST_MAX:
            continue                                    # too big to carry: not a fault of the task
        good = evals.run_python_test(task, canon[it["id"]])
        empty = evals.run_python_test(task, "    pass")
        if good["ok"] is not True:
            left_out[it["id"]] = "its canonical solution does not pass here (%s)" % (good["note"] or good["why"])
        elif empty["ok"] is not False:
            left_out[it["id"]] = "an empty function passes"
        else:
            kept.append(task)
            print("  proven %s (%d)" % (it["id"], len(kept)))
    if len(kept) < PY_TASKS:
        sys.exit("only %d usable tasks of %d" % (len(kept), PY_TASKS))
    write_set("python", {
        "name": "Python functions",
        "about": "%d Python functions to complete, each checked by running it against many inputs in the sandbox. "
                 "Needs python3 on this computer." % len(kept),
        "instruction": man["instruction"], "instruction_first": True, "scorer": {"type": "python"},
        "source": {"name": "HumanEval+", "license": man["source"]["license"], "repo": man["source"]["repo"],
                   "revision": man["source"]["revision"],
                   "picked": "the first %d tasks of our pinned %d whose checks are under %d characters; each proven in a "
                             "sandbox with plain Python standing in for numpy" % (len(kept), man["n"], PY_TEST_MAX),
                   "left_out": left_out},
    }, kept, gz=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    maths(os.path.expanduser(sys.argv[1]))
    python(os.path.expanduser(sys.argv[1]), os.path.expanduser(sys.argv[2]))
