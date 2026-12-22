import os
import tempfile
import unittest

os.environ["HOME"] = tempfile.mkdtemp()  # no real ~/.claude in the test
import ember_commands as cmds  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class CommandsTest(unittest.TestCase):
    def test_finds_user_project_and_plugin_commands_and_skills(self):
        home = os.path.expanduser("~/.claude")
        write(f"{home}/commands/deploy.md", "---\ndescription: Ship it\n---\nbody")
        write(f"{home}/skills/notes/SKILL.md", "---\nname: notes\ndescription: \"Take notes\"\n---\n")
        write(f"{home}/plugins/cache/mkt/ponytail/5.4/skills/ponytail-review/SKILL.md", "---\ndescription: Review a change\n---\n")
        write(f"{home}/plugins/cache/mkt/ponytail/5.4/commands/help.md", "---\ndescription: Ponytail help\n---\n")
        project = tempfile.mkdtemp()
        write(f"{project}/.claude/commands/lint.md", "no frontmatter")
        found = dict(cmds.custom_commands(project))
        self.assertEqual(found["/deploy"], "Ship it")
        self.assertEqual(found["/notes"], "Take notes")
        self.assertEqual(found["/ponytail:ponytail-review"], "Review a change")
        self.assertEqual(found["/ponytail:help"], "Ponytail help")
        self.assertEqual(found["/lint"], "")

    def test_matching_prefers_prefix_and_keeps_builtins_first(self):
        commands = cmds.all_commands()
        names = [n for n, _ in cmds.match("co", commands)]
        self.assertEqual(names[:3], ["/compact", "/context", "/cost"])  # prefix matches, in catalog order
        self.assertIn("/config", names)  # contains "co" at the start too
        self.assertEqual([n for n, _ in cmds.match("zzzz", commands)], [])
        self.assertEqual(cmds.match("", commands)[0][0], "/compact")  # a bare "/" lists the catalog

    def test_a_custom_command_never_shadows_a_builtin(self):
        write(os.path.expanduser("~/.claude/commands/compact.md"), "description: mine")
        cmds._cache.clear()
        self.assertEqual(sum(1 for n, _ in cmds.all_commands() if n == "/compact"), 1)


if __name__ == "__main__":
    unittest.main()
