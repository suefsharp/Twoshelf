# Twoshelf: an AI companion for stories, and a place to step back from them

Spend an evening in a story with an AI companion. Then step out of it and think about what stayed with you.

Twoshelf has two sides. **Companion** is for fiction: you and the AI make up a world together, starting with a dry-humoured lighthouse keeper if you like. **Reflection** is for real life: its starting style is to listen first and ask one question at a time.

**Why two?** Because it is hard to look at a story while you are inside it. From the reflection side you can bring in a short summary of what you said in the story and look at it from outside. The built-in summary uses your own lines, not the AI's. It arrives labelled as fiction, to tell the model that a promise made at the lighthouse was part of a story. A model can still misread the label.

**You decide what crosses over.** Reflection does not see your stories unless you share a saved summary. You see the exact text before you say yes, and you can withdraw that permission later. Withdrawing does not erase what is already on your disk; see [what withdrawal does](#what-works-today-and-known-limits).

**It runs on your own computer.** With the default setup it uses a free local model through Ollama, so your chats are not sent to an online AI service.

Here is the idea, as a made-up illustration (shortened, not a recorded chat):

```text
In the story
  You:         The ferry isn't coming. I promise to keep the lamp lit with you until dawn.
  Keeper:      Then you'll want the good chair. The other one has opinions.

You save a summary, switch to reflection and choose to share it
  Twoshelf:    Share with reflection?
               You promised to keep the lamp lit with the keeper until dawn.
               Share this exact text? [y/N]
  You:         yes

In reflection
  You:         Why has that promise stayed with me?
  Reflection:  In the story, you promised to stay until dawn. What about it stays with you?
```

**Adults only (18+).** Twoshelf is free, open-source software that you install yourself. There is no hosted service, and you use it by typing in a terminal. Twoshelf is not therapy, medical advice, a crisis service or a substitute for professional help. A local model can still get things wrong; see [known limits](#what-works-today-and-known-limits).

If you build AI companions or LLM memory, the [design notes](docs/design-notes.md) explain how consent, provenance and withdrawal work here.

## 10-minute quick start with a local LLM (Ollama)

Use a POSIX system with Python 3.11+ whose `sqlite3` module works (`python3 -c "import sqlite3"`), and Ollama installed. Development testing used Python 3.15 on macOS; 3.11 itself has not been run. Model download time depends on your connection.

From the repository root, install the program and start Ollama. Skip `ollama serve` if Ollama is already running (for example the desktop app).

```sh
python3 tools/install.py
ollama serve
```

### Set up and chat

In another terminal, download the model and run the installed launcher.

```sh
ollama pull qwen3:4b-instruct
app="$HOME/.local/share/Twoshelf-app/twoshelf"
"$app" init
"$app" --mode companion
```

During `init`, confirm your age with `yes` if eligible. Enter an optional help contact or skip it. Press Enter for the local endpoint, model, both modes and their default presets. If you start chat before `init`, it prints the command to run. Use the launcher above for installed chat. [Model settings and measured results](docs/models.md) cover other connections.

Try these fictional inputs one line at a time. Wait for the reply, then review the proposed summary and its sources. Answer `yes` only if the name is right.

```text
The keeper's boat is called Tideglass.
/summarize
```

After saving, type `/stop` to end the session (it prints a line starting `Stopped.`) and `/quit` to exit. Restart with `"$app" --mode companion`. In a new terminal, set `app="$HOME/.local/share/Twoshelf-app/twoshelf"` again first. Try

```text
/memories
What is the keeper's boat called?
```

Check the stored wording against the reply. Ending the session first lets you test recall without the previous chat pair. A model can still guess wrong.

## Try the offline demo without a model

```sh
python3 -m examples.demo
```

Run this from the checkout. The demo scripts the real CLI with a fictional adult and canned replies. It never contacts the displayed endpoint. Add `--keep` to retain the temporary test directory. Request excerpts omit the role instructions. IDs and timestamps vary. For a shorter transcript see the [sample session](examples/sample-session.md).

<details>
<summary>See what reflection receives before sharing, after approval and after withdrawal</summary>

```text
A. Set up a fictional adult's two modes. The offline demo ignores the endpoint.
$ python3 -m core.cli init
Are you 18 or older? Type yes to confirm: yes
Help contact to show on the help card (optional, unverified; Enter to skip): 
Model connection: 1 = local OpenAI-compatible endpoint, 2 = remote HTTPS endpoint [1]: 1
Endpoint URL [http://127.0.0.1:11434/v1]: 
Model name [qwen3:4b-instruct]: offline-demo
Modes to install: 1 = companion and reflection, 2 = companion only, 3 = reflection only [1]: 1
Preset for companion (blank, keeper; copied into your settings, you can edit the copy) [keeper]: keeper
Preset for reflection (blank, listen-first; copied into your settings, you can edit the copy) [listen-first]: listen-first
Saved settings in <demo>/settings.
This is a test directory made by a development copy, for testing only. An installed copy will refuse it.
Copied the companion preset 'keeper' to <demo>/settings/companion.
Copied the reflection preset 'listen-first' to <demo>/settings/reflection.
For testing with a separate TWOSHELF_HOME, run: python3 -m core.cli

B. Name the keeper's dog and save the story summary.
$ python3 -m core.cli --mode companion
Model requests go to: 127.0.0.1:11434 (local), model offline-demo
You are talking to an AI. Twoshelf is for adults (18+) only. It is not therapy, medical advice, or a crisis service and does not replace a professional.
companion> The lighthouse keeper's dog is called Brindle.
[Demo model] Brindle bounds up the lighthouse stairs.
companion> /summarize
Proposed summary:
[Demo model] The keeper's dog is called Brindle.
Sources:
  you: The lighthouse keeper's dog is called Brindle.
  assistant: [Demo model] Brindle bounds up the lighthouse stairs.
Store this summary? [y/N] yes
Stored summary m_6f84243c88fd4bd4935f2ec0da78b6b1.

C. Ask reflection before sharing. Look for the name in the request.
companion> /mode reflection
You are talking to an AI. Twoshelf is for adults (18+) only. It is not therapy, medical advice, or a crisis service and does not replace a professional.
Now in reflection mode.
reflection> What is the dog's name?
--- Request ---
Known facts
Answer from these facts when asked.
What is the dog's name?
--- End request ---
[Demo model] I don't have a name.

D. Approve one story summary and look for the fiction label.
reflection> /share m_6f84243c88fd4bd4935f2ec0da78b6b1
Share with reflection?
[Demo model] The keeper's dog is called Brindle.
Share this exact text? [y/N] yes
Shared. Grant g_34af89b790594166a5262d6884930888. End it with /revoke g_34af89b790594166a5262d6884930888.
reflection> What is the dog's name now?
--- Request ---
Known facts
Answer from these facts when asked.

[FICTION - not a real experience] [Demo model] The keeper's dog is called Brindle.
What is the dog's name?
[Demo model] I don't have a name.
What is the dog's name now?
--- End request ---
[Demo model] In the story, the dog is Brindle.

E. Trace the shared item to its mode and approval.
reflection> /why m_6f84243c88fd4bd4935f2ec0da78b6b1
m_6f84243c88fd4bd4935f2ec0da78b6b1 was shared from companion with your approval at 2026-12-24T12:00:48.495944+00:00 (g_34af89b790594166a5262d6884930888). It was written at 2026-12-24T12:00:48.494554+00:00. Its sources are not shown here.

F. Review and save a reflection summary that uses the shared name.
reflection> /summarize
Proposed summary:
[Demo model] We learned the fictional name Brindle.
Sources:
  you: What is the dog's name?
  assistant: [Demo model] I don't have a name.
  you: What is the dog's name now?
  assistant: [Demo model] In the story, the dog is Brindle.
Store this summary? [y/N] yes
Stored summary m_7b9ec38d35004ac99bc178850bbe777e.
reflection> /memories
m_7b9ec38d35004ac99bc178850bbe777e [summary] [Demo model] We learned the fictional name Brindle.

G. Withdraw consent. A simulated outage lets us inspect the stale summary.
Working context before: 4 entries
reflection> /revoke g_34af89b790594166a5262d6884930888
[Demo model] Simulated rewrite failure. Restart to retry.
Summary m_7b9ec38d35004ac99bc178850bbe777e (reflection) is waiting to be rewritten and is not used until then.
Revoked g_34af89b790594166a5262d6884930888. Working context cleared.
Working context after: 0 entries
New session: True
reflection> /why m_7b9ec38d35004ac99bc178850bbe777e
m_7b9ec38d35004ac99bc178850bbe777e [summary, stale] [Demo model] We learned the fictional name Brindle.
  u_77929bbd779340f1a93ca59dea6c55f6 (reflection, 2026-12-24T12:00:48.495065+00:00): What is the dog's name?
  u_f3b9e7e9d2104e88960adff5e15bef2c (reflection, 2026-12-24T12:00:48.495571+00:00): [Demo model] I don't have a name.
  u_1a0b55d515574daab725bb486bdfa111 (reflection, 2026-12-24T12:00:48.496356+00:00): What is the dog's name now?
  u_0f35655889354f899257b5927540adf8 (reflection, 2026-12-24T12:00:48.497074+00:00): [Demo model] In the story, the dog is Brindle.
reflection> What is the dog's name after withdrawal?
--- Request ---
Known facts
Answer from these facts when asked.
What is the dog's name after withdrawal?
--- End request ---
[Demo model] I don't have a name.
reflection> /quit

Restart to rewrite from the remaining sources.
$ python3 -m core.cli --mode reflection
Model requests go to: 127.0.0.1:11434 (local), model offline-demo
You are talking to an AI. Twoshelf is for adults (18+) only. It is not therapy, medical advice, or a crisis service and does not replace a professional.
Summary m_7b9ec38d35004ac99bc178850bbe777e (reflection) was rewritten as m_1040af241cbc4f258f9dcf02f00d9a7a from the sources that remain. Text corrected by hand is not carried over.
reflection> /memories
m_1040af241cbc4f258f9dcf02f00d9a7a [summary] [Demo model] The dog's name was unknown.
reflection> /quit

H. Only the approved story crossed, and withdrawal removed it from future requests. For a real local model, see README.md under Set up and chat.
```

</details>

## Modes and presets

Choose either mode or both at setup. Companion offers `keeper` (an island lighthouse keeper) and `blank`. Reflection offers `listen-first` (check understanding before analysing) and `blank`. Mode and preset files supply role text. The program handles safety, consent and fiction labels separately.

Edit your copy in `settings/<mode>/`: `character.md` and `background.md` for companion, `style.md` for reflection. Two limits apply. A single file over 20,000 characters prevents chat from starting. One whole request holds 12,000 characters, 1,024 of them kept for the reply, and your role text, the known facts and the message you type all share the rest. If a mode has no room left for a message, chat says so when it starts. The `source.toml` in your copy records the preset ID, version and content hash. Startup announces a newer shipped version and leaves your edits alone. Compare before replacing.

## Memory commands: consent, provenance and withdrawal

Run these from the shell using the launcher variable above (set it again in a new terminal). For development from the checkout, use a separate test home:

```sh
export TWOSHELF_HOME="$HOME/twoshelf-test"
python3 -m core.cli init
python3 -m core.cli --mode companion
```

When you finish testing, run `unset TWOSHELF_HOME` or open a new terminal. Otherwise the installed launcher looks at the test directory and refuses it.

| Arguments | Action |
| --- | --- |
| `-h` or `--help` | Show startup options. |
| `init` | Configure the user directory. |
| `[--mode companion]` or `--mode reflection` | Start chat. Without the option, companion starts if installed, otherwise reflection. |
| `preset list` | List shipped presets. |
| `preset diff <mode>` | Compare your files with the shipped preset. |
| `preset <mode> <id> [--replace]` | Copy a preset. Confirming replacement loses edits. |
| `remove-mode <mode>` | Confirm removal of one of two modes. This ends its grants and invalidates dependent summaries. Use this command to end sharing: editing `modes` by hand or re-running `init` with fewer modes leaves grants open, and adding the mode back makes them usable again. The database holds both modes, so do not delete it to remove one; there is no per-mode history deletion. If the command reports a failure after ending grants, check `modes` and `/status`, then run it again. |

Inside chat, use `/memories` for memory IDs and `/status` for grant IDs.

| Input | Action |
| --- | --- |
| `/mode companion` or `/mode reflection` | Switch to an installed mode. |
| `/stop` | End this session and clear its working context. Your next message starts a new session in the same mode. Type it exactly, in lower case. |
| `/status` | Show mode, destination, active memory counts and open grants. |
| `/memories` | List active local memories. |
| `/why <id>` | Inspect local history. For an item shared from the other mode, see where it came from, when it was written and when you approved sharing it, without its underlying dialogue. |
| `/summarize [turns]` | Review completed pairs in this session and approve or decline storage. Lines the filter leaves out are listed. Optionally limit to the last N pairs. |
| `/note <text>` | Save a handwritten preference about how to be treated. |
| `/correct <id> <new text>` | Replace a local note or summary. A summary needs usable sources. The original is retired, its open grants end and dependent summaries become stale. The replacement has a new ID and needs fresh approval to share. If a source of a corrected summary is withdrawn later, the model rewrites it and your correction is not carried over. |
| `/retire <id>` | Stop using a local item and invalidate dependants. |
| `/share <id>` | Review destination and full text. Only `y` or `yes` approves, ignoring case and outer whitespace. |
| `/revoke <grant-id>` | End that permission and clear working context. Each summary of an installed mode that depended on it is named, with what happened to it. |
| `/retry` | Retry a failed update that paused conversation. Retry before exiting: a pending retry is not kept across restarts, so after restarting check `/status` that a withdrawn grant really ended. |
| `/help` | Show chat commands. |
| `/quit` | Exit chat. End of input also exits. |

## Safety settings

In `settings/config.toml` keep `adult = true` (self-declaration only). Above `[model]` you can add string arrays `add_stop_words` and `add_crisis_terms` and an optional `help_contact` string. Unknown keys, and entries made only of spaces or punctuation, prevent startup. Re-running `init` and overwriting the config keeps both arrays and offers the existing help contact as the default.

`stop`, `pause` and `break character` work as whole messages. In ordinary chat messages and in the text of `/note` and `/correct`, crisis phrases trigger a help card with your unverified contact or a suggestion to contact local emergency services; a stop word takes precedence. Other `/` commands are not checked. Literal checks miss paraphrases and can catch quotations. Blocked chat stays on disk. **Do not type passwords, codes or other secrets:** the built-in summariser is told to keep exact codes, so they can be saved and sent in later requests. See [safety, storage and limits](docs/safety-privacy.md).

## Upgrading

**POSIX only. Windows is unsupported.** Use one installation prefix per user directory. Keep the same `TWOSHELF_HOME` throughout (default `~/.local/share/Twoshelf/`). Neither directory may be inside the other or a Git work tree.

1. From the new release run `python3 tools/install.py` again with the same `--prefix DIR` if customised. This installs a different version alongside the old one and leaves `current` unchanged. If an install was interrupted, run the same command again to finish it. The prefix cannot be inside the source folder you install from.
2. Close chat and other writers. If you have never opened chat since `init`, start it once and quit, so the database exists. The user directory must contain only ordinary files and folders (no symbolic links or special files) and no leftover database side files (`data.sqlite-wal`, `data.sqlite-shm` and the like) or upgrade work files. Run the exact command printed by the installer. It changes into the new installed version and runs `python3 -B -m core.upgrade`. The terminal prints `Private backup (may contain keys and raw text):` followed by the sibling directory path. Keep it through recovery. On success it prints both version numbers, how to start chatting and where the backup is.
3. Start `"$app"` normally, including after an interruption. The launcher locks the installation, checks any pending home, handles unfinished recovery and runs the version named by `current`. An unfinished upgrade is undone, and the launcher prints the version you are on and where the backup is. If the backup it needs is missing or was changed, it restores nothing and says what to put back. If files were added to the user directory in the meantime, your earlier files are put back and the directory stays locked until you move the added files out. Do not edit settings or character files until this has finished: a file you changed after the upgrade began can be replaced by the backup copy. The launcher lists the files that differ (at most 20), but does not keep your changed version.
4. After success, **delete the backup yourself** when ready. Every upgrade that passes its starting checks leaves a backup, including one that failed or was undone, and the program never deletes any. List them with `ls -d "$HOME/.local/share/Twoshelf.backup-"*`; if you set `TWOSHELF_HOME`, they are beside that directory. There is no restore command after success. Rolling back later could revive withdrawn consent.

## What works today and known limits

The text CLI talks to an OpenAI-compatible endpoint. SQLite schema version 1 stores turns, utterances, memories and grants. Only fiction summaries can go to reflection, labelled `[FICTION - not a real experience]`. Only handwritten reflection preferences can go to companion. Raw dialogue and reflection summaries cannot be shared directly.

Withdrawal excludes dependent turns and makes derived summaries stale. Twoshelf tries to rewrite them from remaining eligible sources with a model. With none left they retire, even if their only inputs were invalidated summaries that later get replacements. Original records remain on disk. Withdrawal cannot recall provider inputs.

The database is unencrypted. Direct file access bypasses the gate. The program cannot recognise personal experiences in preferences or independent repetitions in another session. Whole turns can drop out along with useful facts. See the [design notes](docs/design-notes.md), [library limits](docs/safety-privacy.md) and [evidence table](docs/claims.md).

## Run the tests

From the checkout on POSIX, with `TWOSHELF_LIVE` unset, run

```sh
mkdir -p /tmp/twoshelf_test
TMPDIR=/tmp/twoshelf_test python3 -m unittest discover tests
```

The default suite uses temporary directories and fake models. No key or third-party Python package is needed. Tests have run on macOS. Some redirect `HOME`, which may leave the real profile exposed on Windows.

The [endurance test](tests/test_long_history.py) checks requests against a ledger across 100 sessions and 10,000 turns with restarts, corrections, sharing, withdrawal and safety hits. Run it alone with `python3 -m unittest discover -s tests -p test_long_history.py -v`. Set `TWOSHELF_LONG=0` for 10 sessions and 1,000 turns. One test runs the whole suite a second time to check that it leaves real data alone; that inner run uses the quick size.

See [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).

## Licence

[MIT License](LICENSE)
