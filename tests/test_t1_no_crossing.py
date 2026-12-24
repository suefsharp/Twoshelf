from pathlib import Path
import tempfile
import unittest

from core.memory import Memory
from core.prompt import build_prompt
from core.store import _open_database


class IsolationTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(db.close)
        self.memory = Memory(db)

    def test_both_directions_without_consent(self):
        for owner, target, realm in (
            ("companion", "reflection", "fiction"),
            ("reflection", "companion", "real"),
        ):
            with self.subTest(owner=owner):
                raw, summary, setting = [f"{owner}-{word}" for word in ("pier", "owl", "fog")]
                source = self.memory.record_turn("trip", owner, realm, raw)
                self.memory.write_summary(owner, realm, summary, [source])
                self.memory.write_user_note("trip", owner, "real", setting)
                local = build_prompt(self.memory, owner)
                other = build_prompt(self.memory, target)
                for token in (raw, summary, setting):
                    self.assertEqual(local.count(token), 1)
                    self.assertNotIn(token, other)

    def test_cross_mode_query_requires_release(self):
        source = self.memory.record_turn("trip", "companion", "fiction", "A pier")
        story = self.memory.write_summary("companion", "fiction", "indigo-ferry", [source])
        self.assertEqual(self.memory.get_memory("companion", story)["text"], "indigo-ferry")
        with self.assertRaises(PermissionError):
            self.memory.get_memory("reflection", story)
