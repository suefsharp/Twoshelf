"""Merge one {"verdict":"correct" or "wrong"} per ambiguous line, in order."""
import argparse
import csv
import json
from pathlib import Path

from .score import summary


def merge(out, review):
    with (out / "results.csv").open(newline="", encoding="utf8") as f:
        rows = list(csv.DictReader(f))
    machine = json.loads((out / "summary.json").read_text())
    pending = [row for row in rows if row["verdict"] == "ambiguous"]
    decisions = [json.loads(line) for line in review.read_text().splitlines()]
    for row, decision in zip(pending, decisions, strict=True):
        if decision.get("question", row["question"]) != row["question"]:
            raise ValueError("Review question out of order")
        if decision["verdict"] not in ("correct", "wrong"):
            raise ValueError("Expected correct or wrong")
        row["verdict"] = decision["verdict"]
    result = summary(rows, json.loads((out / "violations.json").read_text()))
    result.update(machine=machine, changed_ids=[r["id"] for r in pending],
                  changed_count=len(pending), gained_ids=[r["id"] for r in pending
                                                         if r["verdict"] == "correct"],
                  evaluation_defect=machine["evaluation_defect"])
    (out / "summary_reviewed.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("review", type=Path)
    args = parser.parse_args()
    print(merge(args.out, args.review)["verdict"])
