"""Layout tests that rely on a property of the writer: streams are uncompressed,
so every glyph it drew can be found in the file's own bytes."""
import sys, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from xcl import pdf as P


class TestWrapping(unittest.TestCase):
    def test_long_words_are_split_not_dropped(self):
        lines = P.wrap("alpha beta gamma", 9, 60)
        self.assertEqual(" ".join(lines), "alpha beta gamma")     # nothing lost

    def test_mono_budget_is_exact_for_courier(self):
        width = P.text_width("x" * 10, 8.5, mono=True)
        self.assertAlmostEqual(width, 10 * 8.5 * 0.6, places=6)   # Courier is exactly 0.6 em


class TestNothingIsClipped(unittest.TestCase):
    """A truncated finding would be a silent loss of evidence."""

    LONG = ("Meta.length_units absent; assumed metres (SI) and recorded as an assumption "
            "because proto3 cannot distinguish an unset field from the default unit")

    def test_table_cells_wrap_and_keep_every_word(self):
        doc = P.Pdf(title="layout probe", timestamp=__import__("datetime").datetime(2026, 1, 1))
        doc.new_page()
        doc.table(["activity", "evidence"], [["Context of use", self.LONG]], [0.34, 0.66], size=8.5)
        data = doc.finish()

        for word in ("Meta.length_units", "assumption", "distinguish"):
            self.assertIn(word.encode(), data)                    # present in the stream
        self.assertNotIn("…".encode("utf-8"), data)               # and nothing was elided

    def test_mono_block_keeps_the_tail_of_a_long_line(self):
        doc = P.Pdf(title="layout probe", timestamp=__import__("datetime").datetime(2026, 1, 1))
        doc.new_page()
        doc.mono([self.LONG])
        data = doc.finish()
        self.assertIn(b"distinguish", data)                       # the last word survived

    def test_mono_wraps_on_words_not_characters(self):
        doc = P.Pdf(title="layout probe", timestamp=__import__("datetime").datetime(2026, 1, 1))
        doc.new_page()
        doc.mono([self.LONG])
        data = doc.finish().decode("cp1252")
        self.assertIn("an assumption because", data)              # intact, not "ass|umption"
        for word in self.LONG.split():                            # every word survives whole
            if len(word) > 6:
                self.assertIn(word, data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
