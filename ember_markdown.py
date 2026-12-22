"""A small Markdown reader for Claude's replies: no GUI imports, so it can be tested without a display.

parse_blocks() turns text into blocks (paragraph, heading, list, table, code); inline() turns the inline
parts (bold, italic, code, links) into Pango markup."""
import html
import re

_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_TABLE_SEP = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")
_LINK = re.compile(r'\[([^\]]+)\]\((https?://[^)\s"]+)\)|(https?://[^\s<>"\')\]*]+)')  # `*` ends a URL: "**https://x.io**" is a bold link, not a URL ending in **


def _cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_blocks(text):
    """[("para", text) | ("heading", level, text) | ("list", [(depth, marker, text)]) |
        ("table", header, rows) | ("code", language, code)]"""
    lines, blocks, para, i = text.split("\n"), [], [], 0

    def flush():
        if para:
            blocks.append(("para", "\n".join(para)))
            para.clear()
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            flush()
            language, code = line.strip()[3:].strip(), []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1  # the closing fence; a reply cut off mid-block has none
            blocks.append(("code", language, "\n".join(code)))
        elif line.strip().startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1].strip()):
            flush()
            header, rows = _cells(line), []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            blocks.append(("table", header, rows))
        elif _HEADING.match(line):
            flush()
            found = _HEADING.match(line)
            blocks.append(("heading", len(found[1]), found[2]))
            i += 1
        elif _LIST.match(line):
            flush()
            items = []
            while i < len(lines) and _LIST.match(lines[i]):
                found = _LIST.match(lines[i])
                marker = found[2] if found[2][0].isdigit() else "•"
                items.append((len(found[1].replace("\t", "  ")) // 2, marker, found[3]))
                i += 1
            blocks.append(("list", items))
        elif not line.strip():
            flush()
            i += 1
        else:
            para.append(line)
            i += 1
    flush()
    return blocks


def _link(found):
    # `found` comes from text that is already escaped, and the URL pattern excludes quotes, so it is attribute-safe
    if found[1]:
        return f'<a href="{found[2]}">{found[1]}</a>'
    url = found[3]
    tail = ""
    while url and url[-1] in ".,;:!?":  # sentence punctuation after a bare URL is not part of it
        tail = url[-1] + tail
        url = url[:-1]
    return f'<a href="{url}">{url}</a>{tail}'


def _plain(text):
    text = html.escape(text, quote=False)
    text = _LINK.sub(_link, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"(?<![\w*])\*(?=\S)([^*\n]*?\S)\*(?![\w*])", r"<i>\1</i>", text)  # not "2 * 3 * 4"


def inline(text):
    """Bold, italic, `code` and links as Pango markup; everything else is escaped."""
    out = []
    for part in re.split(r"(`[^`\n]+`)", text):
        if len(part) > 2 and part[0] == "`" and part[-1] == "`":
            out.append('<span font_family="monospace" background="#88888833">'
                       + html.escape(part[1:-1], quote=False) + "</span>")
        else:
            out.append(_plain(part))
    return "".join(out)
