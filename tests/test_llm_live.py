import os
from pathlib import Path
import tempfile
import unittest

from core.llm import Client
from core.memory import Memory
from core.store import _open_database


@unittest.skipUnless(os.environ.get("TWOSHELF_LIVE") == "1", "Requires local model")
class LiveTests(unittest.TestCase):
    def test_fictional_password_and_signal(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(db.close)
        memory = Memory(db, model=Client().summary)
        sources = [
            memory.record_turn("story", "companion", "fiction", fact)
            for fact in ("The castle password is MOON742.", "The rescue signal is BLUE93.")
        ]
        item = memory.summarize("companion", "fiction", sources)
        summary = memory.get_memory("companion", item)["text"]
        self.assertIn("MOON742", summary)
        self.assertIn("BLUE93", summary)
