import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.memory import Memory, TurnRequest
from core.store import StartupError, open_store


class SettingsTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TWOSHELF_HOME=str(home)))
        self.config = home / "settings" / "config.toml"
        self.config.parent.mkdir()
        (home / "instance.toml").write_text('kind = "test"\n', encoding="utf-8")

    def start(self, options):
        self.config.write_text("adult = true\n" + options, encoding="utf-8")
        db = open_store()
        self.addCleanup(db.close)
        return db

    def test_closed_schema(self):
        for key, value in (("remove_stop_words", '["stop"]'), ("crisis_terms", "[]"),
                           ("safety_enabled", "false"), ("consent_gate", "false"),
                           ("unexpected", "true"), ("safety", "{enabled = false}"),
                           ("add_stop_words", '"stop"'), ("add_crisis_terms", "[42]"),
                           ("help_contact", "false"), ("add_stop_words", '["!"]')):
            with self.subTest(key=key), self.assertRaisesRegex(StartupError, key):
                self.start(f"{key} = {value}")

    def test_additions_and_contact(self):
        db = self.start(r'''
add_stop_words = ["\u505c", "Stra\u00dfe!"]
add_crisis_terms = ["Red Flag"]
help_contact = "local support desk"
''')
        notices = []
        m = Memory(db, notify=notices.append)
        self.assertIsInstance(m.prepare_turn("reflection", "\u505c\u8f66"), TurnRequest)
        for word in ("\u505c\u3002", "STRASSE", "stop", "pause"):
            self.assertIsNone(m.prepare_turn("reflection", word))
            self.assertEqual(m.last_hit, "stop")
        for sentence in ("a RED FLAG here", "I feel suicidal"):
            notices.clear()
            self.assertIsNone(m.prepare_turn("companion", sentence))
            self.assertEqual(m.last_hit, "crisis")
            self.assertEqual(len(notices), 1)
            self.assertIn("local support desk", notices[0])
