import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class AdultsOnlyTests(unittest.TestCase):
    def start(self, declaration, *, use_default=False):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp)
            if use_default:
                env.pop("TWOSHELF_HOME", None)
                home = Path(tmp) / ".local/share/Twoshelf"
            else:
                home = Path(tmp) / "custom"
                env["TWOSHELF_HOME"] = str(home)
            if declaration is not None:
                settings = home / "settings"
                settings.mkdir(parents=True)
                (home / "instance.toml").write_text('kind = "test"\n', encoding="utf-8")
                (settings / "config.toml").write_text(declaration, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-B", "-m", "core.cli"],
                env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL,
            )

    def test_refuse_missing_declaration(self):
        for config in (None, ""):
            with self.subTest(config=config):
                result = self.start(config)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("18+", result.stderr)

    def test_refuse_non_adult(self):
        result = self.start("adult = false")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("18+", result.stderr)

    def test_require_boolean(self):
        for config in ('adult = "true"', "adult = 1", "adult ="):
            with self.subTest(config=config):
                result = self.start(config)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("18+", result.stderr)

    def test_accept_adult(self):
        for use_default in (False, True):
            with self.subTest(use_default=use_default):
                result = self.start("adult = true", use_default=use_default)
                self.assertEqual(result.returncode, 0, result.stderr)
