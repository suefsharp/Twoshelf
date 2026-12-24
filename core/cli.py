"""Interactive command line: setup wizard and chat loop. Standard library only."""

import argparse
import json
import os
import re
import sys
import tempfile
import tomllib
from urllib.parse import urlsplit

from . import consent, layers, llm, presets, prompt, safety
from .memory import ConversationPaused, Memory
from .store import (DEFAULT_BASE_URL, DEFAULT_MODEL, MODES, StartupError,
                    _startup_full, checked_home, open_store, user_dir)

NOT_FOUND = "No such item here."
MODEL_FAILED = ("The model request failed. Your message is saved. Check that the model server is running "
                "and the model is installed (/status shows its address and name), then type it again.")
_NONE_ONLY = re.compile(r"\W*(?:none|nothing|n/a|no (?:new )?facts)\W*", re.I)
# Control characters (except newline and tab) and bidirectional overrides.
_HIDDEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
PAUSED = "A failed update paused the conversation. Type /retry to finish it."
HELP = """Commands (anything else you type is sent to the model):
  /mode companion|reflection  Switch to an installed mode. Each mode keeps its own story
                              and memories.
  /stop                       End this session now and clear its working context. Your next
                              message starts a new session in the same mode.
  /status                     Show mode, model endpoint, memory counts and active grants.
  /memories                   List this mode's active memories with ids.
  /why <id>                   Show where a memory came from (only items this mode may read).
  /summarize [turns]          Propose a summary of this session. Stored only if you say yes.
  /note <text>                Save a handwritten preference in this mode (how to be treated,
                              not experiences).
  /correct <id> <new text>    Replace a summary or note. The old one stops being used;
                              its history stays inspectable. Nothing is detected automatically.
  /retire <id>                Stop using a memory. Anything built on it becomes stale and any
                              consent for it ends.
  /share <id>                 Offer a memory to the other mode. You see the full text and
                              approve or decline.
  /revoke <grant-id>          End a sharing consent. Dependent summaries become stale and
                              the working context is cleared.
  /retry                      Finish an update that failed and paused the conversation.
  /help                       Show this screen.
  /quit                       Exit (also end of input).
A message that is only "stop", "pause" or "break character" works like /stop.
A message with a crisis term shows a help card and is not sent to the model."""


# ----------------------------------------------------------------------------- helpers

class _Visible:
    """Print hidden characters as escapes: model or stored text must not drive the terminal."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        return self._stream.write(_HIDDEN.sub(
            lambda m: f"\\x{ord(m[0]):02x}" if ord(m[0]) < 256 else f"\\u{ord(m[0]):04x}", text))

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _is_yes(answer):
    return answer.strip().lower() in ("y", "yes")


def _toml_text(value):
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _write_private(path, text):
    """Create the file with mode 0600 from the start (mkstemp), then move it into place."""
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


def _endpoint_line(config):
    parts = urlsplit(config.base_url)
    where = "REMOTE" if config.remote else "local"
    return f"Model requests go to: {parts.netloc} ({where}), model {config.name}"


# ----------------------------------------------------------------------------- init

_MODE_CHOICES = {"1": MODES, "2": ("companion",), "3": ("reflection",)}


class _InputEnded(Exception):
    pass


def _init(stdin, out, err):
    saving = []
    try:
        return _wizard(stdin, out, err, saving)
    except _InputEnded:
        print("\nInput ended before the last question. Nothing was written.", file=err)
        return 1
    except KeyboardInterrupt:
        print("\nStopped while saving. Run init again to finish." if saving
              else "\nStopped. Nothing was written.", file=err)
        return 130


def _wizard(stdin, out, err, saving):
    """Ask everything first, then save. `saving` is filled just before the first write."""
    def ask(prompt, default=""):
        out.write(prompt + (f" [{default}]" if default else "") + ": ")
        out.flush()
        line = stdin.readline()
        if not line:  # end of input is not the Enter key: never take it as a default
            raise _InputEnded
        return line.strip() or default

    def refuse(message):
        print(message + " Nothing was written.", file=err)
        return 1

    try:
        home = user_dir()
        program, state = layers.check(home)
    except StartupError as error:
        print(error, file=err)
        return 1
    except layers.LayerError as error:
        print(f"{error} Nothing was written.", file=err)
        return 1
    config_path = home / "settings" / "config.toml"
    previous = {}
    additions = ("add_stop_words", "add_crisis_terms")
    overwrite = config_path.exists()
    if overwrite:
        if not _is_yes(ask(f"{config_path} already exists. Overwrite it? yes/no", "no")):
            print("Nothing was changed.", file=out)
            return 1
        try:
            with config_path.open("rb") as stream:
                previous = tomllib.load(stream)
        except (OSError, ValueError):
            return refuse("Cannot read or parse config.toml. Check it before retrying.")
        if not isinstance(previous.get("help_contact", ""), str):
            return refuse("help_contact must be text.")
        for key in additions:
            values = previous.get(key, [])
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                return refuse(f"{key} must be an array of strings.")
    if not _is_yes(ask("Are you 18 or older? Type yes to confirm")):
        return refuse("Twoshelf is for adults (18+) only.")
    old_contact = previous.get("help_contact", "")
    action = "keep" if old_contact else "skip"
    contact = ask(f"Help contact to show on the help card (optional, unverified; Enter to {action})",
                  old_contact)
    choice = ask("Model connection: 1 = local OpenAI-compatible endpoint, "
                 "2 = remote HTTPS endpoint", "1")
    api_key = None
    if choice == "1":
        url = ask("Endpoint URL", DEFAULT_BASE_URL)
        name = ask("Model name", DEFAULT_MODEL)
        allow_remote = False
    elif choice == "2":
        url = ask("Remote HTTPS endpoint URL")
        name = ask("Model name")
        api_key = ask("API key (stored in secrets.toml; the backup made by an upgrade holds a copy)")
        if not url or not name or not api_key:
            return refuse("A remote connection needs a URL, a model name and an API key.")
        allow_remote = True
    else:
        return refuse("Unknown choice.")
    try:
        llm._destination(url, allow_remote)
    except ValueError:
        return refuse("That endpoint is not valid (a local endpoint is on localhost; "
                      "a remote one needs https).")
    if allow_remote:
        print(f"Your messages and the memories in prompts will be sent to {urlsplit(url).hostname} "
              "over the internet.", file=out)
        if not _is_yes(ask("Allow remote? Type yes to confirm")):
            return refuse("Remote use was not allowed.")

    choice = ask("Modes to install: 1 = companion and reflection, 2 = companion only, "
                 "3 = reflection only", "1")
    if choice not in _MODE_CHOICES:
        return refuse("Unknown choice.")
    installed = _MODE_CHOICES[choice]
    picks = {}
    for mode in installed:
        options = presets.list_presets(mode)
        default = next((o["id"] for o in options if o["id"] != "blank"),
                       options[0]["id"] if options else "")
        picks[mode] = ask(f"Preset for {mode} ({', '.join(o['id'] for o in options)}; "
                          "copied into your settings, you can edit the copy)", default)
        if picks[mode] not in {o["id"] for o in options}:
            return refuse("Unknown preset.")

    lines = ["adult = true", f"modes = {json.dumps(list(installed))}"]
    kept = [key for key in additions if key in previous]
    for key in kept:
        lines.append(f"{key} = {_toml_text(previous[key])}")
    if contact == previous.get("help_contact"):
        kept.append("help_contact")
    if contact or "help_contact" in previous:
        lines.append(f"help_contact = {_toml_text(contact)}")
    lines += ["", "[model]", f"base_url = {_toml_text(url)}", f"name = {_toml_text(name)}",
              f"allow_remote = {'true' if allow_remote else 'false'}", ""]
    settings = home / "settings"
    saving.append(True)
    home.parent.mkdir(parents=True, exist_ok=True)
    home.mkdir(mode=0o700, exist_ok=True)  # private when new; an existing one is left alone
    # The marker goes in first: a home with other content and no marker is refused from then on.
    if state == "new":
        _write_private(home / layers.INSTANCE_MARKER, layers.marker_text(program))
    settings.mkdir(mode=0o700, exist_ok=True)
    secrets = settings / "secrets.toml"
    if api_key is not None:
        _write_private(secrets, f"api_key = {_toml_text(api_key)}\n")
    _write_private(config_path, "\n".join(lines))
    print(f"Saved settings in {settings}.", file=out)
    if overwrite:
        print("Kept safety settings: " + (", ".join(kept) or "none") + ".", file=out)
    if program == "development":
        print("This is a test directory made by a development copy, for testing only. "
              "An installed copy will refuse it.", file=out)
    for mode, preset_id in picks.items():
        if presets.has_copy(home, mode):
            print(f"Kept your existing {mode} copy; it was not changed.", file=out)
        else:
            presets.copy_preset(home, mode, preset_id)
            print(f"Copied the {mode} preset '{preset_id}' to {settings / mode}.", file=out)
    if api_key is None and secrets.exists():
        print("An older secrets.toml was left in place. Delete it if you no longer need it.",
              file=out)
    if program == "installed":
        print(f"Start chatting with: {layers.command()}", file=out)
    else:
        print(f"For testing with a separate TWOSHELF_HOME, run: {layers.command()}", file=out)
    return 0


# ----------------------------------------------------------------------------- chat

class _Declined(Exception):
    pass


class _ModelFailed(Exception):
    pass


class Chat:
    def __init__(self, memory, client, stdin, out, mode):
        self.memory = memory
        self.client = client
        self.stdin = stdin
        self.out = out
        self.mode = mode

    def say(self, text=""):
        self.out.write(text + "\n")
        self.out.flush()

    def ask_yes(self, question):
        self.out.write(question + " [y/N] ")
        self.out.flush()
        return _is_yes(self.stdin.readline())

    @property
    def realm(self):
        return "fiction" if self.mode == "companion" else "real"

    def enter(self, mode):
        self.mode = mode
        self.memory.park_context()
        self.memory.enter_mode(mode)

    def run(self):
        while True:
            self.out.write(f"{self.mode}> ")
            self.out.flush()
            line = self.stdin.readline()
            if line == "":
                self.say()
                return 0
            text = line.rstrip("\r\n")
            if not text.strip():
                continue
            if text.strip() == "/quit":
                return 0
            said_paused = False
            try:
                if text.strip().startswith("/") and text.strip() != "/stop":
                    self.command(text.strip())
                else:
                    self.chat(text)
            except ConversationPaused:
                said_paused = True
                self.say(PAUSED)
            except (ValueError, PermissionError) as error:
                self.say(f"Not done: {error}")
            except Exception:
                self.say("Something went wrong. What you typed may already be saved on this "
                         "device. Type /status to check before you try again.")
            else:
                continue
            if self.memory.paused and not said_paused:
                self.say(PAUSED)

    def chat(self, text):
        request = self.memory.prepare_turn(self.mode, text)
        if request is None:
            if self.memory.paused and self.memory.last_hit == safety.Hit.STOP:
                self.say(PAUSED)
            return
        try:
            reply = self.memory.complete_turn(request, self.client.complete)
        except ConversationPaused:
            raise
        except Exception:
            # Never print the exception: it may carry request or credential data.
            self.say(MODEL_FAILED)
            return
        self.say(reply)

    def command(self, line):
        name, _, rest = line.partition(" ")
        handler = getattr(self, "cmd_" + name[1:].lower(), None) if name[1:].isalpha() else None
        if handler is None:
            self.say(f"Unknown command {name}. Type /help for the list.")
            return
        handler(rest.strip())

    def cmd_help(self, rest):
        self.say(HELP)

    def cmd_mode(self, rest):
        if rest not in MODES:
            self.say("Usage: /mode companion|reflection")
            return
        if rest not in self.memory.db.installed_modes:
            self.say(f"The {rest} mode is not installed.")
            return
        self.enter(rest)
        self.say(f"Now in {rest} mode.")

    def cmd_status(self, rest):
        db = self.memory.db
        self.say(f"Mode: {self.mode}")
        self.say(_endpoint_line(db.model_config))
        counts = dict(db.execute(
            "SELECT mode, COUNT(*) FROM memory WHERE status = 'active' GROUP BY mode").fetchall())
        self.say("Active memories: " + ", ".join(
            f"{m} {counts.get(m, 0)}" for m in db.installed_modes))
        grants = self.memory.db.execute(
            'SELECT * FROM "grant" WHERE ended_at IS NULL ORDER BY rowid').fetchall()
        self.say(f"Active grants: {len(grants)}")
        for grant in grants:
            self.say(f"  {grant['id']}: {grant['memory_id']} "
                     f"{grant['from_mode']} -> {grant['to_mode']}")

    def cmd_memories(self, rest):
        items = self.memory.local_memories(self.mode).fetchall()
        if not items:
            self.say("No active memories in this mode.")
        for item in items:
            self.say(f"{item['id']} [{item['kind']}] {item['text']}")

    def _own(self, item_id):
        """Return an item of this mode, or None. Other modes' items stay invisible."""
        row = self.memory.db.execute("SELECT * FROM memory WHERE id = ?", (item_id,)).fetchone()
        return row if row is not None and row["mode"] == self.mode else None

    def _shared_in(self, item_id):
        for grant in self.memory.incoming_grants(self.mode).fetchall():
            if grant["memory_id"] != item_id:
                continue
            item = self.memory.db.execute(
                "SELECT * FROM memory WHERE id = ?", (item_id,)).fetchone()
            if consent.permits(item, self.mode, grant):
                return item, grant
        return None

    def cmd_why(self, rest):
        item = self._own(rest)
        if item is None:
            shared = self._shared_in(rest)
            if shared is None:
                self.say(NOT_FOUND)
                return
            item, grant = shared
            self.say(f"{item['id']} was shared from {item['mode']} with your approval at "
                     f"{grant['granted_at']} ({grant['id']}). It was written at {item['at']}. "
                     "Its sources are not shown here.")
            return
        self.say(f"{item['id']} [{item['kind']}, {item['status']}] {item['text']}")
        for node in self.memory.provenance(self.mode, item["id"]):
            if "grant" in node:
                when, = self.memory.db.execute(
                    'SELECT granted_at FROM "grant" WHERE id = ?', (node["grant"],)).fetchone()
                self.say(f"  from {node['mode']}: {node['id']}, written at {node['at']}, "
                         f"shared with approval {node['grant']} at {when}")
            else:
                self.say(f"  {node['id']} ({node['mode']}, {node['at']}): {node['text']}")

    def cmd_note(self, rest):
        if not rest:
            self.say("Usage: /note <text>")
            return
        self.say(consent.NOTE_REMINDER)
        note = self.memory.write_user_note(None, self.mode, self.realm, rest)
        self.say(f"Saved note {note}." if note else self._note_blocked())

    def _note_blocked(self):
        return "Not saved as a note." + (
            " The text stays in the local history." if self.memory.last_stored else "")

    def cmd_correct(self, rest):
        parts = rest.split(None, 1)
        if len(parts) != 2:
            self.say("Usage: /correct <id> <new text>")
            return
        item_id, text = parts
        settings = self.memory.db.safety_settings
        hit = safety.matches(text, settings)
        old = None if hit == safety.Hit.CRISIS else self._own(item_id)
        if hit == safety.Hit.CRISIS:  # before any lookup: a wrong id must not hide the card
            self.say(settings.help_card())
            self.say("Not saved.")
            return
        if old is None or old["status"] == "retired":
            self.say(NOT_FOUND)
            return
        if old["kind"] == "user_note":
            new = self.memory.write_user_note(None, self.mode, self.realm, text, replaces=item_id)
        else:
            if hit is not None:
                self.say("Not saved.")
                return
            sources, grants = self.memory._remaining(old)
            if not sources:
                self.say("No usable sources remain for this summary. Use /retire instead.")
                return
            new = self.memory.write_summary(self.mode, old["realm"], text, sources,
                                            grants=grants, replaces=item_id)
        if new:
            self.say(f"Replaced {item_id} with {new}. The old one is no longer used.")
            if old["kind"] == "summary":
                self.say("If one of its sources is withdrawn later, the model rewrites this "
                         "summary and your correction is not carried over.")
            if self.memory.paused:
                self.say(PAUSED)
        else:
            self.say(self._note_blocked())

    def cmd_retire(self, rest):
        if self._own(rest) is None:
            self.say(NOT_FOUND)
            return
        self.memory.retire(rest)
        self.say(f"Retired {rest}.")
        if self.memory.paused:
            self.say(PAUSED)

    def cmd_share(self, rest):
        row = self.memory.db.execute("SELECT mode FROM memory WHERE id = ?", (rest,)).fetchone()
        if row is None or row["mode"] not in self.memory.db.installed_modes:
            self.say(NOT_FOUND)
            return
        target = "reflection" if row["mode"] == "companion" else "companion"

        def ask(message):
            self.say(message)
            return self.ask_yes("Share this exact text?")

        grant = consent.request(self.memory, rest, target, ask)
        self.say(f"Shared. Grant {grant}. End it with /revoke {grant}." if grant
                 else "Not shared.")

    def cmd_revoke(self, rest):
        row = self.memory.db.execute(
            'SELECT 1 FROM "grant" WHERE id = ? AND ended_at IS NULL '
            "AND (from_mode = ? OR to_mode = ?)", (rest, self.mode, self.mode)).fetchone()
        if row is None:
            self.say("No such active grant.")
            return
        try:
            self.memory.revoke(rest)
        except ConversationPaused:
            raise
        except Exception:
            self.say(f"Not revoked: the update failed and {rest} is still open. "
                     "The conversation is paused. Type /retry to finish it.")
            return
        self.say(f"Revoked {rest}. Working context cleared.")
        if self.memory.paused:
            self.say(PAUSED)

    def cmd_retry(self, rest):
        if not self.memory.paused:
            self.say("Nothing to retry.")
            return
        try:
            self.memory.retry_update()
        except Exception:
            self.say("The update failed again. Nothing was changed. Try /retry later.")
            return
        self.say("Update finished.")
        if self.memory.paused:
            self.say(PAUSED)

    def cmd_summarize(self, rest):
        pairs = list(reversed(list(self.memory.recent_pairs(self.mode))))
        if rest:
            if not rest.isdigit() or int(rest) < 1:
                self.say("Usage: /summarize [number of recent turns]")
                return
            pairs = pairs[-int(rest):]
        if not pairs:
            self.say("Nothing to summarize in this session yet.")
            return
        sources = [pair[key] for pair in pairs for key in ("user_id", "reply_id")]

        def propose(prompt):
            # Runs inside Memory.summarize before anything is written.
            try:
                raw = self.client.summary(prompt)
                text = llm.filter_summary(raw)
            except Exception:
                raise _ModelFailed from None
            lost = [line for line in raw.splitlines() if line.strip()
                    and not _NONE_ONLY.fullmatch(line) and not llm.filter_summary(line)]
            if lost:
                self.say("Left out by the filter, not stored:\n" + "\n".join(lost))
            if not text:
                raise _Declined("Nothing in the model's answer can be stored. If a line above is "
                                "a fact, say it in other words and run /summarize again."
                                if lost else "Nothing new to remember.")
            self.say("Proposed summary:\n" + text + "\nSources:")
            for pair in pairs:
                self.say(f"  you: {pair['question']}\n  assistant: {pair['answer']}")
            if not self.ask_yes("Store this summary?"):
                raise _Declined("Not stored.")
            return text

        original, self.memory.model = self.memory.model, propose
        try:
            item = self.memory.summarize(self.mode, self.realm, sources)
        except _Declined as reason:
            self.say(str(reason))
            return
        except _ModelFailed:
            self.say(MODEL_FAILED)
            return
        except ValueError as error:
            self.say(f"Not done: {error}. Try /summarize with fewer turns.")
            return
        finally:
            self.memory.model = original
        self.say(f"Stored summary {item}." if item else "Not stored.")


# ----------------------------------------------------------------------------- presets, modes

def _preset_usage():
    run = layers.command()
    return f"""Usage:
  {run} preset list
      List the shipped presets.
  {run} preset <mode> <id> [--replace]
      Copy a preset into your settings.
  {run} preset diff <mode>
      Show how your copy differs from the shipped preset."""


def _preset(args, stdin, out, err):
    try:
        if args == ["list"]:
            for mode in MODES:
                for item in presets.list_presets(mode):
                    print(f"{mode} {item['id']} (version {item['version']}): "
                          f"{item['description']}", file=out)
            return 0
        home, _, _, installed = _startup_full()
        if len(args) == 2 and args[0] == "diff" and args[1] in MODES:
            text = presets.diff(home, args[1])
            print(text or "No differences from the shipped preset.", file=out, end="" if text else "\n")
            return 0
        replace = "--replace" in args
        args = [a for a in args if a != "--replace"]
        if len(args) != 2 or args[0] not in MODES:
            print(_preset_usage(), file=err)
            return 2
        mode, preset_id = args
        if mode not in installed:
            print(f"The {mode} mode is not installed.", file=err)
            return 1
        presets.load_preset(mode, preset_id)
        if presets.has_copy(home, mode):
            if not replace:
                print(f"Your {mode} settings already hold a copy. Nothing was changed. "
                      "To replace it (your edits are lost) add --replace.", file=err)
                return 1
            out.write(f"Replace your {mode} copy with '{preset_id}'? Your edits are lost. "
                      "Type yes to confirm: ")
            out.flush()
            if not _is_yes(stdin.readline()):
                print("Nothing was changed.", file=out)
                return 1
        presets.copy_preset(home, mode, preset_id, replace=True)
        print(f"Copied the {mode} preset '{preset_id}' to {home / 'settings' / mode}.", file=out)
        return 0
    except (StartupError, presets.PresetError) as error:
        print(error, file=err)
        return 1


def _set_modes(path, modes):
    """Rewrite only the `modes` line of config.toml. Refuse if the result is not what we meant."""
    text = path.read_text(encoding="utf-8")
    line = f"modes = {json.dumps(list(modes))}"
    if re.search(r"(?m)^modes\s*=.*$", text):
        new = re.sub(r"(?m)^modes\s*=.*$", lambda _: line, text, count=1)
    else:
        table = re.search(r"(?m)^\[", text)
        at = table.start() if table else len(text)
        new = text[:at] + line + "\n" + text[at:]
    try:
        ok = tomllib.loads(new).get("modes") == list(modes)
    except ValueError:
        ok = False
    if not ok:
        raise StartupError(f"Cannot edit modes in {path}. Edit it by hand to: {line}")
    _write_private(path, new)


def _remove_mode(args, stdin, out, err):
    if len(args) != 1 or args[0] not in MODES:
        print(f"Usage: {layers.command()} remove-mode companion|reflection", file=err)
        return 2
    mode = args[0]
    try:
        home, _, _, installed = _startup_full()
        if mode not in installed:
            print(f"The {mode} mode is not installed.", file=err)
            return 1
        if len(installed) < 2:
            print(f"The {mode} mode is the only installed mode. Nothing was changed.", file=err)
            return 1
        out.write(f"Remove the {mode} mode? Every sharing consent involving it ends and "
                  "summaries built on it become stale. Its data is not deleted: it stays "
                  f"unread in {home / 'data.sqlite'} and {home / 'settings' / mode}. "
                  "Type yes to confirm: ")
        out.flush()
        if not _is_yes(stdin.readline()):
            print("Nothing was changed.", file=out)
            return 1
        db = open_store()
    except StartupError as error:
        print(error, file=err)
        return 1
    try:
        memory = Memory(db, None, notify=lambda text: None if text == "recorded"
                        else out.write(text + "\n"))
        ended = memory.remove_mode(mode)
    except (StartupError, ConversationPaused, ValueError, PermissionError) as error:
        print(f"Not done: {error}", file=err)
        return 1
    else:
        try:
            _set_modes(home / "settings" / "config.toml", [m for m in installed if m != mode])
        except (StartupError, OSError, ValueError) as error:
            print(f"Could not update config.toml: {error}. Sharing grants were already ended "
                  f"({len(ended)}). Check modes in config.toml and run remove-mode {mode} again.",
                  file=err)
            return 1
    finally:
        db.close()
    print(f"Removed the {mode} mode. Ended {len(ended)} sharing consent(s). "
          f"Its data stays on disk. You may delete settings/{mode}/ by hand. "
          "Both modes share the data.sqlite database. Do not delete it to remove one mode. "
          "There is no command to delete history for just one mode.", file=out)
    return 0


# ----------------------------------------------------------------------------- main

def _default_client(config):
    return llm.Client(config.base_url, config.name, api_key=config.api_key,
                      allow_remote=config.allow_remote, notify=None)


def _chat(mode, stdin, out, err, client_factory, memory_hook):
    try:
        db = open_store()
    except StartupError as error:
        print(error, file=err)
        return 1
    except KeyboardInterrupt:
        out.write("\n")
        return 130
    mode = mode or db.installed_modes[0]
    if mode not in db.installed_modes:
        print(f"The {mode} mode is not installed. Installed: {', '.join(db.installed_modes)}.",
              file=err)
        db.close()
        return 1

    def notify(text):
        if text != "recorded":
            out.write(text + "\n")
            out.flush()

    try:
        # No model yet: Memory.__init__ would otherwise rewrite stale summaries at once.
        memory = Memory(db, None, notify=notify)
        if memory_hook is not None:
            memory_hook(memory)
        for line in presets.notices(db.home, db.installed_modes):
            out.write(line + "\n")
        # The destination is disclosed before any model call, including the rewrite below.
        out.write(_endpoint_line(db.model_config) + "\n")
        out.flush()
        try:
            client = client_factory(db.model_config)
        except Exception:
            print("Cannot set up the model connection. Check the [model] settings.", file=err)
            return 1
        memory.model = client.summary
        chat = Chat(memory, client, stdin, out, mode)
        for each in db.installed_modes:
            memory.resume_mode(each)
        memory.enter_mode(mode)
        try:
            memory.rewrite_stale()
            for line in prompt.room_notices(memory):  # also raises if the rewrite paused us
                chat.say(line)
        except ConversationPaused:
            chat.say(PAUSED)
        return chat.run()
    except KeyboardInterrupt:
        out.write("\n")
        return 130
    finally:
        db.close()


def main(argv=None, stdin=None, stdout=None, *, client_factory=None, stderr=None,
         memory_hook=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    stdin = sys.stdin if stdin is None else stdin
    out = sys.stdout if stdout is None else stdout
    out = _Visible(out)
    err = out if stderr is None else _Visible(stderr)
    if argv[:1] == ["init"]:
        return _init(stdin, out, err)
    try:
        if argv[:1] == ["preset"]:
            return _preset(argv[1:], stdin, out, err)
        if argv[:1] == ["remove-mode"]:
            return _remove_mode(argv[1:], stdin, out, err)
    except KeyboardInterrupt:
        print("\nStopped.", file=err)
        return 130
    parser = argparse.ArgumentParser(
        prog=layers.command(), formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Start chat or run a subcommand.",
        epilog="""Subcommands:
  init                Set up your settings and model connection.
  preset              List, copy or compare mode presets.
  remove-mode MODE    Remove a mode and end its sharing grants.""")
    parser.add_argument("--mode", choices=MODES, default=None)
    if argv in (["-h"], ["--help"]):
        parser.print_help(file=out)
        return 0
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    return _chat(args.mode, stdin, out, err, client_factory or _default_client, memory_hook)


if __name__ == "__main__":
    sys.exit(main(stdout=sys.stdout, stderr=sys.stderr))
