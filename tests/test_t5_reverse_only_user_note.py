from pathlib import Path
import tempfile
import unittest

from core import consent
from core.memory import Memory
from core.prompt import build_prompt
from core.store import _open_database


class ReverseConsentTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(self.db.close)
        self.memory = Memory(self.db)

    def test_only_user_note_prompts_and_refusal_writes_nothing(self):
        raw = self.memory.record_turn("review", "reflection", "real", "private-owl")
        summary = self.memory.write_summary("reflection", "real", "private-ferry", [raw])
        text = "  Please pause.\nAsk one question at a time."
        note = self.memory.write_user_note("review", "reflection", "real", text)
        shown = []

        def refuse(message):
            shown.append(message)
            return False

        for item in (raw, summary):
            with self.subTest(item=item):
                with self.assertRaises(ValueError):
                    consent.request(self.memory, item, "companion", refuse)
                self.assertEqual(shown, [])

        self.assertIsNone(consent.request(self.memory, note, "companion", refuse))
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0].endswith(text))
        self.assertIn("Write only how you want to be treated.", shown[0])
        self.assertIn("Do not include experiences or analysis.", shown[0])
        self.assertEqual(self.db.execute('SELECT count(*) FROM "grant"').fetchone()[0], 0)
        self.assertNotIn(text, build_prompt(self.memory, "companion"))

        consent.request(self.memory, note, "companion", lambda message: True)
        self.assertEqual(build_prompt(self.memory, "companion"), text)
