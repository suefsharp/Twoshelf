#!/usr/bin/env python3
"""Stable POSIX launcher, copied verbatim outside version folders.

Windows upgrades are unsupported: this protocol requires flock across exec.
No release imports, schema knowledge or restore command belong here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys

RECORD = ".upgrade.json"
LOCK = ".writer.lock"
WORK = ".upgrade.sqlite"
ARTIFACTS = (WORK, WORK + "-journal", WORK + "-wal", WORK + "-shm", WORK + ".tmp")


def lock(path):
    import fcntl
    stream = path.open("a+b")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise RuntimeError("Close chat and any other writer before continuing.") from None
    return stream


def atomic(path, text):
    temp = path.with_name(WORK + ".tmp" if path.name == RECORD else path.name + ".tmp")
    temp.unlink(missing_ok=True)
    with temp.open("x") as out:
        os.chmod(temp, 0o600)
        out.write(text)
    os.replace(temp, path)


def version(prefix):
    name = (prefix / "current").read_text().strip()
    if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]*", name):
        raise RuntimeError("Invalid current version.")
    return name


def walk(root):
    # Propagate unreadable directory errors instead of silently omitting data.
    for path in root.iterdir():
        yield path
        if not path.is_symlink() and path.is_dir():
            yield from walk(path)


def snapshot(root):
    result = {}
    for path in walk(root):
        if path.parent == root and path.name in (RECORD, LOCK, *ARTIFACTS):
            continue
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise RuntimeError("Upgrade requires ordinary files and directories. "
                               f"This is neither: {shown(path)}")
        key = str(path.relative_to(root))
        if path.is_dir():
            result[key] = None
        else:
            result[key] = digest(path)
    return result


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def shown(name):
    """File names are printed, so one with control characters must not reach the terminal raw."""
    return str(name) if str(name).isprintable() else ascii(str(name))


def listed(found, wanted, limit=20):
    """One line for each file or folder that differs from the record; a long list is cut short."""
    lines = []
    for key in sorted(found.keys() | wanted.keys()):
        if key not in found:
            lines.append(f"  missing: {shown(key)}")
        elif key not in wanted:
            lines.append(f"  added: {shown(key)}")
        elif found[key] != wanted[key]:
            lines.append(f"  changed: {shown(key)}")
    if len(lines) > limit:
        lines[limit:] = [f"  and {len(lines) - limit} more"]
    return "\n".join(lines)


def present(home, files):
    """The recorded names as they are now. Unlike snapshot, something unreadable only differs."""
    now = {}
    for key, wanted in files.items():
        path = home / key
        try:
            if path.is_symlink() or path.exists():
                same_kind = not path.is_symlink() and path.is_dir() == (wanted is None)
                now[key] = "other" if not same_kind else wanted if wanted is None else digest(path)
        except OSError:
            now[key] = "unreadable"
    return now


def recover(prefix, home):
    """Only called with both locks held. Keep the record until rollback completes."""
    record = home / RECORD
    if not record.exists():
        return
    state = json.loads(record.read_text())
    pending = json.loads((prefix / ".pending").read_text())
    if (state["prefix"] != str(prefix) or pending["home"] != str(home)
            or pending["backup"] != state["backup"] or pending["old"] != state["old"]):
        raise RuntimeError("Use the original installation to finish recovery.")
    backup, start = Path(state["backup"]), shlex.quote(str(prefix / "twoshelf"))
    started = state["stage"] == "started"
    if not started:
        if not backup.is_dir():
            raise RuntimeError(
                f"An upgrade is unfinished, and the backup needed to undo it is not at {backup}. "
                f"Put it back at that path, then run {start}. Nothing was changed.")
        found = snapshot(backup)
        if found != state["files"]:
            raise RuntimeError(
                "An upgrade is unfinished, and the backup needed to undo it is not as it was "
                f"made:\n{listed(found, state['files'])}\nIn {backup}, put back what is missing "
                f"or changed and move out what was added, then run {start}. Nothing was changed.")
    for name in ARTIFACTS:
        (home / name).unlink(missing_ok=True)
    if not started:
        replaced = listed(present(home, state["files"]), state["files"])
        if replaced:
            print("These differ from the backup and are replaced by the copy in it (data.sqlite "
                  f"differs if the upgrade had already converted it):\n{replaced}", flush=True)
        atomic(prefix / "current", state["old"] + "\n")
        # Repeatable even if killed during recovery. Never replace the lock inode.
        for key, wanted in state["files"].items():
            dest = home / key
            if wanted is None:
                dest.mkdir(exist_ok=True, mode=0o700)
            else:
                (home / WORK).touch(mode=0o600, exist_ok=False)
                shutil.copyfile(backup / key, home / WORK)
                os.replace(home / WORK, dest)
        found = snapshot(home)
        if found != state["files"]:
            raise RuntimeError(
                f"Your files are back as they were before the upgrade, but {home} also differs "
                f"from that state:\n{listed(found, state['files'])}\nMove what was added out of "
                f"that directory, then run {start}. It stays locked until then.")
    record.unlink()
    if started:
        print(f"The upgrade stopped before its backup was complete. It changed nothing in {home}. "
              f"You are on version {state['old']}. You may delete the unfinished backup, which "
              f"may contain keys and raw text: {backup}", flush=True)
    else:
        print(f"The upgrade did not finish and was undone. You are on version {state['old']}. "
              f"The backup is still in {backup}", flush=True)


def main():
    prefix = Path(__file__).resolve().parent
    gate = lock(prefix / ".launch.lock")
    home = Path(os.environ.get("TWOSHELF_HOME", "~/.local/share/Twoshelf")).expanduser().resolve()
    pending = prefix / ".pending"
    if pending.exists():
        expected = json.loads(pending.read_text())["home"]
        if expected != str(home):
            raise RuntimeError("Start with TWOSHELF_HOME set to " + expected)
    if (home / RECORD).exists():
        with lock(home / LOCK):
            recover(prefix, home)
    pending.unlink(missing_ok=True)
    os.environ["TWOSHELF_HOME"] = str(home)
    os.chdir(prefix / version(prefix))
    os.set_inheritable(gate.fileno(), True)
    os.execv(sys.executable, [sys.executable, "-B", "-m", "core.cli", *sys.argv[1:]])


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        sys.exit(str(error))
