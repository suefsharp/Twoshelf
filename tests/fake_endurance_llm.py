"""Deterministic, bounded, offline fake model for the long-history endurance test.

Unlike tests/fake_llm.py (which echoes its input so a test can inspect an exact request),
this fake keeps its answers short and builds summaries only from the request it received:
every token (marker) that reaches a summary request shows up in the summary, and nothing
else does. It keeps a log of every call so a test can compare the log with what it expects.
"""

import random
import re
import zlib

# Markers carried by test texts, and the tokens that identify a stored item.
MARKER = re.compile(r"CANARY-[A-Z]\d+")
TOKEN = re.compile(r"CANARY-[A-Z]\d+|(?:SUM|NOTE|FIX|TEA|PLACE)-\d+")
OWN = re.compile(r"(?:SUM|NOTE|FIX)-\d+")

WORDS = ("lantern", "harbor", "violet", "kettle", "orchard", "ferry", "whistle", "mossy",
         "copper", "drift", "bridge", "meadow", "puzzle", "ember", "willow", "compass",
         "thistle", "quiet", "marble", "garden")


class EnduranceLLM:
    """Seeded fake. Replies and summaries are pure functions of the request (plus a counter)."""

    def __init__(self, seed=0, *, summary_base=0, reply_cap=120, summary_cap=1500):
        self.seed = seed
        self.summary_base = summary_base
        self.reply_cap = reply_cap
        self.summary_cap = summary_cap
        self.summaries = 0
        self.fail_summary = False
        self.during = None  # called with the request messages inside a chat call
        self.log = []

    def reply_for(self, user_text):
        rng = random.Random(zlib.crc32(f"{self.seed}:{user_text}".encode()))
        words = " ".join(rng.choice(WORDS) for _ in range(rng.randint(3, 8)))
        match = re.search(r"CANARY-U(\d+)", user_text)
        head = f"ack CANARY-R{match.group(1)} " if match else "ack "
        text = head + words
        assert len(text) <= self.reply_cap, "reply would exceed its cap"
        return text

    def complete(self, messages, temperature=None):
        messages = [dict(m) for m in messages]
        reply = self.reply_for(messages[-1]["content"])
        self.log.append({"kind": "chat", "payload": messages, "output": reply})
        if self.during is not None:
            self.during(messages)
        return reply

    def summary_text(self, prompt):
        seen = []
        for token in TOKEN.findall(prompt):
            if token not in seen:
                seen.append(token)
        self.summaries += 1
        text = f"SUM-{self.summary_base + self.summaries}\n" + "\n".join("- " + t for t in seen)
        assert len(text) <= self.summary_cap, "summary would exceed its cap"
        return text

    def summary(self, prompt):
        if self.fail_summary:
            self.log.append({"kind": "summary", "payload": prompt, "error": "simulated failure"})
            raise RuntimeError("Simulated model failure")
        text = self.summary_text(prompt)
        self.log.append({"kind": "summary", "payload": prompt, "output": text})
        return text

    __call__ = summary
