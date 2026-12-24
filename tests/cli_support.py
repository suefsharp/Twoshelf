"""Shared helpers for the command-line tests: scripted input, fake model, temp home."""

import io
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from core import cli


class Script:
    """Scripted stdin. An item may be a function of the output so far.

    hooks maps a line index to a function called just before that line is read,
    i.e. after the previous line was fully handled.
    """

    def __init__(self, items, out, hooks=None):
        self.items, self.out, self.hooks, self.n = list(items), out, hooks or {}, 0

    def readline(self):
        hook = self.hooks.get(self.n)
        if hook:
            hook()
        if self.n >= len(self.items):
            self.n += 1
            return ""
        item = self.items[self.n]
        self.n += 1
        return (item(self.out.getvalue()) if callable(item) else item) + "\n"


class FakeClient:
    def __init__(self, out, *, fail=None, fail_calls=None):
        self.out, self.fail, self.fail_calls = out, fail, fail_calls
        self.calls = []  # (kind, payload, output offset at call time)

    def _record(self, kind, payload):
        self.calls.append((kind, payload, len(self.out.getvalue())))

    def complete(self, messages, temperature=None):
        self._record("chat", messages)
        if self.fail is not None and (self.fail_calls is None
                                      or len([c for c in self.calls if c[0] == "chat"])
                                      <= self.fail_calls):
            raise RuntimeError(self.fail)
        return "echo: " + messages[-1]["content"]

    def summary(self, prompt):
        self._record("summary", prompt)
        if self.fail is not None:
            raise RuntimeError(self.fail)
        return "SUMMARY: " + prompt.replace("\n\n", " | ")

    def chats(self):
        return [payload for kind, payload, _ in self.calls if kind == "chat"]


def last_match(pattern, text):
    import re
    return re.findall(pattern, text)[-1]


class CliCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.tmp / "home"
        self.enterContext(patch.dict(os.environ, {"TWOSHELF_HOME": str(self.home),
                                                  "HOME": str(self.tmp)}))
        self.settings = self.home / "settings"

    def write_config(self, text="adult = true\n"):
        self.settings.mkdir(parents=True, exist_ok=True)
        (self.home / "instance.toml").write_text('kind = "test"\n', encoding="utf-8")
        (self.settings / "config.toml").write_text(text, encoding="utf-8")

    def write_remote(self, key="sk-test-SECRET-1234", mode=0o600):
        self.write_config('adult = true\n[model]\nbase_url = "https://api.example.test/v1"\n'
                          'name = "remote-model"\nallow_remote = true\n')
        path = self.settings / "secrets.toml"
        path.write_text(f'api_key = "{key}"\n', encoding="utf-8")
        path.chmod(mode)
        return key

    def run_cli(self, items, argv=(), *, hooks=None, fail=None, fail_calls=None, setup=None):
        """Run the chat once. Returns (exit code, output text, fake client, memory)."""
        out = io.StringIO()
        client = FakeClient(out, fail=fail, fail_calls=fail_calls)
        box = []
        configs = []

        def factory(config):
            configs.append(config)
            return client

        script = Script(items, out, hooks)
        if hooks:
            hooks = {i: (lambda f=f: f(box[0])) for i, f in hooks.items()}
            script.hooks = hooks
        code = cli.main(list(argv), script, out, client_factory=factory,
                        memory_hook=box.append)
        client.configs = configs
        return code, out.getvalue(), client, (box[0] if box else None)

    def query(self, sql, args=()):
        db = sqlite3.connect(self.home / "data.sqlite")
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()
