import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class UserDirTests(unittest.TestCase):
    def test_refuse_git_work_tree(self):
        for depth, marker_file in [(0, False), (2, False), (2, True)]:
            with self.subTest(depth=depth, marker_file=marker_file), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                marker = root / ".git"
                if marker_file:
                    marker.write_text("gitdir: ../metadata\n", encoding="utf-8")
                else:
                    marker.mkdir()
                home = root.joinpath(*(["nested"] * depth))
                settings = home / "settings"
                settings.mkdir(parents=True)
                (home / "instance.toml").write_text('kind = "test"\n', encoding="utf-8")
                (settings / "config.toml").write_text("adult = true\n", encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, "-B", "-m", "core.cli"],
                    env=dict(os.environ, HOME=tmp, TWOSHELF_HOME=str(home)),
                    capture_output=True, text=True, stdin=subprocess.DEVNULL,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Git work tree", result.stderr)
