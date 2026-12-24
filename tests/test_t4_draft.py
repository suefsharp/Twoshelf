"""T4: nested summaries and chained grants record the approvals they depend on.

Revocation and rewriting are tested in test_t4_revoke_rewrite.py.
"""

import json
from pathlib import Path
import tempfile
import unittest

from core.memory import Memory
from core.store import _open_database
from fake_llm import FakeLLM


class GrantSetupTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(self.db.close)
        self.memory = Memory(self.db)
        self.model = FakeLLM()

    def item(self, item_id):
        return self.db.execute("SELECT * FROM memory WHERE id = ?", (item_id,)).fetchone()

    def test_nested_summaries_and_later_user_repetition(self):
        secret = "indigo-ferry"
        raw = self.memory.record_turn("story", "companion", "fiction", secret)
        story = self.memory.write_summary("companion", "fiction", self.model(secret), [raw])
        grant = self.memory.record_grant(story, "reflection")
        turn = self.memory.record_turn("review", "reflection", "real", "Which ferry?",
                                       grants=[grant])
        reply = self.memory.append_reply(turn, "assistant", self.model(secret))
        first = self.memory.write_summary("reflection", "real", self.model(secret),
                                          [turn, reply, story], grants=[grant])
        second = self.memory.write_summary("reflection", "real", self.model(secret), [first])
        for item in (first, second):
            self.assertEqual(json.loads(self.item(item)["used_grants"]), [grant])
            self.assertTrue(self.item(item)["contains_fiction"])
        boundary = self.memory.provenance("reflection", second)[-1]
        self.assertEqual(boundary, dict(id=story, mode="companion",
                                        at=self.item(story)["at"], grant=grant))
        repeated = self.memory.record_turn("review", "reflection", "real", f"I recall {secret}")
        row = self.db.execute(
            "SELECT t.used_grants FROM turn t JOIN utterance u ON t.id = u.turn WHERE u.id = ?",
            (repeated,),
        ).fetchone()
        self.assertEqual(json.loads(row[0]), [grant])

    def test_chained_grants(self):
        note = self.memory.write_user_note("settings", "reflection", "real", "Say amber-owl.")
        self.assertEqual(self.item(note)["used_grants"], "[]")
        outbound = self.memory.record_grant(note, "companion")
        story = self.memory.write_summary("companion", "fiction", self.model("amber-owl"),
                                          [note], grants=[outbound])
        inbound = self.memory.record_grant(story, "reflection")
        self.assertEqual(json.loads(self.item(story)["used_grants"]), [outbound])
        row = self.db.execute('SELECT * FROM "grant" WHERE id = ?', (inbound,)).fetchone()
        self.assertEqual(row["memory_id"], story)
        self.assertEqual(row["to_mode"], "reflection")
        self.assertIsNone(row["ended_at"])
