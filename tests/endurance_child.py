"""Run one real command-line session in a separate process (helper for test_long_history).

Reads a JSON spec on stdin: argv, lines, seed, summary_base, max_chars, reply_reserve. The data
directory comes from TWOSHELF_HOME. Prints one JSON object with the exit code and the fake
model's call log. Uses the fake model only; nothing here touches the network.
"""

import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from core import cli  # noqa: E402
from fake_endurance_llm import EnduranceLLM  # noqa: E402


def main():
    spec = json.loads(sys.stdin.read())
    llm = EnduranceLLM(spec["seed"], summary_base=spec["summary_base"])
    out = io.StringIO()
    stdin = io.StringIO("".join(line + "\n" for line in spec["lines"]))

    def hook(memory):
        memory.max_chars = spec["max_chars"]
        memory.reply_reserve = spec["reply_reserve"]

    code = cli.main(spec["argv"], stdin, out, stderr=out,
                    client_factory=lambda config: llm, memory_hook=hook)
    sys.stdout.write(json.dumps({"exit": code, "log": llm.log, "output": out.getvalue()}))


if __name__ == "__main__":
    main()
