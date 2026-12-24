"""Exercise both entry points with an isolated home and no sockets."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
GUARD = """
import os
import sys

def guard(event, args):
    if event.startswith("socket."):
        os._exit(91)

sys.addaudithook(guard)
print("socket guard installed", file=sys.stderr)
"""


class DemoTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()
        (self.root / "sitecustomize.py").write_text(GUARD, encoding="utf-8")

    def run_demo(self, *args):
        home = self.root / "user-data"
        env = dict(os.environ, TMPDIR=str(self.tmp), HOME=str(self.root),
                   TWOSHELF_HOME=str(home), PYTHONPATH=str(self.root))
        start = time.monotonic()
        result = subprocess.run([sys.executable, "-B", *args], cwd=ROOT, env=env,
                                text=True, capture_output=True, timeout=60)
        self.assertLess(time.monotonic() - start, 60)
        self.assertIn("socket guard installed", result.stderr)
        self.assertNotEqual(result.returncode, 91, "Socket operation attempted")
        self.assertFalse(home.exists(), "Demo used the caller's TWOSHELF_HOME")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result.stdout

    def request(self, step):
        requests = re.findall(r"--- Request ---\n(.*?)\n--- End request ---", step, re.S)
        self.assertEqual(len(requests), 1, step)
        self.assertTrue(requests[0].startswith("Known facts\n"))
        self.assertIn("What is the dog's name", requests[0])
        return requests[0]

    def test_walkthrough(self):
        output = self.run_demo("-m", "examples.demo")
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(re.findall(r"^([A-H])\. (\w+)", output, re.M), list(zip(
            "ABCDEFGH", "Set Name Ask Approve Trace Review Withdraw Only".split())))
        _, setup, story, before, share, why, save, revoke, closing = re.split(
            r"^[A-H]\. ", output, flags=re.M)
        self.assertIn("Type yes to confirm: yes", setup)
        item = re.search(r"Stored summary (m_\w+)", story)[1]
        self.assertNotIn("Brindle", self.request(before))
        self.assertIn(f"/share {item}\n", share)
        self.assertIn("Share this exact text? [y/N] yes", share)
        grant = re.search(r"Shared\. Grant (g_\w+)", share)[1]
        self.assertIn("[FICTION - not a real experience] [Demo model] The keeper's dog "
                      "is called Brindle.", self.request(share).splitlines())
        self.assertIn(f"/why {item}\n{item} was shared from companion", why)
        self.assertRegex(why, rf"with your approval at \S+ \({grant}\)\. It was written at ")
        self.assertIn("Store this summary? [y/N] yes", save)
        summary = re.search(r"Stored summary (m_\w+)", save)[1]
        self.assertIn(f"{summary} [summary] [Demo model] We learned the fictional name Brindle.", save)
        self.assertIn(f"/revoke {grant}\n", revoke)
        self.assertIn("Working context before: 4 entries", revoke)
        self.assertIn("Working context after: 0 entries\nNew session: True", revoke)
        self.assertIn(f"{summary} [summary, stale]", revoke)
        after = self.request(revoke)
        self.assertNotIn("Brindle", after)
        self.assertNotIn("FICTION", after)
        self.assertEqual(after.count("What is"), 1)
        rewritten = revoke.split("reflection> /memories\n")[-1]
        self.assertNotIn("Brindle", rewritten)
        self.assertNotIn(summary, rewritten)
        self.assertIn("[summary] [Demo model] The dog's name was unknown.", rewritten)
        self.assertIn("README.md under Set up and chat", closing)

    def test_script_keeps_only_its_test_directory(self):
        output = self.run_demo("examples/demo.py", "--keep")
        home = Path(output.split("Kept demo directory: ")[1].strip())
        self.assertEqual(list(self.tmp.iterdir()), [home])
        self.assertEqual((home / "instance.toml").read_text().strip(), 'kind = "test"')
        self.assertTrue((home / "data.sqlite").is_file())
