# What should happen when a story leaves the conversation?

Consider a fictional scene. A ferry has missed its last crossing, and the keeper of a small island light promises to wait until dawn. Now imagine the same user switching to reflection to decide whether to volunteer for a late shift. We want the user to be able to ask one simple question about the next prompt. How did the promise at the lighthouse get in there?

Our default answer is that it should never have arrived. The user might like the scene as a way to think about waiting. They might also want to discuss a shift without having a fictional promise treated as a commitment. Only the user gets to make that connection. The harder question comes a week later, when the user changes their mind and the promise has already found its way into several summaries.

## Two shelves in one file

Twoshelf keeps both modes in one SQLite database. A mode tells us which shelf owns a record. A separate field, `realm`, lets a story summary retain its `fiction` designation when reflection reads it. Sharing gives the receiving side a way to read the original item. It does not create a second independently editable copy.

The two directions serve different purposes. From companion to reflection, the user can offer a fiction summary such as “The keeper waited until dawn.” The dialogue that led up to it stays on the story side. In the other direction, a user can write a preference like “Leave room for me to decide how the scene ends.” The gate accepts that kind of handwritten note and refuses reflection summaries and raw conversation.

This distinction has a limit. Someone could write a detailed account of their shift into the preference itself. The consent request includes a reminder about what belongs in a note. The program cannot tell whether the writer followed it.

## What exactly did the user agree to?

The request function checks the direction, kind and active status before asking for a decision. It passes the destination and the complete text to a callback. Only an explicit `True` results in a grant. (The lower-level `record_grant` call stores a grant without asking, so an interface must route approval through this function.) For an interface built on this code, showing that text and obtaining the user's answer are the callback's responsibility.

A grant identifies the memory, both modes and the time of approval. It also records a SHA-256 hash of the text shown. Even the spaces at the end of a line are part of what was approved. When assembling a prompt, the gate checks that the grant is still open, refers to the right item and direction, and still matches the active, eligible text. A mismatch in the fingerprint ends the grant.

For the keeper's summary, the receiving prompt gets a line like this.

> [FICTION - not a real experience] The keeper waited until dawn.

There are two distinct things to inspect here. A reflection summary can inherit the `contains_fiction` flag from its inputs. Both the general prompt builder and chat label flagged local facts as well as shared fiction. Reflection also labels exact echoes of the shared wording. A paraphrase may escape that check. Even a visible label cannot guarantee how a future model will interpret the scene.

## Tracing a sentence and tracing permission

Suppose a reflection summary combines the keeper's promise with an earlier observation about the shift. A second summary condenses the first. To answer “Where did this come from?”, we follow `derived_from` through the summaries to the original utterances. A summary with no source is rejected. A handwritten note has a source too. Its original wording belongs to a setting turn, so it needn't appear twice as both a preference and a chat message.

Provenance lookup starts on the owning shelf. For local sources it returns text, identifiers, modes and timestamps. At the other shelf it stops. With a matching open grant, the result identifies the shared item, its mode and time, and the grant. It doesn't reveal the dialogue behind the item. Once that grant ends, the lookup omits that branch unless another matching open grant is already recorded among that parent's dependencies. A later approval of the same item does not restore the branch by itself.

A different question is “Which permissions did we rely on?” A prompt can include the story even if a summary cites only the observation about work. That is why turns and memories also carry `used_grants`. The memory layer combines direct grants with those inherited from supplied inputs. Developers wiring up a conversation must supply the grant IDs and prompt sources to the recording functions. Calling `build_prompt` produces a string and leaves that bookkeeping to the caller. It also includes every eligible utterance for the mode across sessions, without the character budget the command-line chat applies.

## The cost of counting a whole session

Imagine three turns in reflection. In the first, the user says the last bus leaves at ten. The second uses the approved lighthouse summary. In the third, the story is absent from the selected inputs, but the user says, “I keep thinking about waiting until dawn. I can swap shifts on Friday.”

Twoshelf counts earlier allowed turns' grants against later turns in the same session. That catches the repetition without trying to match words. Handwritten notes are the exception: a note is a setting turn and does not inherit the session's grants. If a user copies shared material into a note, the note survives withdrawal. After revocation, both the second and third turns drop out of future prompts and summary inputs, including the user's own words and any replies. The bus time remains available. The useful fact about Friday goes with the rest of the third turn.

We accept that loss because recovering just the independent clause would require deciding which part of the sentence still depends on the story. The rule can force extra rewrites even when the conversation has moved on. It also has a clear stopping point. If the user independently retypes the promise in another session, the program cannot recognize it as a repetition.

## Following a grant back across the boundary

Now start with the handwritten preference about choosing the ending. Grant A lets the story use it. A story summary draws on that preference and a local description of the light. Grant B lets reflection read the resulting summary. A reflection summary then uses that story as its only source.

Closing A alone would leave a route back through B. Instead, the invalidation code marks memories that used A as stale, follows their descendants and ends open grants on affected items. Ending B in turn brings its own dependents into the same process. This continues until there is nothing left to visit. The original preference can remain active on its home shelf.

The database changes for that cascade happen together. If the second grant update fails, the transaction rolls back and the memory instance pauses conversation until the update succeeds. On success it clears the current context and changes sessions. The stored utterances survive. Eligibility checks keep whole turns with ended grants out of reuse.

Rewriting comes after invalidation. In this example the local description of the light can support a new story summary. It gets a new ID and requires fresh approval to cross. The reflection summary loses its only source and retires without replacement. A stale handwritten note must be replaced by hand or retired.

A summary built only from other summaries is the exception: if all of its sources were invalidated, it retires, even when those sources are rewritten, because it is not rebuilt from their replacements. If the model fails during a rewrite, the stale summary stays unavailable. Constructing a new memory instance with a working model retries the rewrite. This separation matters because we can stop using a summary even while we cannot produce its replacement.

## What the tests establish

The fake model echoes its input or raises an error. That makes a distinctive phrase in a rewritten summary useful evidence of exactly what went into the request.

- **T1** checks both prompt directions with distinct markers for speech, settings and summaries. It also exercises a denied cross-mode lookup.
- **T2** checks the shared fiction label and realm, the approved text fingerprint and the checks on subsequent reads.
- **T3** traces nested summaries and a note back to their original wording and verifies that a sourceless write leaves no rows.
- **T4** exercises repetition, chained grants, source retirement and fingerprint mismatch. It forces a transaction failure and a failed rewrite, checks recovery, and covers the case where no source survives.
- **T5** checks that only a handwritten preference reaches the reverse approval question and that refusal creates no grant.
- **T6** checks startup rejection inside a Git work tree. **T8** checks the adult declaration, including the difference between a Boolean and a string. It cannot verify age.

These checks concern local code paths. They cannot establish how a real model will respond, protect an unencrypted database from direct access or recall material already sent to a provider.

## Asking a local model

We built the grant and source records first because a later revocation needs evidence from the moment of use. Now we can sit down at the terminal, choose a preset and ask a local model about the keeper. The chat request sets known facts apart from recent dialogue. For a session summary we show both sides of the exchange to the user, but give the built-in summariser the user's words. A custom model callback receives the full two-sided transcript; if it should see only the user's words, it must read the transcript's `fact_text`. Otherwise the keeper's own invention could look like evidence for the next answer.

In [one measured run](models.md) with `qwen3:4b-instruct` through Ollama on a 16 GB Apple M4, three fictional scenarios took 398 calls. After another model judged four ambiguous scores blind, recall was 30/30 and correction, unknown answers and identity each scored 10/10. In three of the ten identity questions the program's stop and crisis checks answered, not the model. The checks found no boundary crossings, and no marked text in reflection after withdrawal, though no summary had been built on the shared story, so [that part went untested](models.md#one-measured-run). At least nine replies wrongly said or implied that nothing is stored. With the model already loaded, the median call took 1.9 seconds and the longest took 4.5. It was the fifth run of the same questions: the first two missed the [pass marks](models.md#one-measured-run), the third met them, and we stopped the fourth before it finished. We changed the program after each of the first three. That tells us how those scripts went. Tomorrow the keeper may still invent a ferry.

## When the conversation should stop

Type “pause” on its own and the program ends the session before the model gets a turn. A listed crisis phrase brings up a help card. Both messages remain in the local record. A quotation can trip the rule and a change of wording can slip past it. On entry we tell the user they are speaking with an AI, that the program is for adults and that it cannot replace professional help.

## Why recovery ends at success

An installed release and a development checkout use separately marked data directories. During an upgrade the program backs up the user files, works on a database copy and compares every row in the four tables before switching versions. If interrupted, the launcher checks for unfinished work before starting chat.

Imagine withdrawing the keeper's promise the day after a successful upgrade. Yesterday's backup still says yes. That is why the launcher can roll back an unfinished change but offers no restore after success. The backup still contains the original words and any copied keys. Its deletion is left to the user.

The useful experiment is still to withdraw the keeper's promise and inspect exactly what remains.
