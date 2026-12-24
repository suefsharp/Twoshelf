"""Transactional writes and provenance for a single open store."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import sqlite3
from uuid import uuid4

from . import consent, safety
from .invalidation import cascade
from .llm import SummaryTranscript, filter_summary
from .prompt import label_echoes, FICTION_PREFIX, labeled, select_chat
from .store import MODES, StartupError


# Generated IDs are nonempty. An empty result can be read back without a row.
EMPTY_SUMMARY = ""
NOT_STORED = ("That message could not be saved on this device. If the earlier session "
              "continues after a restart, type /stop again.")


@dataclass(frozen=True)
class TurnRequest:
    turn_id: str
    user_id: str
    source_ids: tuple
    grant_ids: tuple
    _messages: tuple

    @property
    def messages(self):
        return [dict(role=role, content=text) for role, text in self._messages]


def _validate(mode, realm):
    if mode not in MODES or realm not in ("real", "fiction") or (
        mode == "reflection" and realm != "real"
    ):
        raise ValueError("Invalid mode and realm combination")


class ConversationPaused(RuntimeError):
    """Retry the failed update before continuing."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _id(prefix):
    return f"{prefix}_{uuid4().hex}"


class Memory:
    def __init__(self, db, model=None, *, notify=print, max_chars=12000, reply_reserve=1024):
        if db.owner is not None:
            raise StartupError("This store already has a memory writer")
        if reply_reserve < 0:
            raise ValueError("Reply reserve must be nonnegative")
        self.reply_reserve = reply_reserve
        self._active = {}
        self._waiting = set()
        self._requests = {}
        self.db = db
        self.model = model
        self.notify = notify
        self.last_hit = None
        self.last_stored = False
        self.max_chars = max_chars
        self._failed = None
        self._rewriting = False
        self._sessions = {}
        self.session = _id("s")
        self.context = []
        db.owner = self
        self.rewrite_stale()

    def require_installed(self, mode):
        """Refuse any read or write for a mode that is not installed."""
        if mode not in MODES:
            raise ValueError("Unknown mode")
        if mode not in self.db.installed_modes:
            raise PermissionError(f"The {mode} mode is not installed")

    def enter_mode(self, mode):
        self.require_installed(mode)
        self.notify(safety.DISCLOSURE)

    @property
    def paused(self):
        return self._failed is not None

    def park_context(self):
        """Clear the working context without ending any mode's own story."""
        self._switch(_id("s"))

    def resume_mode(self, mode):
        """After a restart, continue a mode's latest session unless a stop ended it."""
        self.require_installed(mode)
        rows = self.db.execute(
            """SELECT t.session, t.state, u.text FROM turn t
               JOIN utterance u ON u.turn = t.id AND u.speaker = 'user'
               WHERE t.mode = ? AND t.state IN ('allowed','blocked')
               ORDER BY t.rowid DESC""", (mode,)).fetchall()
        for row in rows:
            if row["state"] == "allowed":
                # A withdrawal ends that session for good: a turn that used an ended
                # grant is unusable, and a new turn would inherit the dead dependency.
                turns = self.db.execute(
                    "SELECT state, used_grants FROM turn WHERE session = ? AND state = 'allowed'",
                    (row["session"],)).fetchall()
                if not all(self._usable_turn(turn) for turn in turns):
                    return None
                self._active[mode] = row["session"]
                return row["session"]
            if safety.matches(row["text"], self.db.safety_settings) == safety.Hit.STOP:
                return None
        return None

    def _leave_mode(self, mode):
        session = self._active.pop(mode, None)
        self._sessions = {k: v for k, v in self._sessions.items() if k[0] != mode}
        if session == self.session:
            self._switch(_id("s"))

    def check_access(self):
        if self._failed is not None:
            raise ConversationPaused("Retry the failed update before continuing")
        consent.recheck(self)

    def retry_update(self):
        if self._failed is not None:
            change, replacement = self._failed
            return self._update(change, replacement)

    def _update(self, change, replacement=None):
        # A caller may own an outer transaction. Never commit its other work.
        nested = self.db.in_transaction
        try:
            self.db.execute("SAVEPOINT invalidate" if nested else "BEGIN IMMEDIATE")
            cascade(self.db, _now(), **change)
            result = replacement() if replacement else None
            if nested:
                self.db.execute("RELEASE invalidate")
            else:
                self.db.commit()
        except BaseException:
            self._failed = (change, replacement)
            if nested and self.db.in_transaction:
                self.db.execute("ROLLBACK TO invalidate")
                self.db.execute("RELEASE invalidate")
            else:
                self.db.rollback()
            raise

        self._failed = None
        self.clear_context()
        if not nested and not self._rewriting:
            self.rewrite_stale()
        return result

    def _end(self, grant_id, reason):
        row = self.db.execute('SELECT ended_at FROM "grant" WHERE id = ?', (grant_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown grant")
        if row[0] is None:
            self._update(dict(grant_id=grant_id, reason=reason))

    def remove_mode(self, mode):
        """End every active grant that involves `mode`, all with end_reason 'mode_removed'.

        Dependent summaries become stale through the normal cascade. Nothing is deleted.
        """
        self.require_installed(mode)
        if self._failed:
            raise ConversationPaused("Retry the failed update before continuing")
        grants = tuple(row[0] for row in self.db.execute(
            'SELECT id FROM "grant" WHERE ended_at IS NULL AND (from_mode = ? OR to_mode = ?) '
            "ORDER BY rowid", (mode, mode)))
        # From here on this writer treats the mode as gone, even if the update below fails.
        self.db.installed_modes = tuple(m for m in self.db.installed_modes if m != mode)
        if grants:
            self._update(dict(grant_ids=grants, reason="mode_removed"))
        return grants

    def revoke(self, grant_id):
        change = dict(grant_id=grant_id, reason="revoked")
        if self._failed == (change, None):
            return self.retry_update()
        if self._failed:
            raise ConversationPaused("Retry the failed update before continuing")
        self._end(grant_id, "revoked")

    def _change_status(self, item_id, status, replacement=None):
        old = self._item(item_id)
        if old["status"] == "retired":
            raise ValueError("Memory already retired")
        return self._update(dict(source=item_id, status=status), replacement)

    def retire(self, item_id):
        self.check_access()
        self._change_status(item_id, "retired")

    def mark_stale(self, item_id):
        self.check_access()
        self._change_status(item_id, "stale")

    def clear_context(self):
        self._sessions.clear()
        self._active.clear()
        self._switch(_id("s"))

    def _switch(self, session):
        if session != self.session:
            self.context.clear()
            self._waiting.clear()
            self._requests.clear()
            self.session = session

    def _session_for(self, mode, label):
        key = (mode, label)
        if key not in self._sessions:
            self._sessions[key] = _id("s")
        return self._sessions[key]

    def recent_pairs(self, mode):
        self.require_installed(mode)
        rows = self.db.execute(
            """SELECT t.state, t.used_grants, u.id AS user_id, u.text AS question,
                      r.id AS reply_id, r.text AS answer
               FROM turn t JOIN utterance u ON u.turn = t.id AND u.speaker = 'user'
               JOIN utterance r ON r.turn = t.id AND r.speaker != 'user'
               WHERE t.mode = ? AND t.session = ? AND t.state = 'allowed'
               ORDER BY t.rowid DESC""", (mode, self._active.get(mode))
        )
        return (row for row in rows if self._usable_turn(row))

    def _item(self, item_id):
        row = self.db.execute("SELECT * FROM memory WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown memory")
        return row

    def _utterance(self, source):
        row = self.db.execute(
            """SELECT u.*, t.state, t.used_grants FROM utterance u
               JOIN turn t ON t.id = u.turn WHERE u.id = ?""", (source,)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown utterance")
        return row

    def _append(self, session, turn, mode, realm, speaker, text):
        source = _id("u")
        self.db.execute("INSERT INTO utterance VALUES (?,?,?,?,?,?,?,?)",
                        (source, session, turn, mode, realm, speaker, text, _now()))
        return source

    def _start(self, session, mode, realm, text, *, setting=False):
        self.last_hit = None
        self.require_installed(mode)
        _validate(mode, realm)
        settings = self.db.safety_settings
        # Default settings call matches(text) so a one-argument replacement keeps working.
        hit = (safety.matches(text, settings) if settings != safety.Settings()
               else safety.matches(text))
        if not hit:
            self.check_access()
        if session is None:
            session = self._active.get(mode) or _id("s")
        else:
            session = self._session_for(mode, session)
        if not setting:
            self._active[mode] = session
            self._switch(session)
        if hit:
            self._block(session, mode, realm, text, hit)
            return None
        turn = _id("t")
        with self.db:
            self.db.execute(
                "INSERT INTO turn (id, session, mode, state) VALUES (?,?,?,'pending')",
                (turn, session, mode),
            )
            source = self._append(session, turn, mode, realm, "user", text)
        return source

    def _block(self, session, mode, realm, text, hit):
        """Answer first, then store. A pause or a failed write must not hold back the answer."""
        self.last_hit = hit
        self.last_stored = False
        if hit == safety.Hit.STOP:
            self._leave_mode(mode)
            self.notify(safety.STOP_REPLY)
        else:
            self.notify(self.db.safety_settings.help_card())
        turn = _id("t")
        try:
            with self.db:
                self.db.execute(
                    "INSERT INTO turn (id, session, mode, state) VALUES (?,?,?,'blocked')",
                    (turn, session, mode))
                self._append(session, turn, mode, realm, "user", text)
            self.last_stored = True
        except sqlite3.Error:
            self.notify(NOT_STORED)

    def _finish(self, source, state, used, sources=()):
        result = self.db.execute(
            """UPDATE turn SET state = ?, used_grants = ?, source_ids = ?
               WHERE id = (SELECT turn FROM utterance WHERE id = ?) AND state = 'pending'""",
            (state, json.dumps(sorted(used)), json.dumps(sources), source),
        )
        if result.rowcount != 1:
            raise ValueError("Turn is no longer pending")

    def record_turn(self, session, mode, realm, text, *, prompt_sources=(), grants=()):
        """Return the initial utterance ID, or None for a blocked turn."""
        source = self._start(session, mode, realm, text)
        if source is None:
            return None
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._allow(source, list(prompt_sources), grants)
        self._waiting.add(source)
        self.context.append(source)
        self.notify("recorded")
        return source

    def _allow(self, source, sources, grants):
        row = self._utterance(source)
        if row["session"] != self.session:
            raise ValueError("Context changed during preparation")
        prior = self.db.execute(
            "SELECT used_grants FROM turn WHERE session = ? AND state = 'allowed'",
            (self.session,),
        )
        inherited = {g for turn in prior for g in json.loads(turn[0])}
        used, _ = self._inputs(row["mode"], sources, grants, inherited)
        self._finish(source, "allowed", used, sources)
        return row["turn"], tuple(sorted(used))

    def prepare_turn(self, mode, user_text):
        if self.db.in_transaction:
            raise ValueError("Finish the current transaction before preparing a turn")
        realm = "fiction" if mode == "companion" else "real"
        source = self._start(None, mode, realm, user_text)
        if source is None:
            return None
        self.check_access()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            messages, sources, grants = select_chat(self, mode, user_text)
            turn, used = self._allow(source, sources, grants)
            request = TurnRequest(turn, source, tuple(sources), used,
                                  tuple((m["role"], m["content"]) for m in messages))
        self._waiting.add(source)
        self._requests[source] = request
        self.context.append(source)
        self.notify("recorded")
        return request

    def complete_turn(self, request, chat_callable):
        self.check_access()
        source = request.user_id
        if self._requests.get(source) is not request or self.db.in_transaction:
            raise ValueError("Request is no longer ready to send")
        del self._requests[source]
        try:
            text = chat_callable(request.messages)
            self.append_reply(source, "assistant", text)
        except BaseException:
            self._waiting.discard(source)
            with self.db:
                self.db.execute("""UPDATE turn SET unanswered = 1 WHERE id = ?
                                   AND NOT EXISTS (SELECT 1 FROM utterance
                                   WHERE turn = ? AND speaker != 'user')""",
                                (request.turn_id, request.turn_id))
            raise
        return text

    def append_reply(self, source, speaker, text):
        self.check_access()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self._utterance(source)
            if source not in self._waiting:
                raise ValueError("Late or duplicate reply discarded")
            if not self._usable_turn(row) or speaker not in ("assistant", "system"):
                raise ValueError("Expected an assistant or system reply to an allowed turn")
            reply = self._append(row["session"], row["turn"], row["mode"],
                                 row["realm"], speaker, text)
        self._waiting.remove(source)
        self._requests.pop(source, None)
        if row["session"] == self.session:
            self.context.append(reply)
        return reply

    def local_memories(self, mode):
        """Include active summaries and handwritten settings exactly once."""
        self.require_installed(mode)
        self.check_access()
        return self.db.execute(
            "SELECT * FROM memory WHERE mode = ? AND status = 'active' ORDER BY rowid",
            (mode,),
        )

    def _usable_turn(self, row):
        return row["state"] == "allowed" and all(
            self.db.execute('SELECT 1 FROM "grant" WHERE id = ? AND ended_at IS NULL',
                            (grant,)).fetchone()
            for grant in json.loads(row["used_grants"])
        )

    def allowed_utterances(self, mode):
        self.require_installed(mode)
        self.check_access()
        rows = self.db.execute(
            """SELECT u.*, t.state, t.used_grants FROM utterance u JOIN turn t ON t.id = u.turn
               WHERE u.mode = ? AND t.state = 'allowed' ORDER BY u.rowid""", (mode,)
        )

        return (row for row in rows if self._usable_turn(row))

    def incoming_grants(self, mode):
        self.require_installed(mode)
        marks = ",".join("?" * len(self.db.installed_modes))
        return self.db.execute(
            'SELECT * FROM "grant" WHERE to_mode = ? AND ended_at IS NULL '
            f"AND from_mode IN ({marks}) ORDER BY rowid", (mode, *self.db.installed_modes)
        )

    def get_memory(self, mode, memory_id, *, grant_id=None):
        self.require_installed(mode)
        self.check_access()
        if memory_id == EMPTY_SUMMARY:
            return {"text": ""}
        item = self._item(memory_id)
        self.require_installed(item["mode"])
        if item["mode"] != mode:
            grant = self.db.execute(
                'SELECT * FROM "grant" WHERE id = ?', (grant_id,)
            ).fetchone()
            if not consent.permits(item, mode, grant):
                raise PermissionError("Cross-mode reads require a valid grant")
        if item["status"] != "active":
            raise PermissionError("Inactive memory")
        return item

    def record_grant(self, memory_id, to_mode, *, shown_text=None):
        """Persist approved consent for the immutable memory identified by memory_id."""
        self.check_access()
        self.require_installed(to_mode)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            item = self._item(memory_id)
            self.require_installed(item["mode"])
            if item["status"] != "active" or not consent.eligible(item, to_mode):
                raise ValueError("Ineligible memory for this grant")
            if shown_text is not None and shown_text != item["text"]:
                raise ValueError("Memory differs from the text shown")
            grant = _id("g")
            self.db.execute(
                """INSERT INTO "grant"
                   (id, memory_id, from_mode, to_mode, shown_text_hash, granted_at)
                   VALUES (?,?,?,?,?,?)""",
                (grant, memory_id, item["mode"], to_mode, consent.fingerprint(item["text"]), _now()),
            )
        return grant

    def _inputs(self, mode, sources, grants, inherited=()):
        """Collect direct and inherited dependencies, including prompt-only inputs."""
        used = set(inherited)
        shared = set()
        fiction = False
        for grant in grants:
            row = self.db.execute(
                'SELECT * FROM "grant" WHERE id = ? AND to_mode = ? AND ended_at IS NULL',
                (grant, mode),
            ).fetchone()
            if row is None:
                raise ValueError("Invalid grant for this mode")
            if not consent.permits(self._item(row["memory_id"]), mode, row):
                raise ValueError("Invalid grant for this memory")
            shared.add(row["memory_id"])
            used.add(grant)

        for source in set(sources) | shared:
            if source.startswith("u_"):
                row = self._utterance(source)
                if not self._usable_turn(row) or row["mode"] != mode:
                    raise ValueError("Expected an allowed utterance in this mode")
                fiction |= row["realm"] == "fiction"
            else:
                row = self._item(source)
                if row["status"] != "active" or (row["mode"] != mode and source not in shared):
                    raise ValueError("Ineligible memory source")
                fiction |= bool(row["contains_fiction"])
            used.update(json.loads(row["used_grants"]))

        for grant in used:
            row = self.db.execute(
                """SELECT m.contains_fiction, m.text, g.shown_text_hash FROM "grant" g JOIN memory m ON m.id = g.memory_id
                   WHERE g.id = ? AND g.ended_at IS NULL AND m.status = 'active'""", (grant,)
            ).fetchone()
            if row is None or consent.fingerprint(row["text"]) != row["shown_text_hash"]:
                raise ValueError("Ended or changed dependency")
            fiction |= bool(row[0])
        return used, fiction

    def _insert(self, mode, realm, kind, text, sources, used, fiction):
        self.require_installed(mode)
        _validate(mode, realm)
        # Existing sources were validated before insertion. New IDs and immutable
        # edges keep every chain rooted in an utterance.
        if not sources:
            raise ValueError("Memory requires at least one source")
        item = _id("m")
        self.db.execute(
            "INSERT INTO memory VALUES (?,?,?,?,?,?,?,?,?,'active')",
            (item, mode, realm, kind, text, _now(), json.dumps(sources),
             realm == "fiction" or fiction, json.dumps(sorted(used))),
        )
        return item

    def write_summary(self, mode, realm, text, derived_from, *,
                      prompt_sources=(), grants=(), replaces=None):
        self.check_access()
        sources = list(derived_from)
        inputs = [*sources, *prompt_sources]
        grants = list(grants)

        def insert():
            used, fiction = self._inputs(mode, inputs, grants)
            return self._insert(mode, realm, "summary", text, sources, used, fiction)

        if replaces is not None:
            self._validate_replacement(replaces, mode, "summary")
            if replaces in inputs:
                raise ValueError("A replacement cannot depend on the retired item")
            self._inputs(mode, inputs, grants)
            if not sources:
                raise ValueError("Memory requires at least one source")
            return self._change_status(replaces, "retired", insert)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return insert()

    def _validate_replacement(self, replaces, mode, kind):
        old = self._item(replaces)
        if (old["mode"], old["kind"]) != (mode, kind) or old["status"] == "retired":
            raise ValueError("Invalid replacement")

    def write_user_note(self, session, mode, realm, text, *, replaces=None):
        if replaces is not None:
            self._validate_replacement(replaces, mode, "user_note")
        source = self._start(session, mode, realm, text, setting=True)
        if source is None:
            return None

        def insert():
            self._finish(source, "setting", [])
            return self._insert(mode, realm, "user_note", text, [source], [], False)

        if replaces is not None:
            return self._change_status(replaces, "retired", insert)
        with self.db:
            return insert()

    def provenance(self, mode, memory_id):
        """Return source nodes in depth-first order, stopping at mode boundaries."""
        self.check_access()
        self.require_installed(mode)
        root = self._item(memory_id)
        if root["mode"] != mode:
            raise ValueError("Look up provenance in the owning mode")
        result = []
        stack = [(root, memory_id)]
        seen = set()
        while stack:
            parent, source = stack.pop()
            if source in seen:
                continue
            seen.add(source)
            raw = source.startswith("u_")
            row = self._utterance(source) if raw else self._item(source)
            if raw and row["state"] not in ("allowed", "setting"):
                continue
            node = {key: row[key] for key in ("id", "mode", "at")}
            if row["mode"] != mode:
                for grant in json.loads(parent["used_grants"]):
                    if self.db.execute(
                        """SELECT 1 FROM "grant" WHERE id = ? AND memory_id = ?
                           AND to_mode = ? AND ended_at IS NULL""", (grant, source, mode)
                    ).fetchone():
                        result.append(dict(node, grant=grant))
                        break
                continue
            if source != memory_id:
                result.append(dict(node, text=row["text"]))
            if not raw:
                stack.extend((row, child) for child in reversed(json.loads(row["derived_from"])))
        return result

    def summarize(self, mode, realm, sources, *, grants=()):
        """Return a stored ID, EMPTY_SUMMARY for no facts, or None if discarded."""
        self.check_access()
        return self._generate(mode, realm, list(sources), list(grants))

    def _summary_inputs(self, mode, sources, grants):
        used, fiction = self._inputs(mode, sources, grants)
        parts, facts = [], []
        shared = list(consent.releases(self, mode)) if mode == "reflection" else []
        for source in sources:
            if source.startswith("u_"):
                row = self._utterance(source)
                prefix = FICTION_PREFIX + " " if row["realm"] == "fiction" else ""
                parts.append(label_echoes(prefix + row["text"], shared))
                if row["speaker"] == "user":
                    facts.append(parts[-1])
            else:
                # Explicit memory sources are used for consolidation and rewrites.
                parts.append(label_echoes(labeled(self._item(source)), shared))
                facts.append(parts[-1])
        return parts, facts, used, fiction

    def _generate(self, mode, realm, sources, grants, *, replaces=None):
        self.require_installed(mode)
        _validate(mode, realm)
        if not sources:
            raise ValueError("Memory requires at least one source")
        snapshot = self._summary_inputs(mode, sources, grants)
        prompt = SummaryTranscript(snapshot[0], snapshot[1])
        waiting = f"Summary {replaces} ({mode}) is waiting to be rewritten and is not used"
        if len(prompt) > self.max_chars:
            if replaces is not None:
                self.notify(f"{waiting}. Its sources are too long: retire it and summarize a "
                            "smaller range.")
                return None
            raise ValueError("Select a smaller range of sources")
        if self.model is None:
            raise ValueError("Summary generation requires a model")
        try:
            text = filter_summary(self.model(prompt))
        except Exception:
            if replaces is None:
                raise
            self.notify(f"{waiting} until then.")
            return None
        # No transaction spans model execution. Compare each input separately
        # so even changes that preserve the joined prompt are detected.
        self.check_access()
        try:
            current = self._summary_inputs(mode, sources, grants)
            if replaces and self._item(replaces)["status"] != "stale":
                current = None
        except ValueError:
            current = None
        if current != snapshot:
            if replaces and self._item(replaces)["status"] == "stale":
                self.notify(f"{waiting}. The new text was discarded because a source or grant "
                            "changed.")
            else:
                self.notify("Summary discarded because a source or grant changed.")
            return None
        if not text:
            if replaces is not None:
                self.notify(f"{waiting} until then.")
            return EMPTY_SUMMARY
        return self.write_summary(mode, realm, text, sources, grants=grants, replaces=replaces)

    def _remaining(self, item):
        mode = item["mode"]
        sources, grants = [], []
        for source in json.loads(item["derived_from"]):
            if source.startswith("u_"):
                row = self._utterance(source)
                if row["mode"] == mode and self._usable_turn(row):
                    sources.append(source)
                continue
            row = self._item(source)
            if row["status"] != "active":
                continue
            if row["mode"] != mode:
                # A new grant must never silently replace the original approval.
                for grant_id in json.loads(item["used_grants"]):
                    grant = self.db.execute(
                        'SELECT * FROM "grant" WHERE id = ?', (grant_id,)
                    ).fetchone()
                    if consent.permits(row, mode, grant):
                        grants.append(grant_id)
                        break
                else:
                    continue
            sources.append(source)
        return sources, grants

    def _rewrite(self, item, name, sources, grants):
        # _generate says why when it stores nothing.
        new = self._generate(item["mode"], item["realm"], sources, grants, replaces=item["id"])
        if new:
            self.notify(f"{name} was rewritten as {new} from the sources that remain. "
                        "Text corrected by hand is not carried over.")

    def rewrite_stale(self):
        """Retry once per stale summary on startup and after invalidation."""
        self._rewriting = True
        try:
            self.check_access()
            items = self.db.execute(
                "SELECT * FROM memory WHERE status = 'stale' ORDER BY rowid"
            ).fetchall()
            for item in items:
                if item["mode"] not in self.db.installed_modes:
                    continue
                if self._item(item["id"])["status"] != "stale":
                    continue
                if item["kind"] == "user_note":
                    self.notify(f"Write a new user note by hand or retire {item['id']}.")
                    continue
                sources, grants = self._remaining(item)
                name = f"Summary {item['id']} ({item['mode']})"
                try:
                    if not sources:
                        self.retire(item["id"])
                        self.notify(f"{name} was retired: none of its sources can be used now.")
                    elif self.model is not None:
                        self._rewrite(item, name, sources, grants)
                except sqlite3.Error:
                    # The change that made it stale is already committed.
                    self.notify(f"{name} could not be rewritten. It is not used.")
                    if self.paused:
                        break
        finally:
            self._rewriting = False
