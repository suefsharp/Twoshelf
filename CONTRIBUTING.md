# Contributing to Twoshelf

Use English only. Make every example fictional. Never include real personal data in issues, fixtures or transcripts. Report vulnerabilities [privately](SECURITY.md).

Keep Python code and tests standard library only. Use Python 3.11+ with SQLite on POSIX. From the repository root with `TWOSHELF_LIVE` unset, run

```sh
mkdir -p /tmp/twoshelf_test
TMPDIR=/tmp/twoshelf_test python3 -m unittest discover tests
```

Keep development data in a separate test directory outside Git. For consent changes, test both directions and inspect requests after withdrawal and restart.

## The published evaluation

Do not change the scripts and questions in `eval/` or `tests/test_eval_harness.py`: the published results would no longer match them. Put new scenarios, scoring rules or review procedures in new files and leave the old ones as they are. New scenarios also need their own runner and pass marks, because `eval/run.py` accepts only the three published scripts. The [evaluation guide](eval/README.md) describes the separate local model run and blind review. Distinguish machine scores from reviewed results.
