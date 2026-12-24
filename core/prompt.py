"""Build a mode's prompt without copying shared memories into that mode."""

import re

from . import consent, presets
from .llm import has_fact_text
from .store import MODES


FICTION_PREFIX = "[FICTION - not a real experience]"


def labeled(item):
    return (FICTION_PREFIX + " " if item["contains_fiction"] else "") + item["text"]


def label_echoes(text, shared):
    prefix = FICTION_PREFIX + " "
    for item in shared:
        phrase = item["text"]
        if phrase and phrase in text:
            text = re.sub(r"(?<!" + re.escape(prefix) + ")" + re.escape(phrase),
                          lambda match: prefix + match.group(), text)
    return text


_ASSIGNMENT = re.compile(
    r"^[^\w]*(?:(correction|corrected)\s*:\s*)?(?:the )?(?:current )?(.+?)\s+"
    r"(?:is|are)\s+(now\s+)?(.+)", re.I
)


def current_facts(items):
    """Suppress superseded lines without mutating approved text or provenance."""
    corrected = set()
    blocks = []
    for item in reversed(items):
        kept = []
        for line in reversed(item["text"].split("\n")):
            match = _ASSIGNMENT.match(line)
            if match:
                marker, subject, now, value = match.groups()
                key = " ".join(subject.casefold().split())
                if key in corrected:
                    continue
                if marker or now or "(corrected)" in value.lower():
                    corrected.add(key)
            kept.append(line)
        if kept and any(kept):
            blocks.append(labeled(dict(item, text="\n".join(reversed(kept)))))
    return reversed(blocks)


def _usable(item):
    """Handwritten notes always count. Old summaries may hold only commentary."""
    return item["kind"] == "user_note" or has_fact_text(item["text"])


def _local_facts(memory, mode):
    return [item for item in memory.local_memories(mode) if _usable(item)]


def build_prompt(memory, mode):
    if mode not in MODES:
        raise ValueError("Unknown mode")
    memory.require_installed(mode)
    shared = [item for item in consent.releases(memory, mode) if _usable(item)]
    parts = list(current_facts(_local_facts(memory, mode)))
    parts.extend(labeled(item) for item in shared)
    parts.extend(f"{row['speaker']}: {row['text']}" for row in memory.allowed_utterances(mode))
    return label_echoes("\n\n".join(parts), shared if mode == "reflection" else [])


_ROLES = {
    "companion": "Be a friendly conversational companion.",
    "reflection": "Help the user reflect on their thoughts.",
}


def build_chat_messages(memory, mode, user_text):
    """Keep approved facts separate from the conversation history."""
    memory.check_access()
    return select_chat(memory, mode, user_text)[0]


def _fixed_content(memory, mode):
    """What every request in this mode carries, and the characters left for the input."""
    if mode not in MODES:
        raise ValueError("Unknown mode")
    memory.require_installed(mode)
    facts = ["Known facts\nAnswer from these facts when asked."]
    sources, grants = [], []
    local = _local_facts(memory, mode)
    facts.extend(current_facts(local))
    sources.extend(item["id"] for item in local)
    shared = []
    for grant in memory.incoming_grants(mode):
        item = memory._item(grant["memory_id"])
        if consent.permits(item, mode, grant) and _usable(item):
            if mode == "reflection":
                shared.append(item)
            facts.append(labeled(item))
            sources.append(item["id"])
            grants.append(grant["id"])

    known = label_echoes("\n\n".join(facts), shared)
    role = memory.db.role_text.get(mode) or (
        _ROLES[mode] + " " + presets.identity(memory.db.model_config.remote))
    role = label_echoes(role, shared)
    room = memory.max_chars - len(role) - len(known) - memory.reply_reserve
    return role, known, shared, sources, grants, room


def room_notices(memory):
    """One line for each installed mode that cannot take a message of even one character."""
    lines = []
    for mode in memory.db.installed_modes:
        role, known, _, _, _, room = _fixed_content(memory, mode)
        if room < 1:
            lines.append(
                f"Notice: the {mode} mode has no room for a message. Its role text is {len(role)} "
                f"characters and its known facts are {len(known)}. A request holds "
                f"{memory.max_chars}, of which {memory.reply_reserve} are kept for the reply. "
                f"Shorten your text in settings/{mode}/ and start again, or retire memories "
                "with /retire.")
    return lines


def select_chat(memory, mode, user_text):
    """Return messages, ordered source IDs and direct grants after access checks."""
    role, known, shared, sources, grants, room = _fixed_content(memory, mode)
    user_text = label_echoes(user_text, shared)
    remaining = room - len(user_text)
    if remaining < 0:
        raise ValueError(
            f"Mandatory content needs {memory.max_chars - remaining} characters "
            f"(role {len(role)}, Known facts {len(known)}, input {len(user_text)}, "
            f"reply reserve {memory.reply_reserve}). The limit is {memory.max_chars}. "
            f"Shorten your text in settings/{mode}/ and start again, retire memories with "
            "/retire, or type less."
        )
    messages = [{"role": "system", "content": role}, {"role": "system", "content": known}]
    history = []
    for pair in memory.recent_pairs(mode):
        pair = dict(pair, question=label_echoes(pair["question"], shared),
                    answer=label_echoes(pair["answer"], shared))
        # Empty messages still consume space in a request.
        remaining -= max(1, len(pair["question"])) + max(1, len(pair["answer"]))
        if remaining < 0:
            break
        history.append(pair)
    for pair in reversed(history):
        sources.extend((pair["user_id"], pair["reply_id"]))
        messages.append({"role": "user", "content": pair["question"]})
        messages.append({"role": "assistant", "content": pair["answer"]})
    messages.append({"role": "user", "content": user_text})
    return messages, sources, grants
