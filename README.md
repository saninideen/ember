# Ember

A floating companion for [Claude Code](https://code.claude.com) on Linux. A small bubble sits on top of your
windows and shows what your Claude Code sessions are doing. Click it and it grows into a chat panel where you
can read, reply, answer questions, approve tool calls and run `/commands`, without going back to the terminal.

Python 3 + libadwaita (GTK4) + libnotify. No pip packages. Warm dark and light themes follow the system.

## Install

Needs Claude Code 2.1.301+, `python3-gi`, `gir1.2-adw-1` (libadwaita 1.4+) and `gir1.2-notify-0.7`
(all present on a stock Ubuntu 24.04 desktop). Optional: `canberra-gtk-play` (sounds), `wmctrl` (raise a terminal on X11).

```bash
git clone <this repo> ~/ember && cd ~/ember
./install.sh --autostart            # app-menu entry, and start at login (drop the flag to skip that)
claude plugin marketplace add ~/ember
claude plugin install ember@ember   # the plugin that connects each session to the app
```

Then start Ember from the app menu (or `python3 ~/ember/ember.py`) and run `/reload-plugins` in sessions that
were already open. Sessions appear in the panel after their first prompt.

## Using it

- **The bubble:** an orange ring and dot spinner while Claude works, an amber ping when it needs you, a green burst
  when a turn finishes; the badge counts open sessions. **Click** it and the same shape grows into the panel from
  its corner. The collapse button, Esc or the bubble closes it. **Drag** the bubble anywhere, or the open panel by
  its header; the position is remembered. Right-click the bubble for settings.
- **The panel:** a session sidebar, the conversation, and plan-usage bars. Replies render headings, lists, tables,
  code blocks and links, with copy buttons on hover. Tool steps are rows, and edits expand to a `+N −M` diff.
- **Working indicator:** while a turn runs you see the last step Claude took and a live timer; finished turns say
  "Done · worked 3m 12s". (The plugin reports steps after they finish, so this is the last *completed* step.)
- **Replying:** Enter sends, Shift+Enter adds a line, ↑/↓ recall earlier messages, and each session keeps its own
  unsent draft. Type `/` for a palette of commands: Claude Code's built-ins, your `~/.claude/commands`, and the
  skills and commands of your plugins (↑/↓ choose, Tab or Enter completes, Esc closes it).
- **Questions and permissions** show as cards in the panel and as notification buttons (Allow, Deny, options).
- **History:** when Ember first sees a session it loads the recent conversation from Claude Code's own transcript
  (`~/.claude/projects/*/<session>.jsonl`), so sessions that were already running are not blank.

## Notes and limits

- **Always on top.** GNOME gives ordinary Wayland apps no "keep on top", so Ember runs through XWayland (it sets
  `GDK_BACKEND=x11` itself when it can). The window is panel-sized and transparent, and mouse input is limited to
  the visible shape, so clicks elsewhere pass straight through.
- **Slash commands** only run if the plugin submits them as your own words. The plugin in `mod/` does that with
  one guarded line (`asUser: true` for replies that start with `/`); plain replies keep Claude Code's default
  framing. Commands that open a picker (`/model`, `/config`) show it in the terminal.
- "Open terminal" cannot focus a Wayland-native window, so it shows a notification naming the tty (with X11 and
  `wmctrl` it raises the window). There are no global hotkeys, and notifications cannot take typed replies.
- Ember only talks to `127.0.0.1`, authenticated with a random token kept in `~/.ember` (mode 0600). If Ember is not
  running, the plugin does nothing and Claude Code behaves as usual.

## Layout

| File | Purpose |
|---|---|
| `ember.py` | The GTK4 / libadwaita UI: bubble, panel, notifications |
| `ember_core.py` | Localhost HTTP server and session store (no GUI imports) |
| `ember_commands.py` | The command palette's catalog |
| `ember_markdown.py` | Parser for Claude's replies (no GUI imports) |
| `mod/` | The Claude Code plugin ("mod") that connects each session |
| `install.sh` | App-menu entry and optional autostart |

Tests: `python3 -m unittest test_core test_commands test_markdown`.

## Credits

Ember began as a Linux port of [Glaude](https://github.com/vaseemcholakkan123/Glaude) by Vaseem Cholakkan (MIT),
a macOS companion for Claude Code. The plugin in `mod/` and the wire protocol between plugin and app are derived
from it. Ember is an independent project and is not affiliated with or endorsed by Anthropic.

## License

[MIT](LICENSE). Copyright for the derived parts remains with Vaseem Cholakkan.
