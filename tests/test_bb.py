"""bb, the CLI, as a user runs it: a separate process that finds (or
starts) the server for its data folder, streams answers, and whose work
shows up in the app's sessions and runs."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "fakes"))
sys.path.insert(0, ROOT)
from test_api import Server  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402
import commands  # noqa: E402

MODEL = "fake-model"


def bb_env(data):
    env = dict(os.environ, BYTEBUNKER_DATA=data, NO_COLOR="1", PYTHONDONTWRITEBYTECODE="1", BB_INTERACTIVE="0")
    env.pop("BYTEBUNKER_HOME", None)
    return env


class BBTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[{"id": MODEL, "max_model_len": 32768}]).start()
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"gateways": [{"name": "fake", "url": cls.eng.url, "key": "", "enabled": True}]})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def bb(self, *args, stdin=None, timeout=60, cwd=None):
        return subprocess.run([sys.executable, os.path.join(ROOT, "bb.py")] + list(args), input=stdin,
                              capture_output=True, text=True, timeout=timeout, env=bb_env(self.data), cwd=cwd)

    def test_ask_streams_the_answer_to_stdout(self):
        self.eng.script([{"content": "four", "reasoning": "2+2"}])
        r = self.bb("ask", "-m", MODEL, "what is 2+2?", stdin="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "four\n")
        self.assertIn(MODEL, r.stderr)                         # the meta line
        sess = self.srv.request("GET", "/api/sessions")[1]
        self.assertEqual(sess[0]["source"], "cli")
        self.assertEqual(sess[0]["title"], "what is 2+2?")

    def test_bare_words_are_a_question_and_the_default_model_is_used(self):
        self.eng.script([{"content": "yes"}])
        r = self.bb("is", "this", "on?", stdin="")
        self.assertEqual((r.returncode, r.stdout), (0, "yes\n"), r.stderr)

    def test_json_output(self):
        self.eng.script([{"content": "structured"}])
        r = self.bb("ask", "--json", "-m", MODEL, "hi", stdin="")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["message"]["content"], d["state"]), ("structured", "done"))

    def test_piped_input_is_attached(self):
        self.eng.script([{"content": "a log"}])
        n = len(self.eng.requests)
        r = self.bb("ask", "-m", MODEL, "what is this?", stdin="ERROR disk full on /dev/sda1\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        content = self.eng.requests[n]["body"]["messages"][-1]["content"]
        text = content if isinstance(content, str) else content[0]["text"]
        self.assertIn("what is this?", text)
        self.assertIn("ERROR disk full on /dev/sda1", text)

    def test_a_failed_turn_exits_1(self):
        self.eng.script([{"status": 500, "error": "engine fell over"}])
        r = self.bb("ask", "-m", MODEL, "hi", stdin="")
        self.assertEqual(r.returncode, 1)
        self.assertIn("engine fell over", r.stderr)

    def test_unknown_profile_is_a_usage_error(self):
        r = self.bb("ask", "-p", "Nope", "hi", stdin="")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no profile named", r.stderr)

    def test_a_title_with_newlines_stays_on_one_row(self):
        self.srv.request("POST", "/api/sessions", {"id": "s-multiline", "title": "#!/bin/sh\nset -e\necho hi",
                                                   "updated": int(time.time() * 1000), "messages": []})
        r = self.bb("sessions", "ls")
        row = [l for l in r.stdout.splitlines() if l.startswith("s-multiline")]
        self.assertEqual(len(row), 1)
        self.assertIn("#!/bin/sh set -e echo hi", row[0])

    def test_lists(self):
        for args, want in ((["models"], MODEL), (["gateways"], "fake"), (["runs", "ls"], "run"),
                           (["sessions", "ls"], "session"), (["help"], "bb ask")):
            r = self.bb(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertIn(want, r.stdout, args)

    def test_the_chat_keeps_one_session_and_reads_slash_commands(self):
        self.eng.script([{"content": "hello there"}, {"content": "still here"}])
        n = len(self.eng.requests)
        r = self.bb("chat", "-m", MODEL, stdin="/models\n/open\nhi\n/effort high\nand again\n/quit\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hello there", r.stdout)
        self.assertIn("still here", r.stdout)
        self.assertIn(MODEL, r.stderr)                          # /models lists it
        second = self.eng.requests[n + 1]["body"]["messages"]
        self.assertEqual([m["content"] for m in second], ["hi", "hello there", "and again"])   # one session

    def test_bb_leaves_the_folder_it_runs_in_as_it_was(self):
        # the terminal tool once made, on import, a folder named after the program's first argument: `bb ask ...`
        # left a folder called ask wherever it was run
        folder = tempfile.mkdtemp()
        try:
            self.eng.script([{"content": "hello"}])
            r = self.bb("ask", "-m", MODEL, "say hi", stdin="", cwd=folder)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(folder), [])
            code = ("import sys; sys.path.insert(0, %r); sys.argv = ['prog', 'made-on-import']; import mcp_terminal; "
                    "print(mcp_terminal.STATE['cwd'])" % ROOT)
            out = subprocess.run([sys.executable, "-c", code], cwd=folder, capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(os.listdir(folder), [])
            # the server itself still makes the folder it is told to work in
            made = os.path.join(folder, "work here")
            out = subprocess.run([sys.executable, os.path.join(ROOT, "mcp_terminal.py"), made], input="", cwd=folder,
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertTrue(os.path.isdir(made))
            # a folder that cannot be made is not kept as the place to work: home is
            with open(os.path.join(folder, "a-file"), "w") as f:
                f.write("x")
            code = ("import os, sys; sys.path.insert(0, %r); import mcp_terminal; mcp_terminal.start_in(%r); "
                    "print(mcp_terminal.STATE['cwd'] == os.path.expanduser('~'), mcp_terminal.STATE['root'] == os.path.realpath(os.path.expanduser('~')))"
                    % (ROOT, os.path.join(folder, "a-file", "under-a-file")))
            out = subprocess.run([sys.executable, "-c", code], cwd=folder, capture_output=True, text=True, timeout=30)
            self.assertEqual(out.stdout.strip(), "True True", out.stderr)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_the_model_works_in_bbs_folder(self):
        folder = tempfile.mkdtemp()
        try:
            with open(os.path.join(folder, "todo.txt"), "w") as f:
                f.write("buy milk\n")
            self.eng.script([{"tool_calls": [{"name": "ws__read", "arguments": {"path": "todo.txt"}}]},
                             {"tool_calls": [{"name": "ws__write", "arguments": {"path": "done.txt", "content": "milk bought\n"}}]},
                             {"content": "done"}])
            r = self.bb("ask", "-m", MODEL, "--yes", "do the todo", stdin="", cwd=folder)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(folder, "done.txt")) as f:
                self.assertEqual(f.read(), "milk bought\n")
            n = len(self.eng.requests)
            self.assertIn("buy milk", json.dumps(self.eng.requests[n - 2]["body"]["messages"][-1]))   # what ws__read returned
            # nobody to ask, no --yes: the write is not made and bb says why (exit 4)
            self.eng.script([{"tool_calls": [{"name": "ws__write", "arguments": {"path": "nope.txt", "content": "x"}}]},
                             {"content": "never"}])
            r = self.bb("ask", "-m", MODEL, "write a file", stdin="", cwd=folder)
            self.assertEqual(r.returncode, 4, r.stderr)
            self.assertIn("--yes", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(folder, "nope.txt")))
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_run_a_workflow(self):
        st, _ = self.srv.request("POST", "/api/workflows", {"action": "save", "name": "greet",
                                                            "workflow": {"prompt": "Say hello to {{who}}"}})
        self.assertEqual(st, 200)
        self.eng.script([{"content": "hello, Ada"}])
        n = len(self.eng.requests)
        r = self.bb("run", "greet", "-p", "who=Ada", stdin="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "hello, Ada\n")
        self.assertEqual(self.eng.requests[n]["body"]["messages"][-1]["content"], "Say hello to Ada")
        r = self.bb("run", "greet", stdin="")
        self.assertEqual(r.returncode, 2)
        self.assertIn("-p who=", r.stderr)
        r = self.bb("workflows")
        self.assertIn("greet", r.stdout)

    def test_doctor(self):
        r = self.bb("doctor")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("gateways: 1 of 1 answer", r.stdout)

    @unittest.skipIf(sys.platform == "win32", "SIGINT to a child is a POSIX thing")
    def test_ctrl_c_stops_the_turn_on_the_server(self):
        self.eng.script([{"content": "word " * 300, "chunk": 5, "pace": 0.05}])
        # a suite started in the background of a script inherits "ignore Ctrl-C", and so would bb: here it must not
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "bb.py"), "ask", "-m", MODEL, "tell me a long story"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             env=bb_env(self.data), preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        time.sleep(2.0)
        p.send_signal(signal.SIGINT)
        out, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 3, err)
        runs = self.srv.request("GET", "/api/runs?kind=chat&limit=5")[1]["runs"]
        self.assertEqual(runs[0]["state"], "cancelled")
        self.assertTrue(out.startswith("word word"))
        self.assertLess(len(out), 1400)


class StartsItsOwnServerTest(unittest.TestCase):
    def test_bb_starts_a_server_when_none_runs(self):
        data = tempfile.mkdtemp()
        with open(os.path.join(data, "config.json"), "w") as f:
            json.dump({"gateways": [], "monitors": []}, f)
        env = bb_env(data)
        env["BYTEBUNKER_CONFIG"] = os.path.join(data, "config.json")
        try:
            r = subprocess.run([sys.executable, os.path.join(ROOT, "bb.py"), "models"], capture_output=True,
                               text=True, timeout=60, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("no models", r.stdout)
            with open(os.path.join(data, "instance.json")) as f:
                pid = json.load(f)["pid"]
        finally:
            try:
                with open(os.path.join(data, "instance.json")) as f:
                    os.kill(json.load(f)["pid"], signal.SIGTERM)
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
            shutil.rmtree(data, ignore_errors=True)
        self.assertTrue(pid)


class InstallCliTest(unittest.TestCase):
    def test_settings_installs_a_working_command(self):
        data, home = tempfile.mkdtemp(), tempfile.mkdtemp()
        env = {"HOME": home, "USERPROFILE": home, "LOCALAPPDATA": os.path.join(home, "AppData", "Local")}
        srv = Server(data, {}, env=env)
        try:
            st, res = srv.request("POST", "/api/settings", {"action": "install_cli"})
            self.assertEqual(st, 200, res)
            names = [os.path.basename(p) for p in res["written"]]
            self.assertIn("bytebunker" + (".cmd" if os.name == "nt" else ""), names)
            self.assertFalse(res["on_path"])
            self.assertTrue(res["hint"])
            cmd = [p for p in res["written"] if os.path.basename(p).startswith("bytebunker")][0]
            with open(cmd, encoding="utf-8") as f:
                script_body = f.read()
            self.assertIn("BYTEBUNKER_DATA", script_body)
            self.assertIn(os.path.basename(data), script_body)
            r = subprocess.run([cmd, "--version"] if os.name != "nt" else ["cmd", "/c", cmd, "--version"],
                               capture_output=True, text=True, timeout=30)
            self.assertIn("ByteBunker", r.stdout + r.stderr)
        finally:
            srv.stop()
            shutil.rmtree(data, ignore_errors=True)
            shutil.rmtree(home, ignore_errors=True)

    @unittest.skipIf(os.name == "nt", "the wrapper is a shell script here; the .cmd is written the same way")
    def test_the_command_finds_an_app_that_was_moved(self):
        # an app started with its own home (BYTEBUNKER_HOME), in a folder with a space: the command it
        # installs carries both folders whole, or bb would start a second app on the default home
        top, home = tempfile.mkdtemp(), tempfile.mkdtemp()
        app_home, data = os.path.join(top, "app home"), os.path.join(top, "its data")
        os.makedirs(app_home)
        os.makedirs(data)
        srv = Server(data, {}, env={"HOME": home, "USERPROFILE": home, "BYTEBUNKER_HOME": app_home})
        try:
            st, res = srv.request("POST", "/api/settings", {"action": "install_cli"})
            self.assertEqual(st, 200, res)
            cmd = [p for p in res["written"] if os.path.basename(p).startswith("bytebunker")][0]
            with open(cmd, encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertTrue(lines[-1].startswith("exec "), lines[-1])
            # the wrapper with its last line replaced: print what it would hand to bb
            probe = "\n".join(lines[:-1] + ['printf "%s\\n%s\\n" "$BYTEBUNKER_HOME" "$BYTEBUNKER_DATA"'])
            clean = {"PATH": "/usr/bin:/bin", "HOME": home}
            r = subprocess.run(["sh", "-c", probe], capture_output=True, text=True, timeout=30, env=clean)
            self.assertEqual(r.stdout.splitlines(), [os.path.abspath(app_home), data], r.stderr)
            # a folder the terminal already names wins
            r = subprocess.run(["sh", "-c", probe], capture_output=True, text=True, timeout=30,
                               env=dict(clean, BYTEBUNKER_HOME="/elsewhere"))
            self.assertEqual(r.stdout.splitlines()[0], "/elsewhere")
        finally:
            srv.stop()
            shutil.rmtree(top, ignore_errors=True)
            shutil.rmtree(home, ignore_errors=True)


class IdleExitTest(unittest.TestCase):
    def start(self, data):
        with open(os.path.join(data, "config.json"), "w") as f:
            json.dump({"gateways": [], "monitors": []}, f)
        env = dict(os.environ, BYTEBUNKER_DATA=data, BYTEBUNKER_CONFIG=os.path.join(data, "config.json"))
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--port", "0", "--idle-exit", "4"],
                             env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 20
        while time.time() < deadline and not os.path.exists(os.path.join(data, "instance.json")):
            time.sleep(0.1)
        with open(os.path.join(data, "instance.json")) as f:
            return p, json.load(f)["port"]

    def test_a_server_bb_started_leaves_when_idle(self):
        data = tempfile.mkdtemp()
        p, _ = self.start(data)
        try:
            p.wait(30)
            self.assertFalse(os.path.exists(os.path.join(data, "instance.json")))
        finally:
            if p.poll() is None:
                p.kill()
            shutil.rmtree(data, ignore_errors=True)

    def test_an_open_app_window_keeps_it(self):
        import http.client
        data = tempfile.mkdtemp()
        p, port = self.start(data)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            with open(os.path.join(data, "instance.json")) as f:
                token = json.load(f)["token"]
            c.request("GET", "/api/events", headers={"Host": "127.0.0.1:%d" % port, "X-BB-Token": token})
            c.getresponse()
            time.sleep(9)
            self.assertIsNone(p.poll())                      # a window is listening
        finally:
            c.close()
            p.kill()
            p.wait(10)
            shutil.rmtree(data, ignore_errors=True)


class AgentsCliTest(unittest.TestCase):
    """bb agents: make one, ask it, read what it remembers, change its rules."""

    @classmethod
    def setUpClass(cls):
        cls.eng = FakeEngine(models=[{"id": "glm-5.3-flash", "max_model_len": 131072}]).start()
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"gateways": [{"name": "fake", "url": cls.eng.url, "key": "", "enabled": True}]})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.eng.stop()
        shutil.rmtree(cls.data, ignore_errors=True)

    def bb(self, *args, stdin="", timeout=60):
        return subprocess.run([sys.executable, os.path.join(ROOT, "bb.py")] + list(args), input=stdin,
                              capture_output=True, text=True, timeout=timeout, env=bb_env(self.data))

    def test_1_new_ls_and_show(self):
        r = self.bb("agents", "ls")
        # the built-in Court is there from the start, and says how much it ran today without a budget
        self.assertIn("no agents of your own yet", r.stdout)
        self.assertTrue(r.stdout.splitlines()[1].startswith("court"), r.stdout)
        self.assertNotIn("/10000", r.stdout)
        r = self.bb("agents", "new", "ops", "--purpose", "Keeps the rack serving.", "--name", "Ops",
                    "--cron", "0 7 * * 1-5", "--prompt", "Morning report.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("made ops (Ops)", r.stderr)
        r = self.bb("agents", "new", "ops", "--purpose", "again")
        self.assertEqual(r.returncode, 2)
        self.assertIn("there is already an agent 'ops'", r.stderr)
        r = self.bb("agents", "ls")
        self.assertIn("ops", r.stdout.splitlines()[2])                  # after the Court, the app's own
        self.assertIn("Keeps the rack serving.", r.stdout)
        self.assertNotIn("no agents of your own yet", r.stdout)
        # the app's own first, as the app lists them, whatever the ids; and the Court is not removed
        self.assertEqual(self.bb("agents", "new", "alpha", "--purpose", "Comes before the Court by its id.").returncode, 0)
        lines = self.bb("agents", "ls").stdout.splitlines()
        self.assertEqual([l.split()[0] for l in lines[1:4]], ["court", "alpha", "ops"], lines)
        r_no_yes = self.bb("agents", "rm", "alpha")
        self.assertEqual(r_no_yes.returncode, 4, r_no_yes.stderr)       # non-interactive rm requires --yes
        self.assertIn("--yes", r_no_yes.stderr)
        self.assertEqual(self.bb("agents", "rm", "alpha", "--yes").returncode, 0)
        r = self.bb("agents", "rm", "court")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("built in", r.stderr)
        r = self.bb("agents", "show", "ops")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("master: glm-5.3-flash (the only live model that fits", r.stdout)
        self.assertIn("outward=ask", r.stdout)
        self.assertIn("wakes on cron 0 7 * * 1-5: Morning report.", r.stdout)
        self.assertEqual(json.loads(self.bb("agents", "show", "ops", "--json").stdout)["agent"]["id"], "ops")
        self.assertEqual(self.bb("agents", "show", "nobody").returncode, 2)

    def test_2_ask_prints_the_answer_and_memory_is_kept(self):
        self.eng.script([{"tool_calls": [{"name": "remember", "arguments": {
            "fact": "the owner asked about disks on monday", "type": "project", "source": "the owner said", "name": "asked-disks"}}]},
            {"content": "Both disks are fine."}])
        r = self.bb("agents", "ask", "ops", "how are the disks?")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "Both disks are fine.\n")
        self.assertIn("remember", r.stderr)                         # the tool call, as it happened
        r = self.bb("agents", "memory", "ops")
        self.assertIn("asked-disks", r.stdout)
        self.assertIn("the owner asked about disks on monday", r.stdout)
        r = self.bb("agents", "memory", "ops", "add", "reports go out before 07:30", "--type", "feedback", "--name", "report-time")
        self.assertIn("remembered as report-time", r.stderr)
        self.assertIn("report-time", self.bb("agents", "memory", "ops").stdout)
        self.assertIn("forgot asked-disks", self.bb("agents", "memory", "ops", "forget", "asked-disks").stderr)
        self.assertNotIn("asked-disks", self.bb("agents", "memory", "ops").stdout)
        self.assertEqual(self.bb("agents", "memory", "ops", "forget", "asked-disks").returncode, 2)
        r = self.bb("agents", "inbox", "ops")
        self.assertIn("how are the disks?", r.stdout)
        self.assertIn("done", r.stdout)

    def test_3_piped_input_is_the_ask_and_an_ask_to_nobody_goes_to_the_concierge(self):
        self.eng.script([{"content": "Summarized."}])
        r = self.bb("agents", "ask", "ops", "summarize this", stdin="line one\nline two\n")
        self.assertEqual(r.stdout, "Summarized.\n")
        sent = [q["body"] for q in self.eng.requests if q["path"].endswith("/chat/completions")][-1]
        self.assertIn("summarize this\n\nline one\nline two", sent["messages"][-1]["content"])
        self.eng.script([{"content": "It is Monday."}])
        r = self.bb("agents", "ask", "what day is it?")
        self.assertEqual((r.returncode, r.stdout), (0, "It is Monday.\n"))
        self.assertIn("concierge", self.bb("agents", "ls").stdout)
        # an option between the words: bb agents ask ops --chat "…"
        self.eng.script([{"content": "In one turn."}])
        r = self.bb("agents", "ask", "ops", "--chat", "answer in one turn")
        self.assertEqual((r.returncode, r.stdout), (0, "In one turn.\n"), r.stderr)

    @unittest.skipIf(os.name == "nt", "a socket as standard input is a POSIX thing")
    def test_3a_standard_input_that_never_ends_does_not_hold_an_ask(self):
        """A scheduler or another program can start bb with a socket as its standard input that stays
        open and says nothing. The ask goes ahead with its words; what did arrive rides along."""
        import socket
        for sent, want in ((b"", "is anyone there?"), (b"a line that arrived\n", "is anyone there?\n\na line that arrived")):
            ours, theirs = socket.socketpair()
            try:
                if sent:
                    ours.sendall(sent)
                self.eng.script([{"content": "Here."}])
                t0 = time.time()
                r = subprocess.run([sys.executable, os.path.join(ROOT, "bb.py"), "agents", "ask", "ops", "--chat", "is anyone there?"],
                                   stdin=theirs.fileno(), capture_output=True, text=True, timeout=60, env=bb_env(self.data))
                self.assertEqual((r.returncode, r.stdout), (0, "Here.\n"), r.stderr)
                self.assertLess(time.time() - t0, 30)
                body = [q["body"] for q in self.eng.requests if q["path"].endswith("/chat/completions")][-1]
                # (an agent's ask carries its date and time on its first line)
                self.assertEqual(re.sub(r"^\[[^\]\n]* local time\]\n", "", body["messages"][-1]["content"]), want)
            finally:
                ours.close()
                theirs.close()
        # bb ask, the same
        ours, theirs = socket.socketpair()
        try:
            self.eng.script([{"content": "Yes."}])
            r = subprocess.run([sys.executable, os.path.join(ROOT, "bb.py"), "ask", "--no-tools", "still there?"],
                               stdin=theirs.fileno(), capture_output=True, text=True, timeout=60, env=bb_env(self.data))
            self.assertEqual((r.returncode, r.stdout), (0, "Yes.\n"), r.stderr)
        finally:
            ours.close()
            theirs.close()

    def test_3c_an_ask_that_fails_says_why_once(self):
        self.eng.script([{"status": 500, "error": "the engine fell over"}] * 6)
        r = self.bb("agents", "ask", "ops", "--chat", "will this work?")
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertEqual(r.stderr.count("the engine fell over"), 1, r.stderr)       # said, and not twice
        self.eng.clear()

    def test_3b_options_go_anywhere_among_an_agents_commands_words(self):
        sys.path.insert(0, os.path.join(HERE, ".."))
        import bb
        p = bb.parser()
        first = lambda *argv: bb.options_first(p, list(argv))
        self.assertEqual(first("agents", "ask", "ops", "--chat", "hello there"), ["agents", "--chat", "ask", "ops", "hello there"])
        self.assertEqual(first("agents", "inbox", "ops", "-n", "5"), ["agents", "-n", "5", "inbox", "ops"])
        self.assertEqual(first("agents", "memory", "ops", "add", "--type=feedback", "be brief", "--name", "brief"),
                         ["agents", "--type=feedback", "--name", "brief", "memory", "ops", "add", "be brief"])
        self.assertEqual(first("agents", "new", "ops", "--pur", "Keeps the rack serving."),
                         ["agents", "--pur", "Keeps the rack serving.", "new", "ops"])
        # what argparse reads as a word stays where it is: a dash with a space, a number, anything after --
        self.assertEqual(first("agents", "ask", "ops", "-v means verbose?"), ["agents", "ask", "ops", "-v means verbose?"])
        self.assertEqual(first("agents", "ask", "ops", "-5"), ["agents", "ask", "ops", "-5"])
        self.assertEqual(first("agents", "ask", "ops", "--", "--chat"), ["agents", "ask", "ops", "--", "--chat"])
        self.assertEqual(first("agents", "ask", "ops", "--nope", "x"), ["agents", "ask", "ops", "--nope", "x"])   # argparse says so
        a = p.parse_args(first("agents", "ask", "ops", "--goal", "research this"))
        self.assertEqual((a.goal, a.shape), (["ask", "ops", "research this"], "goal"))

    def test_4_rules_and_budget_are_shown_and_set(self):
        r = self.bb("agents", "rules", "ops")
        self.assertRegex(r.stdout, r"outward\s+ask\s+a message to any channel")
        self.assertRegex(r.stdout, r"spend\s+deny")
        r = self.bb("agents", "rules", "ops", "rack=deny", "egress=+developer.nvidia.com,docs.vllm.ai", "runs_day=20", "quiet=22:00-06:00")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("developer.nvidia.com, docs.vllm.ai", r.stdout)
        self.assertIn("20 runs a day", r.stdout)
        self.assertIn("quiet 22:00-06:00", r.stdout)
        agent = json.loads(self.bb("agents", "show", "ops", "--json").stdout)["agent"]
        self.assertEqual((agent["rules"]["rack"], agent["budget"]["runs_day"]), ("deny", 20))
        r = self.bb("agents", "rules", "ops", "egress=-docs.vllm.ai", "rack=sometimes")
        self.assertEqual(r.returncode, 2)
        self.assertIn("rules.rack is allow, ask or deny", r.stderr)
        # the list is all its court reaches; any is a * the shell does not expand; none empties it
        self.assertIn("egress  developer.nvidia.com, docs.vllm.ai (and nothing else)", self.bb("agents", "rules", "ops").stdout)
        r = self.bb("agents", "rules", "ops", "egress=any")
        self.assertIn("egress  any public site (your own network is refused)", r.stdout)
        self.assertEqual(json.loads(self.bb("agents", "show", "ops", "--json").stdout)["agent"]["rules"]["egress"],
                         ["developer.nvidia.com", "docs.vllm.ai", "*"])
        self.assertIn("egress  none (nothing outside is reachable)", self.bb("agents", "rules", "ops", "egress=none").stdout)
        self.assertIn("egress  docs.vllm.ai (and nothing else)", self.bb("agents", "rules", "ops", "egress=+docs.vllm.ai,-any").stdout)

    def test_5_off_on_router_and_rm(self):
        self.assertIn("ops is off", self.bb("agents", "off", "ops").stderr)
        self.assertIn("off", self.bb("agents", "ls").stdout)
        self.bb("agents", "on", "ops")
        r = self.bb("agents", "router")
        self.assertIn("glm-5.3-flash", r.stdout)
        self.assertIn("auto, a goal:", r.stdout)
        r = self.bb("agents", "rm", "ops", "--yes")
        self.assertIn("its folder is kept at", r.stderr)
        self.assertNotIn("ops  ", self.bb("agents", "ls").stdout)


class CommandTableTest(unittest.TestCase):
    def test_every_command_has_its_handler_and_route(self):
        import bb
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as f:
            src = f.read()
        for c in commands.cli_commands():
            self.assertIn(c["cli"].split()[0], bb.HANDLERS, c)
        with open(os.path.join(ROOT, "bb.py"), encoding="utf-8") as f:
            bb_src = f.read()
        for c in commands.slash_commands():
            self.assertIn('word == "%s"' % c["slash"], bb_src, c)
        for route in commands.routes():
            method, path = route.split(" ", 1)
            stem = path.split("<id>")[0].rstrip("/")
            self.assertIn(stem, src, route)


class TwoAtOnceTest(unittest.TestCase):
    """bb starts a server when none runs. Two bb at the same moment each start one, and one server wins
    the data folder: the bb whose own server lost waits for that one and uses it."""

    def test_two_bb_started_together_both_get_their_answer(self):
        # the app's own layout (a home, its data in it, the config a first start writes): the server bb
        # starts is then the headless app, as an installed bb's is, and the one that loses the folder
        # leaves before the winner answers
        home = tempfile.mkdtemp()
        data = os.path.join(home, "data")
        env = dict(bb_env(data), BYTEBUNKER_HOME=home, BYTEBUNKER_LOCAL_RACK="off")      # (no rack of this computer's)
        try:
            procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "bb.py"), "models"], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, env=env) for _ in range(2)]
            said = [p.communicate(timeout=90) for p in procs]
            self.assertEqual([p.returncode for p in procs], [0, 0], said)
        finally:
            try:
                with open(os.path.join(data, "instance.json")) as f:
                    os.kill(json.load(f)["pid"], signal.SIGTERM)
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
            shutil.rmtree(home, ignore_errors=True)

    def connect(self, finds):
        """bb.connect() with a server of its own that has left already (it lost the folder to another, or it
        broke as it started), while find() answers what finds says, in turn, then nothing. The clock is a
        stand-in: a wait costs no time, and says how long it would have been. (what came back, seconds waited)."""
        import types
        from unittest import mock
        import bb
        data = tempfile.mkdtemp()
        answers, clock = list(finds), [1000.0]
        gone = mock.Mock()
        gone.poll.return_value = 2
        fake = types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        try:
            with mock.patch.dict(os.environ, {"BYTEBUNKER_DATA": data}), mock.patch.object(bb, "time", fake), \
                    mock.patch.object(bb.subprocess, "Popen", return_value=gone), \
                    mock.patch.object(bb.instancemod, "find", side_effect=lambda d: answers.pop(0) if answers else None):
                try:
                    return bb.connect(), clock[0] - 1000.0
                except bb.BBError as e:
                    return e, clock[0] - 1000.0
        finally:
            shutil.rmtree(data, ignore_errors=True)

    def test_the_bb_whose_own_server_has_left_waits_for_the_one_that_answers(self):
        import bb
        got, waited = self.connect([None, None, None, {"port": 4321, "token": "t"}])
        self.assertIsInstance(got, bb.Server, got)
        self.assertEqual(got.port, 4321)

    def test_it_fails_only_at_the_deadline_and_says_how_long_it_waited(self):
        import bb
        got, waited = self.connect([])
        self.assertIsInstance(got, bb.BBError)
        self.assertEqual(got.code, bb.EXIT_NO_SERVER)
        self.assertGreaterEqual(waited, 30)
        self.assertIn("none answered in 30 s", str(got))


@unittest.skipIf(os.name == "nt", "a controlling terminal, and a pty to stand for it, are POSIX")
class AskAtTheTerminalTest(unittest.TestCase):
    # Run as a process of its own (a pty is made by forking, which a test process with threads should not do):
    # its child has the pty as its controlling terminal and something that is not a terminal as standard input,
    # as bb has behind a pipe, and asks through bb.ask_user. Says what the terminal showed and what came back.
    DRIVER = r'''
import json, os, pty, select, sys, time
root, answer = sys.argv[1], sys.argv[2]
pid, master = pty.fork()
if pid == 0:
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    code = ("import sys; sys.path.insert(0, %r); import bb; "
            "open(%r, 'w').write(repr(bb.ask_user(bb.Out(color=False), 'go ahead? [y/N] ')))" % (root, answer))
    os.execv(sys.executable, [sys.executable, "-c", code])
seen, typed, status, deadline = b"", False, None, time.time() + 30
while status is None and time.time() < deadline:
    if select.select([master], [], [], 0.2)[0]:
        try:
            seen += os.read(master, 4096)
        except OSError:
            pass
    if not typed and b"[y/N]" in seen:
        os.write(master, b"yes\n")
        typed = True
    done, st = os.waitpid(pid, os.WNOHANG)
    if done:
        status = st
if status is None:
    os.kill(pid, 9)
    os.waitpid(pid, 0)
print(json.dumps({"shown": seen.decode("utf-8", "replace"), "typed": typed}))
'''

    def test_a_question_is_asked_on_the_terminal_when_standard_input_is_not_one(self):
        tmp = tempfile.mkdtemp()
        answer = os.path.join(tmp, "answer")
        try:
            r = subprocess.run([sys.executable, "-c", self.DRIVER, ROOT, answer], capture_output=True, text=True, timeout=60,
                               env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", BB_INTERACTIVE="1"))
            said = json.loads(r.stdout)
            self.assertIn("go ahead? [y/N]", said["shown"], r.stderr)
            with open(answer) as f:
                self.assertEqual(f.read(), "'yes'")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class HistoryFileTest(unittest.TestCase):
    def test_with_a_data_folder_of_its_own_the_chat_history_stays_beside_it(self):
        import bb
        from unittest import mock
        home = tempfile.mkdtemp()
        data = os.path.join(home, "install", "data")
        try:
            with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home, "BYTEBUNKER_DATA": data}):
                os.environ.pop("BYTEBUNKER_HOME", None)
                self.assertEqual(bb.history_file(), os.path.join(home, "install", "history"))      # not the default home
                os.environ["BYTEBUNKER_HOME"] = os.path.join(home, "elsewhere")
                self.assertEqual(bb.history_file(), os.path.join(home, "elsewhere", "history"))
                del os.environ["BYTEBUNKER_HOME"], os.environ["BYTEBUNKER_DATA"]
                self.assertEqual(bb.history_file(), os.path.join(bb.paths.home_dir(), "history"))
        finally:
            shutil.rmtree(home, ignore_errors=True)


class UpdateCliTest(unittest.TestCase):
    """bb update --apply, against a stand-in for the server that says what POST /api/update/apply says: its
    phases, "ready" when the new version is in place, and an end that carries no exit code."""

    WORKED = [{"run": "update-1", "kind": "update"}, {"phase": "download", "got": 0, "total": 2000000},
              {"phase": "download", "got": 2000000, "total": 2000000}, {"phase": "verify"}, {"phase": "unpack"},
              {"phase": "ready", "version": "9.9.9"}, {"phase": "done", "exit": None, "killed": False}]
    WHY = "the download does not match the checksum its release publishes: nothing was changed"
    FAILED = [{"run": "update-1", "kind": "update"}, {"phase": "download", "got": 0, "total": 2000000}, {"phase": "verify"},
              {"error": WHY}, {"error": WHY}, {"phase": "done", "exit": None, "killed": "error"}]

    def update(self, frames, *flags, newer=True):
        import contextlib
        import io
        from unittest import mock
        import bb
        asked = []

        class Srv:
            def get(self, path):
                return {"current": "1.0.0", "latest": "9.9.9", "newer": newer, "can_update": True, "why_not": None, "page": ""}

            def stream(self, method, path, body=None):
                asked.append((method, path))
                for f in frames:
                    if f is KeyboardInterrupt:
                        raise KeyboardInterrupt
                    yield {"data": json.dumps(f)}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(bb, "connect", lambda **kw: Srv()), mock.patch.dict(os.environ, {"BB_INTERACTIVE": "0"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bb.cmd_update(bb.parser().parse_args(["update"] + list(flags)), bb.Out(color=False))
        return code, out.getvalue(), err.getvalue(), asked

    def test_it_asks_first_and_does_nothing_when_nobody_can_answer(self):
        code, out, err, asked = self.update(self.WORKED, "--apply")
        self.assertEqual((code, asked), (4, []), err)
        self.assertIn("--yes", err)

    def test_an_update_that_worked_shows_its_phases_and_exits_0(self):
        code, out, err, asked = self.update(self.WORKED, "--apply", "--yes")
        self.assertEqual((code, asked), (0, [("POST", "/api/update/apply")]), err)
        for words in ("downloading 9.9.9", "checking it against the checksum", "unpacking it", "ready: ByteBunker closes now"):
            self.assertIn(words, err)
        self.assertIn("9.9.9", out)

    def test_an_update_that_failed_says_why_once_and_exits_1(self):
        code, out, err, asked = self.update(self.FAILED, "--apply", "--yes")
        self.assertEqual((code, err.count(self.WHY)), (1, 1), err)

    def test_json_is_the_one_thing_on_stdout(self):
        code, out, err, asked = self.update(self.WORKED, "--apply", "--yes", "--json")
        self.assertEqual((code, json.loads(out)["ok"], json.loads(out)["latest"]), (0, True, "9.9.9"))
        code, out, err, asked = self.update(self.FAILED, "--apply", "--yes", "--json")
        self.assertEqual((code, json.loads(out)["ok"], json.loads(out)["error"]), (1, False, self.WHY))
        code, out, err, asked = self.update(self.WORKED, "--apply", "--yes", "--json", newer=False)
        self.assertEqual((code, json.loads(out)["updated"], asked), (0, False, []))

    def test_ctrl_c_says_the_update_goes_on_in_the_app(self):
        code, out, err, asked = self.update(self.WORKED[:2] + [KeyboardInterrupt], "--apply", "--yes")
        self.assertEqual(code, 3)
        self.assertIn("the update goes on in the app", err)
        self.assertIn("bb runs stop update-1", err)


class HealthCliTest(unittest.TestCase):
    """bb health in words, with a stand-in monitor sampled every second: its machines, and an alert as it fires."""

    @classmethod
    def setUpClass(cls):
        from test_health import node
        from test_monitors import FakeMonitor
        cls.nodes = [node(name="box")]
        cls.mon = FakeMonitor("tok", cls.nodes)
        cls.data = tempfile.mkdtemp()
        cls.srv = Server(cls.data, {"monitors": [{"name": "rack", "url": cls.mon.url, "token": "tok", "enabled": True}],
                                    "alerts": {"engine_down": {"minutes": 0}}},
                         env={"BYTEBUNKER_POLL_CAP_S": "1", "BYTEBUNKER_LOCAL_RACK": "off"})

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.mon.close()
        shutil.rmtree(cls.data, ignore_errors=True)

    def bb(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, "bb.py")] + list(args), capture_output=True, text=True,
                              timeout=60, env=bb_env(self.data))

    def until(self, fn, what, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.srv.request("GET", "/api/health?window=600")[1]
            if fn(d):
                return d
            time.sleep(0.2)
        self.fail("never saw %s: %r" % (what, d))

    def test_the_machines_and_an_alert_in_words(self):
        d = self.until(lambda d: d.get("last") and d.get("nodes") and d["nodes"][0]["samples"] >= 1, "a sample")
        r = self.bb("health")
        self.assertEqual(r.returncode, 0, r.stderr)                 # sampled, and it still answers
        self.assertIn("no alerts firing", r.stdout)
        row = next(l.split() for l in r.stdout.splitlines() if l.startswith("box"))
        self.assertEqual((row[1], row[2], row[3]), ("ok", "90.0%", self.nodes[0]["engines"][0]["models"][0]), r.stdout)
        # the engine stops answering: the alert is there in the API's own words, and bb exits 1
        self.nodes[0]["engines"][0]["ok"] = False
        d = self.until(lambda d: d["alerts"]["firing"], "the alert")
        text = d["alerts"]["firing"][0]["text"]
        self.assertTrue(text)
        r = self.bb("health")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("! engine_down on box: " + text, r.stdout)
        self.assertEqual(self.bb("health", "--alerts").returncode, 1)


if __name__ == "__main__":
    unittest.main()
