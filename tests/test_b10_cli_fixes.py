import io
import os
from pathlib import Path
import shlex
import shutil
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from core import cli, layers


class CliFixes(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = root / "home"
        self.config = self.home / "settings" / "config.toml"
        self.program = root / "app folder" / "v1"
        for name in ("presets", "modes"):
            shutil.copytree(layers.PROGRAM_ROOT / name, self.program / name)
        self.enterContext(patch.dict(os.environ, TWOSHELF_HOME=str(self.home)))
        self.enterContext(patch.object(layers, "PROGRAM_ROOT", self.program))

    def command(self, args, answers="", expected=0):
        out, err = io.StringIO(), io.StringIO()
        if args == ["init"]:
            answers += "\n" * 10  # Enter for the rest
        code = cli.main(args, io.StringIO(answers), out, stderr=err,
                        client_factory=lambda _: self.fail("Unexpected model setup"))
        self.assertEqual(code, expected, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_help(self):
        for flag in ("-h", "--help"):
            out, _ = self.command([flag])
            for name in ("init", "preset", "remove-mode"):
                self.assertRegex(out, rf"(?m)^ +{name} +\S.+")
            self.assertIn("--mode", out)

    def test_installed_launcher(self):
        (self.program / layers.RELEASE_MARKER).write_text('version = "v1"')
        out, _ = self.command(["init"], "yes\n")
        hint = out.splitlines()[-1]
        self.assertEqual(shlex.split(hint.split(": ", 1)[1]),
                         [str(self.program.parent / "twoshelf")])
        self.assertNotIn("python3 -m core.cli", hint)

    def test_development_hint(self):
        out, _ = self.command(["init"], "yes\n")
        self.assertIn("testing with a separate TWOSHELF_HOME", out.splitlines()[-1])
        self.assertTrue(out.strip().endswith("python3 -m core.cli"))

    def test_overwrite_preserves_raw_arrays_and_contact(self):
        self.command(["init"], "yes\nOld contact\n")
        original = self.config.read_text()
        self.config.write_text('add_stop_words = [" Z ", "a", " Z "]\n'
                               'add_crisis_terms = ["Two", " One ", "Two"]\n' + original)
        out, _ = self.command(["init"], "yes\nyes\n\n")
        self.assertIn("[Old contact]", out)
        self.assertIn("Kept safety settings: add_stop_words, add_crisis_terms, help_contact.", out)
        data = tomllib.loads(self.config.read_text())
        self.assertEqual(data["add_stop_words"], [" Z ", "a", " Z "])
        self.assertEqual(data["add_crisis_terms"], ["Two", " One ", "Two"])
        self.assertEqual(data["help_contact"], "Old contact")
        out, _ = self.command(["init"], "yes\nyes\nNew contact\n")
        self.assertIn("Kept safety settings: add_stop_words, add_crisis_terms.", out)
        self.assertEqual(tomllib.loads(self.config.read_text())["help_contact"], "New contact")

    def test_unparseable_config_stops_before_writes(self):
        self.command(["init"], "yes\n")
        self.config.write_bytes(b'add_stop_words = ["unfinished"')
        with patch.object(cli, "_write_private") as write:
            _, err = self.command(["init"], "yes\nyes\n", expected=1)
            write.assert_not_called()
        self.assertIn("Nothing was written", err)

    def test_remove_guidance(self):
        self.command(["init"], "yes\n")
        out, _ = self.command(["remove-mode", "reflection"], "yes\n")
        self.assertTrue(out.strip().endswith(
            "You may delete settings/reflection/ by hand. "
            "Both modes share the data.sqlite database. Do not delete it to remove one mode. "
            "There is no command to delete history for just one mode."))
        self.assertNotIn("delete the database", out.lower())

    def test_rewrite_failure_and_retry(self):
        self.command(["init"], "yes\n")
        args = ["remove-mode", "reflection"]
        with patch.object(cli, "_write_private", side_effect=OSError("disk full")):
            _, err = self.command(args, "yes\n", expected=1)
        self.assertIn("grants were already ended", err)
        self.assertIn("Check modes in config.toml and run remove-mode reflection again", err)
        self.command(args, "yes\n")
