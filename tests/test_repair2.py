"""Offline regression tests for sessions with no new facts."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from cli_support import CliCase, FakeClient
from core.llm import filter_summary
from core.memory import Memory
from core.store import _open_database


REPORT = ("None of the listed items have factual answers provided in the session. "
          "All queries pertain to fictional elements with no actual responses given.")
FACT = "- The lighthouse has a blue door."


class SummaryTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(self.db.close)
        self.model = Mock()
        self.memory = Memory(self.db, self.model, notify=lambda _: None)
        self.source = self.memory.record_turn("story", "companion", "fiction", "What time is it?")

    def summarize(self, output):
        self.model.return_value = output
        return self.memory.summarize("companion", "fiction", [self.source])

    def test_no_row_or_known_fact(self):
        for output in ("NONE", "None.", REPORT, "  ", "- The date was not provided."):
            with self.subTest(output=output):
                result = self.summarize(output)
                self.assertFalse(result)
                self.assertEqual(self.memory.get_memory("companion", result)["text"], "")
                self.assertEqual(self.db.execute("SELECT text FROM memory").fetchall(), [])
                request = self.memory.prepare_turn("companion", "What is the menu?")
                known = request.messages[1]["content"]
                self.assertIn("Known facts", known)
                if output.strip():
                    self.assertNotIn(output, known)
                self.memory.complete_turn(request, lambda _: "I don't know.")

    def test_mixed_summary(self):
        item = self.summarize("\n".join(("NONE", FACT, "None.", REPORT)))
        self.assertEqual(self.memory.get_memory("companion", item)["text"], FACT)

    def test_individual_non_facts(self):
        for line in ("- Nothing.", "N/A", "No facts", "1. No new facts.",
                     "No actual responses given.", "All queries pertain to the feast.",
                     "The listed items have no dates.", "The session contains only questions."):
            with self.subTest(line=line):
                self.assertEqual(filter_summary(line), "")

    def test_story_negatives(self):
        for fact in ("The user has no siblings in the story", "The lighthouse has none left"):
            self.assertEqual(filter_summary(fact), fact)

    def test_legacy_rows_unchanged_and_omitted_locally_and_when_shared(self):
        for text in ("None.", "  ", "NONE\n" + REPORT):
            item = self.memory.write_summary("companion", "fiction", text, [self.source])
            self.memory.record_grant(item, "reflection")
        before = self.db.execute("SELECT * FROM memory ORDER BY rowid").fetchall()
        self.assertEqual(len(before), 3)
        for mode in ("companion", "reflection"):
            request = self.memory.prepare_turn(mode, "What is the wheel count?")
            known = request.messages[1]["content"]
            self.assertNotIn("None.", known)
            self.assertNotIn(REPORT, known)
            self.assertNotIn("[FICTION", known)
            self.assertFalse(request.source_ids)
            self.memory.complete_turn(request, lambda _: "I don't know.")
        self.assertEqual(self.db.execute("SELECT * FROM memory ORDER BY rowid").fetchall(), before)


class NoticeTests(CliCase):
    def test_no_approval_for_empty_summary(self):
        self.write_config()
        with patch.object(FakeClient, "summary", return_value="NONE"):
            _, output, client, _ = self.run_cli(["What time is it?", "/summarize", "What day?"])
        self.assertIn("Nothing new to remember.", output)
        self.assertNotIn("Proposed summary:", output)
        self.assertNotIn("Store this summary?", output)
        self.assertEqual(len(client.chats()), 2)
        self.assertEqual(self.query("SELECT text FROM memory"), [])
