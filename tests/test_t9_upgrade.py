"""T9 exercises real installed entry points with local SQLite and no model calls."""
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from core import launcher, store
from tools import install


OLD = '''
import os, sqlite3, sys
from pathlib import Path
db = sqlite3.connect(Path(os.environ["TWOSHELF_HOME"]) / "data.sqlite")
if db.execute("PRAGMA user_version").fetchone()[0] != 0:
    sys.exit("Unsupported database version")
print("old", db.execute('SELECT count(*) FROM "grant"').fetchone()[0])
'''

V0 = store._SCHEMA.replace("PRAGMA user_version = 1;", "DROP INDEX one_reply;") + """
INSERT INTO turn VALUES ('t','s','reflection','allowed','["a"]','["m"]',0);
INSERT INTO utterance VALUES ('u','s','t','reflection','real','user','raw','now');
INSERT INTO utterance VALUES ('r','s','t','reflection','real','assistant','reply','then');
INSERT INTO memory VALUES ('m','companion','real','user_note','note','at','[]',0,'[]','active');
INSERT INTO memory VALUES ('n','reflection','real','summary','sum','at','["u"]',0,'["a"]','active');
INSERT INTO "grant" VALUES ('a','m','companion','reflection','hash','first',NULL,NULL);
INSERT INTO "grant" VALUES ('b','m','companion','reflection','hash','before','after','revoked');
"""


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        return [db.execute(f'SELECT * FROM "{table}" ORDER BY id').fetchall()
                for table in ('turn', 'utterance', 'memory', 'grant')]


class UpgradeCase(unittest.TestCase):
    """An old release with data in the user directory, and the new release installed beside it."""

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / "user"
        self.prefix = self.base / "app"
        self.old = self.prefix / "old"
        (self.old / "core").mkdir(parents=True)
        (self.old / "core/__init__.py").touch()
        (self.old / "core/cli.py").write_text(OLD)
        self.current = self.prefix / "current"
        self.current.write_text("old\n")
        self.new = install.install(self.prefix)
        self.assertEqual(self.current.read_text(), "old\n")
        self.launch = self.prefix / "twoshelf"
        self.env = dict(os.environ, TWOSHELF_HOME=str(self.home))
        self.settings = self.home / "settings"
        (self.settings / "companion").mkdir(parents=True)
        (self.home / "instance.toml").write_text('kind = "production"')
        (self.settings / "config.toml").write_bytes(b"adult = true\r\n")
        (self.settings / "secrets.toml").write_text('api_key = "private"')
        (self.settings / "secrets.toml").chmod(0o600)
        (self.settings / "companion/character.md").write_bytes(b"Keep my boundaries.\r\n")
        self.live = self.home / "data.sqlite"
        with closing(sqlite3.connect(self.live)) as db:
            db.executescript(V0)
        self.original = self.live.read_bytes()
        self.before = rows(self.live)
        self.config = self.contents(self.settings)

    def contents(self, root):
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def run_cmd(self, *args, cwd=None):
        return subprocess.run(args, cwd=cwd or self.new, env=self.env, input="",
                              capture_output=True, text=True, timeout=15)

    def inject(self, code):
        return self.run_cmd(sys.executable, "-B", "-c", """
from core import upgrade as u
import os, signal, sqlite3
from pathlib import Path
home = u.store.checked_home()
live = home / 'data.sqlite'
""" + code + "\nu.upgrade()")

    def check_old(self):
        result = self.run_cmd(self.launch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("old 2", result.stdout)
        self.assertEqual(self.current.read_text(), "old\n")
        self.assertFalse((self.home / ".upgrade.json").exists())
        self.assertEqual(self.original, self.live.read_bytes())
        self.assertEqual(self.config, self.contents(self.settings))
        self.assertEqual(rows(self.live), self.before)


@unittest.skipUnless(os.name == "posix", "POSIX launcher")
class Upgrade(UpgradeCase):
    def test_success_and_no_restore(self):
        result = self.run_cmd(sys.executable, "-B", "-m", "core.upgrade")
        self.assertEqual(result.returncode, 0, result.stderr)
        backup, = self.base.glob("user.backup-*")
        self.assertIn(str(backup), result.stdout)
        for path in [backup, *backup.rglob("*")]:
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(self.original, (backup / "data.sqlite").read_bytes())
        self.assertEqual(self.config, self.contents(backup / "settings"))
        self.assertEqual(self.config, self.contents(self.settings))
        self.assertEqual(self.before, rows(self.live))
        self.assertEqual(self.current.read_text().strip(), self.new.name)
        self.assertFalse((self.home / ".upgrade.json").exists())
        old = self.run_cmd(sys.executable, "-B", "-m", "core.cli", cwd=self.old)
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("Unsupported database version", old.stderr)
        with closing(sqlite3.connect(self.live)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertTrue(db.execute("SELECT 1 FROM sqlite_master WHERE name='one_reply'").fetchone())
            db.execute("""UPDATE "grant" SET ended_at='later', end_reason='revoked' WHERE id='a'""")
            db.commit()
        withdrawn = rows(self.live)
        for command in [(self.launch,), (self.launch, "--restore", backup),
                        (sys.executable, "-B", "-m", "core.upgrade", "--restore", backup)]:
            run = self.run_cmd(*command)
            if len(command) == 1:
                self.assertEqual(run.returncode, 0, run.stderr)
            else:
                self.assertNotEqual(run.returncode, 0)
            self.assertNotIn("--restore", run.stdout)
            self.assertEqual(rows(self.live), withdrawn)

        help_text = self.run_cmd(self.launch, "--help")
        self.assertNotIn("restore", help_text.stdout.lower())
        # A stale user-side record cannot reopen the rollback window.
        stale = dict(stage="switched", old="old", backup=str(backup), prefix=str(self.prefix),
                     files=launcher.snapshot(backup))
        (self.home / ".upgrade.json").write_text(json.dumps(stale))
        self.assertNotEqual(self.run_cmd(self.launch).returncode, 0)
        self.assertEqual(rows(self.live), withdrawn)

    def test_backup_mismatch_aborts_before_conversion(self):
        result = self.inject("""
copy = u.shutil.copyfile
def corrupt(src, dst):
    copy(src, dst)
    if dst.name == 'config.toml':
        dst.write_text('changed')
u.shutil.copyfile = corrupt
""")
        self.assertIn("Backup contents differ", result.stderr)
        self.check_old()

    def test_conversion_isolated_and_restores_backup(self):
        result = self.inject("""
def fail(path):
    assert not path.samefile(live)
    assert not path.samefile(next(home.parent.glob('user.backup-*/data.sqlite')))
    path.write_bytes(b'broken conversion')
    live.write_bytes(b'independent damage')
    (home / 'settings/config.toml').write_text('damage')
    raise RuntimeError('conversion fault')
u.convert = fail
""")
        self.assertIn("conversion fault", result.stderr)
        self.assertEqual(self.original, self.live.read_bytes())
        self.check_old()

    def test_switch_failure(self):
        result = self.inject("""
switch = u.switch
def fail(prefix):
    switch(prefix)
    raise RuntimeError('switch fault')
u.switch = fail
""")
        self.assertIn("switch fault", result.stderr)
        self.check_old()

    def test_verification(self):
        for sql in [
            """UPDATE "grant" SET end_reason='mode_removed' WHERE id='b'""",
            """UPDATE "grant" SET ended_at='changed' WHERE id='b'""",
            """UPDATE "grant" SET granted_at='changed' WHERE id='a'""",
            """UPDATE "grant" SET ended_at=NULL,end_reason=NULL WHERE id='b'""",
            """DELETE FROM "grant" WHERE id='a'""",
            "UPDATE turn SET used_grants='[]'",
            "UPDATE turn SET source_ids='[]'",
            "DROP TRIGGER immutable_content; UPDATE memory SET derived_from='[]'",
            "DROP TRIGGER immutable_content; UPDATE memory SET used_grants='[]'",
            None,
        ]:
            with self.subTest(sql=sql):
                result = self.inject(f"""
convert = u.convert
def corrupt(path):
    convert(path)
    sql = {sql!r}
    if sql:
        with sqlite3.connect(path) as db:
            trigger = db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_content'").fetchone()[0]
            db.executescript(sql)
            if sql.startswith("DROP TRIGGER"):
                db.execute(trigger)
    else:
        (home / 'settings/companion/character.md').write_text('changed')
u.convert = corrupt
""")
                self.assertIn("Upgrade verification failed", result.stderr)
                self.check_old()

    def test_kill_restart(self):
        for name in ("started", "backup_done", "conversion_done", "switched"):
            with self.subTest(stage=name):
                inode = self.live.stat().st_ino
                result = self.inject(f"""
stage = u.stage
def kill(home, state, name):
    stage(home, state, name)
    if name == {name!r}:
        os.kill(os.getpid(), signal.SIGKILL)
u.stage = kill
""")
                self.assertEqual(result.returncode, -signal.SIGKILL, result.stderr)
                state = json.loads((self.home / ".upgrade.json").read_text())
                self.assertEqual(state["stage"], name)
                with self.assertRaisesRegex(store.StartupError, "Unfinished"):
                    store._open_database(self.live)
                if name != "started":
                    self.live.write_bytes(b"force recovery")
                self.check_old()
                if name == "started":
                    self.assertEqual(inode, self.live.stat().st_ino)

    def test_version_guard_and_lock(self):
        import fcntl
        with (self.home / ".writer.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("Close chat", self.inject("").stderr)
        for number in (0, 2):
            with closing(sqlite3.connect(self.live)) as db:
                db.execute(f"PRAGMA user_version = {number}")
            with self.assertRaisesRegex(store.StartupError, f"Unsupported database version: {number}"):
                store._open_database(self.live)
            self.assertEqual(self.before, rows(self.live))
