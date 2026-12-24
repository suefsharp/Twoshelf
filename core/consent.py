"""Consent decisions and per-read checks for sharing a single memory."""

from hashlib import sha256


NOTE_REMINDER = (
    "Write only how you want to be treated. "
    "Do not include experiences or analysis."
)


def fingerprint(text):
    return sha256(text.encode("utf-8")).hexdigest()


def eligible(item, to_mode):
    direction = (item["mode"], to_mode)
    if direction == ("companion", "reflection"):
        return item["kind"] == "summary" and item["realm"] == "fiction"
    return direction == ("reflection", "companion") and item["kind"] == "user_note"


def request(memory, memory_id, to_mode, ask):
    """Show the complete stored text and return a grant ID only on approval."""
    memory.check_access()
    memory.require_installed(to_mode)
    item = memory._item(memory_id)
    memory.require_installed(item["mode"])
    if item["status"] != "active" or not eligible(item, to_mode):
        raise ValueError("This memory cannot be shared in that direction")
    message = f"Share with {to_mode}?\n"
    if item["kind"] == "user_note":
        message += NOTE_REMINDER + "\n"
    if ask(message + item["text"]) is not True:
        return None
    return memory.record_grant(memory_id, to_mode, shown_text=item["text"])


def permits(item, mode, grant):
    return (
        grant is not None
        and grant["memory_id"] == item["id"]
        and grant["from_mode"] == item["mode"]
        and grant["to_mode"] == mode
        and grant["ended_at"] is None
        and item["status"] == "active"
        and eligible(item, mode)
        and grant["shown_text_hash"] == fingerprint(item["text"])
    )


def releases(memory, mode):
    memory.require_installed(mode)
    memory.check_access()
    for grant in memory.incoming_grants(mode):
        item = memory._item(grant["memory_id"])
        if permits(item, mode, grant):
            yield item


def revoke(memory, grant_id):
    memory.revoke(grant_id)


def recheck(memory):
    """Check dependencies too, including grants in the opposite direction."""
    for grant in memory.db.execute('SELECT * FROM "grant" WHERE ended_at IS NULL').fetchall():
        item = memory._item(grant["memory_id"])
        if item["status"] != "active":
            memory._end(grant["id"], "source_ended")
        elif grant["shown_text_hash"] != fingerprint(item["text"]):
            memory._end(grant["id"], "text_changed")
