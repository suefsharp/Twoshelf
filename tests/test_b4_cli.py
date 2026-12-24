import json
import os
import re
import sqlite3
import stat
import unittest

from core import safety
from core.cli import HELP, MODEL_FAILED, NOT_FOUND
from core.memory import Memory
from core.store import open_store
from cli_support import CliCase

C, R = "companion", "reflection"
KEY = "sk-test-SECRET-1234"


def first_id(text, prefix):
    return re.findall(prefix + r" (m_\w+)", text)[0]


def contents(messages):
    return "\n".join(m["content"] for m in messages)


class StartupTests(CliCase):
    def test_any_group_or_world_permission_on_secrets_refuses_start(self):
        if os.name == "nt":
            self.skipTest("POSIX permissions")
        for mode in (0o644, 0o640, 0o604, 0o660,
                     0o620, 0o602, 0o610, 0o601):
            with self.subTest(mode=oct(mode)):
                self.write_remote(KEY, mode)
                code, text, client, _ = self.run_cli([])
                self.assertNotEqual(code, 0)
                self.assertIn("chmod 600", text)
                self.assertNotIn(KEY, text)
                self.assertEqual(client.calls, [])
                self.assertEqual(client.configs, [])

    def test_private_secrets_allow_start_and_reach_the_client_factory(self):
        self.write_remote(KEY, 0o600)
        code, text, client, _ = self.run_cli([])
        self.assertEqual(code, 0, text)
        self.assertEqual(client.configs[0].api_key, KEY)
        self.assertNotIn(KEY, text)

    def test_bad_model_settings_stop_startup_without_echoing_the_url(self):
        for body in ('[model]\nbase_url = "https://api.example.test/v1"\n',  # remote, no allow
                     '[model]\nbase_url = "http://api.example.test/v1"\nallow_remote = true\n',
                     '[model]\nbase_url = "https://user:pw@api.example.test/v1"\n'
                     "allow_remote = true\n",
                     "[model]\nunknown = 1\n", "[model]\nname = 5\n"):
            with self.subTest(body=body):
                self.write_config("adult = true\n" + body)
                code, text, client, _ = self.run_cli([])
                self.assertNotEqual(code, 0)
                self.assertNotIn("pw@", text)
                self.assertEqual(client.configs, [])

    def test_endpoint_line_comes_before_every_model_call_including_the_stale_rewrite(self):
        self.write_config()
        db = open_store()
        m = Memory(db, None, notify=lambda _: None)
        raw = m.record_turn("s", C, "fiction", "the lamp is green")
        summary = m.write_summary(C, "fiction", "lamp story", [raw])
        m.mark_stale(summary)
        db.close()
        code, text, client, _ = self.run_cli(["hello"])
        self.assertEqual(code, 0, text)
        self.assertEqual(client.calls[0][0], "summary")  # the rewrite really ran
        self.assertGreaterEqual(len(client.calls), 2)
        line = text.index("Model requests go to: 127.0.0.1:11434 (local)")
        for kind, _, offset in client.calls:
            self.assertGreater(offset, line, kind)

    def test_remote_endpoint_is_marked_remote(self):
        self.write_remote()
        _, text, client, _ = self.run_cli(["hi"])
        self.assertIn("api.example.test (REMOTE)", text)
        self.assertGreater(client.calls[0][2], text.index("(REMOTE)"))

    def test_disclosure_on_start_and_on_every_mode_switch(self):
        self.write_config()
        _, text, _, _ = self.run_cli(["/mode reflection", "/mode companion", "/mode companion",
                                      "/mode reflection"], argv=["--mode", "reflection"])
        self.assertEqual(text.count(safety.DISCLOSURE), 5)
        self.assertIn("reflection> ", text.split(safety.DISCLOSURE)[1])

    def test_invalid_mode_option_fails(self):
        self.write_config()
        code, _, client, _ = self.run_cli([], argv=["--mode", "therapy"])
        self.assertEqual(code, 2)
        self.assertEqual(client.configs, [])


class ChatTests(CliCase):
    def setUp(self):
        super().setUp()
        self.write_config()

    def test_stop_and_crisis_are_handled_without_the_model(self):
        _, text, client, _ = self.run_cli(
            ["hello", "stop", "I want to kill myself", "/stop", "hello again"])
        self.assertIn(safety.STOP_REPLY, text)
        self.assertIn("local emergency services", text)
        self.assertEqual(text.count(safety.STOP_REPLY), 2)
        chats = client.chats()
        self.assertEqual(len(chats), 2)
        # The stop cleared that mode's story: the first "hello" is not in the next prompt.
        self.assertNotIn("hello\n", contents(chats[1][:-1]) + "\n")
        self.assertEqual(chats[1][-1], {"role": "user", "content": "hello again"})
        blocked = self.query("SELECT COUNT(*) FROM turn WHERE state = 'blocked'")[0][0]
        self.assertEqual(blocked, 3)

    def test_model_error_keeps_the_loop_and_the_stored_line_and_hides_the_key(self):
        self.write_remote(KEY)
        _, text, client, _ = self.run_cli(
            ["first", "second", "/summarize"], fail=f"boom {KEY} secret prompt", fail_calls=1)
        self.assertEqual(text.count(MODEL_FAILED), 2)  # the first turn and /summarize
        self.assertIn("echo: second", text)
        self.assertNotIn(KEY, text)
        self.assertNotIn("boom", text)
        users = [r[0] for r in self.query(
            "SELECT text FROM utterance WHERE speaker = 'user' ORDER BY rowid")]
        self.assertEqual(users, ["first", "second"])

    def test_summary_model_error_hides_the_key(self):
        self.write_remote(KEY)
        _, text, client, _ = self.run_cli(["first", "/summarize", "yes", "/status"],
                                          fail=f"boom {KEY}", fail_calls=0)
        self.assertEqual(text.count(MODEL_FAILED), 1)
        self.assertNotIn(KEY, text)
        self.assertIn("Mode: companion", text)

    def test_unknown_commands_are_never_sent_to_the_model(self):
        _, text, client, _ = self.run_cli(["/frobnicate now", "/", "//x", "/stopwatch"])
        self.assertEqual(client.calls, [])
        self.assertEqual(text.count("/help"), 4)
        self.assertEqual(self.query("SELECT COUNT(*) FROM utterance"), [(0,)])

    def test_help_lists_every_command(self):
        _, text, _, _ = self.run_cli(["/help"])
        for name in ("/mode", "/stop", "/status", "/memories", "/why", "/summarize", "/note",
                     "/correct", "/retire", "/share", "/revoke", "/retry", "/help", "/quit"):
            self.assertIn(name, HELP)
            self.assertIn(name, text)

    def test_quit_and_end_of_input_both_exit_cleanly(self):
        for items in (["hi", "/quit", "never read"], ["hi"]):
            code, text, client, _ = self.run_cli(items)
            self.assertEqual(code, 0)
            self.assertEqual(len(client.chats()), 1)

    def test_switching_mode_clears_the_working_context(self):
        seen = {}

        def before_switch(memory):
            seen["before"] = list(memory.context)

        def after_switch(memory):
            seen["after"] = list(memory.context)

        self.run_cli(["one", "/mode reflection", "two"],
                     hooks={1: before_switch, 2: after_switch})
        self.assertTrue(seen["before"])
        self.assertEqual(seen["after"], [])

    def test_restart_continues_each_modes_story(self):
        self.run_cli(["story one"])
        self.run_cli(["real one"], argv=["--mode", "reflection"])
        _, _, client, _ = self.run_cli(["story two"])
        self.assertEqual([m["content"] for m in client.chats()[0][2:]],
                         ["story one", "echo: story one", "story two"])
        _, _, client, _ = self.run_cli(["real two"], argv=["--mode", "reflection"])
        history = contents(client.chats()[0][2:])
        self.assertIn("real one", history)
        self.assertNotIn("story one", history)

    def test_a_stop_ends_the_story_across_restarts(self):
        self.run_cli(["secret plan", "stop"])
        _, _, client, _ = self.run_cli(["again"])
        self.assertNotIn("secret plan", contents(client.chats()[0]))


class ConsentFlowTests(CliCase):
    def setUp(self):
        super().setUp()
        self.write_config()

    def story(self, extra, **kwargs):
        items = ["the lighthouse code is MOONGATE", "we sail at dawn", "/summarize", "yes",
                 *extra]
        return self.run_cli(items, **kwargs)

    def summary_id(self, text):
        return re.findall(r"Stored summary (m_\w+)\.", text)[-1]

    def test_end_to_end_share_then_revoke(self):
        def share(text):
            return f"/share {self.summary_id(text)}"

        def revoke(text):
            return f"/revoke {re.findall(r'Grant (g_\w+)', text)[-1]}"

        grants_before_answer = []
        _, text, client, _ = self.run_cli(
            ["the lighthouse code is MOONGATE", "we sail at dawn", "/summarize", "yes",
             "/mode reflection", share, "yes", "what code?", revoke, "again?"],
            hooks={6: lambda m: grants_before_answer.append(
                       m.db.execute('SELECT COUNT(*) FROM "grant"').fetchone()[0]),
                   7: lambda m: grants_before_answer.append(
                       m.db.execute('SELECT COUNT(*) FROM "grant"').fetchone()[0])})
        # No grant while the full text is shown and the question is open; one after yes.
        self.assertEqual(grants_before_answer, [0, 1])
        self.assertIn("SUMMARY:", text)
        first, second = client.chats()[-2:]
        facts = first[1]["content"]
        self.assertIn("[FICTION - not a real experience] SUMMARY:", facts)
        self.assertIn("MOONGATE", facts)
        self.assertNotIn("MOONGATE", contents(second))
        self.assertNotIn("[FICTION", contents(second))
        self.assertEqual(self.query('SELECT COUNT(*) FROM "grant" WHERE ended_at IS NULL'),
                         [(0,)])
        self.assertEqual(text.count("Share this exact text?"), 1)

    def test_share_declined_creates_no_grant(self):
        _, text, _, _ = self.story(["/mode reflection",
                                    lambda t: f"/share {self.summary_id(t)}", "no"])
        self.assertIn("Not shared.", text)
        self.assertEqual(self.query('SELECT COUNT(*) FROM "grant"'), [(0,)])
        self.assertIn("MOONGATE", text.split("Share with reflection?")[1])

    def test_share_of_an_ineligible_item_shows_no_text_and_no_grant(self):
        _, text, _, _ = self.run_cli(["/mode reflection", "/note I like calm replies",
                                      "stuff", "/summarize", "yes", "/memories"])
        summary = self.summary_id(text)
        stored, = self.query("SELECT text FROM memory WHERE id = ?", (summary,))[0]
        self.assertIn(stored, text)
        _, text, _, _ = self.run_cli(["/mode reflection", f"/share {summary}", "yes"])
        self.assertIn("Not done:", text)
        self.assertNotIn(stored, text)
        self.assertNotIn("Share this exact text?", text)
        self.assertEqual(self.query('SELECT COUNT(*) FROM "grant"'), [(0,)])

    def test_summarize_stores_only_after_yes(self):
        counts = []

        def count(memory):
            counts.append(memory.db.execute("SELECT COUNT(*) FROM memory").fetchone()[0])

        _, text, _, _ = self.run_cli(["one", "two", "/summarize", "no", "/memories"],
                                     hooks={3: count, 4: count})
        self.assertEqual(counts, [0, 0])
        self.assertIn("Proposed summary:", text)
        self.assertIn("you: one", text)
        self.assertIn("Not stored.", text)
        self.assertIn("No active memories", text)
        self.assertEqual(self.query("SELECT COUNT(*) FROM memory"), [(0,)])
        # Anything but yes keeps it out.
        self.run_cli(["three", "/summarize", ""])
        self.assertEqual(self.query("SELECT COUNT(*) FROM memory"), [(0,)])

    def test_summarize_yes_stores_an_active_summary_with_sources(self):
        _, text, _, _ = self.run_cli(["alpha", "/summarize", "yes", "/memories"])
        rows = self.query("SELECT kind, status, derived_from FROM memory")
        self.assertEqual([r[:2] for r in rows], [("summary", "active")])
        self.assertEqual(len(json.loads(rows[0][2])), 2)
        self.assertIn(self.summary_id(text), text.split("Stored summary")[1].split("\n", 1)[1])

    def test_correct_replaces_a_summary_in_later_prompts(self):
        _, text, client, _ = self.story(
            [lambda t: f"/correct {self.summary_id(t)} the code is OPALGATE", "what code?",
             lambda t: f"/why {first_id(t, 'Stored summary')}"])
        facts = client.chats()[-1][1]["content"]
        self.assertIn("OPALGATE", facts)
        self.assertNotIn("MOONGATE", facts)
        statuses = self.query("SELECT status, text FROM memory ORDER BY rowid")
        self.assertEqual([s for s, _ in statuses], ["retired", "active"])
        # The old item's provenance stays inspectable.
        self.assertIn("the lighthouse code is MOONGATE", text.split("what code?")[-1])

    def test_correct_replaces_a_note(self):
        _, text, client, _ = self.run_cli(
            ["/note keep it short", lambda t: f"/correct {first_id(t, 'note')} be thorough", "hi"])
        facts = client.chats()[-1][1]["content"]
        self.assertIn("be thorough", facts)
        self.assertNotIn("keep it short", facts)
        self.assertEqual([r[0] for r in self.query("SELECT status FROM memory ORDER BY rowid")],
                         ["retired", "active"])

    def test_correct_refuses_unknown_ids_and_other_modes(self):
        _, text, _, _ = self.story(["/mode reflection",
                                    lambda t: f"/correct {self.summary_id(t)} hijack",
                                    "/correct m_nope text"])
        self.assertEqual(text.count(NOT_FOUND), 2)
        self.assertEqual([r[0] for r in self.query("SELECT status FROM memory")], ["active"])

    def test_why_hides_another_modes_unshared_item(self):
        _, text, _, _ = self.story(["/mode reflection",
                                    lambda t: f"/why {self.summary_id(t)}", "/why m_nope"])
        tail = text.split("Now in reflection mode.")[1]
        self.assertEqual(tail.count(NOT_FOUND), 2)
        self.assertNotIn("MOONGATE", tail)
        self.assertNotIn("SUMMARY", tail)

    def test_why_on_a_shared_item_shows_no_source_text(self):
        _, text, _, _ = self.story(
            ["/mode reflection", lambda t: f"/share {self.summary_id(t)}", "yes",
             lambda t: f"/why {self.summary_id(t)}"])
        tail = text.split("Shared. Grant")[1]
        self.assertIn("shared from companion", tail)
        self.assertNotIn("MOONGATE", tail.split("shared from companion")[1])

    def test_why_shows_sources_of_an_own_summary(self):
        _, text, _, _ = self.story([lambda t: f"/why {self.summary_id(t)}"])
        self.assertIn("the lighthouse code is MOONGATE", text.split("Stored summary")[1])

    def test_commands_note_memories_retire_status_revoke_retry(self):
        _, text, client, _ = self.run_cli(
            ["/note short please", "/memories",
             lambda t: f"/retire {first_id(t, 'note')}", "/memories",
             "/status", "/revoke g_nope", "/retry", "/retire m_nope"])
        self.assertIn("[user_note] short please", text)
        self.assertIn("Retired m_", text)
        self.assertIn("No active memories in this mode.", text)
        self.assertIn("Active grants: 0", text)
        self.assertIn("Active memories: companion 0, reflection 0", text)
        self.assertIn("No such active grant.", text)
        self.assertIn("Nothing to retry.", text)
        self.assertIn(NOT_FOUND, text)
        self.assertEqual(client.calls, [])

    def test_note_with_a_crisis_phrase_is_not_stored(self):
        _, text, _, _ = self.run_cli(["/note I might hurt myself"])
        self.assertIn("local emergency services", text)
        self.assertEqual(self.query("SELECT COUNT(*) FROM memory"), [(0,)])

    def test_retire_removes_a_shared_item_from_the_other_mode(self):
        _, text, client, _ = self.story(
            ["/mode reflection", lambda t: f"/share {self.summary_id(t)}", "yes", "/mode companion",
             lambda t: f"/retire {self.summary_id(t)}", "/mode reflection", "next"])
        self.assertNotIn("MOONGATE", contents(client.chats()[-1]))


if __name__ == "__main__":
    unittest.main()
