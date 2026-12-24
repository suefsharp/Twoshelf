"""T4: exercise real releases, session inheritance, invalidation and recovery."""

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from core import consent
from core.memory import ConversationPaused, Memory
from core.prompt import build_prompt
from core.store import _open_database
from fake_llm import FakeLLM


SECRET = "indigo-ferry"
C = "companion"
R = "reflection"


class InvalidationTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data.sqlite"
        self.messages = []
        self.start()

    def start(self):
        self.db = _open_database(self.path)
        self.addCleanup(self.db.close)
        self.model = FakeLLM()
        self.m = Memory(self.db, self.model, notify=self.messages.append)

    def share(self, item, mode):
        return consent.request(self.m, item, mode, lambda message: True)

    def grant(self, grant):
        return self.db.execute('SELECT * FROM "grant" WHERE id = ?', (grant,)).fetchone()

    def ended(self, grant, reason):
        row = self.grant(grant)
        self.assertEqual(row["end_reason"], reason)
        self.assertIsNotNone(row["ended_at"])

    def status(self, *items):
        return [self.m._item(item)["status"] for item in items]

    def count(self):
        return self.db.execute("SELECT count(*) FROM memory").fetchone()[0]

    def exercise(self, reason):
        m = self.m
        raw = m.record_turn("story", C, "fiction", SECRET)
        story = m.summarize(C, "fiction", [raw])
        grant = self.share(story, R)
        safe = m.record_turn("review", R, "real", "clean opening")
        turn = m.record_turn("review", R, "real", "original question", grants=[grant])
        reply = m.append_reply(turn, "assistant", "answer " + SECRET)
        first = m.summarize(R, "real", [safe, turn, reply, story], grants=[grant])
        second = m.summarize(R, "real", [first, safe])
        repeated = m.record_turn("review", R, "real", "I recall " + SECRET)
        later = m.append_reply(repeated, "assistant", "later answer")
        third = m.summarize(R, "real", [safe, repeated, later])
        old = [first, second, third]
        for item in old:
            self.assertIn(SECRET, m._item(item)["text"])
        self.assertIn("I recall " + SECRET, build_prompt(m, R))
        previous = m.session
        self.assertIn(repeated, m.context)
        self.model.fail = True
        if reason == "revoked":
            consent.revoke(m, grant)
        elif reason == "source_ended":
            m.retire(story)
        else:
            with self.db:
                self.db.execute('UPDATE "grant" SET shown_text_hash = ? WHERE id = ?',
                                ("mismatch", grant))
            self.assertNotIn(SECRET, build_prompt(m, R))
        self.ended(grant, reason)
        self.assertEqual(m.context, [])
        self.assertNotEqual(previous, m.session)
        self.assertEqual(self.status(*old), ["stale"] * 3)
        self.assertEqual(self.count(), 4)
        self.assertEqual(list(m.local_memories(R)), [])
        self.assertEqual(build_prompt(m, R), "user: clean opening")
        self.assertEqual([u["id"] for u in m.allowed_utterances(R)], [safe])
        self.assertEqual(m._utterance(repeated)["text"], "I recall " + SECRET)
        self.assertEqual(m._utterance(reply)["text"], "answer " + SECRET)
        with self.assertRaises(PermissionError):
            m.get_memory(R, story, grant_id=grant)
        self.model.fail = False
        for source in [turn, reply, repeated, later, *old]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                m.summarize(R, "real", [source])
        fresh = m.record_turn("review", R, "real", "new start")
        self.assertNotEqual(m._utterance(fresh)["session"], previous)
        self.assertEqual(m._utterance(fresh)["used_grants"], "[]")
        self.db.close()
        self.start()
        self.assertEqual(self.status(*old), ["retired"] * 3)
        new = list(self.m.local_memories(R))
        self.assertEqual(len(new), 3)
        for row in new:
            self.assertNotIn(row["id"], old)
            self.assertEqual(row["text"], "clean opening")
            self.assertEqual(json.loads(row["derived_from"]), [safe])
            self.assertEqual(row["used_grants"], "[]")
            self.assertFalse(row["contains_fiction"])
        self.assertNotIn(SECRET, build_prompt(self.m, R))

    def test_revoke_and_restart(self):
        self.exercise("revoked")

    def test_gate_detects_text_change_before_collecting_local_context(self):
        self.exercise("text_changed")

    def test_retirement_ends_grant_immediately(self):
        self.exercise("source_ended")

    def chain(self):
        note = self.m.write_user_note("settings", R, "real", SECRET)
        outbound = self.share(note, C)
        local = self.m.record_turn("story", C, "fiction", "safe story")
        story = self.m.summarize(C, "fiction", [local, note], grants=[outbound])
        inbound = self.share(story, R)
        review = self.m.summarize(R, "real", [story], grants=[inbound])
        self.assertIn(SECRET, self.m._item(review)["text"])
        return note, outbound, story, inbound, review

    def test_chain_rewrite_requires_new_approval(self):
        note, outbound, story, inbound, review = self.chain()
        consent.revoke(self.m, outbound)
        self.ended(outbound, "revoked")
        self.ended(inbound, "source_ended")
        self.assertEqual(self.status(note, story, review), ["active", "retired", "retired"])
        self.assertNotIn(SECRET, build_prompt(self.m, C))
        self.assertNotIn("safe story", build_prompt(self.m, R))
        new, = self.m.local_memories(C)
        self.assertNotEqual(new["id"], story)
        self.assertIn("safe story", new["text"])
        self.assertNotIn(SECRET, new["text"])
        self.assertEqual(new["used_grants"], "[]")
        self.assertEqual(self.count(), 4)
        self.share(new["id"], R)
        self.assertIn("safe story", build_prompt(self.m, R))

    def test_abort_at_second_grant_pauses_until_retry(self):
        note, outbound, story, inbound, review = self.chain()
        self.db.execute("""
            CREATE TEMP TRIGGER fail_chain BEFORE UPDATE OF ended_at ON "grant"
            WHEN NEW.end_reason = 'source_ended'
            BEGIN SELECT RAISE(ABORT, 'chain failure'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "chain failure"):
            consent.revoke(self.m, outbound)
        self.assertFalse(self.db.in_transaction)
        for grant in (outbound, inbound):
            self.assertIsNone(self.grant(grant)["ended_at"])
            self.assertIsNone(self.grant(grant)["end_reason"])
        self.assertEqual(self.status(note, story, review), ["active"] * 3)
        self.db.execute("DROP TRIGGER fail_chain")
        with self.assertRaises(ConversationPaused):
            self.m.record_turn("fresh", C, "real", "must refuse")
        with self.assertRaises(ConversationPaused):
            build_prompt(self.m, C)
        self.assertEqual(self.db.execute("SELECT count(*) FROM turn").fetchone()[0], 2)
        self.m.retry_update()
        self.ended(outbound, "revoked")
        self.ended(inbound, "source_ended")
        self.assertIsNotNone(self.m.record_turn("fresh", C, "real", "resumed"))

    def test_follow_source_edges_without_any_inherited_grant(self):
        raw = self.m.record_turn("trip", C, "fiction", "clean")
        root = self.m.write_summary(C, "fiction", SECRET, [raw])
        child = self.m.summarize(C, "fiction", [root, raw])
        leaf = self.m.summarize(C, "fiction", [child, raw])
        grant = self.share(leaf, R)
        self.model.fail = True
        self.m.mark_stale(root)
        self.assertEqual(self.status(root, child, leaf), ["stale"] * 3)
        self.ended(grant, "source_ended")
        self.assertNotIn(SECRET, build_prompt(self.m, C))
        self.assertNotIn(SECRET, build_prompt(self.m, R))

    def test_no_remaining_source(self):
        note = self.m.write_user_note("settings", R, "real", SECRET)
        grant = self.share(note, C)
        only = self.m.summarize(C, "fiction", [note], grants=[grant])
        consent.revoke(self.m, grant)
        self.assertEqual(self.status(only), ["retired"])
        self.assertEqual(self.count(), 2)
        self.assertEqual(build_prompt(self.m, C), "")

    def test_stale_note_requires_handwriting(self):
        note = self.m.write_user_note("settings", R, "real", SECRET)
        grant = self.share(note, C)
        self.m.mark_stale(note)
        self.ended(grant, "source_ended")
        self.assertEqual(self.status(note), ["stale"])
        self.assertEqual(self.count(), 1)
        self.assertEqual(build_prompt(self.m, R), "")
        self.assertIn("by hand", self.messages[-1])
        self.assertIn("retire", self.messages[-1])
        new = self.m.write_user_note("new", R, "real", "new note", replaces=note)
        self.assertNotEqual(new, note)
        self.assertEqual(self.status(note, new), ["retired", "active"])
        self.assertEqual(build_prompt(self.m, C), "")

    def test_replacing_shared_source_ends_release(self):
        note, outbound, story, inbound, review = self.chain()
        self.m.write_user_note("new", R, "real", "another setting", replaces=note)
        self.ended(outbound, "source_ended")
        self.ended(inbound, "source_ended")
        self.assertEqual(self.status(note, story, review), ["retired"] * 3)
        self.assertNotIn(SECRET, build_prompt(self.m, C))

    def test_keep_only_still_approved_sources(self):
        note = self.m.write_user_note("settings", R, "real", SECRET)
        other = self.m.write_user_note("settings", R, "real", "speak slowly")
        first, second = self.share(note, C), self.share(other, C)
        old = self.m.summarize(C, "fiction", [note, other], grants=[first, second])
        consent.revoke(self.m, first)
        new, = self.m.local_memories(C)
        self.assertEqual(self.status(old), ["retired"])
        self.assertEqual(new["text"], "speak slowly")
        self.assertEqual(json.loads(new["derived_from"]), [other])
        self.assertEqual(json.loads(new["used_grants"]), [second])
        self.assertIsNone(self.grant(second)["ended_at"])
        consent.revoke(self.m, second)
        self.assertEqual(self.status(new["id"]), ["retired"])

    def test_prompt_only_grant_and_input_limit(self):
        note = self.m.write_user_note("settings", R, "real", SECRET)
        grant = self.share(note, C)
        raw = self.m.record_turn("clean", C, "real", "clean source")
        item = self.m.write_summary(C, "real", SECRET, [raw], grants=[grant])
        self.m.max_chars = 3
        with self.assertRaisesRegex(ValueError, "smaller range"):
            self.m.summarize(C, "real", [raw])
        consent.revoke(self.m, grant)
        self.assertEqual(self.status(item), ["stale"])
        self.assertNotIn(SECRET, build_prompt(self.m, C))
        self.assertIn("smaller range", self.messages[-1])
        self.m.max_chars = 100
        self.m.rewrite_stale()
        new, = self.m.local_memories(C)
        self.assertEqual(new["text"], "clean source")
