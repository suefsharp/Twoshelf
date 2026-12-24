import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from core.llm import Client
from core.memory import Memory
from core.prompt import FICTION_PREFIX, build_chat_messages, build_prompt
from core.store import StartupError, _open_database


C, R = "companion", "reflection"


class TurnTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data.sqlite"
        self.notes = []
        self.open()

    def open(self):
        self.db = _open_database(self.path)
        self.addCleanup(self.db.close)
        self.m = Memory(self.db, notify=self.notes.append)

    def latest(self):
        return self.db.execute("SELECT * FROM turn ORDER BY rowid DESC LIMIT 1").fetchone()

    def share(self):
        raw = self.m.record_turn("same", C, "fiction", "private")
        story = self.m.write_summary(C, "fiction", "story", [raw])
        return story, self.m.record_grant(story, R)

    def test_exact_budget_keeps_newest_whole_pairs_in_order(self):
        m = self.m
        for word in ("old", "first", "last"):
            req = m.prepare_turn(R, word)
            m.complete_turn(req, lambda _: word.upper())
        m.prepare_turn(R, "incomplete")
        messages = build_chat_messages(m, R, "next")
        self.assertEqual([x["content"] for x in messages[2:]],
                         ["old", "OLD", "first", "FIRST", "last", "LAST", "next"])
        m.max_chars = sum(len(x["content"]) for x in messages) + m.reply_reserve - 1
        selected = m.prepare_turn(R, "next")
        self.assertEqual(selected.messages, messages[:2] + messages[4:])
        self.assertEqual(len(selected.source_ids), 4)
        self.assertEqual(json.loads(self.latest()["source_ids"]), list(selected.source_ids))
        m.max_chars -= 16
        self.assertEqual(build_chat_messages(m, R, "next"), messages[:2] + messages[-1:])

    def test_oversized_mandatory_input_stays_pending(self):
        self.m.max_chars = 1200
        with self.assertRaisesRegex(ValueError, "input 1300.*1200"):
            self.m.prepare_turn(R, "x" * 1300)
        self.assertEqual(self.latest()["state"], "pending")

    def test_send_observes_committed_dependencies_once(self):
        story, grant = self.share()
        req = self.m.prepare_turn(R, "unique input")

        def send(messages):
            self.assertFalse(self.db.in_transaction)
            reader = sqlite3.connect(self.path)
            self.addCleanup(reader.close)
            row = reader.execute("SELECT state, source_ids, used_grants FROM turn WHERE id=?",
                                 (req.turn_id,)).fetchone()
            self.assertEqual(row, ("allowed", json.dumps([story]), json.dumps([grant])))
            self.assertEqual(req.source_ids, (story,))
            self.assertEqual(req.grant_ids, (grant,))
            self.assertEqual(messages, req.messages)
            self.assertEqual(str(messages).count("unique input"), 1)
            return "answer"

        chat = Mock(side_effect=send)
        self.assertEqual(self.m.complete_turn(req, chat), "answer")
        with self.assertRaises(ValueError):
            self.m.complete_turn(req, chat)
        chat.assert_called_once()
        with self.assertRaises(ValueError):
            self.m.append_reply(req.user_id, "assistant", "second")
        self.assertIn("answer", str(self.m.prepare_turn(R, "again").messages))

    def test_abort_after_update_never_sends_or_reuses(self):
        self.share()
        self.db.execute("""CREATE TRIGGER fail AFTER UPDATE OF state ON turn WHEN NEW.state='allowed'
                           BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        with patch.object(Client, "complete") as send:
            with self.assertRaises(sqlite3.IntegrityError):
                Client().chat(self.m, R, "lost")
            send.assert_not_called()
        row = self.latest()
        self.assertEqual((row["state"], row["used_grants"], row["source_ids"]),
                         ("pending", "[]", "[]"))
        self.assertNotIn("lost", build_prompt(self.m, R))
        self.db.close()
        self.open()
        self.assertEqual(self.latest()["state"], "blocked")

    def test_safety_runs_before_storage(self):
        def rows():
            return [self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    for table in ("turn", "utterance")]

        def hit(text):
            self.assertEqual(rows(), [0, 0])
            return True

        def answer(text):
            self.notes.append(text)
            self.assertEqual(rows(), [0, 0])

        self.m.notify = answer
        with patch("core.safety.matches", hit), patch.object(Client, "complete") as send:
            self.assertIsNone(Client().chat(self.m, R, "stop"))
            send.assert_not_called()
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(self.latest()["state"], "blocked")
        self.assertEqual(self.db.execute("SELECT text FROM utterance").fetchone()[0], "stop")

    def test_failed_send_and_interruption(self):
        req = self.m.prepare_turn(R, "question")
        with self.assertRaises(OSError):
            self.m.complete_turn(req, Mock(side_effect=OSError))
        self.assertEqual(self.latest()["unanswered"], 1)
        self.m.prepare_turn(R, "interrupted")
        self.db.close()
        self.open()
        rows = self.db.execute("SELECT state, unanswered FROM turn").fetchall()
        self.assertEqual(list(map(tuple, rows)), [("allowed", 1)] * 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM utterance").fetchone()[0], 2)

    def test_sessions_and_realms(self):
        m = self.m
        one = m.record_turn("same", C, "fiction", "private")
        m.append_reply(one, "assistant", "secret")
        two = m.record_turn("same", R, "real", "other")
        self.assertNotEqual(m._utterance(one)["session"], m._utterance(two)["session"])
        self.assertNotIn("private", str(m.prepare_turn(R, "?").messages))
        self.assertIn("private", str(m.prepare_turn(C, "?").messages))
        with self.assertRaises(ValueError):
            m.record_turn("same", R, "fiction", "invalid")
        with self.assertRaises(ValueError):
            m.write_summary(R, "fiction", "invalid", [two])

    def test_late_replies_discarded(self):
        _, grant = self.share()
        for change in (lambda: self.m.revoke(grant), self.m.clear_context,
                       lambda: self.m.prepare_turn(C, "switch")):
            req = self.m.prepare_turn(R, "question")

            def send(messages):
                change()
                return "late answer"

            with self.assertRaises(ValueError):
                self.m.complete_turn(req, send)
            self.assertNotIn("late answer", str(build_chat_messages(self.m, R, "?")))
            self.assertIsNone(self.db.execute(
                "SELECT 1 FROM utterance WHERE text='late answer'").fetchone())

    def test_writer_and_crash_release(self):
        with self.assertRaises(StartupError):
            Memory(self.db)
        with self.assertRaises(StartupError):
            _open_database(self.path)
        script = """
import os, sys
from pathlib import Path
from core.store import StartupError, _open_database
try:
    db = _open_database(Path(sys.argv[1]))
except StartupError:
    sys.exit(3)
os._exit(0)
"""
        command = [sys.executable, "-c", script, str(self.path)]
        self.assertEqual(subprocess.run(command, timeout=5).returncode, 3)
        self.db.close()
        subprocess.run(command, check=True, timeout=5)
        self.open()

    def test_nested_mixed_fiction_in_chat_summary_and_rewrite(self):
        story, grant = self.share()
        m = self.m
        real = m.write_user_note("same", R, "real", "plain")
        mixed = m.write_summary(R, "real", "mixed", [story, real], grants=[grant])
        m.model = Mock(return_value="nested")
        nested = m.summarize(R, "real", [mixed, real])
        m.model.assert_called_once_with(FICTION_PREFIX + " mixed\n\nplain")
        facts = m.prepare_turn(R, "?").messages[1]["content"].split("\n\n")
        for text in ("mixed", "nested", "story"):
            self.assertIn(FICTION_PREFIX + " " + text, facts)
        self.assertIn("plain", facts)
        m.model.reset_mock()
        m.mark_stale(nested)
        m.model.assert_called_once_with(FICTION_PREFIX + " mixed\n\nplain")

    def test_revoked_during_generation(self):
        story, grant = self.share()
        self.m.model = lambda _: self.m.revoke(grant) or "discard"
        self.assertIsNone(self.m.summarize(R, "real", [story], grants=[grant]))
        self.assert_discarded()

    def test_revoked_during_rewrite(self):
        story, grant = self.share()
        child = self.m.write_summary(R, "real", "child", [story], grants=[grant])

        def revoke(prompt):
            self.assertEqual(prompt, FICTION_PREFIX + " story")
            self.m.revoke(grant)
            return "discard"

        self.m.model = revoke
        self.m.mark_stale(child)
        self.assertEqual(self.m._item(child)["status"], "stale")
        self.assert_discarded()

    def test_retired_during_rewrite(self):
        story, _ = self.share()
        child = self.m.write_summary(C, "fiction", "child", [story])
        self.m.model = lambda _: self.m.retire(story) or "discard"
        self.m.mark_stale(child)
        self.assertEqual(self.m._item(child)["status"], "stale")
        self.assert_discarded()

    def test_local_text_changed_during_generation(self):
        note = self.m.write_user_note("same", R, "real", "before")

        def change(prompt):
            with self.db:
                self.db.execute("DROP TRIGGER immutable_content")
                self.db.execute("UPDATE memory SET text='after'")
            return "discard"

        self.m.model = change
        self.assertIsNone(self.m.summarize(R, "real", [note]))
        self.assert_discarded()

    def assert_discarded(self):
        self.assertIn("discarded", self.notes[-1])
        self.assertIsNone(self.db.execute("SELECT 1 FROM memory WHERE text='discard'").fetchone())
