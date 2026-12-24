"""Keep three places apart: development code, an installed copy and the user data directory.

A program is an installed copy only if it carries a release marker AND is not inside any Git
work tree. Everything else is a development copy. A development copy may open only a user
directory marked `kind = "test"`; an installed copy may open only one marked
`kind = "production"`. The check reads nothing but the marker and runs before the database
is opened. It prevents accidental connection. It does not stop someone who edits the marker.
"""

from pathlib import Path
import shlex
import tomllib

PROGRAM_ROOT = Path(__file__).resolve().parent.parent
RELEASE_MARKER = "release.toml"
INSTANCE_MARKER = "instance.toml"
KINDS = ("production", "test")


class LayerError(Exception):
    """The program and the user directory do not belong together."""


def inside_git_tree(path) -> bool:
    path = Path(path).resolve()
    return any((directory / ".git").exists() for directory in (path, *path.parents))


def program_kind(root=None) -> str:
    """Return "installed" or "development" for the program rooted at `root`."""
    root = Path(PROGRAM_ROOT if root is None else root).resolve()
    try:
        with (root / RELEASE_MARKER).open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, ValueError):
        return "development"
    version = data.get("version")
    if not isinstance(version, str) or not version or inside_git_tree(root):
        return "development"
    return "installed"


def command() -> str:
    """What the user types to run this copy: the launcher when installed, else the module."""
    if program_kind() == "installed":
        return shlex.quote(str(PROGRAM_ROOT.parent / "twoshelf"))
    return "python3 -m core.cli"


def directory_state(home) -> str:
    """Return production, test, unmarked or new. Anything unreadable or unknown is refused."""
    home = Path(home)
    try:
        entries = list(home.iterdir())
    except FileNotFoundError:
        return "new"
    except OSError:
        raise LayerError(f"Cannot read the user directory {home}.") from None
    if not entries:
        return "new"
    marker = home / INSTANCE_MARKER
    if not marker.is_file():
        return "unmarked"
    try:
        with marker.open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, ValueError):
        raise LayerError(f"{marker} cannot be read. It must contain only: "
                         'kind = "production" or kind = "test".') from None
    if set(data) != {"kind"} or data["kind"] not in KINDS:
        raise LayerError(f'{marker} must contain only kind = "production" or kind = "test".')
    return data["kind"]


def marker_text(program: str) -> str:
    return f'kind = "{"production" if program == "installed" else "test"}"\n'


def check(home, *, root=None) -> tuple[str, str]:
    """Refuse mismatches. Returns (program, directory state). Writes nothing."""
    program = program_kind(root)
    state = directory_state(home)
    needed = "production" if program == "installed" else "test"
    if state == "new":
        return program, state
    if state == "unmarked":
        raise LayerError(
            f"This is a {program} copy of the program. The directory {home} has content but no "
            f"{INSTANCE_MARKER} type marker, so it cannot be told apart from real data. "
            "Nothing was opened. If it is yours, add a "
            f'{INSTANCE_MARKER} file containing: kind = "{needed}" (only if this program is '
            "the right one for it). Otherwise choose another TWOSHELF_HOME.")
    if state != needed:
        if program == "development":
            raise LayerError(
                f"This is a development copy of the program, and {home} is a "
                f"{state} directory. A development copy opens only test directories. Nothing "
                "was opened. Use an installed copy (python3 tools/install.py) for real use, "
                "or set TWOSHELF_HOME to a test directory.")
        raise LayerError(
            f"This is an installed copy of the program, and {home} is a {state} directory. "
            "An installed copy opens only production directories. Nothing was opened. "
            "Use the development copy for test data, or set TWOSHELF_HOME to a production "
            "directory.")
    return program, state
