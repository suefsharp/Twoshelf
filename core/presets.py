"""Read-only presets, user copies and the role text built from them.

Modes and presets are text and settings only. Nothing in modes/, presets/ or the user
directory is ever executed. Role text is guidance for tone and story: the safety checks,
the consent gate and the fiction label are enforced by the program, not by this text.
"""

from hashlib import sha256
import difflib
import os
from pathlib import Path
import re
import tempfile
import tomllib

from . import layers

IDENTITY = (
    "You are an AI, not a person or therapist, and cannot diagnose. "
    "Twoshelf stores conversations and memories locally on this device. "
    "Never promise confidentiality or say nothing is stored."
)

# Added only when the configured model is not on this device.
REMOTE_NOTE = "The conversation is also sent over the network to a remote model."

MODES = ("companion", "reflection")
# Closed list of text files per mode: (file name, heading in the prompt).
MODE_FILES = {
    "companion": (("character.md", "Character"), ("background.md", "Background")),
    "reflection": (("style.md", "Reflection style"),),
}
MAX_FILE_CHARS = 20000
_ID = re.compile(r"[a-z0-9][a-z0-9-]*\Z")
SOURCE = "source.toml"


class PresetError(Exception):
    pass


def asset_root():
    return layers.PROGRAM_ROOT


def _read_toml(path):
    try:
        with Path(path).open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, ValueError) as error:
        raise PresetError(f"Cannot read {path}: {error}") from None


def _read_text(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        raise PresetError(f"Cannot read {path}") from None
    if len(text) > MAX_FILE_CHARS:
        raise PresetError(f"{path} is longer than {MAX_FILE_CHARS} characters")
    return text


def _check_mode(mode):
    if mode not in MODES:
        raise PresetError(f"Unknown mode: {mode}")


def mode_text(mode):
    """The program's own role text for a mode (modes/<mode>/system.md)."""
    _check_mode(mode)
    folder = asset_root() / "modes" / mode
    data = _read_toml(folder / "mode.toml")
    if set(data) - {"mode", "description"} or data.get("mode") != mode:
        raise PresetError(f"{folder / 'mode.toml'} is not a valid mode file")
    return _read_text(folder / "system.md").strip()


def load_preset(mode, preset_id):
    _check_mode(mode)
    if not _ID.match(preset_id or ""):
        raise PresetError("A preset id uses lowercase letters, digits and hyphens")
    folder = asset_root() / "presets" / mode / preset_id
    data = _read_toml(folder / "preset.toml")
    if set(data) - {"id", "version", "mode", "description"}:
        raise PresetError(f"Unknown key in {folder / 'preset.toml'}")
    version = data.get("version")
    if (data.get("id") != preset_id or data.get("mode") != mode
            or not isinstance(version, int) or isinstance(version, bool) or version < 1
            or not isinstance(data.get("description"), str)):
        raise PresetError(f"{folder / 'preset.toml'} is not a valid preset file")
    files = {name: _read_text(folder / name) for name, _ in MODE_FILES[mode]}
    return {"id": preset_id, "version": version, "mode": mode,
            "description": data["description"], "files": files}


def list_presets(mode):
    _check_mode(mode)
    folder = asset_root() / "presets" / mode
    if not folder.is_dir():
        return []
    return [load_preset(mode, entry.name) for entry in sorted(folder.iterdir())
            if entry.is_dir() and _ID.match(entry.name)]


def content_hash(mode, files):
    digest = sha256()
    for name, _ in MODE_FILES[mode]:
        digest.update(name.encode() + b"\0" + files[name].encode("utf-8") + b"\0")
    return digest.hexdigest()


def _write(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def has_copy(home, mode):
    """Any one of the mode's text files, or the source record, is the user's own copy."""
    target = Path(home) / "settings" / mode
    return any(os.path.lexists(target / name)
               for name in (SOURCE, *(name for name, _ in MODE_FILES[mode])))


def copy_preset(home, mode, preset_id, *, replace=False):
    """Copy a preset into settings/<mode>/ with a record of where it came from."""
    preset = load_preset(mode, preset_id)
    target = Path(home) / "settings" / mode
    if has_copy(home, mode) and not replace:
        raise PresetError(f"{target} already holds a copy. Nothing was changed.")
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in preset["files"].items():
        _write(target / name, text)
    _write(target / SOURCE, f'preset = "{preset_id}"\nversion = {preset["version"]}\n'
           f'sha256 = "{content_hash(mode, preset["files"])}"\n')
    return preset


def read_copy(home, mode):
    """Return (files, source record or None) of the user's copy. Never writes."""
    _check_mode(mode)
    target = Path(home) / "settings" / mode
    files = {}
    for name, _ in MODE_FILES[mode]:
        path = target / name
        files[name] = _read_text(path) if path.is_file() else ""
    source = None
    if (target / SOURCE).is_file():
        source = _read_toml(target / SOURCE)
        version = source.get("version")
        if (set(source) != {"preset", "version", "sha256"}
                or not all(isinstance(source[k], str) for k in ("preset", "sha256"))
                or not isinstance(version, int) or isinstance(version, bool)):
            raise PresetError(f"{target / SOURCE} is not a valid preset record")
    return files, source


def identity(remote=False):
    return IDENTITY + (" " + REMOTE_NOTE if remote else "")


def role_text(home, mode, *, remote=False):
    """Program role text for the mode followed by the user's own copy, used as is."""
    parts = [mode_text(mode), identity(remote)]
    files, _ = read_copy(home, mode)
    for name, heading in MODE_FILES[mode]:
        text = files[name].strip()
        if text:
            parts.append(f"{heading}\n{text}")
    return "\n\n".join(parts)


def notices(home, modes):
    """Lines to print when a shipped preset is newer than the copy. Reads only."""
    lines = []
    for mode in modes:
        files, source = read_copy(home, mode)
        if source is None:
            continue
        try:
            shipped = load_preset(mode, source["preset"])
        except PresetError:
            continue
        if shipped["version"] > source["version"]:
            edited = content_hash(mode, files) != source["sha256"]
            lines.append(
                f"Notice: the {mode} preset '{source['preset']}' has a newer version "
                f"({shipped['version']}; your copy is from version {source['version']}). "
                f"Your copy is not changed{' and keeps your edits' if edited else ''}. "
                f"See what differs: {layers.command()} preset diff {mode}")
    return lines


def diff(home, mode):
    files, source = read_copy(home, mode)
    if source is None:
        raise PresetError(f"The {mode} settings do not record a preset to compare with.")
    shipped = load_preset(mode, source["preset"])
    out = []
    for name, _ in MODE_FILES[mode]:
        out.extend(difflib.unified_diff(
            files[name].splitlines(True), shipped["files"][name].splitlines(True),
            f"your {name}", f"shipped {name} (version {shipped['version']})"))
    return "".join(out)
