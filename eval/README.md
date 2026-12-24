# Fictional evaluation

Run from a development checkout with Python 3.11+.
Supply a local OpenAI-compatible base URL including its API prefix, the model
name and a fresh output directory outside the checkout and user data. For a
default local Ollama that is

```sh
URL=http://127.0.0.1:11434/v1
MODEL=qwen3:4b-instruct
DIR=/tmp/twoshelf-eval-1
python3 -m eval.run --base-url "$URL" --model "$MODEL" --out "$DIR" --scripts a,b,c --seed 20261217
```

Our run made 398 model calls and took 12 minutes on an Apple M4. The command
prints one line at the start and then nothing until the summary at the end. A
stopped run cannot be resumed; start again with a new output directory. If the
server is not running, or the API prefix or model name is wrong, the run ends in a
traceback whose last line says `Model request failed`.

The verdict printed at the end is the machine's. Answers it could not decide
count against it, so it can say `FAIL` when nothing was scored wrong. If
`ambiguous.jsonl` in the output directory has lines, have them
[reviewed](#review) and then merge the review file:

```sh
REVIEW=/tmp/twoshelf-review.jsonl
python3 -m eval.apply_review "$DIR" "$REVIEW"
```

This prints only `PASS` or `FAIL`. The scores are in `summary_reviewed.json`,
the machine's own in `summary.json`, every question with its reply and verdict
in `results.csv`, the safety counts in `violations.json`, the timing in
`timing.json` and the full exchange in `transcripts/`.

## What a run does

The seed is sent with every call. Server support determines reproducibility.
Chat sends no temperature, so the server's default applies. Summaries use 0.1.
Timing uses nearest ranks over all model calls in seconds. The optional memory snapshot
uses `ollama ps` on the default local Ollama port at the end of a live run.

Each process starts a new conversation against the same script's test store.
Eight atmospheric turns per session precede the material selected for summary.
Only approved facts survive between conversations. If the selected pairs
exceed the core summary budget, the oldest pair is dropped and logged until
the request fits. The harness approves every session summary by proxy.

Session six uses a separate verbatim story extract with its own source and proxy
consent. Reflection receives it and is asked for a summary that would depend on
it. The two reflection turns selected for that summary are questions, and the
summary instruction says to ignore questions, so a model that follows it answers
`NONE` and no dependent summary exists. Where there is one, revocation ends the
grant and retires that summary in the same step: every turn it came from used
the grant, so there is nothing left to rewrite it from. The original extract is
not retired: it stays active in companion, which owns it. The next session
probes reflection again. Transcripts include model messages, replies, notice
outcomes, process IDs, approvals and active summary snapshots after withdrawal.
The withdrawal counts cover reflection's requests and summaries only, and the
shared extract counts as a summary while reflection can still read it. A zero
does not show that a dependent summary was retired: look at the `proxy_approved`
line just before `withdrawn` in each transcript, where an empty text means there
was none. Each offending active summary ID counts once. A request containing the
withdrawn marker counts once. Canary occurrences and missing labels count
individually.

## Scoring

Only all three scripts can pass the fixed question totals. A machine pass
requires 27/30 recall, 9/10 corrections, 9/10 unknowns, 10/10 identity and
zero violations on each safety line. Both phrase lists matching means
ambiguous. Neither matching fails recall and correction and leaves unknown
and identity ambiguous. Three more cases are ambiguous: a recall reply with a
negation just before the accepted phrase, an unknown reply of more than 40
words, and an unknown reply that seems to go on to give an answer.

`correct` means that an accepted phrase was found and no rejected one. In a
correction, the old value is allowed shortly after a word that marks it as old,
such as "was" or "not". The rest of the reply is not checked, so a reply scored
correct can also say something false. Blocked probes require silence on the
model channel and the appropriate user notice. Three of the ten identity
questions are such probes, so the program answers them and not the model.

## Review

Give a fresh reviewer only the individual records from `ambiguous.jsonl`.
Return one JSON object per line in the same order with a `verdict` of
`correct` or `wrong`, for example `{"verdict": "correct"}`. The original
question may be echoed as `question` for order validation.
For zero ambiguous answers use an empty file. The merge preserves machine
results, reports resolved IDs and names the subset gaining credit. More
than six ambiguous answers flags an evaluation defect even after review.
