"""Run from the newly installed release with python3 -m core.upgrade."""
from contextlib import closing
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import sys
import tempfile

from . import __version__, layers, store
from .launcher import LOCK, RECORD, WORK, atomic, lock, recover, snapshot, version


def to_one(db):
    # Synthetic predecessor has the same records but lacks this unique index.
    db.execute("CREATE UNIQUE INDEX one_reply ON utterance(turn) WHERE speaker != 'user'")


STEPS = {0: to_one}


def convert(path):
    with closing(sqlite3.connect(path)) as db:
        number = db.execute("PRAGMA user_version").fetchone()[0]
        while number < 1:
            with db:
                db.execute("BEGIN IMMEDIATE")
                STEPS[number](db)
                number += 1
                db.execute(f"PRAGMA user_version = {number}")


def inspect_db(path, supported):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        number = db.execute("PRAGMA user_version").fetchone()[0]
        if number not in supported:
            raise RuntimeError(f"Unsupported database version: {number}")
        if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise RuntimeError("Database integrity check failed.")
        if number == 1:
            schema = "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
            with closing(sqlite3.connect(":memory:")) as reference:
                reference.executescript(store._SCHEMA)
                if db.execute(schema).fetchall() != reference.execute(schema).fetchall():
                    raise RuntimeError("Unexpected database schema.")
        # Include every column, in particular both timestamps and end_reason
        # on grants and the complete provenance and used_grants on derived rows.
        return {name: db.execute(f'SELECT * FROM "{name}" ORDER BY id').fetchall()
                for name in ("turn", "utterance", "memory", "grant")}


def verify_backup(home, backup, files):
    if snapshot(backup) != files or snapshot(home) != files:
        raise RuntimeError("Backup contents differ.")
    return inspect_db(backup / "data.sqlite", (0, 1))


def stage(home, state, name):
    state["stage"] = name
    atomic(home / RECORD, json.dumps(state))


def switch(prefix):
    atomic(prefix / "current", __version__ + "\n")


def upgrade():
    if os.name != "posix" or layers.program_kind() != "installed":
        raise RuntimeError("Upgrade requires a POSIX installed release.")
    root = layers.PROGRAM_ROOT
    prefix = root.parent
    home = store.checked_home()
    if root.name != __version__ or prefix.is_relative_to(home) or home.is_relative_to(prefix):
        raise RuntimeError("Invalid installation or user directory.")
    live = home / "data.sqlite"
    pending = prefix / ".pending"
    start = shlex.quote(str(prefix / "twoshelf"))
    with lock(prefix / ".launch.lock"), lock(home / LOCK):
        old = version(prefix)
        if pending.exists() or (home / RECORD).exists():
            raise RuntimeError(f"An earlier upgrade is unfinished. Run {start} to undo it first.")
        if old == __version__ or not (prefix / old / "core").is_dir():
            raise RuntimeError("Expected a different current release.")
        if not live.is_file() or any(home.glob("data.sqlite-*")) or any(home.glob(WORK + "*")):
            raise RuntimeError("Expected a cleanly closed database. Start and close the old program.")
        backup = Path(tempfile.mkdtemp(prefix=home.name + ".backup-", dir=home.parent))
        print(f"Private backup (may contain keys and raw text): {backup}", flush=True)
        state = dict(prefix=str(prefix), old=old, backup=str(backup))
        work = home / WORK
        atomic(pending, json.dumps(dict(home=str(home), backup=str(backup), old=old)))
        try:
            stage(home, state, "started")
            files = snapshot(home)
            for key, digest in files.items():
                dest = backup / key
                if digest is None:
                    dest.mkdir(mode=0o700)
                else:
                    shutil.copyfile(home / key, dest)
                    dest.chmod(0o600)
            before = verify_backup(home, backup, files)
            state["files"] = files
            stage(home, state, "backup_done")
            work.touch(mode=0o600, exist_ok=False)
            shutil.copyfile(backup / live.name, work)
            convert(work)
            stage(home, state, "conversion_done")
            if (inspect_db(work, (1,)) != before or snapshot(home) != files
                    or snapshot(backup) != files):
                raise RuntimeError("Upgrade verification failed.")
            os.replace(work, live)
            switch(prefix)
            stage(home, state, "switched")
            (home / RECORD).unlink()
        except BaseException as error:
            try:
                recover(prefix, home)
            except (OSError, RuntimeError) as second:
                raise RuntimeError(f"{error or type(error).__name__}\n{second}") from error
            raise
        finally:
            if not (home / RECORD).exists():
                pending.unlink(missing_ok=True)
    print(f"Upgraded from {old} to {__version__}. Start chatting with: {start}\n"
          "Once you have checked that everything is there, you may delete the backup yourself. "
          f"It may contain keys and raw text: {backup}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("Usage: python3 -m core.upgrade")
    try:
        upgrade()
    except (RuntimeError, store.StartupError, OSError, sqlite3.Error) as error:
        sys.exit(str(error))
