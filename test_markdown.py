import unittest

import ember_markdown as md


class MarkdownTest(unittest.TestCase):
    def test_blocks(self):
        text = "# Title\nSome **bold** text\nsecond line\n\n- one\n  - nested\n2. two\n\n| a | b |\n|---|:-:|\n| 1 | 2 |\n| 3 | 4 |\n\n```py\nprint(1)\n```\nafter"
        kinds = [b[0] for b in md.parse_blocks(text)]
        self.assertEqual(kinds, ["heading", "para", "list", "table", "code", "para"])
        blocks = md.parse_blocks(text)
        self.assertEqual(blocks[0], ("heading", 1, "Title"))
        self.assertEqual(blocks[1], ("para", "Some **bold** text\nsecond line"))  # one paragraph, two lines
        self.assertEqual(blocks[2][1], [(0, "•", "one"), (1, "•", "nested"), (0, "2.", "two")])
        self.assertEqual(blocks[3], ("table", ["a", "b"], [["1", "2"], ["3", "4"]]))
        self.assertEqual(blocks[4], ("code", "py", "print(1)"))

    def test_unterminated_fence_and_pipes_that_are_not_a_table(self):
        self.assertEqual(md.parse_blocks("```\ncut off"), [("code", "", "cut off")])
        self.assertEqual([b[0] for b in md.parse_blocks("| not | a table |\nno separator")], ["para"])

    def test_inline(self):
        self.assertEqual(md.inline("**b** and *i*"), "<b>b</b> and <i>i</i>")
        self.assertIn("&lt;script&gt;", md.inline("<script>"))  # markup in the reply is text, not markup
        self.assertEqual(md.inline("`a **b** <c>`"), '<span font_family="monospace" background="#88888833">a **b** &lt;c&gt;</span>')
        self.assertEqual(md.inline("[docs](https://x.io/a?b=1&c=2)"), '<a href="https://x.io/a?b=1&amp;c=2">docs</a>')
        self.assertEqual(md.inline("see https://x.io/p."), 'see <a href="https://x.io/p">https://x.io/p</a>.')  # the full stop stays outside
        self.assertEqual(md.inline("`https://x.io`"), '<span font_family="monospace" background="#88888833">https://x.io</span>')  # no link inside code

    def test_a_bullet_star_is_not_italics(self):
        self.assertEqual(md.parse_blocks("* item *x*")[0][1][0][2], "item *x*")
        self.assertEqual(md.inline("2 * 3 * 4"), "2 * 3 * 4")

    def test_bold_around_a_url_stays_well_formed(self):
        self.assertEqual(md.inline("**https://x.io/a**"), '<b><a href="https://x.io/a">https://x.io/a</a></b>')
        self.assertEqual(md.inline("see **[docs](https://x.io)** now"), 'see <b><a href="https://x.io">docs</a></b> now')

    def test_output_is_always_valid_markup(self):
        from xml.dom import minidom
        nasty = ["**https://a.io**", "*https://a.io*", "[x](https://a.io/?q=1&r=2)", "a < b > c & d", "`<b>` and **bold `code`**",
                 "**unclosed", "*", "**", "***", "[bad](", "[a](https://x.io) [b](https://y.io)", "https://a.io/x*y*",
                 "_x_ **a*b**", "**a**b**c**", "<script>alert(1)</script>", "&amp; &lt;", "``", "` `"]
        for text in nasty:
            minidom.parseString("<m>" + md.inline(text) + "</m>")  # raises if the markup is not well-formed


if __name__ == "__main__":
    unittest.main()
