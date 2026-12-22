"""The Claude Code commands Ember's palette offers: the built-ins, plus the user's own commands and skills,
found on disk (user and project commands, user skills, and the commands and skills of installed plugins)."""
import glob
import os
import re
import time

BUILTIN = (
    ("/compact", "Summarize the conversation to free up context"),
    ("/context", "Show what is filling the context window"),
    ("/cost", "Show token usage and cost"),
    ("/model", "Switch the model"),
    ("/clear", "Clear the conversation"),
    ("/init", "Create a CLAUDE.md for this project"),
    ("/review", "Review a pull request"),
    ("/memory", "Edit Claude's memory files"),
    ("/config", "Open settings"),
    ("/permissions", "Manage tool permissions"),
    ("/agents", "Manage subagents"),
    ("/mcp", "Manage MCP servers"),
    ("/resume", "Resume a past conversation"),
    ("/rewind", "Rewind the conversation"),
    ("/status", "Show the current status"),
    ("/doctor", "Check the installation"),
    ("/export", "Export the conversation"),
    ("/add-dir", "Add a working directory"),
    ("/help", "Show help"),
)

_cache = {}  # cwd -> (when, commands): scanning the plugin cache is not free, and commands rarely change


def _describe(path):
    """The `description:` line of a command or skill file, trimmed; empty when there is none."""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(3000)
    except OSError:
        return ""
    found = re.search(r"^description:\s*(.+)$", head, re.M)
    return found.group(1).strip().strip("\"'")[:90] if found else ""


def custom_commands(cwd=""):
    """[(name, description)] from the user's own commands and skills and from installed plugins."""
    now = time.time()
    if cwd in _cache and now - _cache[cwd][0] < 30:
        return _cache[cwd][1]
    root = os.path.join(os.path.expanduser("~"), ".claude")
    found = {}

    def add(name, path):
        found.setdefault("/" + name, _describe(path))
    for path in glob.glob(os.path.join(root, "commands", "*.md")):
        add(os.path.basename(path)[:-3], path)
    if cwd:
        for path in glob.glob(os.path.join(cwd, ".claude", "commands", "*.md")):
            add(os.path.basename(path)[:-3], path)
    for path in glob.glob(os.path.join(root, "skills", "*", "SKILL.md")):
        add(os.path.basename(os.path.dirname(path)), path)
    # plugins/cache/<marketplace>/<plugin>/<version>/{commands/<name>.md, skills/<name>/SKILL.md}
    for path in glob.glob(os.path.join(root, "plugins", "cache", "*", "*", "*", "skills", "*", "SKILL.md")):
        parts = path.split(os.sep)
        add(f"{parts[-5]}:{parts[-2]}", path)
    for path in glob.glob(os.path.join(root, "plugins", "cache", "*", "*", "*", "commands", "*.md")):
        parts = path.split(os.sep)
        add(f"{parts[-4]}:{os.path.basename(path)[:-3]}", path)
    result = sorted(found.items())
    _cache[cwd] = (now, result)
    return result


def all_commands(cwd=""):
    builtin = dict(BUILTIN)
    return list(BUILTIN) + [(n, d) for n, d in custom_commands(cwd) if n not in builtin]


def match(query, commands, limit=8):
    """Commands whose name starts with `query` first, then those containing it. `query` has no leading slash."""
    q = query.lower()
    starts = [c for c in commands if c[0][1:].lower().startswith(q)]
    inside = [c for c in commands if q in c[0][1:].lower() and c not in starts]
    return (starts + inside)[:limit]
