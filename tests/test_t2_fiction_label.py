from datetime import datetime
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from core import consent
from core.memory import Memory
from core.prompt import build_prompt
from core.store import _open_database


class FictionTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(self.db.close)
        self.memory = Memory(self.db)
        self.raw = self.memory.record_turn("trip", "companion", "fiction", "private-pier")
        self.text = "indigo-ferry\n  Wait until dawn. "
        self.story = self.memory.write_summary("companion", "fiction", self.text, [self.raw])

    def test_shared_summary_keeps_fiction_realm_and_gets_label(self):
        shown = []

        def approve(message):
            shown.append(message)
            return True

        grant = consent.request(self.memory, self.story, "reflection", approve)
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0].endswith(self.text))
        row = self.db.execute('SELECT * FROM "grant" WHERE id = ?', (grant,)).fetchone()
        self.assertEqual(row["shown_text_hash"], sha256(self.text.encode()).hexdigest())
        self.assertIsNotNone(datetime.fromisoformat(row["granted_at"]).utcoffset())
        prompt = build_prompt(self.memory, "reflection")
        self.assertIn("[FICTION - not a real experience] " + self.text, prompt.split("\n\n"))
        self.assertNotIn("private-pier", prompt)
        item = self.memory.get_memory("reflection", self.story, grant_id=grant)
        self.assertEqual(item["realm"], "fiction")
        self.assertEqual(item["text"], self.text)
        with self.assertRaises(PermissionError):
            self.memory.get_memory("reflection", self.story)

    def test_only_fiction_summaries_can_be_offered(self):
        real = self.memory.write_summary("companion", "real", "A real note", [self.raw])
        note = self.memory.write_user_note("trip", "companion", "fiction", "Speak slowly.")
        for item in (real, note):
            with self.subTest(item=item), self.assertRaises(ValueError):
                consent.request(self.memory, item, "reflection", self.fail)

    def test_each_build_rechecks_grant_and_memory(self):
        grant = consent.request(self.memory, self.story, "reflection", lambda message: True)
        for change, key in (
            ("""UPDATE "grant" SET shown_text_hash = 'wrong' WHERE id = ?""", grant),
            ("""UPDATE "grant" SET ended_at = granted_at, end_reason = 'revoked'
                WHERE id = ?""", grant),
            ("UPDATE memory SET status = 'retired' WHERE id = ?", self.story),
        ):
            with self.subTest(change=change):
                self.assertIn(self.text, build_prompt(self.memory, "reflection"))
                self.db.execute(change, (key,))
                try:
                    self.assertNotIn("indigo-ferry", build_prompt(self.memory, "reflection"))
                finally:
                    self.db.rollback()
