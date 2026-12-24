# Safety and privacy

## What stays on disk

`TWOSHELF_HOME` selects the user directory, default `~/.local/share/Twoshelf/`. Keep it outside Git. For development, choose a separate empty directory and export it before every command, for example `export TWOSHELF_HOME="$HOME/twoshelf-test"`. Run `unset TWOSHELF_HOME` when you finish testing, or the installed program looks at the test directory and refuses it.

| Location | Contents |
| --- | --- |
| `instance.toml` | `init` sets `kind = "production"` for installed use or `kind = "test"` for development. |
| `settings/config.toml` | Adult declaration, optional contact, extra safety terms, modes and model settings. |
| `settings/secrets.toml` | Optional plaintext API key. See [model setup](models.md) before changing providers. |
| `settings/<mode>/` | Editable preset text and source record. |
| `data.sqlite` | Both modes' turns, raw utterances, replies, notes, summaries, source IDs, grants, approval hashes, times and grant endings. |
| `.writer.lock` | Advisory lock that coordinates Twoshelf's own writers. Other SQLite clients and file readers do not have to take it. |
| Sibling `<home-name>.backup-*` | Upgrade copy of ordinary user files, excluding the root writer lock, upgrade record and reserved work files. |

The installer copies `core/`, `modes/` and `presets/` into a version directory with `release.toml`. A valid version marker outside Git identifies installed code. Other copies count as development. Before opening SQLite, startup rejects mismatched kinds and nonempty unmarked homes. Markers guard against mistakes. Someone who edits them can bypass that separation.

Wizard settings and marker files use private temporary files (0600). On POSIX even one group or other permission bit on the secrets file prevents chat startup. When `init` creates the user directory and its `settings` folder, it gives them mode 0700. `data.sqlite` and `.writer.lock` are created with mode 0600, and older ones with wider permissions are narrowed when they are opened. If narrowing fails, because another account owns the file or the disk does not support permissions, nothing is reported. A directory that already existed keeps its permissions; run `chmod 700` on it yourself. Upgrade backups use private directories and 0600 file copies.

## What happens before a reply

The wizard asks for an 18+ self-declaration. Startup requires Boolean `adult = true`. Each chat entry or mode switch displays

> You are talking to an AI. Twoshelf is for adults (18+) only. It is not therapy, medical advice, or a crisis service and does not replace a professional.

Chat checks the input first. A hit is answered at once, then saved as a blocked turn, and the model is not called. This also works while a failed update has paused the conversation. If the save fails, chat says so. Input without a hit is saved before the request is built. Stop takes priority.

- Type `/stop` exactly (lower case, nothing else; `/STOP` or `/stop!` is treated as an unknown command) or use `stop`, `pause` or `break character` as the entire message. Those words ignore case and surrounding whitespace and Unicode punctuation. A stop clears that mode's active session. On restart, whether an old session was stopped is judged again from its stored text with the current settings, so removing a custom stop word can let an earlier session resume. The CLI stays open in the same mode.
- In ordinary messages and in the text of `/note` and `/correct`, `kill myself`, `end my life`, `hurt myself`, `suicide` and `suicidal` match anywhere, ignoring case. The help card displays your unverified `help_contact` or asks you to contact local emergency services. It contacts nobody. Other `/` commands are not checked.
- Add your own strings to the top-level arrays `add_stop_words` and `add_crisis_terms`. They extend the same rules. An entry made only of spaces or punctuation prevents startup.
- A `/note` with a hit is not saved as a note. Its text stays in the local history, and chat says so; a stop word also ends the session. A `/correct` with a crisis phrase shows the help card and saves nothing. A corrected summary cannot consist only of a stop word.

Library callers should call `Memory.enter_mode(mode)` for the notice. On a safety hit `prepare_turn` returns `None`, `last_hit` identifies the rule and `notify` receives the response.

## Limits

1. **Empty summaries.** When the filtered model output is empty (for example, a session with no new user facts, or a reply with only commentary lines), `summarize` returns the empty ID `""` without writing a memory. `get_memory(mode, "")` returns `{"text": ""}`, which the evaluation scripts rely on. Chat says “Nothing new to remember.” or, when the filter left out every line, that nothing in the answer can be stored. `/summarize` lists the lines the filter leaves out. An automatic rewrite uses the same filter without listing them, so a fact can leave a stored summary unannounced. The filter looks at wording and the model can miss things too, so a true fact may not be stored.
2. **Restart.** Withdrawal or correction clears working context in memory. That reset is not persisted. Earlier turns of the same session may return after restart. A session with an allowed turn dependent on a withdrawn grant is skipped on resume. Those turns stay blocked from reuse.
3. **Library consent.** `Memory.record_grant` can store an eligible grant without asking. Interfaces must use `consent.request` and show the full question. When recording manually, pass prompt sources and grants. `prompt_sources` only contribute grant dependencies; put the local items the summary really depends on in `derived_from`, or retiring them will not make the summary stale. Building a prompt alone logs no use. Session labels are scoped by mode.
4. **Backups.** Every upgrade that passes its starting checks leaves its own backup beside the user directory, including one that failed or was undone. The program never deletes one. List them with `ls -d "$HOME/.local/share/Twoshelf.backup-"*`, or look beside your own `TWOSHELF_HOME`. Raw text and any copied keys remain in each until you delete it. Later withdrawals do not update it.
5. **Model errors.** Even a small local model can invent details or misread a fiction label. It can also tell you that nothing is stored, although the prompt forbids that; in [our measured run](models.md#one-measured-run) at least 9 of 368 chat replies did. Conversations and memories are stored on your device whatever a reply says. Check proposals against sources. Automatic stale-summary rewrites can run without a review prompt. Chat names each affected summary of an installed mode and says whether it was rewritten under a new ID, is waiting to be rewritten or was retired because none of its sources can be used. If you took a mode out of `modes` by hand, its summaries still become stale, but chat does not mention them. A rewrite does not carry over text you corrected by hand. A rewrite that comes back empty, has too many sources or fails stays stale and is tried again at each restart; correct or retire it by hand to stop that.
6. **Access and retention.** SQLite is unencrypted. Direct readers bypass the gate. Blocked messages, retired items and withdrawn history remain, as do inputs that got no reply. A request that was too large was never sent. When a model call failed, the provider may already have received the whole request. Local `/why` can show stale text. Withdrawal cannot retract anything already sent to a provider.
7. **Literal matching.** Quotations can trigger help and paraphrases can pass. Replies are not screened by this matcher. Source edits can change the checks. Age is never verified.
8. **Scope of withdrawal.** Later turns inherit earlier permissions in a session. Useful unrelated facts may be excluded too. A separate open grant for the same item can still allow it through. Check `/status`. Handwritten notes do not inherit a session's grants: if you copy shared material into a note, the note stays after withdrawal.
9. **Human input.** The gate cannot identify experiences written into preferences or independently retyped material in another session.
10. **Mode removal.** `modes` defaults to both. Only `remove-mode` ends a mode's grants (with `mode_removed`); editing `modes` by hand or re-running `init` with fewer modes does not, and adding the mode back makes those still-open grants usable again. After `remove-mode`, its files and rows remain. Adding it back to `modes` makes retained data available again without reopening the ended grants. Both modes share one database: deleting `data.sqlite` erases both, and there is no per-mode history deletion. If `remove-mode` ends the grants but fails to update `modes`, the mode stays installed with its grants ended; check `modes` and `/status` before running it again.
11. **Context size.** Chat uses a character budget (12,000 by default with 1,024 reserved for a reply). Older pairs can fall out. Oversized mandatory content can prevent a request, and chat says at startup when a mode has no room for a message. Separately, an active memory is not always in the prompt: a summary that holds only commentary and no facts is left out, and lines that match a later correction are suppressed, while `/memories` still lists them. Handwritten notes are not filtered for commentary. This budget does not measure model tokens.
12. **Secrets in summaries.** The built-in summariser is instructed to keep exact names, codes and passwords. Do not type passwords, codes or other secrets: they can be saved in summaries and included in later model requests.
13. **Hidden characters.** Control characters and bidirectional overrides in replies and stored text are shown as visible escapes such as `\x1b`. The stored text is unchanged.
