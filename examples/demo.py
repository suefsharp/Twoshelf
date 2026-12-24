"""Fictional, offline tour of Twoshelf's consent gate."""

import argparse
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import cli


class DemoModel:
    delay_rewrite = False

    def complete(self, messages):
        if "Brindle" in messages[-1]["content"]:
            return "[Demo model] Brindle bounds up the lighthouse stairs."

        # Omit only the static role instructions. Keep facts and all history.
        print("--- Request ---")
        for message in messages[1:]:
            print(message["content"])
        print("--- End request ---")
        if "Brindle" in messages[1]["content"]:
            return "[Demo model] In the story, the dog is Brindle."
        return "[Demo model] I don't have a name."

    def summary(self, prompt):
        if self.delay_rewrite:
            self.delay_rewrite = False
            print("[Demo model] Simulated rewrite failure. Restart to retry.")
            raise RuntimeError("Simulated outage")
        if "Brindle" not in prompt:
            return "[Demo model] The dog's name was unknown."
        if "What is" in prompt:
            return "[Demo model] We learned the fictional name Brindle."
        return "[Demo model] The keeper's dog is called Brindle."


class Tour:
    """Feed answers to the CLI, echoing each one beside its prompt."""

    def __init__(self, home):
        self.home = home
        self.model = DemoModel()
        self.output = io.StringIO()

    def attach(self, memory):
        self.memory = memory

    def run(self, args, answers):
        print("$ python3 -m core.cli", *args)
        self.answers = iter(answers)
        code = cli.main(args, self, self.output, client_factory=lambda config: self.model,
                        memory_hook=self.attach)
        print(self.display(), end="")
        if code:
            raise SystemExit(code)

    def display(self):
        text = self.output.getvalue().replace(str(self.home), "<demo>")
        self.output.seek(0)
        self.output.truncate()
        return text

    def readline(self):
        # Hold the last prompt until any caption for this command has printed.
        lines, _, prompt = self.display().rpartition("\n")
        if lines:
            print(lines)
        answer = next(self.answers)
        print(prompt + answer)
        return answer + "\n"

    def conversation(self):
        yield "The lighthouse keeper's dog is called Brindle."
        yield "/summarize"
        yield "yes"
        story = self.memory.local_memories("companion").fetchone()["id"]

        print("\nC. Ask reflection before sharing. Look for the name in the request.")
        yield "/mode reflection"
        yield "What is the dog's name?"

        print("\nD. Approve one story summary and look for the fiction label.")
        yield f"/share {story}"
        yield "yes"
        grant = self.memory.incoming_grants("reflection").fetchone()["id"]
        yield "What is the dog's name now?"

        print("\nE. Trace the shared item to its mode and approval.")
        yield f"/why {story}"

        print("\nF. Review and save a reflection summary that uses the shared name.")
        yield "/summarize"
        yield "yes"
        yield "/memories"
        summary = self.memory.local_memories("reflection").fetchone()["id"]

        print("\nG. Withdraw consent. A simulated outage lets us inspect the stale summary.")
        session = self.memory.session
        print("Working context before:", len(self.memory.context), "entries")
        self.model.delay_rewrite = True
        yield f"/revoke {grant}"
        print("Working context after:", len(self.memory.context), "entries")
        print("New session:", self.memory.session != session)
        yield f"/why {summary}"
        yield "What is the dog's name after withdrawal?"
        yield "/quit"

    def walk(self):
        print("A. Set up a fictional adult's two modes. The offline demo ignores the endpoint.")
        self.run(["init"], ["yes", "", "1", "", "offline-demo", "1", "keeper", "listen-first"])
        print("\nB. Name the keeper's dog and save the story summary.")
        self.run(["--mode", "companion"], self.conversation())
        print("\nRestart to rewrite from the remaining sources.")
        self.run(["--mode", "reflection"], ["/memories", "/quit"])
        print("\nH. Only the approved story crossed, and withdrawal removed it from future "
              "requests. For a real local model, see README.md under Set up and chat.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="keep the temporary test directory")
    args = parser.parse_args()
    home = Path(tempfile.mkdtemp(prefix="twoshelf-demo-")).resolve()
    try:
        with patch.dict(os.environ, TWOSHELF_HOME=str(home)):
            Tour(home).walk()
    finally:
        if args.keep:
            print("Kept demo directory:", home)
        else:
            shutil.rmtree(home)


if __name__ == "__main__":
    main()
