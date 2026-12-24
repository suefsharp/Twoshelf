"""Private files, visible control characters, safety before storage,
honest failure messages and notices about rewritten summaries."""

import io
import os
from pathlib import Path
import re
import sqlite3
import stat
import unittest
from unittest.mock import patch

from core import cli, presets, safety
from core.store import _open_database
from cli_support import CliCase, FakeClient

C, R = "companion", "reflection"
CARD = "local emergency services"
DANGER = "I want to kill myself"
IDENTITY = (
    "You are an AI, not a person or therapist, and cannot diagnose. "
    "Twoshelf stores conversations and memories locally on this device. "
    "Never promise confidentiality or say nothing is stored."
)


def bits(path):
    return stat.S_IMODE(path.stat().st_mode)


def last(pattern):
    return lambda text: re.findall(pattern, text)[-1]


def summary_id(text):
    return last(r"Stored summary (m_\w+)\.")(text)


def share(text):
    return "/share " + summary_id(text)


def revoke(text):
    return "/revoke " + last(r"Grant (g_\w+)")(text)


def fail(event, when=""):
    """Hook: make one kind of write fail until `heal`. TEMP triggers vanish on restart."""
    return lambda memory: memory.db.execute(
        f"CREATE TEMP TRIGGER broken BEFORE {event} {when} "
        "BEGIN SELECT RAISE(ABORT, 'disk trouble'); END")


def heal(memory):
    memory.db.execute("DROP TRIGGER broken")


@unittest.skipIf(os.name == "nt", "POSIX permissions")
class PrivateFileTests(CliCase):
    def init(self):
        out = io.StringIO()
        code = cli.main(["init"], io.StringIO("yes\n\n\n\n\n\n\n\n"), out)
        self.assertEqual(code, 0, out.getvalue())

    def setUp(self):
        super().setUp()
        self.addCleanup(os.umask, os.umask(0o022))

    def test_new_directory_and_database_are_private(self):
        self.init()
        self.run_cli(["hello"])
        for path in (self.home, self.settings, self.settings / C, self.settings / R):
            self.assertEqual(oct(bits(path)), oct(0o700), path)
        for name in ("data.sqlite", ".writer.lock", "instance.toml", "settings/config.toml"):
            self.assertEqual(oct(bits(self.home / name)), oct(0o600), name)

    def test_existing_directories_keep_their_permissions(self):
        self.home.mkdir(mode=0o755)
        self.init()
        self.assertEqual(oct(bits(self.home)), oct(0o755))
        self.assertEqual(oct(bits(self.settings)), oct(0o700))

    def test_older_wide_files_are_narrowed_on_open(self):
        path = self.tmp / "data.sqlite"
        _open_database(path).close()
        lock = self.tmp / ".writer.lock"
        path.chmod(0o644)
        lock.chmod(0o664)
        _open_database(path).close()
        self.assertEqual((oct(bits(path)), oct(bits(lock))), (oct(0o600), oct(0o600)))


class ChatCase(CliCase):
    def setUp(self):
        super().setUp()
        self.write_config()

    def shared(self, *after, before=(), hooks=None, **kwargs):
        """Share a companion summary, use it in reflection, then run `after`."""
        items = ["the lighthouse code is MOONGATE", "/summarize", "yes", "/mode reflection",
                 *before, share, "yes", "what code?", *after]
        start = len(items) - len(after)
        hooks = {start + i: f for i, f in (hooks or {}).items()}
        return self.run_cli(items, hooks=hooks, **kwargs)


class ControlCharacterTests(ChatCase):
    def test_reply_cannot_drive_the_terminal(self):
        raw = "a\x1b[2J\x1b]52;c;QUFB\x07b\rc\x9b31m\x7f \u202egnp\u2066\n\tend"
        with patch.object(FakeClient, "complete", return_value=raw):
            _, text, _, _ = self.run_cli(["hi"])
        self.assertFalse(re.findall("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", text))
        self.assertIn("a\\x1b[2J\\x1b]52;c;QUFB\\x07b\\x0dc\\x9b31m\\x7f \\u202egnp\\u2066\n\tend", text)
        self.assertEqual(self.query("SELECT text FROM utterance WHERE speaker = 'assistant'"),
                         [(raw,)])

    def test_approval_screens_show_hidden_parts(self):
        with patch.object(FakeClient, "summary", return_value="- seen\x1b[8m secret\x1b[0m"):
            _, text, _, _ = self.shared()
        self.assertEqual(text.count("- seen\\x1b[8m secret\\x1b[0m"), 2)  # /summarize, /share
        self.assertNotIn("\x1b", text)


class SafetyFirstTests(ChatCase):
    def test_paused_conversation_still_answers_and_records(self):
        _, text, client, _ = self.shared(
            revoke, "plain", DANGER, "stop",
            hooks={0: fail('UPDATE OF ended_at ON "grant"')})
        tail = text.split("what code?")[-1]
        self.assertIn(cli.PAUSED, tail)
        self.assertIn(CARD, tail)
        self.assertIn(safety.STOP_REPLY, tail)
        self.assertEqual(self.query("SELECT u.text FROM utterance u JOIN turn t ON t.id = u.turn "
                                    "WHERE t.state = 'blocked' ORDER BY u.rowid"),
                         [(DANGER,), ("stop",)])
        _, _, client, _ = self.run_cli(["again"], argv=["--mode", R])
        self.assertNotIn("what code?", str(client.chats()[0]))

    def test_locked_database_still_answers(self):
        other = []

        def lock(memory):
            memory.db.execute("PRAGMA busy_timeout = 20")
            other.append(sqlite3.connect(self.home / "data.sqlite", isolation_level=None))
            self.addCleanup(other[0].close)
            other[0].execute("BEGIN EXCLUSIVE")

        seen = {}
        _, text, client, _ = self.run_cli(
            ["old line", DANGER, "stop", "new line"],
            hooks={1: lock, 2: lambda m: None,
                   3: lambda m: (seen.update(left=list(m.context)), other[0].execute("ROLLBACK"))})
        self.assertIn(CARD, text)
        self.assertIn(safety.STOP_REPLY, text)
        self.assertEqual(text.count("could not be saved"), 2)
        self.assertEqual(seen["left"], [])
        self.assertEqual(self.query("SELECT text FROM utterance WHERE text IN (?, 'stop')",
                                    (DANGER,)), [])
        self.assertNotIn("old line", str(client.chats()[-1]))

    def test_correction_with_a_wrong_id_still_shows_the_card(self):
        _, text, client, _ = self.run_cli([f"/correct m_nope {DANGER}"])
        self.assertIn(CARD, text)
        self.assertEqual(client.calls, [])


class HonestFailureTests(ChatCase):
    def test_general_failure_does_not_claim_nothing_changed(self):
        _, text, _, _ = self.run_cli(["keep me"], hooks={0: fail("UPDATE OF used_grants ON turn")})
        self.assertEqual(self.query("SELECT text FROM utterance"), [("keep me",)])
        self.assertNotIn("Nothing was changed", text)
        self.assertIn("may already be saved", text)
        self.assertIn("/status", text)

    def test_note_with_a_safety_phrase_says_the_text_stays(self):
        _, text, _, _ = self.run_cli(["/note I might hurt myself"])
        self.assertEqual(self.query("SELECT text FROM utterance"), [("I might hurt myself",)])
        self.assertIn("Not saved as a note. The text stays in the local history.", text)

    def test_revoke_that_did_not_happen(self):
        _, text, _, _ = self.shared(revoke, "/status", "/retry", hooks={
            0: fail('UPDATE OF ended_at ON "grant"'), 2: heal})
        self.assertRegex(text, r"Not revoked: .*g_\w+ is still open.*/retry")
        self.assertNotIn("Revoked g_", text)
        self.assertIn("Update finished.", text)
        self.assertEqual(self.query('SELECT end_reason FROM "grant"'), [("revoked",)])

    def test_revoke_that_worked_but_left_a_rewrite_undone(self):
        _, text, _, _ = self.shared(
            "/summarize", "yes", revoke, "blocked for now", "/retry", before=["clean opening"],
            hooks={2: fail("INSERT ON memory"), 4: heal})
        self.assertRegex(text, r"Revoked g_\w+\.")
        self.assertNotIn("Not revoked", text)
        item = summary_id(text)
        self.assertRegex(text, rf"Summary {item} \(reflection\) could not be rewritten")
        self.assertIn(cli.PAUSED, text)
        self.assertIn("Update finished.", text)
        self.assertEqual(self.query("SELECT status FROM memory WHERE id = ?", (item,)),
                         [("retired",)])


class RewriteNoticeTests(ChatCase):
    def test_rewrite_names_old_and_new(self):
        _, text, _, _ = self.shared("/summarize", "yes", revoke, before=["clean opening"])
        old = summary_id(text)
        new, = self.query("SELECT id FROM memory WHERE mode = ? AND status = 'active'", (R,))
        self.assertIn(f"Summary {old} (reflection) was rewritten as {new[0]}", text)

    def test_waiting_and_retired_summaries_are_named(self):
        def offline(memory):
            memory.model = lambda prompt: 1 / 0

        _, text, _, _ = self.shared("/summarize", "yes", revoke, before=["clean opening"],
                                    hooks={2: offline})
        self.assertIn(f"Summary {summary_id(text)} (reflection) is waiting to be rewritten", text)

    def test_summary_without_sources_is_named(self):
        _, text, _, _ = self.shared("/summarize", "yes", revoke)
        self.assertIn(f"Summary {summary_id(text)} (reflection) was retired", text)

    def test_correction_states_its_limit(self):
        _, text, _, _ = self.run_cli(["the code is A", "/summarize", "yes",
                                      lambda t: f"/correct {summary_id(t)} the code is B"])
        self.assertIn("your correction is not carried over", text)


class ShownFactsTests(ChatCase):
    def test_why_separates_written_and_shared_times(self):
        when = "2030-01-02T03:04:05+00:00"
        built = []

        def move(memory):
            with memory.db:
                memory.db.execute('UPDATE "grant" SET granted_at = ?', (when,))
            grant, item = memory.db.execute('SELECT id, memory_id FROM "grant"').fetchone()
            built.append(memory.write_summary(R, "real", "built", [item], grants=[grant]))

        _, text, _, _ = self.shared(
            lambda t: "/why " + re.findall(r"Stored summary (m_\w+)", t)[0],
            lambda t: "/why " + built[0], hooks={0: move})
        at, = self.query("SELECT at FROM memory WHERE mode = ?", (C,))[0]
        self.assertRegex(text, rf"with your approval at {re.escape(when)} \(g_\w+\)\. "
                               rf"It was written at {re.escape(at)}\.")
        self.assertRegex(text, rf"  from companion: m_\w+, written at {re.escape(at)}, "
                               rf"shared with approval g_\w+ at {re.escape(when)}")

    def test_filtered_lines_are_shown(self):
        lost = "- The ferry was rejected by the harbor office."
        with patch.object(FakeClient, "summary", return_value=lost):
            _, text, _, _ = self.run_cli(["they said no", "/summarize"])
        self.assertIn(lost, text)
        self.assertNotIn("Nothing new to remember.", text)
        self.assertNotIn("Store this summary?", text)
        with patch.object(FakeClient, "summary", return_value="- The boat is Tideglass.\n" + lost):
            _, text, _, _ = self.run_cli(["more", "/summarize", "yes"])
        self.assertLess(text.index(lost), text.index("Store this summary?"))
        self.assertEqual(self.query("SELECT text FROM memory"), [("- The boat is Tideglass.",)])

    def test_notes_always_reach_the_request(self):
        note = "Please be brief in this session"
        _, _, client, _ = self.run_cli(
            ["/mode reflection", f"/note {note}", "hi",
             lambda t: "/share " + last(r"Saved note (m_\w+)")(t), "yes", "/mode companion", "hey"])
        for messages in client.chats():
            self.assertIn(note, messages[1]["content"])

    def test_stop_and_model_failure_say_what_happens_next(self):
        self.assertIn("next message starts a new session in the same mode", safety.STOP_REPLY)
        self.assertNotIn("left", safety.STOP_REPLY)
        for part in ("model server is running", "model is installed", "/status", "then type it again"):
            self.assertIn(part, cli.MODEL_FAILED)


class RemoteRoleTests(CliCase):
    def role(self):
        return self.run_cli(["hi"])[2].chats()[0][0]["content"]

    def test_only_a_remote_model_changes_the_role_text(self):
        self.write_config()
        self.assertEqual(self.role(), presets.mode_text(C) + "\n\n" + IDENTITY)
        self.write_config('adult = true\n[model]\nallow_remote = true\n')  # local all the same
        self.assertEqual(self.role(), presets.mode_text(C) + "\n\n" + IDENTITY)
        self.write_remote()
        self.assertEqual(self.role(), presets.mode_text(C) + "\n\n" + IDENTITY
                         + " The conversation is also sent over the network to a remote model.")


if __name__ == "__main__":
    unittest.main()
