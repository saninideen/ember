"""Ember core for Linux: the localhost HTTP server and session store.

The wire protocol (events, long-polls, token file) follows Glaude by Vaseem Cholakkan (MIT), whose macOS app
this started as a Linux port of. No GUI imports here.
"""
import glob
import json
import os
import secrets
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request
from urllib.parse import parse_qs, urlparse

PREFERRED_PORT = 47822
WAIT_TIMEOUT = 120  # a question/permission card waits this long, then the terminal takes it
POLL_TIMEOUT = 25  # every long-poll answers within this: the mod's fetches give up at 30 s
MAX_ITEMS = 300
HOME_DIR = os.path.join(os.path.expanduser("~"), ".ember")


def _write_private(name, text):
    os.makedirs(HOME_DIR, exist_ok=True)
    path = os.path.join(HOME_DIR, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def load_or_create_token():
    try:
        with open(os.path.join(HOME_DIR, "token")) as f:
            token = f.read().strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_hex(32)
    _write_private("token", token)
    return token


def permission_detail(tool, tool_input):
    for key in ("command", "file_path", "notebook_path", "url"):
        if isinstance(tool_input.get(key), str):
            return tool_input[key]
    return json.dumps(tool_input, indent=2, sort_keys=True)


VERBS = {"edit": "Edited", "bash": "Ran", "read": "Read", "search": "Searched", "web": "Fetched",
         "agent": "Delegated", "tool": "Used"}


def tool_item(data, s):
    """(symbol, text, diff) for a PostToolUse event; updates the session's turn counters."""
    tool = data.get("tool_name") or "Tool"
    inp = data.get("tool_input") or {}
    path = inp.get("file_path") or inp.get("notebook_path") or ""
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        rel = s.relative(path)
        if rel not in s.turn_files:
            s.turn_files.append(rel)
        diff = None
        if isinstance(data.get("added"), int) and isinstance(data.get("removed"), int):
            diff = {"added": data["added"], "removed": data["removed"],
                    "hunks": data.get("patch") or [], "truncated": bool(data.get("patch_truncated"))}
            s.turn_added += diff["added"]
            s.turn_removed += diff["removed"]
        return ("edit", rel, diff)
    if tool == "Bash":
        s.turn_commands += 1
        return ("bash", (inp.get("command") or "").split("\n")[0], None)
    if tool == "Read":
        return ("read", s.relative(path), None)
    if tool in ("Grep", "Glob"):
        return ("search", inp.get("pattern") or tool, None)
    if tool in ("WebFetch", "WebSearch"):
        return ("web", inp.get("url") or inp.get("query") or tool, None)
    if tool in ("Task", "Agent"):
        return ("agent", inp.get("description") or "Agent", None)
    parts = tool.split("__")
    label = f"{parts[1]} · {'__'.join(parts[2:])}" if len(parts) >= 3 and parts[0] == "mcp" else tool
    return ("tool", label, None)


HISTORY_BYTES = 3_000_000  # only the end of a transcript is read: the recent history is what matters


def load_history(sid):
    """Recent chat items for a session, from Claude Code's own transcript, so a session that was
    already running when Ember started isn't blank. Same item shapes as live events, minus diffs."""
    files = glob.glob(os.path.join(os.path.expanduser("~"), ".claude", "projects", "*", f"{sid}.jsonl"))
    if not files:
        return []
    items = []
    try:
        with open(files[0], "rb") as f:
            f.seek(0, os.SEEK_END)
            start = max(0, f.tell() - HISTORY_BYTES)
            f.seek(start)
            lines = f.read().splitlines()
        if start:
            lines = lines[1:]  # the first line is cut in half
    except OSError:
        return []
    scratch = Session(sid)  # tool_item wants a session to count into; the counts are dropped
    for line in lines:
        if b'"user"' not in line and b'"assistant"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") not in ("user", "assistant") or d.get("isMeta") or d.get("isSidechain"):
            continue
        scratch.cwd = d.get("cwd") or scratch.cwd
        content = (d.get("message") or {}).get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        if d["type"] == "user":
            text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
            if text and not text.startswith("<"):  # <command-…>, <system-reminder>… are the engine's
                items.append({"kind": "user", "text": text})
        else:
            for b in blocks:
                if b.get("type") == "text" and b.get("text", "").strip():
                    items.append({"kind": "assistant", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    symbol, text, _ = tool_item({"tool_name": b.get("name"), "tool_input": b.get("input")}, scratch)
                    items.append({"kind": "tool", "symbol": symbol, "text": text, "diff": None})
    return items[-MAX_ITEMS:]


class Session:
    def __init__(self, sid, pid=0, cwd=""):
        self.id, self.pid, self.cwd = sid, pid, cwd
        self.state = "idle"  # idle | working | needs | done
        self.items = []  # dicts: {kind: user|assistant|tool|summary, ...}
        self.pending = None  # {kind: permission|questions|terminal, key, ...}
        self.turn_files, self.turn_commands, self.turn_added, self.turn_removed = [], 0, 0, 0
        self.unseen_done = False
        self.tty = self.launch_dir = ""
        self.context_percent = None
        self.last_activity = time.time()
        self.echoes = []  # replies sent from Ember not yet seen again as UserPromptSubmit
        self.working_since = 0.0  # when the current turn began, for "working for 42s" and "worked for 3m"
        self.activity = ""  # the last thing the session did ("Ran pytest -q"), or "Thinking…"

    @property
    def name(self):
        return os.path.basename(self.cwd.rstrip("/")) or "session"

    def relative(self, path):
        prefix = self.cwd if self.cwd.endswith("/") else self.cwd + "/"
        return path[len(prefix):] if path.startswith(prefix) else path

    def reset_turn(self):
        self.turn_files, self.turn_commands, self.turn_added, self.turn_removed = [], 0, 0, 0

    def clear_terminal_card(self):
        if self.pending and self.pending["kind"] == "terminal":
            self.pending = None
            if self.state == "needs":
                self.state = "working"


class Request:
    """A question/permission the mod long-polls for."""

    def __init__(self, session_id, pending):
        self.session_id, self.pending = session_id, pending
        self.event = threading.Event()  # set once answered or gone
        self.answer = None  # None + event set = gone


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.sessions = {}  # insertion-ordered
        self.requests = {}
        self.reply_queue = {}  # session -> [text]
        self.reply_cond = threading.Condition(self.lock)
        self.reply_gen = {}  # session -> id of the newest poller; older ones return 204
        self.reply_seen = {}  # session -> last time its mod polled
        self.notify_mode = "ember"
        self.plan_limits = []  # [{kind, percent, resets_at}]
        self.selected_id = None
        self.chat_visible = False
        # Hooks set by the UI; called without the lock held, possibly from server threads.
        self.on_change = lambda: None
        self.on_done = lambda session: None
        self.on_needs_you = lambda session, title: None
        self.schedule = self._schedule
        self.ended = set()  # sessions that sent SessionEnd: a late poll must not bring them back

    @staticmethod
    def _schedule(seconds, fn):
        t = threading.Timer(seconds, fn)
        t.daemon = True  # a pending card timer must not keep the process alive after Quit
        t.start()

    # ---- queries -------------------------------------------------------------------
    def selected(self):
        return self.sessions.get(self.selected_id) or next(iter(self.sessions.values()), None)

    def aggregate(self):
        ss = list(self.sessions.values())
        if any(s.pending or s.state == "needs" for s in ss):
            return "needs"
        if any(s.state == "working" for s in ss):
            return "working"
        if any(s.unseen_done for s in ss):
            return "done"
        return "idle"

    def can_reply(self, sid):
        return time.time() - self.reply_seen.get(sid, 0) < POLL_TIMEOUT + 3  # a live mod re-polls at once

    def select(self, sid):
        self.selected_id = sid
        self.mark_seen()

    def mark_seen(self):
        with self.lock:
            s = self.selected()
            if self.chat_visible and s:
                s.unseen_done = False
        self.on_change()

    # ---- events from the mod -------------------------------------------------------
    def ensure(self, sid, pid=0, cwd=""):
        s = self.sessions.get(sid)
        if not s:
            s = self.sessions[sid] = Session(sid, pid, cwd)
            s.items = load_history(sid)
        else:
            if pid and s.pid != pid:
                s.pid = pid
            if not s.cwd and cwd:
                s.cwd = cwd
        return s

    def handle_event(self, data):
        sid = data.get("session_id") or ""
        if not sid:
            return
        event = data.get("hook_event_name") or ""
        fire = None
        with self.lock:
            if event == "SessionEnd":
                self._end_session(sid)
            else:
                self.ended.discard(sid)
                s = self.ensure(sid, data.get("pid") or 0, data.get("cwd") or "")
                self._absorb_context(s, data)
                if event == "UserPromptSubmit":
                    prompt = data.get("prompt") or ""
                    if prompt.strip() in s.echoes:
                        s.echoes.remove(prompt.strip())
                    elif not (s.items and s.items[-1] == {"kind": "user", "text": prompt}):  # not in the backfill already
                        s.items.append({"kind": "user", "text": prompt})
                    s.clear_terminal_card()
                    if s.state != "working":
                        s.working_since = time.time()
                    s.state, s.unseen_done = "working", False
                    s.activity = "Thinking…"
                    s.reset_turn()
                elif event == "PostToolUse":
                    symbol, text, diff = tool_item(data, s)
                    s.items.append({"kind": "tool", "symbol": symbol, "text": text, "diff": diff})
                    s.activity = f"{VERBS.get(symbol, 'Used')} {text}"
                    s.clear_terminal_card()
                    if not s.pending:
                        s.state = "working"
                        s.working_since = s.working_since or time.time()
                elif event == "PermissionAsk":
                    tool = data.get("tool_name") or "tool"
                    fire = self._terminal_card(s, f"Allow {tool}?",
                                               permission_detail(tool, data.get("tool_input") or {}))
                elif event == "ToolRunning":
                    s.clear_terminal_card()
                elif event == "PlanReady":
                    fire = self._terminal_card(s, "Plan ready for approval",
                                               "Approve, edit or reject the plan in the terminal.")
                elif event == "Stop":
                    text = data.get("last_assistant_message")
                    if text:
                        s.items.append({"kind": "assistant", "text": text})
                    seconds = round(time.time() - s.working_since) if s.working_since else None
                    s.items.append({"kind": "summary", "files": list(s.turn_files), "commands": s.turn_commands,
                                    "added": s.turn_added, "removed": s.turn_removed, "seconds": seconds})
                    s.working_since, s.activity = 0.0, ""
                    s.clear_terminal_card()
                    s.state = "done"
                    s.unseen_done = not (self.chat_visible and self.selected() is s)
                    fire = lambda: self.on_done(s)
                del s.items[:-MAX_ITEMS]
        if fire:
            fire()
        self.on_change()

    def _absorb_context(self, s, data):
        if isinstance(data.get("notify"), str):
            self.notify_mode = data["notify"]
        if data.get("tty"):
            s.tty = data["tty"]
        if data.get("launch_dir"):
            s.launch_dir = data["launch_dir"]
        usage = data.get("usage") or {}
        if isinstance(usage.get("contextPercent"), (int, float)):
            s.context_percent = usage["contextPercent"]
        s.last_activity = time.time()
        limits = [{"kind": l["kind"], "percent": l["percentUsed"], "resets_at": l.get("resetsAt")}
                  for l in usage.get("limits") or [] if "kind" in l and "percentUsed" in l]
        if limits:
            self.plan_limits = limits

    def _terminal_card(self, s, title, detail):
        if s.pending and s.pending.get("key"):
            self._finish(s.pending["key"], None)
        s.pending = {"kind": "terminal", "key": None, "title": title, "detail": detail}
        s.state = "needs"
        return lambda: self.on_needs_you(s, title)

    def _end_session(self, sid):
        for key, r in list(self.requests.items()):
            if r.session_id == sid:
                self._finish(key, None)
        self.reply_queue.pop(sid, None)
        self.reply_seen.pop(sid, None)
        self.reply_gen[sid] = object()  # releases a waiting poller
        self.reply_cond.notify_all()
        self.sessions.pop(sid, None)
        self.ended.add(sid)

    # ---- questions and permissions the mod waits on --------------------------------
    def open_request(self, key, data):
        sid = data.get("session_id")
        if not sid:
            return
        with self.lock:
            if key in self.requests:
                return
            s = self.ensure(sid, data.get("pid") or 0, data.get("cwd") or "")
            tool = data.get("tool_name") or "tool"
            inp = data.get("tool_input") or {}
            if data.get("hook_event_name") == "Questions":
                title = "Claude has a question"
                pending = {"kind": "questions", "key": key, "questions": [
                    {"text": q.get("question", ""), "header": q.get("header", ""),
                     "multi": bool(q.get("multiSelect")),
                     "options": [{"label": o.get("label", ""), "description": o.get("description", "")}
                                 for o in q.get("options") or []]}
                    for q in inp.get("questions") or []]}
            else:
                title = f"Allow {tool}?"
                pending = {"kind": "permission", "key": key, "tool": tool,
                           "detail": permission_detail(tool, inp)}
            if s.pending and s.pending.get("key"):  # a newer prompt replaces an older one
                self._finish(s.pending["key"], None)
            self.requests[key] = Request(sid, pending)
            s.pending, s.state = pending, "needs"
        self.schedule(WAIT_TIMEOUT, lambda: self.finish(key, None))
        self.on_needs_you(s, title)
        self.on_change()

    def poll_request(self, key):
        """Blocks up to POLL_TIMEOUT: ('answered', answer) | ('waiting', None) | ('gone', None)."""
        r = self.requests.get(key)
        if not r:
            return ("gone", None)
        if not r.event.wait(POLL_TIMEOUT):
            return ("waiting", None)
        with self.lock:
            self.requests.pop(key, None)
        return ("answered", r.answer) if r.answer is not None else ("gone", None)

    def finish(self, key, answer):
        with self.lock:
            self._finish(key, answer)
        self.on_change()

    def _finish(self, key, answer):
        r = self.requests.get(key)
        if not r or r.event.is_set():
            return
        s = self.sessions.get(r.session_id)
        if s and s.pending is r.pending:
            s.pending = None
            if s.state == "needs":
                s.state = "working"
        r.answer = answer
        r.event.set()

    def answer_permission(self, key, allow):
        self.finish(key, {"decision": "allow" if allow else "deny"})

    def answer_questions(self, key, answers):
        self.finish(key, {"answers": answers})

    # ---- replies typed in Ember ---------------------------------------------------
    def poll_reply(self, sid, cwd="", pid=0):
        """Blocks up to POLL_TIMEOUT for a reply to hand to the session's mod; None for none."""
        with self.reply_cond:
            if sid and sid not in self.ended:
                self.ensure(sid, pid, cwd)
            gen = self.reply_gen[sid] = object()
            self.reply_cond.notify_all()  # an older poller of this session returns
            deadline = time.time() + POLL_TIMEOUT
            try:
                while True:
                    self.reply_seen[sid] = time.time()
                    queue = self.reply_queue.get(sid)
                    if queue:
                        return queue.pop(0)
                    left = deadline - time.time()
                    if left <= 0 or self.reply_gen.get(sid) is not gen:
                        return None
                    self.reply_cond.wait(left)
            finally:
                if sid not in self.sessions:  # an ended session leaves nothing behind
                    self.reply_seen.pop(sid, None)
                    if self.reply_gen.get(sid) is gen:
                        del self.reply_gen[sid]

    def send(self, text, sid):
        with self.reply_cond:
            s = self.sessions.get(sid)
            if not s or not self.can_reply(sid):
                return False
            s.items.append({"kind": "user", "text": text})
            s.echoes.append(text)
            if s.state != "working":
                s.working_since = time.time()
            s.state = "working"
            s.activity = "Thinking…"
            s.reset_turn()
            self.reply_queue.setdefault(sid, []).append(text)
            self.reply_cond.notify_all()
        self.on_change()
        return True

    def debug_state(self):
        with self.lock:
            sel = self.selected()
            return {"aggregate": self.aggregate(), "notifyMode": self.notify_mode, "selected": sel.name if sel else None, "panelOpen": self.chat_visible,
                    "waitingRequests": len(self.requests),
                    "planLimits": [f"{l['kind']} {l['percent']}%" for l in self.plan_limits],
                    "sessions": [{"id": s.id, "pid": s.pid, "name": s.name, "state": s.state,
                                  "pending": s.pending["kind"] if s.pending else None,
                                  "canReply": self.can_reply(s.id), "tty": s.tty,
                                  "launchDir": s.launch_dir, "items": len(s.items)}
                                 for s in self.sessions.values()]}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # one request per connection

    def log_message(self, *a):
        pass

    def _respond(self, status, body=None):
        data = json.dumps(body).encode() if body is not None else b""
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            if data:
                self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            return False  # the poller went away
        return True

    def _body(self):
        try:
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return {}

    def _handle(self, method):
        server = self.server
        if not secrets.compare_digest(self.headers.get("X-Ember-Token", ""), server.token):
            return self._respond(403)
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        store, route = server.store, (method, url.path)
        if route == ("POST", "/event"):
            store.handle_event(self._body())
            self._respond(200)
        elif route == ("POST", "/wait"):
            if not q.get("request"):
                return self._respond(404)
            store.open_request(q["request"], self._body())
            self._poll_request(q["request"])
        elif route == ("GET", "/wait/next"):
            self._poll_request(q.get("request", ""))
        elif route == ("POST", "/cancel"):
            store.finish(q.get("request", ""), None)
            self._respond(200)
        elif route == ("GET", "/reply/next"):
            sid = q.get("session", "")
            try:
                pid = int(q.get("pid") or 0)
            except ValueError:
                pid = 0
            text = store.poll_reply(sid, q.get("cwd", ""), pid)
            if text is None:
                self._respond(204)
            elif not self._respond(200, {"text": text}):
                with store.reply_cond:  # undeliverable: keep it for the next poll
                    store.reply_queue.setdefault(sid, []).insert(0, text)
        elif route == ("GET", "/state"):
            self._respond(200, store.debug_state())
        else:
            self._respond(404)

    def _poll_request(self, key):
        outcome, answer = self.server.store.poll_request(key)
        if outcome == "answered":
            self._respond(200, answer)
        else:
            self._respond(202 if outcome == "waiting" else 204)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


class AlreadyRunning(Exception):
    pass


def _is_ember(port, token):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/state", headers={"X-Ember-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def start_server(store, token, port=PREFERRED_PORT):
    """Starts the server on 127.0.0.1 in a thread. If our own app already holds the port,
    raises AlreadyRunning (a second app would steal the mod's port file); if something else
    holds it, falls back to a free port. Returns the server."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    except OSError:
        if port and _is_ember(port, token):
            raise AlreadyRunning(port)
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    server.store, server.token = store, token
    _write_private("port", str(server.server_address[1]))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
