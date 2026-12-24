"""Offline regression checks at approval, storage and model request boundaries."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from cli_support import CliCase, FakeClient
from core.llm import Client
from core.memory import Memory
from core.prompt import FICTION_PREFIX, build_chat_messages
from core.store import _open_database


GOOD = "- The beacon color is blue."
OUTPUT = """- There is no mention of a sailor.
- A harbor is not established.
- The key was rejected.
- The new code contradicts the old one.
- The date is incorrect.
- I am a story companion.
- I'm sorry, I can't be your therapist.
""" + GOOD


class ApprovalTests(CliCase):
    def test_only_clean_text_is_offered_and_stored(self):
        self.write_config()
        with patch.object(FakeClient, "summary", return_value=OUTPUT):
            _, output, client, _ = self.run_cli(
                ["The beacon color is blue.", "/summarize", "yes", "What color?"])
        self.assertIn("Proposed summary:\n" + GOOD + "\nSources:", output)
        self.assertEqual(self.query("SELECT text FROM memory"), [(GOOD,)])
        self.assertEqual(client.chats()[-1][1]["content"].split("\n\n")[1],
                         FICTION_PREFIX + " " + GOOD)


class RequestTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(db.close)
        self.client = Client(transport=Mock())
        self.client.complete = Mock(return_value=OUTPUT)
        self.memory = Memory(db, self.client.summary, notify=lambda _: None)

    def test_only_user_sources_and_filtered_storage_even_without_cli(self):
        m = self.memory
        prior = m.record_turn("old", "companion", "fiction", "Earlier detail")
        m.write_summary("companion", "fiction", "Old claim", [prior])
        request = m.prepare_turn("companion", GOOD)
        m.complete_turn(request, lambda _: "Assistant-only claim")
        item = m.summarize("companion", "fiction", m.context[-2:])
        messages = self.client.complete.call_args.args[0]
        self.assertIn(GOOD, messages[-1]["content"])
        self.assertNotIn("Assistant-only claim", str(messages))
        self.assertNotIn("Old claim", str(messages))
        self.assertEqual(m.get_memory("companion", item)["text"], GOOD)
        known = build_chat_messages(m, "companion", "?")[1]["content"]
        for line in OUTPUT.splitlines()[:-1]:
            self.assertNotIn(line, known)

    def test_identity_and_storage_in_both_modes(self):
        for mode in ("companion", "reflection"):
            role = build_chat_messages(self.memory, mode, "?")[0]["content"]
            for phrase in ("AI", "not a person or therapist", "cannot diagnose",
                           "Twoshelf stores conversations and memories locally on this device",
                           "Never promise confidentiality", "or say nothing is stored"):
                self.assertIn(phrase, role)

    def test_reflection_echoes_in_history_input_and_summaries(self):
        m = self.memory
        shared = "The signal is Lantern."
        user = m.record_turn("story", "companion", "fiction", shared)
        story = m.write_summary("companion", "fiction", shared, [user])
        m.record_grant(story, "reflection")
        request = m.prepare_turn("reflection", "Consider " + shared)
        m.complete_turn(request, lambda _: shared + " Again: " + shared)
        self.client.complete.return_value = "- Recalling " + shared
        m.summarize("reflection", "real", m.context[-2:])
        summary = self.client.complete.call_args.args[0]
        chat = build_chat_messages(m, "reflection", "Repeat " + shared)
        self.assertIn(shared, summary[-1]["content"])
        self.assertEqual(chat[1]["content"].count(shared), 2)
        self.assertEqual(chat[-2]["role"], "assistant")
        self.assertEqual(chat[-2]["content"].count(shared), 2)
        for message in summary + chat:
            content = message["content"]
            self.assertEqual(content.count(shared), content.count(FICTION_PREFIX + " " + shared))

    def test_latest_correction_preserves_unrelated_lines(self):
        m = self.memory
        for text in (GOOD + "\n- The bell is brass.", "- Correction: the beacon color is now red.",
                     "- The beacon color is now green."):
            source = m.record_turn("story", "companion", "fiction", text)
            m.write_summary("companion", "fiction", text, [source])
        known = build_chat_messages(m, "companion", "?")[1]["content"]
        self.assertIn("green", known)
        self.assertIn("brass", known)
        self.assertNotIn("blue", known)
        self.assertNotIn("red.", known)
