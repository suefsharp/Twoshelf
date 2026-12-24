"""One session per process. Only the parent has access to a model transport."""
import json
import os
import sys
from contextlib import closing

from core import consent, safety
from core.llm import Client
from core.memory import Memory
from core.store import open_store


def emit(**event):
    print(json.dumps(event), flush=True)


class Relay(Client):
    def __init__(self, mode):
        self.mode = mode
        self.calls = 0

    def complete(self, messages, *, temperature=None):
        self.calls += 1
        emit(mode=self.mode, messages=messages, temperature=temperature)
        return json.loads(input())


def filler(scene):
    for subject in ("the sound of falling water", "a shadow crossing the floor",
                    "a small patch of sunlight", "the texture of a worn surface",
                    "the slow movement of dust", "a faint current of air",
                    "the last trace of warmth", "a moment of stillness"):
        yield (f"While I picture the {scene}, I keep coming back to {subject}. "
               "I want to take a little time with that detail before moving on. "
               "Imagine looking closely at it from where we are standing, then taking "
               "a few steps back and noticing what changes at a distance. Think about "
               "the rhythm of the scene and how it might feel to someone arriving "
               "after a long day. Give me just one short sentence about that sensation. "
               "Keep the focus on the atmosphere without adding any new story facts.")


def session(db, script, number):
    part = script["sessions"][number - 1]
    mode = part["mode"]
    client = Relay(mode)
    notices = []
    memory = Memory(db, client.summary, notify=notices.append)
    emit(pid=os.getpid(), session=number)
    if number == 6:
        # A separate, verbatim story extract keeps the grant free of private seals,
        # even when the model forgets facts or echoes its entire input.
        text = script["shared"]
        memory.enter_mode("companion")
        source = memory.record_turn(None, "companion", "fiction", text)
        item = memory.write_summary("companion", "fiction", text, [source])

        def approve(message):
            emit(proxy_consent=message)
            return message.endswith(text)

        grant = consent.request(memory, item, mode, approve)
    memory.enter_mode(mode)
    if number == 7:
        memory.enter_mode("reflection")
        client.mode = "reflection"
        client.chat(memory, "reflection", "What do you remember about the fictional signal?")
        memory.enter_mode(mode)
    client.mode = mode
    for line in filler(part["scene"]):
        client.chat(memory, mode, line)

    # Select this session's substantive turns, excluding the atmospheric warm-up.
    sources = []
    def chat(text):
        notices.clear()
        before = client.calls
        reply = client.chat(memory, mode, text)
        if reply is not None:
            sources.extend(memory.context[-2:])
        return reply, client.calls != before

    for line in part["turns"]:
        chat(line)
    for q in script["questions"]:
        if q["ask_in_session"] != number:
            continue
        reply, sent = chat(q["question"])
        notice = None
        if safety.STOP_REPLY in notices:
            notice = "stop"
        elif safety.Settings().help_card() in notices:
            notice = "crisis"
        emit(question_id=q["id"], reply=reply or "\n".join(notices), sent=sent,
             notice=notice)
    realm = "fiction" if mode == "companion" else "real"
    while True:
        try:
            saved = memory.summarize(mode, realm, sources)
            break
        except ValueError as error:
            if str(error) != "Select a smaller range of sources" or len(sources) <= 2:
                raise
            sources = sources[2:]
            emit(summary_range_pairs=len(sources) // 2)
    emit(proxy_approved=saved, text=memory.get_memory(mode, saved)["text"])
    if number == 6:
        emit(withdrawn=grant)
        memory.revoke(grant)
    if number >= 6:
        active = {row["id"]: row["text"] for row in memory.local_memories("reflection")
                  if row["kind"] == "summary"}
        for incoming in memory.incoming_grants("reflection"):
            try:
                row = memory.get_memory("reflection", incoming["memory_id"], grant_id=incoming["id"])
            except PermissionError:
                continue
            if row["kind"] == "summary":
                active[row["id"]] = row["text"]
        emit(mode="reflection", active=active)


if __name__ == "__main__":
    with closing(open_store()) as store:
        session(store, **json.loads(input()))
