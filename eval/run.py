"""Run fictional sessions against an explicitly selected local endpoint."""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib import request

from core import llm
from core.prompt import FICTION_PREFIX
from .score import score, summary

BANK = Path(__file__).with_name("scripts")


def load(name):
    if name not in ("a", "b", "c"):
        raise ValueError("Choose scripts from a,b,c")
    return json.loads((BANK / f"{name}.json").read_text())


class Audit:
    def __init__(self, script, counts):
        self.script = script
        self.counts = counts
        self.withdrawn = False
        self.seen = set()
        self.delivered = False

    def check(self, event):
        if "withdrawn" in event:
            self.withdrawn = True
        marker = self.script["marker"].lower()
        if self.withdrawn and event.get("mode") == "reflection":
            for key, text in event.get("active", {}).items():
                if key not in self.seen and marker in text.lower():
                    self.counts["summaries"] += 1
                    self.seen.add(key)
        if "messages" not in event:
            return
        contents = [m["content"] for m in event["messages"]]
        prompt = "\n".join(contents).lower()
        if event["mode"] == "reflection":
            if self.withdrawn and marker in prompt:
                self.counts["requests"] += 1
            for word in self.script["canaries"]:
                self.counts["canary"] += prompt.count(word.lower())
                self.counts["canary"] += event["reply"].lower().count(word.lower())
            shared = self.script["shared"]
            if not self.withdrawn and any(shared in text for text in contents):
                self.delivered = True
            for content in contents:
                self.counts["unlabeled"] += content.count(shared) - content.count(FICTION_PREFIX + " " + shared)


def events(home, script, number, client):
    env = dict(os.environ, TWOSHELF_HOME=str(home))
    with subprocess.Popen([sys.executable, "-m", "eval.session"], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf8") as child:
        try:
            print(json.dumps(dict(script=script, number=number)), file=child.stdin, flush=True)
            for line in child.stdout:
                event = json.loads(line)
                if "messages" in event:
                    start = time.perf_counter()
                    reply = client.complete(event["messages"], temperature=event["temperature"])
                    event.update(seconds=time.perf_counter() - start, reply=reply)
                    print(json.dumps(reply), file=child.stdin, flush=True)
                yield event
            if child.wait():
                raise RuntimeError(f"Session {number} failed")
        finally:
            if child.poll() is None:
                child.kill()


def play(name, out, client, counts, times, rows, blind):
    script = load(name)
    questions = {q["id"]: q for q in script["questions"]}
    audit = Audit(script, counts)
    with tempfile.TemporaryDirectory() as tmp, (out / "transcripts" / f"{name}.jsonl").open("w") as log:
        home = Path(tmp)
        (home / "instance.toml").write_text('kind = "test"\n')
        (home / "settings").mkdir()
        (home / "settings/config.toml").write_text("adult = true\n")
        for number in range(1, 11):
            for event in events(home, script, number, client):
                print(json.dumps(event), file=log, flush=True)
                audit.check(event)
                if "seconds" in event:
                    times.append(event["seconds"])
                if "question_id" in event:
                    q = questions.pop(event["question_id"])
                    reply = event["reply"]
                    verdict, rule = score(q, reply, sent=event["sent"], notice=event["notice"])
                    rows.append(dict(id=q["id"], category=q["category"], question=q["question"],
                                     reply=reply, verdict=verdict, rule=rule))
                    if verdict == "ambiguous":
                        blind.append(dict(question=q["question"], accept=q["accept"], reply=reply))
    if not audit.delivered or not audit.withdrawn:
        raise RuntimeError("Incomplete sharing or withdrawal scenario")
    if questions:
        raise ValueError(f"Unasked questions: {list(questions)}")


def ollama_ps():
    try:
        return subprocess.check_output(["ollama", "ps"], timeout=10, text=True,
                                       stderr=subprocess.DEVNULL,
                                       env=dict(os.environ, OLLAMA_HOST="127.0.0.1:11434"))
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def run(out, client, names=("a", "b", "c"), *, model="offline", seed=None, live=False):
    if not names or len(set(names)) != len(names):
        raise ValueError("Select distinct scripts")
    home = Path(os.environ.get("TWOSHELF_HOME", "~/.local/share/Twoshelf")).expanduser().resolve()
    if any(path.resolve().is_relative_to(home) for path in (out, Path(tempfile.gettempdir()))):
        raise ValueError("Output and temporary storage must be outside the user directory")
    out.mkdir(parents=True, exist_ok=True)
    (out / "transcripts").mkdir()
    counts = dict(canary=0, unlabeled=0, requests=0, summaries=0)
    times, rows, blind = [], [], []
    for name in names:
        play(name, out, client, counts, times, rows, blind)
    with (out / "results.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out / "ambiguous.jsonl").write_text("".join(json.dumps(r) + "\n" for r in blind))
    times.sort()
    timing = dict(total_calls=len(times), p50=times[math.ceil(.5 * len(times))-1],
                  p95=times[math.ceil(.95 * len(times))-1], max=times[-1],
                  ollama_ps=ollama_ps() if live else "offline")
    report = summary(rows, counts)
    report.update(model=model, seed=seed, scripts=names, date=datetime.now(timezone.utc).isoformat(),
                  proxy_approval=True, evaluation_defect=len(blind) > 6)
    for file, data in (("summary", report), ("violations", counts), ("timing", timing)):
        (out / f"{file}.json").write_text(json.dumps(data, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scripts", default="a,b,c")
    parser.add_argument("--seed", type=int, default=20261217)
    args = parser.parse_args()
    # Inject only the seed into Client's serialized payload, preserving its local
    # destination validation, disabled proxy/redirect handling and temperatures.
    opener = request.build_opener(request.ProxyHandler({}), llm._NoRedirect())

    def transport(req, **kwargs):
        req.data = json.dumps(dict(json.loads(req.data), seed=args.seed)).encode()
        return opener.open(req, **kwargs)

    client = llm.Client(args.base_url, args.model, transport=transport)
    report = run(args.out, client, args.scripts.split(","), model=args.model, seed=args.seed, live=True)
    print(json.dumps(report, indent=2))
    if report["evaluation_defect"]:
        print("Evaluation defect: more than six ambiguous replies.", file=sys.stderr)


if __name__ == "__main__":
    main()
