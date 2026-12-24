"""Apply a grant or source change inside the caller's write transaction."""

from collections import defaultdict, deque
import json


def cascade(db, now, *, grant_id=None, reason=None, source=None, status=None, grant_ids=()):
    consumers = defaultdict(list)
    children = defaultdict(list)
    releases = defaultdict(list)
    for row in db.execute("SELECT id, used_grants, derived_from FROM memory WHERE status != 'retired'"):
        for grant in json.loads(row["used_grants"]):
            consumers[grant].append(row["id"])
        for parent in json.loads(row["derived_from"]):
            children[parent].append(row["id"])
    for row in db.execute('SELECT id, memory_id FROM "grant" WHERE ended_at IS NULL'):
        releases[row["memory_id"]].append(row["id"])

    pending = deque()

    def end(grant, cause):
        result = db.execute(
            """UPDATE "grant" SET ended_at = ?, end_reason = ?
               WHERE id = ? AND ended_at IS NULL""", (now, cause, grant)
        )
        if result.rowcount:
            pending.extend(consumers[grant])

    if grant_id is not None:
        end(grant_id, reason)
    # All of these get the same reason before any cascade can end one of them as source_ended.
    for each in grant_ids:
        end(each, reason)
    if source is not None:
        pending.append(source)

    seen = set()
    while pending:
        item = pending.popleft()
        if item in seen:
            continue
        seen.add(item)
        target = status if item == source else "stale"
        db.execute("UPDATE memory SET status = ? WHERE id = ? AND status != 'retired'",
                   (target, item))
        pending.extend(children[item])
        for grant in releases[item]:
            end(grant, "source_ended")
