from dataclasses import dataclass, field
import sqlite3
import os
from pathlib import Path
import tomllib
from urllib.parse import urlsplit

from . import layers, llm, presets, safety

DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "qwen3:4b-instruct"
LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")


class StartupError(Exception):
    """The user data directory or settings prevents startup."""


@dataclass(frozen=True)
class ModelConfig:
    base_url: str = DEFAULT_BASE_URL
    name: str = DEFAULT_MODEL
    allow_remote: bool = False
    api_key: str | None = field(default=None, repr=False)

    @property
    def remote(self):
        return urlsplit(self.base_url).hostname not in LOCAL_HOSTS


def checked_user_dir() -> Path:
    return _startup()[0]


def user_dir() -> Path:
    """Resolve the user data directory and refuse any Git work tree."""
    home = Path(os.environ.get("TWOSHELF_HOME", "~/.local/share/Twoshelf")).expanduser().resolve()
    for directory in (home, *home.parents):
        if (directory / ".git").exists():
            raise StartupError("TWOSHELF_HOME must be outside any Git work tree.")
    return home


def _model_config(table, api_key) -> ModelConfig:
    if not isinstance(table, dict):
        raise StartupError("model must be a table")
    for key in table:
        if key not in {"base_url", "name", "allow_remote"}:
            raise StartupError(f"Unknown model key: {key}")
    config = ModelConfig(table.get("base_url", DEFAULT_BASE_URL),
                         table.get("name", DEFAULT_MODEL),
                         table.get("allow_remote", False), api_key)
    if (not isinstance(config.base_url, str) or not isinstance(config.name, str)
            or not config.name.strip() or not isinstance(config.allow_remote, bool)):
        raise StartupError("model.base_url and model.name must be text and "
                           "model.allow_remote must be true or false")
    try:
        llm._destination(config.base_url, config.allow_remote)
    except ValueError:
        # Never echo the URL: it could carry credentials.
        raise StartupError("model.base_url is invalid, or it is remote without "
                           "allow_remote = true and HTTPS") from None
    return config


def _load_secrets(home: Path):
    path = home / "settings" / "secrets.toml"
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    except OSError:
        raise StartupError(f"Cannot read {path}") from None
    if os.name != "nt" and mode & 0o077:
        raise StartupError(f"{path} is readable by other users. Fix it with: chmod 600 {path}")
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, ValueError):
        raise StartupError(f"Cannot read {path}") from None
    key = data.get("api_key")
    if set(data) - {"api_key"} or not isinstance(key, str) or not key.strip():
        raise StartupError(f"{path} must contain only a nonempty api_key text value")
    return key


def _startup() -> tuple[Path, safety.Settings]:
    return _startup_full()[:2]


def checked_home() -> Path:
    """Resolve the user directory and refuse a program/directory mismatch. Writes nothing."""
    home = user_dir()
    try:
        layers.check(home)
    except layers.LayerError as error:
        raise StartupError(str(error)) from None
    return home


def _modes(value) -> tuple:
    if (not isinstance(value, list) or not value or len(set(value)) != len(value)
            or not all(mode in MODES for mode in value)):
        raise StartupError("modes must list each installed mode once: companion, reflection")
    return tuple(mode for mode in MODES if mode in value)


def _startup_full() -> tuple[Path, safety.Settings, ModelConfig, tuple]:
    # Before anything else: the type check reads one marker and opens nothing.
    home = checked_home()

    config = home / "settings" / "config.toml"
    try:
        with config.open("rb") as stream:
            settings = tomllib.load(stream)
    except FileNotFoundError:
        raise StartupError(f"Twoshelf is not set up yet: there is no 18+ declaration in {config}. "
                           f"Set it up with: {layers.command()} init") from None
    except (OSError, ValueError) as error:
        raise StartupError(f"Cannot read the 18+ declaration in {config}: {error}") from error

    for key in settings:
        if key not in {"adult", "add_stop_words", "add_crisis_terms", "help_contact", "model", "modes"}:
            raise StartupError(f"Unknown settings key: {key}")
    if settings.get("adult") is not True:
        raise StartupError(f"Twoshelf is for adults (18+) only. Expected adult = true in {config}.")
    contact = settings.get("help_contact", "")
    if not isinstance(contact, str):
        raise StartupError("help_contact must be a string")
    model = _model_config(settings.get("model", {}), _load_secrets(home))
    installed = _modes(settings["modes"]) if "modes" in settings else MODES

    def additions(key, normalize):
        values = settings.get(key, [])
        if not isinstance(values, list) or not all(
            isinstance(value, str) and safety.stop_key(value) for value in values
        ):
            raise StartupError(f"{key} must be an array of text entries, and none may be empty or "
                               "only spaces and punctuation")
        return tuple(normalize(value) for value in values)

    return home, safety.Settings(
        frozenset(additions("add_stop_words", safety.stop_key)),
        additions("add_crisis_terms", lambda term: term.strip().casefold()),
        contact.strip(),
    ), model, installed


MODES = ("companion", "reflection")

_SCHEMA = f"""
BEGIN IMMEDIATE;
CREATE TABLE turn (
    id TEXT PRIMARY KEY NOT NULL,
    session TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN {MODES}),
    state TEXT NOT NULL CHECK (state IN ('pending','allowed','blocked','setting')),
    used_grants TEXT NOT NULL DEFAULT '[]',
    source_ids TEXT NOT NULL DEFAULT '[]',
    unanswered INTEGER NOT NULL DEFAULT 0 CHECK (unanswered IN (0,1)),
    CHECK (state = 'allowed' OR used_grants = '[]'),
    UNIQUE (id, session, mode)
);
CREATE TABLE utterance (
    id TEXT PRIMARY KEY NOT NULL,
    session TEXT NOT NULL,
    turn TEXT NOT NULL,
    mode TEXT NOT NULL,
    realm TEXT NOT NULL CHECK (realm IN ('fiction','real')),
    speaker TEXT NOT NULL CHECK (speaker IN ('user','assistant','system')),
    text TEXT NOT NULL,
    at TEXT NOT NULL,
    FOREIGN KEY (turn, session, mode) REFERENCES turn (id, session, mode)
);
CREATE UNIQUE INDEX one_reply ON utterance(turn) WHERE speaker != 'user';
CREATE TRIGGER immutable_utterance BEFORE UPDATE ON utterance
BEGIN SELECT RAISE(ABORT, 'Utterances are append-only'); END;
CREATE TRIGGER keep_utterance BEFORE DELETE ON utterance
BEGIN SELECT RAISE(ABORT, 'Utterances are append-only'); END;
CREATE TABLE memory (
    id TEXT PRIMARY KEY NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN {MODES}),
    realm TEXT NOT NULL CHECK (realm IN ('fiction','real')),
    kind TEXT NOT NULL CHECK (kind IN ('summary','user_note')),
    text TEXT NOT NULL,
    at TEXT NOT NULL,
    derived_from TEXT NOT NULL,
    contains_fiction INTEGER NOT NULL CHECK (contains_fiction IN (0,1)),
    used_grants TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active','stale','retired')),
    CHECK (kind != 'user_note' OR used_grants = '[]'),
    UNIQUE (id, mode)
);
CREATE TRIGGER immutable_content BEFORE UPDATE OF
    id, mode, realm, kind, text, at, derived_from, contains_fiction, used_grants ON memory
BEGIN SELECT RAISE(ABORT, 'Create a new memory to change content'); END;
CREATE TABLE "grant" (
    id TEXT PRIMARY KEY NOT NULL,
    memory_id TEXT NOT NULL,
    from_mode TEXT NOT NULL,
    to_mode TEXT NOT NULL CHECK (to_mode IN {MODES} AND to_mode != from_mode),
    shown_text_hash TEXT NOT NULL,
    granted_at TEXT NOT NULL,
    ended_at TEXT,
    end_reason TEXT CHECK (end_reason IN ('revoked','text_changed','source_ended','mode_removed')),
    CHECK ((ended_at IS NULL) = (end_reason IS NULL)),
    FOREIGN KEY (memory_id, from_mode) REFERENCES memory (id, mode)
);
PRAGMA user_version = 1;
COMMIT;
"""


def open_store() -> sqlite3.Connection:
    home, settings, model, installed = _startup_full()
    # Only installed modes load any text: another mode's settings never reach a prompt.
    try:
        roles = {mode: presets.role_text(home, mode, remote=model.remote) for mode in installed}
    except presets.PresetError as error:
        raise StartupError(str(error)) from None
    db = _open_database(home / "data.sqlite")
    db.safety_settings = settings
    db.model_config = model
    db.installed_modes = installed
    db.home = home
    db.role_text = roles
    return db


class _Writer(sqlite3.Connection):
    owner = None
    safety_settings = safety.Settings()
    model_config = ModelConfig()
    installed_modes = MODES
    home = None
    role_text = {}

    def close(self):
        super().close()
        self.lock.close()


def _private(path, flags=os.O_RDWR | os.O_CREAT):
    """Open a file as 0600 from creation and narrow an older, wider one (POSIX)."""
    fd = os.open(path, flags, 0o600)
    if os.name != "nt" and os.fstat(fd).st_mode & 0o077:
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass  # Not the owner, or a file system without permissions.
    return fd


def _open_database(path: Path) -> sqlite3.Connection:
    """Open the store, or raise StartupError with one line that says what is wrong."""
    try:
        return _open_locked(path)
    except OSError as error:
        raise StartupError(f"Cannot open {error.filename or path}: "
                           f"{error.strerror or error}.") from error
    except sqlite3.DatabaseError as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF  # the low byte is the main code
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise StartupError(f"{path} is in use by another program. Close that program, "
                               "then start again.") from error
        if code in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
            raise StartupError(f"{path} is damaged or is not a Twoshelf database ({error}). "
                               "Twoshelf did not change it. Keep the file, and put a backup copy "
                               "in its place if you have one.") from error
        raise StartupError(f"Cannot open {path}: {error}.") from error


def _open_locked(path):
    lock = open(path.parent / ".writer.lock", "a+b", opener=_private)
    try:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        lock.close()
        raise StartupError("Cannot lock data directory. Close any other writer.") from error
    try:
        if (path.parent / ".upgrade.json").exists():
            raise StartupError("Unfinished upgrade. Start the installed launcher for recovery.")
        # SQLite gives its journal the permissions of the database file.
        os.close(_private(path))
        db = sqlite3.connect(path, factory=_Writer)
    except BaseException:
        lock.close()
        raise
    db.lock = lock
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            db.executescript(_SCHEMA)
        elif version != 1:
            raise StartupError(f"Unsupported database version: {version}")
        with db:
            db.execute("UPDATE turn SET state = 'blocked' WHERE state = 'pending'")
            db.execute("""UPDATE turn SET unanswered = 1 WHERE state = 'allowed'
                          AND NOT EXISTS (SELECT 1 FROM utterance u
                                          WHERE u.turn = turn.id AND u.speaker != 'user')""")
        return db
    except BaseException:
        db.close()
        raise
