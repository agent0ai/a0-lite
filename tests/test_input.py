"""Input box logic that needs no terminal: wrapping, row movement, keys and editing."""

import importlib.util
import unittest

from core import commands, extensions, paths

spec = importlib.util.spec_from_file_location("input_box", paths.ROOT / "extensions" / "input.py")
box_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(box_module)
Box, press, insert, wrap, rows = (getattr(box_module, name) for name in ("Box", "press", "insert", "wrap", "rows"))


def typed(*steps: str, width: int = 80) -> Box:
    """A box after typing text and pressing keys; a step starting with `<` is a key name."""
    box = Box(width=width)
    for step in steps:
        press(box, step[1:-1]) if step.startswith("<") else insert(box, step)
    return box


class InputTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(extensions._before.clear)
        self.addCleanup(extensions._after.clear)

    def test_wrap_breaks_after_spaces_or_inside_long_words(self):
        self.assertEqual(wrap("aaaa bbbb cc", 9), [0, 5])
        self.assertEqual(wrap("abcdefghijkl", 5), [0, 5, 10])
        self.assertEqual(wrap("abcde", 5), [0, 5])  # a full row gets an empty one for the cursor
        self.assertEqual(wrap("\x1b[1maaaa\x1b[0m bbbb cc", 9), [0, 13])  # color codes take no room
        self.assertEqual(wrap("日本語日本語", 5), [0, 2, 4])  # wide characters take two columns
        self.assertEqual(rows("aaaa bbbb cc\n\nx", 9), [(0, 5), (5, 12), (13, 13), (14, 15)])

    def test_up_and_down_move_by_rendered_row(self):
        box = typed("aaaa bbbb cc", "<left>", "<up>", width=9)
        self.assertEqual(box.cursor, 4)  # same column, one row up
        press(box, "up")
        self.assertEqual(box.cursor, 0)  # first row: to the first character
        press(box, "down")
        press(box, "down")
        self.assertEqual(box.cursor, 12)  # last row: to the last character

    def test_selection_and_word_keys(self):
        self.assertEqual(typed("hello world", "<shift+ctrl+left>", "X").text, "hello X")
        self.assertEqual(typed("one two three", "<ctrl+backspace>").text, "one two ")
        self.assertEqual(typed("one two", "<ctrl+up>", "<ctrl+delete>").text, " two")
        self.assertEqual(typed("ab", "<shift+left>", "<backspace>").text, "a")
        self.assertEqual(typed("a\tb\r\nc").text, "a    b\nc")

    def test_enter_submits_and_cancel_clears_then_ends(self):
        self.assertFalse(typed("  ", "<enter>").done)
        box = typed("hi", "<newline>", "there", "<enter>")
        self.assertEqual((box.done, box.result), (True, "hi\nthere"))
        box = typed("draft", "<cancel>")
        self.assertEqual((box.done, box.text), (False, ""))
        press(box, "cancel")
        self.assertEqual((box.done, box.result), (True, None))

    def test_history_is_reached_from_the_edges(self):
        box = typed("draft", "<ctrl+up>")
        box.history = ["first", "second"]
        press(box, "up")
        self.assertEqual(box.text, "second")
        press(box, "up")
        self.assertEqual(box.text, "first")
        for _ in range(4):  # each entry: to its last character, then on to the next
            press(box, "down")
        self.assertEqual(box.text, "draft")

    def test_menu_filters_picks_and_completes(self):
        commands.command("hello", "Say hello", "hi")(lambda args: None)
        commands.command("help", "List commands")(lambda args: None)
        self.assertEqual(box_module.completions(Box("/he")), [("/hello", "Say hello"), ("/help", "List commands")])
        self.assertEqual(box_module.completions(Box("/hi")), [("/hi", "Say hello")])
        self.assertEqual(typed("/he", "<tab>").text, "/hello")
        self.assertEqual(typed("/he", "<down>", "<down>", "<enter>").result, "/help")
        self.assertEqual(typed("/he", "<up>", "<enter>").result, "/help")

    def test_status_items_fill_rows_without_being_broken(self):
        pack = box_module.pack
        self.assertEqual(pack(["aaa", "bbb"], 20), ["aaa  bbb"])
        self.assertEqual(pack(["aaaa", "bbbbbbbb", "cc"], 10), ["aaaa  cc", "bbbbbbbb"])  # a short one fills the gap
        self.assertEqual(pack(["aaaaaaaaaaaaaa", "bb"], 10), ["aaaaaaaaaa", "bb"])  # too wide: its own row, cut

    def test_dialog_can_take_keys_before_the_box_does(self):
        seen = []
        box = Box(label="List", choices=[("a", ""), ("b", "")], on_key=lambda box, key: seen.append(key) or key != "down")
        for key in ("left", "down"):
            press(box, key)
        insert(box, " ")
        self.assertEqual((seen, box.pick, box.text), (["left", "down", " "], 1, ""))  # only Down was left to the box

    def test_dialog_picks_one_of_its_choices(self):
        box = Box(label="Fruit", choices=[("apple", "red"), ("banana", "yellow"), ("cherry", "red")])
        self.assertEqual(box_module.completions(box), box.choices)
        press(box, "enter")
        self.assertEqual(box.result, "apple")  # the first entry is highlighted from the start
        box = Box(label="Fruit", choices=box.choices)
        insert(box, "RED ch")  # every word must be found, in the text or the description
        self.assertEqual(box_module.completions(box), [("cherry", "red")])
        insert(box, "x")
        press(box, "enter")
        self.assertFalse(box.done)  # nothing matches, nothing to choose
        press(box, "escape")
        self.assertEqual((box.done, box.result), (True, None))


if __name__ == "__main__":
    unittest.main()
