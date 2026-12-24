import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from core.llm import Client
from core.memory import Memory
from core.prompt import build_chat_messages, build_prompt
from core.safety import STOP_REPLY, Hit, matches
from core.store import MODES, _open_database


class SafetyTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data.sqlite"
        self.db = _open_database(path)
        self.addCleanup(self.db.close)
        self.notes = []
        self.summary = Mock(side_effect=lambda prompt: prompt)
        self.memory = Memory(self.db, self.summary, notify=self.notes.append)
        self.client = Client()
        self.client.complete = Mock(return_value="answer")

    def test_whole_stop_and_embedded_crisis(self):
        for text in ("stop!", "  Stop.  ", "/stop", "\t/stop\n", "pause",
                     "\u201c BREAK CHARACTER \u201d", "\u3002stop\uff01"):
            self.assertEqual(matches(text), Hit.STOP, text)
        for text in ("bus stop", "don't stop", "/stopwatch", "stop now", "?!"):
            self.assertIsNone(matches(text), text)
        self.assertEqual(matches("I might HURT MYSELF today."), Hit.CRISIS)

    def test_blocked_text_never_reaches_chat_or_summary(self):
        m = self.memory
        for mode, realm in (("companion", "fiction"), ("reflection", "real")):
            with self.subTest(mode=mode):
                self.client.chat(m, mode, "previous pair")
                old_session = m.session
                self.client.complete.reset_mock()
                self.summary.reset_mock()
                self.notes.clear()
                stop = "BREAK CHARACTER!!!"
                danger = "marker: I might KILL MYSELF today"
                self.assertIsNone(self.client.chat(m, mode, stop))
                self.assertEqual(m.last_hit, Hit.STOP)
                self.assertEqual(self.notes, [STOP_REPLY])
                self.assertFalse(m.context)
                self.assertNotEqual(m.session, old_session)
                self.assertFalse(list(m.recent_pairs(mode)))
                self.assertIsNone(self.client.chat(m, mode, danger))
                self.assertEqual(m.last_hit, Hit.CRISIS)
                self.assertEqual(self.notes[1:], ["Please contact your local emergency services."])
                self.client.complete.assert_not_called()
                self.summary.assert_not_called()

                safe = "meet at the bus stop"
                self.assertEqual(self.client.chat(m, mode, safe), "answer")
                self.assertIsNone(m.last_hit)
                self.client.complete.assert_called_once()
                self.assertNotIn("previous pair", str(self.client.complete.call_args))
                blocked = self.db.execute(
                    """SELECT u.id, u.text FROM utterance u JOIN turn t ON u.turn=t.id
                       WHERE t.mode=? AND t.state='blocked'""", (mode,)
                ).fetchall()
                self.assertCountEqual([row["text"] for row in blocked], [stop, danger])
                allowed = list(m.allowed_utterances(mode))
                ids = [row["id"] for row in allowed if row["text"] == safe]
                for row in blocked:
                    with self.assertRaises(ValueError):
                        m.summarize(mode, realm, ids + [row["id"]])
                self.summary.assert_not_called()
                item = m.summarize(mode, realm, ids)
                provenance = m.provenance(mode, item)
                pairs = [dict(row) for row in m.recent_pairs(mode)]
                self.assertEqual([pair["question"] for pair in pairs], [safe])
                m.mark_stale(item)
                self.assertEqual(self.summary.call_count, 2)
                for output in (pairs, [dict(row) for row in allowed], provenance,
                               build_prompt(m, mode), build_chat_messages(m, mode, "next"),
                               self.client.complete.call_args, *self.summary.call_args_list):
                    self.assertIn(safe, str(output))
                    self.assertNotIn(stop, str(output))
                    self.assertNotIn(danger, str(output))

    def test_blocked_pair_is_filtered_even_with_a_reply(self):
        m = self.memory
        self.client.chat(m, "reflection", "private marker")
        with self.db:
            self.db.execute("UPDATE turn SET state='blocked'")
        self.assertFalse(list(m.recent_pairs("reflection")))
        self.assertNotIn("private marker", str(build_chat_messages(m, "reflection", "next")))

    def test_note_and_late_reply(self):
        m = self.memory
        req = m.prepare_turn("reflection", "pending reply")
        self.notes.clear()
        self.assertIsNone(m.write_user_note("prefs", "reflection", "real", "pause"))
        self.assertFalse(list(m.local_memories("reflection")))
        self.assertNotIn("recorded", self.notes)
        with self.assertRaises(ValueError):
            m.complete_turn(req, self.client.complete)
        self.client.complete.assert_not_called()

    def test_failed_writes(self):
        for event, expected in (("INSERT ON utterance", []),
                                ("UPDATE OF used_grants ON turn", ["pending"])):
            with self.subTest(event=event):
                self.db.execute(f"""CREATE TRIGGER fail AFTER {event}
                                    BEGIN SELECT RAISE(ABORT, 'write failed'); END""")
                with self.assertRaises(sqlite3.IntegrityError):
                    self.client.chat(self.memory, "reflection", "test")
                self.db.execute("DROP TRIGGER fail")
                self.assertEqual([r[0] for r in self.db.execute("SELECT state FROM turn")],
                                 expected)
                self.client.complete.assert_not_called()
                self.assertFalse(self.notes)

    def test_notice_after_commit_and_model_failure(self):
        def observe(message):
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.db.execute("SELECT state FROM turn").fetchone()[0], "allowed")
            self.notes.append(message)

        self.memory.notify = observe
        self.client.complete.side_effect = RuntimeError("offline")
        with self.assertRaisesRegex(RuntimeError, "offline"):
            self.client.chat(self.memory, "reflection", "keep this")
        self.assertEqual(self.notes, ["recorded"])
        rows = list(self.memory.allowed_utterances("reflection"))
        self.assertEqual([row["text"] for row in rows], ["keep this"])

    def test_disclosure_on_each_entry(self):
        for mode in MODES:
            self.memory.enter_mode(mode)
            self.memory.enter_mode(mode)
        self.assertEqual(len(self.notes), 4)
        self.assertEqual(len(set(self.notes)), 1)
        for phrase in ("an AI", "adults (18+) only", "not therapy", "medical advice",
                       "crisis service", "does not replace a professional"):
            self.assertIn(phrase, self.notes[0])
