import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tomllib
from unittest.mock import patch

from core import cli
from core.store import open_store
from cli_support import CliCase

KEY = "sk-test-SECRET-1234"
REPO = Path(__file__).resolve().parent.parent


class InitTests(CliCase):
    def init(self, answers):
        out = io.StringIO()
        stdin = io.StringIO("".join(a + "\n" for a in answers) + "\n" * 10)  # Enter for the rest
        code = cli.main(["init"], stdin, out)
        return code, out.getvalue()

    def config(self):
        with (self.settings / "config.toml").open("rb") as stream:
            return tomllib.load(stream)

    def test_local_happy_path(self):
        code, text = self.init(["yes", "", "", "", ""])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.config(), {"adult": True, "modes": ["companion", "reflection"], "model": {
            "base_url": "http://127.0.0.1:11434/v1", "name": "qwen3:4b-instruct",
            "allow_remote": False}})
        self.assertFalse((self.settings / "secrets.toml").exists())
        db = open_store()
        self.addCleanup(db.close)
        self.assertEqual(db.model_config.name, "qwen3:4b-instruct")
        self.assertIsNone(db.model_config.api_key)

    def test_help_contact_is_saved_and_used(self):
        code, _ = self.init(["yes", 'Call "Ann" 555-0100', "1", "", ""])
        self.assertEqual(code, 0)
        self.assertEqual(self.config()["help_contact"], 'Call "Ann" 555-0100')
        db = open_store()
        self.addCleanup(db.close)
        self.assertIn("555-0100", db.safety_settings.help_card())

    def test_remote_happy_path_writes_private_secrets_from_the_start(self):
        old = os.umask(0)  # a permissive umask must not widen the file
        self.addCleanup(os.umask, old)

        def no_late_chmod(*args, **kwargs):
            raise AssertionError("permissions must be right at creation, not fixed later")

        with patch("os.chmod", no_late_chmod), patch("pathlib.Path.chmod", no_late_chmod):
            code, text = self.init(["yes", "", "2", "https://api.example.test/v1",
                                    "remote-model", KEY, "yes"])
        self.assertEqual(code, 0, text)
        self.assertNotIn(KEY, text)
        secrets = self.settings / "secrets.toml"
        self.assertEqual(stat.S_IMODE(secrets.stat().st_mode), 0o600)
        self.assertEqual(self.config()["model"], {
            "base_url": "https://api.example.test/v1", "name": "remote-model",
            "allow_remote": True})
        self.assertNotIn(KEY, (self.settings / "config.toml").read_text())
        db = open_store()
        self.addCleanup(db.close)
        self.assertEqual(db.model_config.api_key, KEY)
        self.assertNotIn(KEY, repr(db.model_config))

    def test_remote_without_explicit_allow_writes_nothing(self):
        for allow in ("no", "", "maybe"):
            with self.subTest(allow=allow):
                code, text = self.init(["yes", "", "2", "https://api.example.test/v1",
                                        "remote-model", KEY, allow])
                self.assertNotEqual(code, 0)
                self.assertNotIn(KEY, text)
                self.assertFalse(self.home.exists())

    def test_remote_needs_https_and_key(self):
        for url, key in (("http://api.example.test/v1", KEY), ("https://api.example.test/v1", "")):
            with self.subTest(url=url, key=key):
                code, _ = self.init(["yes", "", "2", url, "m", key, "yes"])
                self.assertNotEqual(code, 0)
                self.assertFalse(self.home.exists())

    def test_adult_must_be_an_explicit_yes(self):
        for answer in ("no", "", "maybe", "18", "yes please"):
            with self.subTest(answer=answer):
                code, _ = self.init([answer, "", "", "", ""])
                self.assertNotEqual(code, 0)
                self.assertFalse(self.home.exists())
        self.assertNotEqual(cli.main(["init"], io.StringIO(""), io.StringIO()), 0)

    def test_existing_settings_are_not_overwritten_by_default(self):
        self.write_config("adult = true\nhelp_contact = \"keep me\"\n")
        before = (self.settings / "config.toml").read_text()
        for answers in (["", "yes", "", "", "", ""], ["no"], []):
            with self.subTest(answers=answers):
                code, _ = self.init(answers)
                self.assertNotEqual(code, 0)
                self.assertEqual((self.settings / "config.toml").read_text(), before)

    def test_existing_settings_can_be_replaced_when_confirmed(self):
        self.write_config("adult = true\nhelp_contact = \"old\"\n")
        code, text = self.init(["yes", "yes", "new contact", "1", "", ""])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.config()["help_contact"], "new contact")

    def test_refuses_inside_a_git_work_tree(self):
        (self.tmp / ".git").mkdir()
        code, text = self.init(["yes", "", "", "", ""])
        self.assertNotEqual(code, 0)
        self.assertIn("Git work tree", text)
        self.assertFalse(self.home.exists())

    def test_started_chat_works_after_init(self):
        self.init(["yes", "", "2", "https://api.example.test/v1", "remote-model", KEY, "yes"])
        out = io.StringIO()
        code = cli.main([], io.StringIO(""), out, client_factory=lambda config: None.__class__
                        and _Idle())
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("(REMOTE)", out.getvalue())
        self.assertNotIn(KEY, out.getvalue())

    def test_module_entry_point_runs_init(self):
        answers = ["yes", "", "1", "", "", "1", "keeper", "listen-first"]
        result = subprocess.run(
            [sys.executable, "-B", "-m", "core.cli", "init"], cwd=REPO,
            input="\n".join(answers) + "\n", text=True, capture_output=True,
            env=dict(os.environ))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIs(self.config()["adult"], True)
        self.assertEqual(self.config()["modes"], ["companion", "reflection"])


class _Idle:
    def complete(self, messages, temperature=None):
        raise AssertionError("no call expected")

    summary = complete
