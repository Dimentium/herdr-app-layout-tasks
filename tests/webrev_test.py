"""Tests of what this copy of webrev changed: python3 tests/webrev_test.py"""

import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "webrev" / "scripts"))
import webrev  # noqa: E402


class SavedNotes(unittest.TestCase):
    def test_a_review_opened_again_finds_its_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            source, page = Path(folder, "a.html"), Path(folder, "page.html")
            for render in (webrev.render, webrev.render_html):
                keys = []
                for text in ("<p>one</p>", "<p>one</p>", "<p>two</p>"):
                    source.write_text(text)
                    render(source, page)
                    keys.append(re.search(r'"nonce": ?"(\w+)"', page.read_text())[1])
                self.assertEqual(keys[0], keys[1])
                self.assertNotEqual(keys[0], keys[2], "a changed document starts clean")


if __name__ == "__main__":
    unittest.main()
