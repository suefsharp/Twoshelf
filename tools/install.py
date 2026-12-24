"""Minimal installer: copy the runtime files into <prefix>/<version>/ and mark the copy.

Usage: python3 tools/install.py [--prefix DIR]

Copies core/, modes/ and presets/ (not tests, not .git), writes release.toml (the release
marker) and a tiny launcher: <prefix>/current names the current version and <prefix>/twoshelf
runs it. It does not migrate data and it never touches the user data directory. If an install
was cut short, run it again: it finishes the job.
"""

import argparse
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from core import __version__  # noqa: E402
from core.layers import RELEASE_MARKER, inside_git_tree  # noqa: E402

DEFAULT_PREFIX = "~/.local/share/Twoshelf-app"
COPY = ("core", "modes", "presets")

def user_data_dir() -> Path:
    return Path(os.environ.get("TWOSHELF_HOME", "~/.local/share/Twoshelf")).expanduser().resolve()


def check_prefix(prefix: Path) -> str | None:
    """Return the reason this prefix is refused, or None."""
    if prefix.is_relative_to(REPO):  # a downloaded copy has no .git to go by
        return (f"The prefix is inside the source folder {REPO}. Choose a directory outside it.")
    if inside_git_tree(prefix):
        return "The prefix is inside a Git work tree. Choose a directory outside any checkout."
    data = user_data_dir()
    if prefix == data or prefix.is_relative_to(data) or data.is_relative_to(prefix):
        return "The prefix and the user data directory must be separate directories."
    return None


def _put(path: Path, data: bytes, mode: int) -> None:
    """Write beside the target and rename, so a reader never sees half a file."""
    staged = path.with_name(f".{path.name}.new")
    staged.write_bytes(data)
    staged.chmod(mode)
    os.replace(staged, path)


def _put_launcher(prefix: Path) -> None:
    _put(prefix / "twoshelf", (REPO / "core" / "launcher.py").read_bytes(), 0o755)


def _put_current(prefix: Path) -> None:
    _put(prefix / "current", (__version__ + "\n").encode(), 0o644)


def install(prefix: Path) -> Path:
    if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]*", __version__):
        raise SystemExit("The program version is not usable as a directory name.")
    target = prefix / __version__
    if target.exists():
        raise SystemExit(f"{target} already exists. Nothing was changed.")
    current, launcher = prefix / "current", prefix / "twoshelf"
    prefix.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=prefix, prefix=".install-"))
    staging.chmod(0o755)
    try:
        for name in COPY:
            shutil.copytree(REPO / name, staging / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (staging / RELEASE_MARKER).write_text(f'version = "{__version__}"\n', encoding="utf-8")
        # The launcher goes in before the version folder: a new version never has to run
        # under an older launcher, however this is interrupted.
        if not launcher.exists() or launcher.read_bytes() != (REPO / "core/launcher.py").read_bytes():
            _put_launcher(prefix)
        os.rename(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    if not current.exists():
        _put_current(prefix)
    return target


def finish(prefix: Path) -> list[Path]:
    """This version is already in place: add the launcher or `current` if it is missing.

    Returns what was added. Never replaces either file, and never guesses which of several
    versions was in use.
    """
    target, current, launcher = prefix / __version__, prefix / "current", prefix / "twoshelf"
    missing = [path for path in (launcher, current) if not path.exists()]
    if not missing or not (target / RELEASE_MARKER).is_file() or not (target / "core").is_dir():
        raise SystemExit(f"{target} already exists. Nothing was changed.")
    versions = sorted(path.parent.name for path in prefix.glob("[!.]*/core") if path.is_dir())
    if current in missing and len(versions) > 1:
        again = " Then run the installer again." if launcher in missing else ""
        raise SystemExit(
            f"Nothing was changed. {current} is missing, and it says which version to run. These "
            f"are installed: {', '.join(versions)}. Write the name of the one you last used into "
            f"that file.{again}")
    if launcher in missing:
        _put_launcher(prefix)
    if current in missing:
        _put_current(prefix)
    return missing


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--prefix", default=DEFAULT_PREFIX)
    args = parser.parse_args(argv)
    prefix = Path(args.prefix).expanduser().resolve()
    reason = check_prefix(prefix)
    if reason:
        print(f"{reason} Nothing was installed.", file=sys.stderr)
        return 1
    target = prefix / __version__
    if target.exists():
        added = " and ".join(str(path) for path in finish(prefix))
        print(f"Version {__version__} is already in {target}, but part of the install was "
              f"missing. Added {added}.")
    else:
        install(prefix)
        print(f"Installed version {__version__} in {target}.")
    if (prefix / "current").read_text().strip() != __version__:
        print(f"Close chat, then upgrade with: (cd {shlex.quote(str(target))} && python3 -B -m core.upgrade)")
        return 0
    run = shlex.quote(str(prefix / "twoshelf"))
    print(f"Run it with: {run}   (first time: {run} init)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
