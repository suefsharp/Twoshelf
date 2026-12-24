from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from core.memory import Memory
from core.store import _open_database
from fake_llm import FakeLLM


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(self.db.close)
        self.memory = Memory(self.db)

    def test_summary_nested_summary_and_user_note(self):
        model = FakeLLM()
        mode = "companion"
        question = "  Where is the ferry?\n"
        answer = "At the pier."
        user = self.memory.record_turn("trip", mode, "fiction", question)
        reply = self.memory.append_reply(user, "assistant", answer)
        first = self.memory.write_summary(mode, "fiction", model("Ferry"), [user, reply])
        second = self.memory.write_summary(mode, "real", model("Trip"), [first])
        note_text = "Please use short sentences."
        note = self.memory.write_user_note("trip", mode, "real", note_text)

        def original(source, text):
            row = self.db.execute("SELECT at FROM utterance WHERE id = ?", (source,)).fetchone()
            self.assertIsNotNone(datetime.fromisoformat(row["at"]).utcoffset())
            return dict(id=source, mode=mode, at=row["at"], text=text)

        expected = [original(user, question), original(reply, answer)]
        self.assertEqual(self.memory.provenance(mode, first), expected)
        nested = self.memory.provenance(mode, second)
        self.assertEqual(nested[0]["id"], first)
        self.assertEqual(nested[1:], expected)
        setting = self.db.execute(
            """SELECT u.id, t.used_grants FROM utterance u JOIN turn t ON u.turn = t.id
               WHERE t.state = 'setting' AND u.speaker = 'user'"""
        ).fetchone()
        self.assertEqual(setting["used_grants"], "[]")
        self.assertEqual(self.memory.provenance(mode, note), [original(setting["id"], note_text)])

    def test_no_source_writes_nothing(self):
        with self.assertRaisesRegex(ValueError, "source"):
            self.memory.write_summary("reflection", "real", "No evidence", [])
        for table in ("memory", "utterance", "turn", "grant"):
            self.assertEqual(self.db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0], 0)
