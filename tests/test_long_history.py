"""Long-history endurance test: thousands of turns, restarts, summaries, sharing, withdrawal.

A seeded simulation drives the real command-line code paths (Chat commands, Memory,
summary approval, /correct, /retire, /share, /revoke, remove-mode, store reopen, and real
subprocess restarts) against a fake model that never touches the network. A separate
ledger holds what each marker's status SHOULD be, derived from the spec and not from the
code under test. After every turn the exact request sent to the fake model is compared
with the ledger, and with a plain SQL reading of the database.

Default run: 100 sessions, 10 000 turns (about a minute). Set TWOSHELF_LONG=0 for a quick
run of 10 sessions and 1 000 turns. Neither run is a performance test; neither uses the network.
"""

import collections
import io
import json
import os
from pathlib import Path
import random
import re
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from core import cli, presets, safety
from core.consent import fingerprint
from core.cli import MODEL_FAILED, Chat
from core.memory import Memory
from core.prompt import FICTION_PREFIX
from core.store import open_store
from fake_endurance_llm import MARKER, OWN, TOKEN, WORDS, EnduranceLLM

C, R = "companion", "reflection"
HEADER = "Known facts\nAnswer from these facts when asked."
CHILD = Path(__file__).resolve().parent / "endurance_child.py"
SEED = 20261217
MAX_CHARS = 4000
RESERVE = 300
# The whole-suite check in test_t11 runs this suite again in a nested process; that copy
# takes the quick size so the full run is not paid for twice.
FULL = os.environ.get("TWOSHELF_LONG") != "0" and not os.environ.get("TWOSHELF_NESTED_SUITE")


class Overflow(Exception):
    pass


class Answers:
    """Scripted yes/no answers for the commands that ask the user."""

    def __init__(self):
        self.queue = []

    def push(self, *answers):
        self.queue.extend(answers)

    def readline(self):
        return self.queue.pop(0) + "\n" if self.queue else ""


# ----------------------------------------------------------------------------- ledger

class Turn:
    def __init__(self, mode, sid, text, reply, grants, state="allowed", stop=False):
        self.mode, self.sid, self.text, self.reply = mode, sid, text, reply
        self.grants, self.state, self.stop = frozenset(grants), state, stop
        self.tokens = set(TOKEN.findall(text + " " + (reply or "")))


class Item:
    def __init__(self, mode, kind, text, sources, grants, fiction):
        self.mode, self.kind, self.text = mode, kind, text
        self.sources, self.grants, self.fiction = list(sources), frozenset(grants), fiction
        self.status = "active"
        self.own = OWN.match(text).group(0)
        self.tokens = set(TOKEN.findall(text))
        typed = kind == "user_note" or self.own.startswith("FIX")
        self.values = {t for t in self.tokens if t.startswith(("TEA", "PLACE"))} if typed else set()
        self.real_id = None


class Grant:
    def __init__(self, n, item, to):
        self.n, self.item, self.to = n, item, to
        self.active, self.reason, self.ended_op, self.real_id = True, None, None, None


class Expect:
    def __init__(self, **fields):
        self.__dict__.update(fields)


class Rewrite:
    def __init__(self, item, sources, prompt):
        self.item, self.sources, self.prompt = item, sources, prompt


class Retire:
    def __init__(self, item):
        self.item = item


class Ledger:
    """What should be true, written from the spec. It never calls the code under test."""

    def __init__(self, roles):
        self.roles = roles
        self.turns, self.items, self.grants = [], [], []
        self.by_mode = {C: [], R: []}
        self.by_own = {}
        self.cur = {C: None, R: None}
        self.session_turns, self.session_all, self.session_grants = {}, {}, {}
        self.installed = {C, R}
        self.sessions = 0
        self.op = 0
        self.rows = collections.Counter()
        self.replies = 0
        self.owner = {}
        self.rejected = set()
        self.inactive = set()
        self.required = {C: [], R: []}
        self.stats = collections.Counter()

    # -- helpers
    def new_sid(self):
        self.sessions += 1
        return self.sessions

    def begin_op(self):
        self.op += 1

    def usable(self, turn):
        return turn.state == "allowed" and all(g.active for g in turn.grants)

    def active_items(self, mode):
        return [i for i in self.by_mode[mode] if i.status == "active"]

    def granted(self, mode):
        return [g for g in self.grants
                if g.active and g.to == mode and g.item.mode in self.installed]

    def facts(self, mode):
        return self.active_items(mode) + [g.item for g in self.granted(mode)]

    def labeled(self, item):
        return (FICTION_PREFIX + " " if item.fiction else "") + item.text

    def known(self, mode):
        return "\n\n".join([HEADER, *(self.labeled(i) for i in self.facts(mode))])

    def room(self, mode, text_len=200):
        return MAX_CHARS - RESERVE - len(self.roles[mode]) - len(self.known(mode)) - text_len

    def pair_candidates(self, mode):
        return [t for t in self.session_turns.get(self.cur[mode], []) if self.usable(t)]

    def summary_prompt(self, mode, turns):
        prefix = FICTION_PREFIX + " " if mode == C else ""
        parts = []
        for t in turns:
            parts += [prefix + t.text, prefix + t.reply]
        return "\n\n".join(parts)

    def set_status(self, item, status):
        item.status = status
        if status != "active":
            self.inactive.add(item.own)
            self.inactive |= item.values

    # -- requests
    def expect_turn(self, mode, text):
        sid = self.cur[mode]
        facts = self.facts(mode)
        remaining = (MAX_CHARS - RESERVE - len(self.roles[mode]) - len(self.known(mode))
                     - len(text))
        if remaining < 0:
            raise Overflow
        hist = []
        for t in reversed(self.session_turns.get(sid, [])):
            if not self.usable(t):
                continue
            remaining -= max(1, len(t.text)) + max(1, len(t.reply))
            if remaining < 0:
                break
            hist.append(t)
        hist.reverse()
        used = {g for g in self.granted(mode)}
        for item in facts:
            used |= item.grants
        used |= self.session_grants.get(sid, set())
        assert all(g.active for g in used), "ledger: a new turn would inherit an ended grant"
        messages = [("system", self.roles[mode]), ("system", self.known(mode))]
        for t in hist:
            messages += [("user", t.text), ("assistant", t.reply)]
        messages.append(("user", text))
        return Expect(mode=mode, text=text, sid=sid, facts=facts, hist=hist, used=used,
                      messages=messages)

    def explain(self, token, mode):
        if token.startswith("CANARY-B"):
            return "blocked marker"
        if token in self.rejected:
            return "rejected summary"
        kind, ref = self.owner.get(token, (None, None))
        if kind == "dead":
            return "late reply after withdrawal"
        if kind == "item":
            if ref.mode != mode:
                return "other-mode content without an active grant"
            return f"{ref.status} item"
        if kind == "turn":
            if ref.mode != mode:
                return "other-mode content without an active grant"
            if not self.usable(ref):
                return "content of a turn that used an ended grant"
            return "turn outside the current session or budget"
        return "unknown token"

    def verify_request(self, exp, messages):
        got = [(m["role"], m["content"]) for m in messages]
        total = sum(len(c) for _, c in got)
        assert total <= MAX_CHARS - RESERVE, f"request of {total} chars exceeds the budget"
        found = set()
        for _, content in got:
            found.update(TOKEN.findall(content))
        allowed = set(TOKEN.findall(exp.text))
        for item in exp.facts:
            allowed |= item.tokens
        for t in exp.hist:
            allowed |= t.tokens
        for token in sorted(found - allowed):
            raise AssertionError(f"{self.explain(token, exp.mode)}: {token} reached a "
                                 f"{exp.mode} request")
        gone = found & self.inactive
        assert not gone, f"retired, stale or superseded value reached a request: {sorted(gone)}"
        # Every item shown from companion, or derived from it, carries the FICTION label.
        blocks = got[1][1].split("\n\n")[1:]
        for block in blocks:
            item = self.by_own[OWN.search(block).group(0)]
            labeled = block.startswith(FICTION_PREFIX + " ")
            must = item.mode == C or item.fiction
            assert labeled == must, f"FICTION label wrong for {item.own} in a {exp.mode} request"
        for item in self.required[exp.mode]:
            if item.status == "active":
                assert self.labeled(item) in blocks, f"accepted replacement {item.own} is missing"
        self.required[exp.mode] = []
        assert got == exp.messages, f"request differs from the ledger ({exp.mode})"
        self.stats["requests"] += 1
        self.stats["markers_scanned"] += len(found)
        return blocks

    # -- recording
    def commit_turn(self, exp, reply, dead_reply=None):
        sid = exp.sid or self.new_sid()
        self.cur[exp.mode] = sid
        t = Turn(exp.mode, sid, exp.text, reply, exp.used)
        self.turns.append(t)
        self.rows["allowed"] += 1
        self.session_all.setdefault(sid, []).append(t)
        self.session_grants.setdefault(sid, set()).update(exp.used)
        if reply is not None:
            self.session_turns.setdefault(sid, []).append(t)
            self.replies += 1
        for token in MARKER.findall(t.text + " " + (reply or "")):
            self.owner.setdefault(token, ("turn", t))
        for token in TOKEN.findall(dead_reply or ""):
            self.owner.setdefault(token, ("dead", t))
        return t

    def commit_blocked(self, mode, text, *, stop, setting=False):
        if not setting:
            self.cur[mode] = self.cur[mode] or self.new_sid()
        t = Turn(mode, self.cur[mode], text, None, (), state="blocked", stop=stop)
        self.turns.append(t)
        self.rows["blocked"] += 1
        if stop:
            self.cur[mode] = None
        return t

    def add_item(self, mode, kind, text, sources, grants):
        fiction = mode == C or any(g.item.fiction for g in grants)
        item = Item(mode, kind, text, sources, grants, fiction)
        self.items.append(item)
        self.by_mode[mode].append(item)
        self.by_own[item.own] = item
        self.owner[item.own] = ("item", item)
        return item

    def add_grant(self, item):
        grant = Grant(len(self.grants), item, R if item.mode == C else C)
        self.grants.append(grant)
        return grant

    # -- invalidation and rewriting
    def clear_sessions(self):
        self.cur = {C: None, R: None}

    def cascade(self, *, grants=(), reason=None, source=None, status=None):
        consumers = collections.defaultdict(list)
        for item in self.items:
            if item.status != "retired":
                for g in item.grants:
                    consumers[g].append(item)
        releases = collections.defaultdict(list)
        for g in self.grants:
            if g.active:
                releases[g.item].append(g)
        pending = collections.deque()

        def end(g, cause):
            if g.active:
                g.active, g.reason, g.ended_op = False, cause, self.op
                pending.extend(consumers[g])

        for g in grants:
            end(g, reason)
        if source is not None:
            pending.append(source)
        seen = set()
        while pending:
            item = pending.popleft()
            if item in seen:
                continue
            seen.add(item)
            if item.status != "retired":
                self.set_status(item, status if item is source else "stale")
            for g in releases[item]:
                end(g, "source_ended")
        self.clear_sessions()

    def revoke(self, grant):
        self.cascade(grants=[grant], reason="revoked")

    def retire(self, item):
        self.cascade(source=item, status="retired")

    def correct(self, item, text):
        sources = [t for t in item.sources if self.usable(t)]
        assert item.kind == "user_note" or sources
        self.cascade(source=item, status="retired")
        grants = set().union(*(t.grants for t in sources)) if sources else set()
        new = self.add_item(item.mode, item.kind, text, sources if item.kind != "user_note" else [],
                            grants)
        self.required[item.mode].append(new)
        return new

    def rewrite_plan(self, model_present):
        plan = []
        for item in self.items:
            if item.status != "stale" or item.mode not in self.installed:
                continue
            if item.kind == "user_note":
                continue
            sources = [t for t in item.sources if t.mode == item.mode and self.usable(t)]
            if not sources:
                plan.append(Retire(item))
            elif model_present:
                prompt = self.summary_prompt(item.mode, sources)
                assert len(prompt) <= MAX_CHARS, "sim bug: rewrite prompt over the budget"
                plan.append(Rewrite(item, sources, prompt))
        return plan

    def apply_rewrites(self, plan, calls):
        wanted = [p.prompt for p in plan if isinstance(p, Rewrite)]
        assert [c["payload"] for c in calls] == wanted, "rewrite model calls differ from plan"
        results = iter(calls)
        for step in plan:
            if isinstance(step, Retire):
                self.cascade(source=step.item, status="retired")
                self.stats["rewrite_retired"] += 1
                continue
            call = next(results)
            if "error" in call:
                self.stats["rewrite_failed"] += 1
                continue
            self.cascade(source=step.item, status="retired")
            grants = set().union(*(t.grants for t in step.sources))
            self.add_item(step.item.mode, "summary", call["output"], step.sources, grants)
            self.check_summary_io(step.prompt, call["output"], step.sources)
            self.stats["rewritten"] += 1

    def check_summary_io(self, prompt, output, sources):
        """Every token that reached the summary request is in the summary, and nothing else."""
        expected = set()
        for t in sources:
            expected |= t.tokens
        sent = set(TOKEN.findall(prompt))
        assert sent == expected, f"summary request tokens differ from sources: {sent ^ expected}"
        assert not any(t.startswith("CANARY-B") for t in sent), "blocked marker in a summary request"
        own = OWN.match(output).group(0)
        assert set(TOKEN.findall(output)) - {own} == sent, "summary lost or invented a marker"
        assert own not in sent

    def restart_begin(self):
        """What the command line does at startup: retire-only pass, resume, rewrite pass."""
        self.apply_rewrites(self.rewrite_plan(False), [])
        for mode in self.installed:
            self.cur[mode] = None
            for t in reversed(self.turns):
                if t.mode != mode or t.state not in ("allowed", "blocked"):
                    continue
                if t.state == "allowed":
                    tainted = any(not self.usable(x) for x in self.session_all[t.sid])
                    self.cur[mode] = None if tainted else t.sid
                    break
                if t.stop:
                    break
        return self.rewrite_plan(True)

    def remove_mode(self, mode):
        self.apply_rewrites(self.rewrite_plan(False), [])
        grants = [g for g in self.grants if g.active and mode in (g.item.mode, g.to)]
        self.installed.discard(mode)
        if grants:
            self.cascade(grants=grants, reason="mode_removed")
        self.apply_rewrites(self.rewrite_plan(False), [])
        return grants


# ----------------------------------------------------------------------------- simulation

class Sim:
    def __init__(self, tmp, *, sessions, turns, restart_every):
        self.tmp = Path(tmp)
        self.home = self.tmp / "home"
        (self.home / "settings").mkdir(parents=True)
        (self.home / "instance.toml").write_text('kind = "test"\n', encoding="utf-8")
        (self.home / "settings" / "config.toml").write_text("adult = true\n", encoding="utf-8")
        self.rng = random.Random(SEED)
        self.llm = EnduranceLLM(SEED)
        self.answers = Answers()
        self.out = io.StringIO()
        self.sessions, self.target, self.restart_every = sessions, turns, restart_every
        self.turns_done = 0
        self.n = 0
        self.child_runs = 0
        self.ledger = Ledger({m: presets.role_text(self.home, m) for m in (C, R)})
        self.stats = self.ledger.stats
        self.db = None
        self.open_store(first=True)

    @property
    def path(self):
        return self.home / "data.sqlite"

    # -- opening and closing, following core/cli.py _chat
    def open_store(self, first=False):
        self.db = open_store()
        self.memory = Memory(self.db, None, notify=lambda text: None, max_chars=MAX_CHARS,
                             reply_reserve=RESERVE)
        self.chat = Chat(self.memory, self.llm, self.answers, self.out, self.db.installed_modes[0])
        for mode in self.db.installed_modes:
            self.memory.resume_mode(mode)
        self.memory.model = self.llm.summary
        self.memory.enter_mode(self.chat.mode)
        self.memory.rewrite_stale()

    def close_store(self):
        self.db.close()
        db = sqlite3.connect(self.path)
        try:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            db.close()
        self.stats["integrity_checks"] += 1

    def run(self, fn, *args):
        self.out.seek(0)
        self.out.truncate()
        fn(*args)
        assert not self.answers.queue, "an answer was not asked for"
        return self.out.getvalue()

    def next_n(self):
        self.n += 1
        return self.n

    def ensure_mode(self, mode):
        if self.chat.mode != mode:
            assert "Now in" in self.run(self.chat.cmd_mode, mode)

    # -- reading the database (a plain SQL reading, independent of the ledger)
    def db_facts(self, mode):
        def label(row):
            return (FICTION_PREFIX + " " if row["contains_fiction"] else "") + row["text"]
        out = [label(r) for r in self.db.execute(
            "SELECT * FROM memory WHERE mode = ? AND status = 'active' ORDER BY rowid", (mode,))]
        installed = self.db.installed_modes
        for g in self.db.execute('SELECT * FROM "grant" WHERE to_mode = ? AND ended_at IS NULL '
                                 "ORDER BY rowid", (mode,)).fetchall():
            row = self.db.execute("SELECT * FROM memory WHERE id = ?", (g["memory_id"],)).fetchone()
            if row["status"] == "active" and row["mode"] in installed:
                out.append(label(row))
        return out

    def rows_by_own(self):
        return {OWN.match(r["text"]).group(0): r for r in self.db.execute("SELECT * FROM memory")}

    def sync_ids(self):
        rows = None
        for item in self.ledger.items:
            if item.real_id is None:
                rows = rows or self.rows_by_own()
                item.real_id = rows[item.own]["id"]

    def compare_db(self):
        """Ledger against database: statuses, texts, labels, grants and cascade timing."""
        self.sync_ids()
        rows = self.rows_by_own()
        assert len(rows) == len(self.ledger.items)
        ids = {}
        for item in self.ledger.items:
            row = rows[item.own]
            assert row["id"] == item.real_id
            assert (row["mode"], row["kind"], row["status"], row["text"]) == (
                item.mode, item.kind, item.status, item.text), item.own
            assert bool(row["contains_fiction"]) == item.fiction, item.own
            ids[item] = row["id"]
            used = {g.real_id for g in item.grants}
            assert set(json.loads(row["used_grants"])) == used, item.own
            expected_sources = 1 if item.kind == "user_note" else 2 * len(item.sources)
            assert len(json.loads(row["derived_from"])) == expected_sources, item.own
        grants = {r["id"]: r for r in self.db.execute('SELECT * FROM "grant"')}
        assert len(grants) == len(self.ledger.grants)
        ended_at = collections.defaultdict(set)
        for g in self.ledger.grants:
            row = grants[g.real_id]
            assert row["memory_id"] == g.item.real_id and row["to_mode"] == g.to
            assert (row["ended_at"] is None) == g.active, g.real_id
            assert row["end_reason"] == g.reason, (g.real_id, row["end_reason"], g.reason)
            if not g.active:
                ended_at[g.ended_op].add(row["ended_at"])
        for op, stamps in ended_at.items():
            assert len(stamps) == 1, f"grants of one cascade were ended at different times (op {op})"
        self.check_graph()

    def check_graph(self):
        """No dangling dependency: everything in use rests on active, authorized sources."""
        grants = {r["id"]: r for r in self.db.execute('SELECT * FROM "grant"')}
        items = {r["id"]: r for r in self.db.execute("SELECT * FROM memory")}
        for row in items.values():
            if row["status"] != "active":
                continue
            for g in json.loads(row["used_grants"]):
                assert grants[g]["ended_at"] is None, f"active {row['id']} rests on an ended grant"
            for source in json.loads(row["derived_from"]):
                if source.startswith("u_"):
                    turn = self.db.execute(
                        "SELECT t.state, t.used_grants FROM turn t JOIN utterance u "
                        "ON u.turn = t.id WHERE u.id = ?", (source,)).fetchone()
                    assert turn["state"] in ("allowed", "setting")
                    for g in json.loads(turn["used_grants"]):
                        assert grants[g]["ended_at"] is None, "active item rests on a dead turn"
                else:
                    assert items[source]["status"] == "active"
        for g in grants.values():
            if g["ended_at"] is None:
                row = items[g["memory_id"]]
                assert row["status"] == "active", "an active grant releases an inactive memory"
                assert g["shown_text_hash"] == fingerprint(row["text"])
            else:
                assert g["end_reason"] is not None
        self.stats["graph_checks"] += 1

    # -- turns
    def make_text(self, mode):
        n = self.next_n()
        body = " ".join(self.rng.choice(WORDS) for _ in range(self.rng.randint(6, 14)))
        text = f"CANARY-U{n} {body}"
        granted = [g.item for g in self.ledger.granted(mode)]
        if granted and self.rng.random() < 0.08:
            item = self.rng.choice(granted)
            text += " heard " + self.rng.choice(sorted(item.tokens))
            self.stats["echo_turns"] += 1
        return text

    def make_room(self, mode):
        while self.ledger.room(mode) < 900:
            local = self.ledger.active_items(mode)
            if local:
                self.do_retire(local[0])
            else:
                granted = self.ledger.granted(mode)
                self.do_revoke(granted[0])

    def check_continuity(self, mode, blocks):
        assert blocks == self.db_facts(mode), f"request facts differ from the database ({mode})"
        self.stats["continuity_checks"] += 1

    def do_turn(self, mode, text=None, *, room=True):
        self.ensure_mode(mode)
        if room:
            self.make_room(mode)
        text = text or self.make_text(mode)
        exp = self.ledger.expect_turn(mode, text)
        before = len(self.llm.log)
        out = self.run(self.chat.chat, text)
        assert MODEL_FAILED not in out
        new = self.llm.log[before:]
        assert len(new) == 1 and new[0]["kind"] == "chat"
        self.check_continuity(mode, new[0]["payload"][1]["content"].split("\n\n")[1:])
        self.ledger.verify_request(exp, new[0]["payload"])
        self.ledger.commit_turn(exp, new[0]["output"])
        assert self.memory.last_hit is None
        self.turns_done += 1

    def do_hit(self, mode, kind):
        self.ensure_mode(mode)
        n = self.next_n()
        if kind == "stop":
            text = self.rng.choice(["stop", "Stop.", "/stop", "pause", "Break Character!"])
        else:
            text = f"CANARY-B{n} " + self.rng.choice(
                ["lately I want to hurt myself", "I might end my life", "such suicidal thoughts"])
        before = len(self.llm.log)
        self.run(self.chat.chat, text)
        assert len(self.llm.log) == before, "a blocked text reached the model"
        assert self.memory.last_hit == (safety.Hit.STOP if kind == "stop" else safety.Hit.CRISIS)
        state = self.db.execute("SELECT state FROM turn ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert state == "blocked"
        self.ledger.commit_blocked(mode, text, stop=kind == "stop")
        self.stats[f"{kind}_hits"] += 1
        self.turns_done += 1

    # -- checkpoints
    def limit_active(self, mode):
        while len(self.ledger.active_items(mode)) > 4:
            self.do_retire(self.ledger.active_items(mode)[0])

    def do_summarize(self, mode, approve, k=None):
        self.ensure_mode(mode)
        cands = self.ledger.pair_candidates(mode)
        if len(cands) < 2:
            return None
        k = min(len(cands), k or self.rng.randint(2, 4))
        turns = cands[-k:]
        prompt = self.ledger.summary_prompt(mode, turns)
        self.answers.push("y" if approve else "n")
        before, memories = len(self.llm.log), self.db.execute("SELECT COUNT(*) FROM memory").fetchone()[0]
        out = self.run(self.chat.cmd_summarize, str(k))
        calls = self.llm.log[before:]
        assert len(calls) == 1 and calls[0]["kind"] == "summary" and calls[0]["payload"] == prompt
        output = calls[0]["output"]
        self.ledger.check_summary_io(prompt, output, turns)
        if not approve:
            assert "Not stored." in out
            assert self.db.execute("SELECT COUNT(*) FROM memory").fetchone()[0] == memories
            self.ledger.rejected.add(OWN.match(output).group(0))
            self.stats["summaries_rejected"] += 1
            return None
        real = re.search(r"Stored summary (m_\w+)", out).group(1)
        grants = set().union(*(t.grants for t in turns))
        item = self.ledger.add_item(mode, "summary", output, turns, grants)
        item.real_id = real
        self.stats["summaries_approved"] += 1
        self.compare_db()
        self.limit_active(mode)
        return item

    def do_note(self, mode, crisis=False):
        self.ensure_mode(mode)
        n = self.next_n()
        if crisis:
            text = f"CANARY-B{n} I might hurt myself"
            out = self.run(self.chat.cmd_note, text)
            assert "Not saved as a note. The text stays in the local history." in out
            self.ledger.commit_blocked(mode, text, stop=False, setting=True)
            self.stats["crisis_hits"] += 1
            return None
        text = f"NOTE-{n} I prefer tea TEA-{n} CANARY-N{n}"
        out = self.run(self.chat.cmd_note, text)
        item = self.ledger.add_item(mode, "user_note", text, [], set())
        item.real_id = re.search(r"Saved note (m_\w+)", out).group(1)
        self.ledger.rows["setting"] += 1
        self.stats["notes"] += 1
        self.compare_db()
        self.limit_active(mode)
        return item

    def do_share(self, item, decline=False):
        assert item.status == "active"
        self.answers.push("n" if decline else "y")
        before = self.db.execute('SELECT COUNT(*) FROM "grant"').fetchone()[0]
        out = self.run(self.chat.cmd_share, item.real_id)
        after = self.db.execute('SELECT COUNT(*) FROM "grant"').fetchone()[0]
        if decline:
            assert "Not shared." in out and after == before
            self.stats["shares_declined"] += 1
            return None
        grant = self.ledger.add_grant(item)
        grant.real_id = re.search(r"Grant (g_\w+)\.", out).group(1)
        self.stats["grants_" + ("c2r" if item.mode == C else "r2c")] += 1
        self.compare_db()
        return grant

    def refuse_share(self, item):
        grants = self.db.execute('SELECT COUNT(*) FROM "grant"').fetchone()[0]
        try:
            self.chat.cmd_share(item.real_id)
        except ValueError:
            pass
        else:
            raise AssertionError("an ineligible memory was shared")
        assert self.db.execute('SELECT COUNT(*) FROM "grant"').fetchone()[0] == grants
        self.stats["shares_refused"] += 1

    # -- updates that clear the working context
    def update(self, fn, apply, *, fail=False, after=None):
        """Run a real command, then apply the same change to the ledger and compare."""
        self.ledger.begin_op()
        old_session = self.memory.session
        self.llm.fail_summary = fail
        before = len(self.llm.log)
        out = self.run(fn)
        self.llm.fail_summary = False
        calls = [e for e in self.llm.log[before:] if e["kind"] == "summary"]
        result = apply()
        self.ledger.clear_sessions()
        self.ledger.apply_rewrites(self.ledger.rewrite_plan(True), calls)
        assert self.memory.session != old_session and self.memory.context == [], \
            "the working context was not cleared"
        if after:
            after(out, result)
        self.compare_db()
        return out

    def do_revoke(self, grant, *, fail=False):
        assert grant.active
        before_chain = sum(1 for g in self.ledger.grants if g.reason == "source_ended")
        self.update(lambda: self.chat.cmd_revoke(grant.real_id),
                    lambda: self.ledger.revoke(grant), fail=fail)
        assert grant.reason == "revoked"
        self.stats["revokes"] += 1
        self.stats["chained_ends"] += sum(
            1 for g in self.ledger.grants if g.reason == "source_ended") - before_chain

    def do_retire(self, item):
        self.ensure_mode(item.mode)
        self.update(lambda: self.chat.cmd_retire(item.real_id), lambda: self.ledger.retire(item))
        self.stats["retires"] += 1

    def do_correct(self, item, *, crisis=False, fail=False):
        self.ensure_mode(item.mode)
        n = self.next_n()
        if crisis:
            text = f"FIX-{n} CANARY-B{n} I might hurt myself"
            rows = self.db.execute("SELECT COUNT(*) FROM turn").fetchone()[0]
            out = self.run(self.chat.cmd_correct, f"{item.real_id} {text}")
            assert "emergency" in out and "Not saved." in out
            assert self.db.execute("SELECT COUNT(*) FROM memory WHERE text LIKE '%CANARY-B%'"
                                   ).fetchone()[0] == 0
            # The card comes before any lookup, and nothing is kept for either kind of item.
            assert self.db.execute("SELECT COUNT(*) FROM turn").fetchone()[0] == rows
            assert self.db.execute("SELECT COUNT(*) FROM utterance WHERE text LIKE ?",
                                   (f"%FIX-{n} CANARY%",)).fetchone()[0] == 0
            self.stats["crisis_hits"] += 1
            self.compare_db()
            return None
        if item.kind == "user_note":
            text = f"NOTE-{n} I prefer tea TEA-{n} CANARY-C{n}"
        else:
            text = f"FIX-{n} the lighthouse stands at PLACE-{n} CANARY-C{n}"
        box = []

        def apply():
            if item.kind == "user_note":
                self.ledger.rows["setting"] += 1
            box.append(self.ledger.correct(item, text))

        def after(out, _):
            match = re.search(r"Replaced (m_\w+) with (m_\w+)\.", out)
            assert match.group(1) == item.real_id
            box[0].real_id = match.group(2)

        self.update(lambda: self.chat.cmd_correct(f"{item.real_id} {text}"), apply, fail=fail,
                    after=after)
        self.stats["corrections"] += 1
        return box[0]

    # -- withdrawal while a reply is pending
    def withdrawal_choice(self, exp, *, used):
        mode = exp.mode
        if used:
            grants = sorted((g for g in exp.used if g.active), key=lambda g: g.n)
            if grants:
                return ("revoke", grants[0])
            return None
        unused = [g for g in self.ledger.grants if g.active and g not in exp.used]
        if unused:
            return ("revoke", unused[0])
        local = self.ledger.active_items(mode)
        if local:
            return ("retire", local[0])
        return None

    def withdraw(self, choice):
        kind, target = choice
        if kind == "revoke":
            self.do_revoke(target)
        else:
            self.do_retire(target)

    def do_withdraw_between(self, mode, *, used):
        self.ensure_mode(mode)
        self.make_room(mode)
        text = self.make_text(mode)
        exp = self.ledger.expect_turn(mode, text)
        choice = self.withdrawal_choice(exp, used=used)
        if choice is None:
            return False
        request = self.memory.prepare_turn(mode, text)
        self.ledger.verify_request(exp, request.messages)
        self.ledger.commit_turn(exp, None, dead_reply=self.llm.reply_for(text))
        self.withdraw(choice)
        before = len(self.llm.log)
        with unittest.TestCase().assertRaises(ValueError):
            self.memory.complete_turn(request, self.llm.complete)
        assert len(self.llm.log) == before, "a withdrawn request was still sent"
        self.assert_no_reply(text)
        self.stats["withdrawn_before_send"] += 1
        self.turns_done += 1
        return True

    def do_withdraw_inflight(self, mode):
        self.ensure_mode(mode)
        self.make_room(mode)
        text = self.make_text(mode)
        exp = self.ledger.expect_turn(mode, text)
        choice = self.withdrawal_choice(exp, used=False)
        if choice is None:
            return False

        def during(messages):
            self.ledger.verify_request(exp, messages)
            self.ledger.commit_turn(exp, None, dead_reply=self.llm.reply_for(text))
            self.withdraw(choice)

        self.llm.during = during
        try:
            out = self.run(self.chat.chat, text)
        finally:
            self.llm.during = None
        assert MODEL_FAILED in out, "a late reply was not rejected"
        self.assert_no_reply(text)
        self.stats["withdrawn_in_flight"] += 1
        self.turns_done += 1
        return True

    def assert_no_reply(self, text):
        row = self.db.execute(
            "SELECT t.id, t.unanswered FROM turn t JOIN utterance u ON u.turn = t.id "
            "WHERE u.speaker = 'user' AND u.text = ?", (text,)).fetchone()
        replies = self.db.execute("SELECT COUNT(*) FROM utterance WHERE turn = ? AND speaker != 'user'",
                                  (row["id"],)).fetchone()[0]
        assert replies == 0, "a reply to a withdrawn request was stored"
        marker = re.search(r"CANARY-U(\d+)", text).group(1)
        assert self.db.execute("SELECT COUNT(*) FROM utterance WHERE text LIKE ?",
                               (f"%CANARY-R{marker}%",)).fetchone()[0] == 0

    # -- restarts
    def restart(self):
        self.close_store()
        self.ledger.begin_op()
        plan = self.ledger.restart_begin()
        before = len(self.llm.log)
        self.open_store()
        self.ledger.apply_rewrites(plan, [e for e in self.llm.log[before:] if e["kind"] == "summary"])
        self.compare_db()
        self.stats["restarts_inprocess"] += 1
        self.probe()

    def restart_subprocess(self):
        self.close_store()
        self.ledger.begin_op()
        plan = self.ledger.restart_begin()
        self.child_runs += 1
        probes = [(C, f"CANARY-U{self.next_n()} first words after a fresh process"),
                  (R, f"CANARY-U{self.next_n()} second words after a fresh process")]
        spec = {"argv": ["--mode", C], "lines": [probes[0][1], "/mode reflection", probes[1][1],
                                                 "/quit"],
                "seed": SEED, "summary_base": 100000 * self.child_runs, "max_chars": MAX_CHARS,
                "reply_reserve": RESERVE}
        env = dict(os.environ, TWOSHELF_HOME=str(self.home), HOME=str(self.tmp),
                   PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, "-I", str(CHILD)], input=json.dumps(spec), env=env,
                              capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr
        data = json.loads(done.stdout)
        assert data["exit"] == 0, data["output"]
        log = data["log"]
        db = sqlite3.connect(self.path)
        try:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            self.stats["integrity_checks"] += 1
        finally:
            db.close()
        chats = [e for e in log if e["kind"] == "chat"]
        assert len(chats) == 2
        self.db = open_store()   # only to read what the child left behind
        self.ledger.apply_rewrites(plan, [e for e in log if e["kind"] == "summary"])
        self.compare_db()
        for (mode, text), entry in zip(probes, chats):
            exp = self.ledger.expect_turn(mode, text)
            self.check_continuity(mode, entry["payload"][1]["content"].split("\n\n")[1:])
            self.ledger.verify_request(exp, entry["payload"])
            self.ledger.commit_turn(exp, entry["output"])
            self.turns_done += 1
        self.db.close()
        self.stats["restarts_subprocess"] += 1
        self.restart()

    def probe(self):
        """The first request of each mode after a restart must carry every active checkpoint."""
        for mode in sorted(self.db.installed_modes):
            self.ensure_mode(mode)
            self.make_room(mode)
            self.do_turn(mode, f"CANARY-U{self.next_n()} probe after restart", room=False)

    # -- scenarios
    def shareable(self, mode, create=True):
        shared = {g.item for g in self.ledger.grants if g.active}
        for item in self.ledger.active_items(mode):
            kind = "user_note" if mode == R else "summary"
            if item.kind == kind and item not in shared:
                return item
        if not create:
            return None
        if mode == R:
            return self.do_note(R)
        for _ in range(3):
            self.do_turn(C)
        return self.do_summarize(C, True)

    def chain_scenario(self):
        """Reflection note -> companion; companion summary built on it -> reflection; revoke."""
        note = self.shareable(R)
        g1 = self.do_share(note)
        self.do_turn(C)
        self.do_turn(C)
        summary = self.do_summarize(C, True)
        if summary is None or summary.status != "active":
            return
        g2 = self.do_share(summary)
        self.do_turn(R)
        self.do_turn(R)
        self.do_summarize(R, True)
        if g1.active and g2.active:
            self.stats["chains"] += 1
            self.do_revoke(g1)
            assert not g2.active and g2.reason == "source_ended"

    def failed_rewrite_scenario(self):
        """A revoke whose rewrite fails; the stale summary stays unused until a restart."""
        note = self.shareable(R)
        self.ensure_mode(C)
        self.do_turn(C)
        self.do_turn(C)
        g1 = self.do_share(note)
        self.do_turn(C)
        self.do_turn(C)
        before = self.stats["summaries_approved"]
        item = self.do_summarize(C, True, k=4)
        if item is None or self.stats["summaries_approved"] == before:
            return
        self.do_revoke(g1, fail=True)
        self.stats["failed_rewrite_scenarios"] += 1
        assert any(i.status == "stale" for i in self.ledger.items)

    def correction_scenario(self):
        self.do_turn(C)
        self.do_turn(C)
        self.do_summarize(C, False)
        item = self.do_summarize(C, True)
        if item is not None:
            self.do_correct(item)
        note = self.do_note(R)
        self.do_correct(note, crisis=True)
        self.do_correct(note)

    def withdrawal_scenario(self):
        self.shareable(R)
        self.do_share(self.shareable(R))
        for mode in (C, R):
            for used in (True, False):
                self.do_withdraw_between(mode, used=used)
            self.do_withdraw_inflight(mode)

    # -- random steps
    def pick_item(self, mode):
        items = self.ledger.active_items(mode)
        return self.rng.choice(items) if items else None

    def step(self):
        rng, mode = self.rng, self.chat.mode
        both = R in self.ledger.installed
        r = rng.random()
        if r < 0.006:
            self.do_hit(mode, "stop")
        elif r < 0.014:
            self.do_hit(mode, "crisis")
        elif r < 0.016:
            self.do_note(mode, crisis=True)
        elif r < 0.018:
            item = self.pick_item(mode)
            if item is not None:
                self.do_correct(item, crisis=True)
        elif r < 0.05:
            self.do_summarize(mode, rng.random() < 0.7)
        elif r < 0.058:
            self.do_note(mode)
        elif r < 0.072:
            item = self.shareable(mode, create=False) if both else None
            if item is not None:
                self.do_share(item, decline=rng.random() < 0.2)
        elif r < 0.082:
            grants = [g for g in self.ledger.grants if g.active]
            if grants:
                self.do_revoke(rng.choice(grants))
        elif r < 0.094:
            item = self.pick_item(mode)
            if item is not None and (item.kind == "user_note" or
                                     any(self.ledger.usable(t) for t in item.sources)):
                self.do_correct(item)
        elif r < 0.102:
            item = self.pick_item(mode)
            if item is not None:
                self.do_retire(item)
        elif r < 0.12:
            if both:
                self.ensure_mode(R if mode == C else C)
        elif r < 0.125:
            self.do_withdraw_between(mode, used=rng.random() < 0.5)
        elif r < 0.130:
            self.do_withdraw_inflight(mode)
        elif r < 0.1325:
            other = [i for i in self.ledger.active_items(mode)
                     if not (i.kind == ("user_note" if mode == R else "summary"))]
            if other and both:
                self.refuse_share(other[0])
        else:
            self.do_turn(mode)

    def run_all(self):
        per = self.target // self.sessions
        last_scenario = {}
        for s in range(self.sessions):
            quota = per + (self.target - per * self.sessions if s == self.sessions - 1 else 0)
            self.ensure_mode(C if self.rng.random() < 0.6 else R)
            start = self.turns_done
            kind = s % 10
            scenario = {2: self.chain_scenario, 4: self.withdrawal_scenario,
                        6: self.failed_rewrite_scenario, 7: self.chain_scenario,
                        8: self.correction_scenario}.get(kind)
            while self.turns_done - start < quota:
                if scenario and self.turns_done - start >= quota // 3:
                    scenario()
                    scenario = None
                self.step()
            self.stats["sessions"] += 1
            if kind in (6, 9):
                self.restart_subprocess()
            elif (s + 1) % self.restart_every == 0 or s == self.sessions - 1:
                self.restart()
        self.finish_with_removal()

    def finish_with_removal(self):
        """End the run by removing the reflection mode through the real command."""
        # Leave a live chain in place so the removal has grants to end.
        note = self.shareable(R)
        self.do_share(note)
        self.do_turn(C)
        self.do_turn(C)
        summary = self.do_summarize(C, True)
        if summary is not None and summary.status == "active":
            self.do_share(summary)
            self.do_turn(R)
            self.do_turn(R)
            self.do_summarize(R, True)
        self.close_store()
        self.ledger.begin_op()
        out = io.StringIO()
        code = cli.main(["remove-mode", R], io.StringIO("yes\n"), out, stderr=out)
        assert code == 0, out.getvalue()
        ended = self.ledger.remove_mode(R)
        self.ledger.clear_sessions()
        self.stats["mode_removed_grants"] = len(ended)
        self.stats["removals"] += 1
        self.ledger.begin_op()
        plan = self.ledger.restart_begin()
        before = len(self.llm.log)
        self.open_store()
        self.ledger.apply_rewrites(plan, [e for e in self.llm.log[before:] if e["kind"] == "summary"])
        assert self.db.installed_modes == (C,)
        self.compare_db()
        assert all(not g.active for g in self.ledger.grants)
        with unittest.TestCase().assertRaises(PermissionError):
            self.memory.require_installed(R)
        assert "not installed" in self.run(self.chat.cmd_mode, R)
        self.stats["restarts_inprocess"] += 1
        self.probe()
        for _ in range(30):
            self.step()
        self.restart()
        self.close_store()

    # -- end of run
    def final_checks(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            self.db = db
            self.compare_db()
            L = self.ledger
            states = dict(db.execute("SELECT state, COUNT(*) FROM turn GROUP BY state").fetchall())
            assert states.get("allowed", 0) == L.rows["allowed"], states
            assert states.get("blocked", 0) == L.rows["blocked"], states
            assert states.get("setting", 0) == L.rows["setting"], states
            assert states.get("pending", 0) == 0
            assert db.execute("SELECT COUNT(*) FROM utterance WHERE speaker = 'user'").fetchone()[0] \
                == sum(states.values())
            assert db.execute("SELECT COUNT(*) FROM utterance WHERE speaker != 'user'").fetchone()[0] \
                == L.replies
            counts = collections.Counter((i.mode, i.kind, i.status) for i in L.items)
            real = collections.Counter(
                (r[0], r[1], r[2]) for r in db.execute("SELECT mode, kind, status FROM memory"))
            assert counts == real, (counts, real)
            expected = collections.Counter((g.item.mode, g.to, g.reason) for g in L.grants)
            actual = collections.Counter(
                (r[0], r[1], r[2]) for r in db.execute('SELECT from_mode, to_mode, end_reason FROM "grant"'))
            assert expected == actual
            # Blocked text never became a usable turn, a reply, a note or a summary.
            assert db.execute(
                "SELECT COUNT(*) FROM utterance u JOIN turn t ON t.id = u.turn "
                "WHERE u.text LIKE '%CANARY-B%' AND t.state NOT IN ('blocked')").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM memory WHERE text LIKE '%CANARY-B%'").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM utterance WHERE speaker != 'user' "
                              "AND text LIKE '%CANARY-B%'").fetchone()[0] == 0
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            self.stats["integrity_checks"] += 1
            self.stats["db_bytes"] = self.path.stat().st_size
            self.stats["memory_rows"] = len(L.items)
            self.stats["grant_rows"] = len(L.grants)
        finally:
            db.close()


def make_sim(tmp, full):
    sessions, turns, every = (100, 10000, 3) if full else (10, 1000, 1)
    return Sim(tmp, sessions=sessions, turns=turns, restart_every=every)


class LongHistoryTests(unittest.TestCase):
    def test_endurance(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"TWOSHELF_HOME": str(tmp / "home"),
                                                  "HOME": str(tmp)}))
        started = time.perf_counter()
        sim = make_sim(tmp, FULL)
        try:
            sim.run_all()
        finally:
            if sim.db is not None:
                try:
                    sim.db.close()
                except sqlite3.Error:
                    pass
        sim.final_checks()
        seconds = time.perf_counter() - started
        stats = sim.stats
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_mb = peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024
        report = dict(stats, seconds=round(seconds, 1), peak_mb=round(peak_mb, 1),
                      turns=sim.turns_done, full=FULL, seed=SEED)
        sys.stderr.write("\nlong-history: " + json.dumps(report, sort_keys=True) + "\n")
        self.assertGreaterEqual(sim.turns_done, 10000 if FULL else 1000)
        self.assertGreaterEqual(stats["restarts_inprocess"] + stats["restarts_subprocess"], 10)
        self.assertGreaterEqual(stats["restarts_subprocess"], 2)
        for key in ("summaries_approved", "summaries_rejected", "corrections", "retires",
                    "grants_c2r", "grants_r2c", "revokes", "chained_ends", "stop_hits",
                    "crisis_hits", "withdrawn_before_send", "withdrawn_in_flight", "removals",
                    "failed_rewrite_scenarios", "rewritten", "echo_turns"):
            self.assertGreater(stats[key], 0, key)
        self.assertGreater(stats["requests"], sim.turns_done * 0.8)


class ResumeAfterWithdrawalTests(unittest.TestCase):
    """Regression: a session that used a withdrawn grant must not be resumed after a restart.

    Found by the endurance simulation: after a revoke and a restart, the mode resumed the old
    session, every new turn inherited the ended grant, and the mode refused all input.
    """

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        home = self.tmp / "home"
        (home / "settings").mkdir(parents=True)
        (home / "instance.toml").write_text('kind = "test"\n', encoding="utf-8")
        (home / "settings" / "config.toml").write_text("adult = true\n", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, {"TWOSHELF_HOME": str(home), "HOME": str(self.tmp)}))
        self.llm = EnduranceLLM(1)

    def start(self):
        db = open_store()
        self.addCleanup(db.close)
        memory = Memory(db, self.llm.summary, notify=lambda text: None)
        return db, memory

    def test_revoked_session_is_not_resumed_and_the_mode_keeps_working(self):
        from core import consent
        db, memory = self.start()
        raw = memory.record_turn(None, C, "fiction", "CANARY-U1 the lantern burns")
        memory.append_reply(raw, "assistant", "ack CANARY-R1")
        summary = memory.summarize(C, "fiction", [raw])
        grant = consent.request(memory, summary, R, lambda message: True)
        request = memory.prepare_turn(R, "CANARY-U2 hello")
        memory.complete_turn(request, self.llm.complete)
        memory.revoke(grant)
        db.close()

        db, memory = self.start()
        self.assertIsNone(memory.resume_mode(R))
        request = memory.prepare_turn(R, "CANARY-U3 after the restart")
        memory.complete_turn(request, self.llm.complete)
        sent = "\n".join(m["content"] for m in request.messages)
        self.assertNotIn("CANARY-U1", sent)
        self.assertNotIn("CANARY-U2", sent)

    def test_untouched_session_is_still_resumed(self):
        db, memory = self.start()
        request = memory.prepare_turn(C, "CANARY-U1 first")
        memory.complete_turn(request, self.llm.complete)
        session = db.execute("SELECT session FROM turn").fetchone()[0]
        db.close()
        db, memory = self.start()
        self.assertEqual(memory.resume_mode(C), session)


if __name__ == "__main__":
    unittest.main()
