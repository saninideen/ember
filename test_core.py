import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

os.environ["HOME"] = tempfile.mkdtemp()  # keep the test out of the real ~/.ember
import ember_core as core  # noqa: E402


class CoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        core.POLL_TIMEOUT = 1
        cls.store = core.Store()
        cls.token = core.load_or_create_token()
        cls.server = core.start_server(cls.store, cls.token, port=0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    def call(self, method, path, body=None, token=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Ember-Token": token or self.token})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, ""

    def event(self, name, sid="s1", **fields):
        return self.call("POST", "/event", {"session_id": sid, "cwd": "/w/proj", "pid": 7,
                                            "tty": "/dev/pts/3", "hook_event_name": name, **fields})

    def test_token_and_port_files(self):
        self.assertEqual(self.call("GET", "/state", token="wrong")[0], 403)
        port = open(os.path.join(core.HOME_DIR, "port")).read()
        self.assertEqual(int(port), self.server.server_address[1])
        self.assertEqual(os.stat(os.path.join(core.HOME_DIR, "token")).st_mode & 0o777, 0o600)

    def test_turn_lifecycle(self):
        self.event("UserPromptSubmit", prompt="hi")
        self.assertEqual((self.store.sessions["s1"].activity, self.store.sessions["s1"].working_since > 0), ("Thinking…", True))
        self.event("PostToolUse", tool_name="Edit", tool_input={"file_path": "/w/proj/a.py"},
                   added=2, removed=1, patch=[{"oldStart": 1, "newStart": 1, "lines": ["-x", "+y", "+z"]}])
        self.event("PostToolUse", tool_name="Bash", tool_input={"command": "ls\nmore"})
        self.assertEqual(self.store.sessions["s1"].state, "working")
        self.assertEqual(self.store.sessions["s1"].activity, "Ran ls")  # the last step, for the working indicator
        self.event("Stop", last_assistant_message="done", usage={"contextPercent": 12.5, "limits": [
            {"kind": "five_hour", "percentUsed": 30.0, "resetsAt": None}]})
        s = self.store.sessions["s1"]
        self.assertEqual((s.state, s.context_percent, s.tty), ("done", 12.5, "/dev/pts/3"))
        summary = dict(s.items[-1])
        self.assertIsInstance(summary.pop("seconds"), int)  # how long the turn took
        self.assertEqual(summary, {"kind": "summary", "files": ["a.py"], "commands": 1, "added": 2, "removed": 1})
        self.assertEqual(self.store.plan_limits[0]["percent"], 30.0)
        self.event("SessionEnd")
        self.assertNotIn("s1", self.store.sessions)

    def test_permission_wait_answered_between_polls(self):
        body = {"session_id": "s2", "cwd": "/w/p", "hook_event_name": "Permission",
                "tool_name": "Bash", "tool_input": {"command": "rm x"}}
        self.assertEqual(self.call("POST", "/wait?request=r1", body)[0], 202)  # nobody answered yet
        self.assertEqual(self.store.sessions["s2"].pending["detail"], "rm x")
        self.store.answer_permission("r1", True)  # answered while the mod is between polls
        status, text = self.call("GET", "/wait/next?request=r1")
        self.assertEqual((status, json.loads(text)), (200, {"decision": "allow"}))
        self.assertEqual(self.call("GET", "/wait/next?request=r1")[0], 204)  # consumed

    def test_cancel_releases_card(self):
        body = {"session_id": "s3", "hook_event_name": "Questions", "tool_input": {"questions": [
            {"question": "Pick", "options": [{"label": "A"}, {"label": "B"}]}]}}
        self.call("POST", "/wait?request=r2", body)
        self.assertEqual(self.store.sessions["s3"].pending["kind"], "questions")
        self.call("POST", "/cancel?request=r2")
        self.assertIsNone(self.store.sessions["s3"].pending)

    def test_reply_reaches_waiting_poller(self):
        got = {}
        t = threading.Thread(target=lambda: got.update(r=self.call("GET", "/reply/next?session=s4&cwd=/c&pid=1")))
        t.start()
        time.sleep(0.2)
        self.assertTrue(self.store.send("hello", "s4"))
        t.join()
        self.assertEqual((got["r"][0], json.loads(got["r"][1])), (200, {"text": "hello"}))
        self.event("UserPromptSubmit", sid="s4", prompt="hello")  # the echo isn't shown twice
        self.assertEqual(sum(i["kind"] == "user" for i in self.store.sessions["s4"].items), 1)
        self.assertEqual(self.call("GET", "/reply/next?session=s4")[0], 204)  # idle poll times out

    def test_card_expires_and_tells_the_mod(self):
        core.WAIT_TIMEOUT = 0.2
        try:
            self.call("POST", "/wait?request=r3", {"session_id": "s5", "hook_event_name": "Permission",
                                                   "tool_name": "Bash", "tool_input": {"command": "ls"}})
            time.sleep(0.5)
        finally:
            core.WAIT_TIMEOUT = 120
        self.assertIsNone(self.store.sessions["s5"].pending)
        self.assertEqual(self.call("GET", "/wait/next?request=r3")[0], 204)

    def test_session_end_clears_card_and_late_poll_does_not_resurrect(self):
        self.call("POST", "/wait?request=r4", {"session_id": "s6", "hook_event_name": "Permission",
                                               "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.event("SessionEnd", sid="s6")
        self.assertNotIn("s6", self.store.sessions)
        self.assertEqual(self.call("GET", "/wait/next?request=r4")[0], 204)
        self.assertEqual(self.call("GET", "/reply/next?session=s6&cwd=/c")[0], 204)
        self.assertNotIn("s6", self.store.sessions)
        self.assertNotIn("s6", self.store.reply_seen)

    def test_second_app_does_not_take_the_port(self):
        with self.assertRaises(core.AlreadyRunning):
            core.start_server(core.Store(), self.token, port=self.server.server_address[1])

    def test_history_is_loaded_from_the_transcript(self):
        d = os.path.join(os.path.expanduser("~"), ".claude", "projects", "-w-p")
        os.makedirs(d)
        rows = [{"type": "user", "cwd": "/w/p", "message": {"content": "<command-name>/model</command-name>"}},
                {"type": "user", "cwd": "/w/p", "message": {"content": "build it"}},
                {"type": "user", "isMeta": True, "message": {"content": "meta"}},
                {"type": "assistant", "cwd": "/w/p", "message": {"content": [
                    {"type": "thinking", "thinking": ""}, {"type": "text", "text": "ok"},
                    {"type": "tool_use", "name": "Edit", "input": {"file_path": "/w/p/a.py"}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
                {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "text", "text": "no"}]}}]
        with open(os.path.join(d, "hist1.jsonl"), "w") as f:
            f.write("\n".join(json.dumps(r) for r in rows) + "\n")
        self.event("UserPromptSubmit", sid="hist1", prompt="next")
        items = [(i["kind"], i.get("text")) for i in self.store.sessions["hist1"].items]
        self.assertEqual(items, [("user", "build it"), ("assistant", "ok"), ("tool", "a.py"), ("user", "next")])


if __name__ == "__main__":
    unittest.main()
