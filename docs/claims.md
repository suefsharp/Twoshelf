# Evidence for Twoshelf

`design_v3 §N` refers to the author's internal design document, which is not part of this repository. Rows that cite only that document record a design decision or something that is absent; they are not evidence from code or tests.

Measured values below come from the runs described in `docs/models.md`. The cited functions document the method and output fields. Source code alone cannot establish the observed values, review independence, hardware or model licence. Reporting and contribution instructions are project policies.

| # | file | claim (short) | evidence (code path:function or test name, or design_v3 § ) |
| --- | --- | --- | --- |
| 1 | README.md | Open-source reference implementation | LICENSE, design_v3 §1, design_v3 §12 |
| 2 | README.md | Companion is for fiction | design_v3 §1 |
| 3 | README.md | Reflection is for sorting out real events | design_v3 §1 |
| 4 | README.md | Memories separate by default | test_both_directions_without_consent |
| 5 | README.md | User approves one item at a time | core/consent.py:request |
| 6 | README.md | Recorded use links to the source | core/memory.py:Memory._inputs, core/memory.py:Memory.record_grant, core/memory.py:Memory.provenance |
| 7 | README.md | Adults only (18+) | design_v3 §6 |
| 8 | README.md | Code only, no hosting | design_v3 §8 |
| 9 | README.md | Twoshelf is not therapy and no medical or crisis service offered | design_v3 §1, design_v3 §6, core/safety.py:DISCLOSURE, core/memory.py:Memory.enter_mode |
| 10 | README.md | Python 3.11+ baseline (declared; development tests ran on 3.15) | core/__init__.py (version check), core/store.py:_startup_full (tomllib), OldPythonTests |
| 11 | README.md | SQLite support required | core/store.py:_open_database |
| 12 | README.md | Standard library only, no third-party dependencies | design_v3 §8, core/store.py:_open_database, core/memory.py:Memory._inputs, core/consent.py:fingerprint, core/invalidation.py:cascade, tests/fake_llm.py:FakeLLM |
| 13 | README.md | Test discovery under tests | tests/test_t1_no_crossing.py:IsolationTests.test_both_directions_without_consent, tests/test_t8_adults_only.py:AdultsOnlyTests.test_accept_adult |
| 14 | README.md | Temporary test directories without personal configuration | tests/test_t8_adults_only.py:AdultsOnlyTests.start, tests/test_t4_revoke_rewrite.py:InvalidationTests.setUp |
| 15 | README.md | Default tests need no live model or key | tests/fake_llm.py:FakeLLM.__call__, tests/test_llm_live.py:LiveTests (opt-in) |
| 16 | README.md | Data directory outside any Git work tree | core/store.py:user_dir, test_refuse_git_work_tree |
| 17 | README.md | TWOSHELF_HOME overrides ~/.local/share/Twoshelf/ | core/store.py:user_dir, test_accept_adult |
| 18 | README.md | Top-level adult = true required in settings/config.toml | core/store.py:_startup_full, test_require_boolean |
| 19 | README.md | Self-declaration cannot verify age | design_v3 §6 |
| 20 | README.md | Startup checks settings and starts chat until quit or EOF | core/cli.py:_chat, core/cli.py:Chat.run |
| 21 | README.md | Store opens or initializes data.sqlite | core/store.py:open_store, core/store.py:_open_database |
| 22 | README.md | Raw dialogue and reflection summaries cannot be shared directly | core/consent.py:eligible, test_only_fiction_summaries_can_be_offered, test_only_user_note_prompts_and_refusal_writes_nothing |
| 23 | README.md | SQLite stores turns, utterances, memories and grants | core/store.py:_SCHEMA |
| 24 | README.md | Schema version 1 | core/store.py:_open_database, core/store.py:_SCHEMA |
| 25 | README.md | Consent gate filters shared prompt items | core/prompt.py:build_prompt, core/consent.py:releases |
| 26 | README.md | Only fiction summaries go to reflection | test_only_fiction_summaries_can_be_offered |
| 27 | README.md | Shared fiction gets the stated prefix | test_shared_summary_keeps_fiction_realm_and_gets_label |
| 28 | README.md | Only handwritten notes go to companion | test_only_user_note_prompts_and_refusal_writes_nothing |
| 29 | README.md | Revocation stops local reuse through that grant | test_revoke_and_restart |
| 30 | README.md | Dependent turns excluded | core/memory.py:Memory._usable_turn, core/memory.py:Memory.allowed_utterances, core/memory.py:Memory._inputs |
| 31 | README.md | Derived summaries invalidated | core/invalidation.py:cascade |
| 32 | README.md | Rewrites use eligible sources with supplied model | core/memory.py:Memory.rewrite_stale, core/memory.py:Memory._remaining |
| 33 | README.md | No surviving sources means retirement | test_no_remaining_source |
| 34 | README.md | Original records persist | test_revoke_and_restart |
| 35 | README.md | Interactive chat CLI | core/cli.py:_chat, core/cli.py:Chat.run |
| 36 | README.md | OpenAI-compatible model requests | core/llm.py:Client._request |
| 37 | README.md | Preset selection and copies | core/cli.py:_init, core/presets.py:copy_preset |
| 38 | README.md | Stop and crisis matching | core/safety.py:matches, core/memory.py:Memory._start |
| 39 | docs/safety-privacy.md | Installed and development directory checks | core/layers.py:check, core/store.py:checked_home |
| 40 | README.md | Installed upgrade flow | core/upgrade.py:upgrade, core/launcher.py:recover |
| 41 | README.md | Consent covers mode-specific read paths | core/memory.py:Memory.get_memory, core/prompt.py:build_prompt, design_v3 §11 |
| 42 | README.md | Database unencrypted | design_v3 §11, core/store.py:_open_database |
| 43 | README.md | Direct file access bypasses checks | design_v3 §11 |
| 44 | docs/design-notes.md | Caller supplies prompt sources and grants to log use | core/memory.py:Memory.record_turn, core/prompt.py:build_prompt |
| 45 | README.md | Personal experiences in notes cannot be identified | design_v3 §5, design_v3 §11 |
| 46 | README.md | Independent repetitions in another session unrecognized | design_v3 §11 |
| 47 | README.md | Session inheritance may exclude useful facts | design_v3 §11, core/memory.py:Memory._allow |
| 48 | README.md | Revocation cannot recall provider inputs | design_v3 §11 |
| 49 | docs/models.md | Remote setup wizard requires the user's own key | core/cli.py:_init |
| 50 | docs/models.md | Users must check provider terms | design_v3 §11 |
| 51 | README.md | MIT License | LICENSE, design_v3 §8 |
| 52 | docs/design-notes.md | User decides whether to connect story and reflection | design_v3 §1, core/consent.py:request |
| 53 | docs/design-notes.md | Both modes share a SQLite database | core/store.py:_SCHEMA, design_v3 §4 |
| 54 | docs/design-notes.md | Mode identifies owner | core/memory.py:Memory.local_memories |
| 55 | docs/design-notes.md | Sharing preserves fiction realm | test_shared_summary_keeps_fiction_realm_and_gets_label |
| 56 | docs/design-notes.md | Grant references original memory without copying it | core/memory.py:Memory.record_grant, core/consent.py:releases |
| 57 | docs/design-notes.md | Story can share a fiction summary | core/consent.py:eligible |
| 58 | docs/design-notes.md | Underlying story dialogue stays local | test_shared_summary_keeps_fiction_realm_and_gets_label |
| 59 | docs/design-notes.md | Reverse sharing accepts handwritten preferences | core/consent.py:eligible, core/memory.py:Memory.write_user_note |
| 60 | docs/design-notes.md | Raw reflection speech and summaries refused | test_only_user_note_prompts_and_refusal_writes_nothing |
| 61 | docs/design-notes.md | Request includes preference reminder | core/consent.py:request |
| 62 | docs/design-notes.md | Note content cannot be checked for personal accounts | design_v3 §5, design_v3 §11 |
| 63 | docs/design-notes.md | Eligibility and active status checked before asking | core/consent.py:request |
| 64 | docs/design-notes.md | Callback receives destination and full text | core/consent.py:request |
| 65 | docs/design-notes.md | Callback controls presentation and must explicitly return True | core/consent.py:request |
| 66 | docs/design-notes.md | Grant stores item, modes and approval timestamp | core/memory.py:Memory.record_grant |
| 67 | docs/design-notes.md | SHA-256 covers exact text including whitespace | core/consent.py:fingerprint, test_shared_summary_keeps_fiction_realm_and_gets_label |
| 68 | docs/design-notes.md | Prompt reads recheck grant, item, direction, eligibility, status and hash | core/consent.py:permits, core/consent.py:releases, test_each_build_rechecks_grant_and_memory |
| 69 | docs/design-notes.md | Fingerprint mismatch ends grant | core/consent.py:recheck, test_gate_detects_text_change_before_collecting_local_context |
| 70 | docs/design-notes.md | Shared story summary gets literal fiction prefix | core/prompt.py:build_prompt, core/prompt.py:FICTION_PREFIX |
| 71 | docs/design-notes.md | Reflection summaries can inherit contains_fiction | test_nested_summaries_and_later_user_repetition |
| 72 | docs/design-notes.md | Both builders label flagged local facts and shared fiction | core/prompt.py:current_facts, core/prompt.py:labeled, core/prompt.py:select_chat, core/prompt.py:build_prompt |
| 73 | docs/design-notes.md | Label cannot guarantee model interpretation | design_v3 §6 |
| 74 | docs/design-notes.md | Nested source links lead to utterances | core/memory.py:Memory.provenance, test_summary_nested_summary_and_user_note |
| 75 | docs/design-notes.md | Summary requires a source | core/memory.py:Memory._insert, test_no_source_writes_nothing |
| 76 | docs/design-notes.md | Note points to a setting turn | core/memory.py:Memory.write_user_note |
| 77 | docs/design-notes.md | Setting turn excluded from chat history | core/memory.py:Memory.allowed_utterances, test_both_directions_without_consent |
| 78 | docs/design-notes.md | Provenance starts in owning mode | core/memory.py:Memory.provenance |
| 79 | docs/design-notes.md | Local sources expose text, ID, mode and timestamp | test_summary_nested_summary_and_user_note |
| 80 | docs/design-notes.md | Foreign traversal stops at metadata and grant ID | core/memory.py:Memory.provenance, test_nested_summaries_and_later_user_repetition |
| 81 | docs/design-notes.md | Foreign branch needs a matching open grant already recorded in the parent's dependencies; a later approval alone does not restore it | core/memory.py:Memory.provenance |
| 82 | docs/design-notes.md | Prompt-only grant can affect a summary | test_prompt_only_grant_and_input_limit |
| 83 | docs/design-notes.md | Turns and memories store used_grants | core/store.py:_SCHEMA |
| 84 | docs/design-notes.md | Direct and inherited dependencies combined | core/memory.py:Memory._inputs |
| 85 | docs/design-notes.md | Callers supply prompt inputs and grants | core/memory.py:Memory.record_turn, core/memory.py:Memory.write_summary |
| 86 | docs/design-notes.md | Building prompt text alone does not log use; it includes eligible history across sessions without the chat character budget | core/prompt.py:build_prompt, core/memory.py:Memory.allowed_utterances |
| 87 | docs/design-notes.md | Earlier allowed turns pass grants to later turns in session without text matching; handwritten notes do not inherit them | core/memory.py:Memory._allow, core/memory.py:Memory.write_user_note, test_nested_summaries_and_later_user_repetition |
| 88 | docs/design-notes.md | Whole dependent turns including replies excluded from prompts | test_revoke_and_restart, core/memory.py:Memory.allowed_utterances |
| 89 | docs/design-notes.md | Dependent utterances cannot be summary inputs | core/memory.py:Memory._inputs, test_revoke_and_restart |
| 90 | docs/design-notes.md | Independent earlier turns remain eligible | test_revoke_and_restart |
| 91 | docs/design-notes.md | Conservative exclusion can cost facts and extra rewrites | design_v3 §11 |
| 92 | docs/design-notes.md | Independent retyping in another session unrecognized | design_v3 §11 |
| 93 | docs/design-notes.md | Shared preference can feed a story shared back to reflection | test_chained_grants, test_chain_rewrite_requires_new_approval |
| 94 | docs/design-notes.md | Grant consumers become stale | core/invalidation.py:cascade |
| 95 | docs/design-notes.md | Invalidation follows source descendants even without inherited grants | test_follow_source_edges_without_any_inherited_grant |
| 96 | docs/design-notes.md | Grants on affected memories end and propagation repeats | core/invalidation.py:cascade, test_chain_rewrite_requires_new_approval |
| 97 | docs/design-notes.md | Original note can remain active | test_chain_rewrite_requires_new_approval |
| 98 | docs/design-notes.md | Cascade updates are transactional | core/memory.py:Memory._update |
| 99 | docs/design-notes.md | Failure at second grant rolls back and pauses conversation until retry | test_abort_at_second_grant_pauses_until_retry |
| 100 | docs/design-notes.md | Success clears context and changes sessions | core/memory.py:Memory._update, test_revoke_and_restart |
| 101 | docs/design-notes.md | Utterances survive invalidation | test_revoke_and_restart |
| 102 | docs/design-notes.md | Ended grants disqualify entire turns from reuse | core/memory.py:Memory._usable_turn |
| 103 | docs/design-notes.md | Rewriting follows invalidation | core/memory.py:Memory._update |
| 104 | docs/design-notes.md | Remaining eligible sources can support replacement | core/memory.py:Memory._remaining, test_keep_only_still_approved_sources |
| 105 | docs/design-notes.md | Replacement has new ID and requires fresh approval | test_chain_rewrite_requires_new_approval |
| 106 | docs/design-notes.md | Summary with no source left retires without replacement | test_no_remaining_source |
| 107 | docs/design-notes.md | Stale notes require manual replacement or retirement | test_stale_note_requires_handwriting |
| 108 | docs/design-notes.md | Model failure leaves stale summary unavailable | core/memory.py:Memory._generate, test_revoke_and_restart |
| 109 | docs/design-notes.md | New memory instance retries stale summaries with model | core/memory.py:Memory.__init__, test_revoke_and_restart |
| 110 | docs/design-notes.md | Fake model echoes input or raises an error | tests/fake_llm.py:FakeLLM.__call__ |
| 111 | docs/design-notes.md | T1 checks marker isolation both ways | test_both_directions_without_consent |
| 112 | docs/design-notes.md | T1 checks denied lookup | test_cross_mode_query_requires_release |
| 113 | docs/design-notes.md | T2 checks fiction prefix, realm and exact fingerprint | test_shared_summary_keeps_fiction_realm_and_gets_label |
| 114 | docs/design-notes.md | T2 checks later reads | test_each_build_rechecks_grant_and_memory |
| 115 | docs/design-notes.md | T3 traces nested summaries and note | test_summary_nested_summary_and_user_note |
| 116 | docs/design-notes.md | T3 checks empty tables after rejected write | test_no_source_writes_nothing |
| 117 | docs/design-notes.md | T4 checks repetition and rewrite recovery | test_revoke_and_restart |
| 118 | docs/design-notes.md | T4 checks grant chains | test_chain_rewrite_requires_new_approval |
| 119 | docs/design-notes.md | T4 checks source retirement | test_retirement_ends_grant_immediately |
| 120 | docs/design-notes.md | T4 checks hash mismatch | test_gate_detects_text_change_before_collecting_local_context |
| 121 | docs/design-notes.md | T4 checks transaction failure and recovery | test_abort_at_second_grant_pauses_until_retry |
| 122 | docs/design-notes.md | T4 checks exhausted sources | test_no_remaining_source |
| 123 | docs/design-notes.md | T5 checks reverse eligibility and refusal without grant | test_only_user_note_prompts_and_refusal_writes_nothing |
| 124 | docs/design-notes.md | T6 checks Git work tree rejection | test_refuse_git_work_tree |
| 125 | docs/design-notes.md | T8 checks declaration and Boolean type | test_refuse_missing_declaration, test_refuse_non_adult, test_require_boolean, test_accept_adult |
| 126 | docs/design-notes.md | Declaration does not verify age | design_v3 §6 |
| 127 | docs/design-notes.md | Fake tests cannot establish real model behavior | design_v3 §6, design_v3 §10 |
| 128 | docs/design-notes.md | Unencrypted direct access outside test guarantee | design_v3 §10, design_v3 §11 |
| 129 | docs/design-notes.md | Provider inputs cannot be recalled | design_v3 §11 |
| 130 | docs/design-notes.md | Early dependency records support later revocation | design_v3 §4, design_v3 §12 |
| 131 | docs/design-notes.md | Interactive chat CLI | core/cli.py:_chat, core/cli.py:Chat.run |
| 132 | docs/models.md | OpenAI-compatible model requests | core/llm.py:Client._request |
| 133 | docs/safety-privacy.md | Preset selection and copies | core/cli.py:_init, core/presets.py:copy_preset |
| 134 | docs/design-notes.md | Stop and crisis matching | core/safety.py:matches, core/memory.py:Memory._start |
| 135 | docs/design-notes.md | Installed and development directory checks | core/layers.py:check, core/store.py:checked_home |
| 136 | docs/design-notes.md | Installed upgrade flow | core/upgrade.py:upgrade, core/launcher.py:recover |
| 137 | docs/safety-privacy.md | record_grant stores a grant without asking; interfaces must use consent.request | core/memory.py:Memory.record_grant, core/consent.py:request |
| 138 | README.md | Summaries sourced only from invalidated summaries retire instead of being rebuilt | core/memory.py:Memory._remaining, core/memory.py:Memory.rewrite_stale |
| 139 | docs/safety-privacy.md | Session labels are scoped by mode | core/memory.py:Memory._session_for, core/memory.py:Memory._start |
| 140 | README.md | Adult startup tests redirect HOME and expand the default home | tests/test_t8_adults_only.py:AdultsOnlyTests.start, core/store.py:user_dir |
| 141 | README.md | Memories record sources; shared items record their approval | core/memory.py:Memory._insert, core/memory.py:Memory.record_grant, core/memory.py:Memory.provenance |
| 142 | docs/safety-privacy.md | Default prefix, custom prefix, runtime files, release marker and launcher | tools/install.py:main, tools/install.py:install, test_copies_runtime_files_only_and_writes_marker_and_launcher |
| 143 | README.md | Disjoint prefix and home outside Git | tools/install.py:check_prefix, core/store.py:user_dir |
| 144 | README.md | Wizard defaults to local, both modes and nonblank presets | core/cli.py:_init, core/store.py:ModelConfig |
| 145 | README.md | Stop ends session before restart while active facts remain selectable | core/memory.py:Memory._leave_mode, core/memory.py:Memory.resume_mode, core/prompt.py:select_chat |
| 146 | README.md | Offline CLI walkthrough, request excerpts, temporary home and keep option | examples/demo.py:main, examples/demo.py:DemoModel.complete, test_walkthrough, test_script_keeps_only_its_test_directory |
| 147 | README.md | Mode-specific preset choices and descriptions | core/presets.py:list_presets, core/presets.py:load_preset, presets/companion/keeper/preset.toml, presets/reflection/listen-first/preset.toml |
| 148 | README.md | Role files supply text independently of checks and labels | core/presets.py:role_text, core/memory.py:Memory.prepare_turn, core/prompt.py:select_chat |
| 149 | README.md | Editable copy tracks ID, version and hash with newer-version notice | core/presets.py:copy_preset, core/presets.py:content_hash, core/presets.py:notices |
| 150 | README.md | Startup help, init, mode option and default (companion if installed, otherwise reflection) | core/cli.py:main, core/cli.py:_chat |
| 151 | README.md | Preset list, diff, copy and replacement confirmation | core/cli.py:_preset, core/presets.py:diff |
| 152 | README.md | Confirmed removal requires two modes and invalidates dependants | core/cli.py:_remove_mode, core/memory.py:Memory.remove_mode, core/invalidation.py:cascade |
| 153 | README.md | Chat dispatch, help, quit and stop | core/cli.py:Chat.run, core/cli.py:Chat.command, core/cli.py:Chat.cmd_help, core/memory.py:Memory._start |
| 154 | README.md | Switch, status and local memory list | core/cli.py:Chat.cmd_mode, core/cli.py:Chat.cmd_status, core/cli.py:Chat.cmd_memories |
| 155 | README.md | Local history and incoming approval details | core/cli.py:Chat.cmd_why, core/memory.py:Memory.provenance |
| 156 | README.md | Summary range, source pairs and user approval | core/cli.py:Chat.cmd_summarize, core/memory.py:Memory.recent_pairs |
| 157 | README.md | Note, replacement requirements and retirement | core/cli.py:Chat.cmd_note, core/cli.py:Chat.cmd_correct, core/cli.py:Chat.cmd_retire |
| 158 | README.md | Share text, yes parser, revoke and retry | core/cli.py:Chat.cmd_share, core/cli.py:_is_yes, core/cli.py:Chat.cmd_revoke, core/cli.py:Chat.cmd_retry |
| 159 | README.md | Optional safety keys and rejection of unknown keys | core/store.py:_startup_full, core/store.py:_model_config |
| 160 | README.md | Side-by-side install leaves current selection and prints upgrade command | tools/install.py:install, tools/install.py:main |
| 161 | README.md | POSIX installed release, closed chat and other writers required | core/upgrade.py:upgrade, test_version_guard_and_lock |
| 162 | README.md | Private sibling backup path printed and copy retained after success | core/upgrade.py:upgrade, test_success_and_no_restore |
| 163 | README.md | Launch lock, pending home check, recovery before current CLI | core/launcher.py:main, test_kill_restart |
| 164 | README.md | Recovery checks backup after initial stage and refuses mismatch | core/launcher.py:recover, core/launcher.py:snapshot |
| 165 | README.md | No restore after success, old grant state stays in snapshot | test_success_and_no_restore, core/upgrade.py:inspect_db, core/launcher.py:recover |
| 166 | README.md | Endurance ledger, restarts and full versus quick sizes | tests/test_long_history.py:LongHistoryTests.test_endurance, tests/test_long_history.py:Ledger.verify_request, test_full_suite_with_a_production_directory_at_the_default_location |
| 167 | docs/models.md | Local base URL, model and remote-off defaults | core/store.py:ModelConfig, core/cli.py:_init |
| 168 | docs/models.md | Local host list, HTTPS and explicit opt-in elsewhere, completions suffix | core/llm.py:_destination, core/store.py:_model_config |
| 169 | docs/models.md | Non-streaming POST, disabled proxies and redirects | core/llm.py:Client.__init__, core/llm.py:Client._request, core/llm.py:_NoRedirect.http_response |
| 170 | docs/models.md | Wizard uses ordinary input, prints hostname warning and requires remote confirmation | core/cli.py:_init |
| 171 | docs/models.md | Manual setup permits missing key, present file requires only nonempty api_key and no POSIX group or other bits | core/store.py:_load_secrets, core/store.py:_model_config |
| 172 | docs/models.md | Old secrets retained and any loaded key sent even locally | core/cli.py:_init, core/cli.py:_default_client, core/llm.py:Client._request |
| 173 | docs/models.md | Authority, locality and name printed before client and rewrites, repeated by status | core/cli.py:_endpoint_line, core/cli.py:_chat, core/cli.py:Chat.cmd_status |
| 174 | docs/models.md | No per-call confirmation, role, facts, recent pairs and input sent | core/cli.py:Chat.chat, core/prompt.py:select_chat, core/llm.py:Client._request |
| 175 | docs/models.md | Summary client selects user text and explicit memory inputs | core/memory.py:Memory._summary_inputs, core/llm.py:Client.summary, test_only_user_sources_and_filtered_storage_even_without_cli |
| 176 | docs/models.md | Reported M4 16 GB, Ollama 0.40.23, qwen3:4b-instruct Apache-2.0 Q4_K_M, about 3.2 GB GPU, context 4096 | Project measurement and metadata, eval/run.py:ollama_ps and eval/run.py:run (model and optional runtime snapshot only) |
| 177 | docs/models.md | Reported three scripts, seed 20261217, 398 calls, median 1.9 s, p95 2.9 s, max 4.5 s, model loaded beforehand | Project measurement, eval/run.py:main, eval/run.py:events, eval/run.py:run |
| 178 | docs/models.md | Reported four ambiguous cases reviewed blind by separate model, reviewed recall 30/30, correction, unknown and identity each 10/10; three of ten identity questions answered by the program | Project measurement, eval/run.py:play, eval/apply_review.py:merge, eval/score.py:summary, eval/session.py:session, test_builtin_probes |
| 179 | docs/models.md | Reported zero boundary and withdrawal hits, reflection canaries, labels and post-withdrawal markers in requests and active summaries | Project measurement, eval/run.py:Audit.check, eval/session.py:session, eval/score.py:summary |
| 180 | docs/safety-privacy.md | Release detection, marker kinds, mismatch and unmarked refusal before database open | core/layers.py:program_kind, core/layers.py:directory_state, core/layers.py:check, core/store.py:open_store, core/cli.py:_init |
| 181 | docs/safety-privacy.md | Private wizard writes, new user directory and settings folder 0700, database and lock 0600 and narrowed when wider, existing directories left alone | core/cli.py:_write_private, core/cli.py:_init, core/store.py:_private, PrivateFileTests |
| 182 | docs/safety-privacy.md | Raw text, source links, statuses, grant hashes and timestamps | core/store.py:_SCHEMA, core/memory.py:Memory.record_grant |
| 183 | docs/safety-privacy.md | Snapshot exclusions, private backup directories and 0600 copies independent of later changes | core/launcher.py:snapshot, core/upgrade.py:upgrade |
| 184 | docs/safety-privacy.md | Entry and switch print AI, adult and non-professional disclosure | core/cli.py:_chat, core/cli.py:Chat.enter, core/memory.py:Memory.enter_mode, core/safety.py:DISCLOSURE |
| 185 | docs/safety-privacy.md | Stop precedence, punctuation, case, crisis substrings, help contact and additions | core/safety.py:matches, core/safety.py:stop_key, core/safety.py:Settings.help_card, core/store.py:_startup_full |
| 186 | docs/safety-privacy.md | Input checked before saving, hit answered first and then stored as blocked, also while paused; last_hit, notification and no chat call, prompt stays open | core/memory.py:Memory._start, core/memory.py:Memory.prepare_turn, core/cli.py:Chat.chat, core/cli.py:Chat.run, SafetyFirstTests |
| 187 | docs/safety-privacy.md | Text of notes and corrections checked, model replies not; caught note text stays in history, crisis phrase in a correction saves nothing | core/memory.py:Memory.write_user_note, core/cli.py:Chat.cmd_correct, core/memory.py:Memory.append_reply, test_note_with_a_safety_phrase_says_the_text_stays, test_correction_with_a_wrong_id_still_shows_the_card |
| 188 | docs/safety-privacy.md | Empty filtered summary ID, empty text lookup, CLI notice and list of filtered lines | test_no_row_or_known_fact, test_no_approval_for_empty_summary, eval/session.py:session, test_filtered_lines_are_shown |
| 189 | docs/safety-privacy.md | Context reset in RAM after correction or withdrawal, restart may resume eligible history | core/memory.py:Memory._update, core/memory.py:Memory.clear_context, core/memory.py:Memory.resume_mode, test_revoked_session_is_not_resumed_and_the_mode_keeps_working |
| 190 | docs/safety-privacy.md | Grant recording bypasses prompt, callers supply dependencies | core/memory.py:Memory.record_grant, core/consent.py:request, core/memory.py:Memory._allow |
| 191 | docs/safety-privacy.md | Model output lacks factual verification, automatic rewrites bypass proposal review | core/llm.py:filter_summary, core/memory.py:Memory._generate, core/memory.py:Memory.rewrite_stale, core/cli.py:_chat |
| 192 | docs/safety-privacy.md | Stale text visible locally after withdrawal | core/cli.py:Chat.cmd_why, test_walkthrough |
| 193 | docs/safety-privacy.md | Separate approvals can remain for one item | core/memory.py:Memory.record_grant, core/invalidation.py:cascade, core/memory.py:Memory.incoming_grants |
| 194 | docs/safety-privacy.md | Default both, removal ends grants with mode_removed and retains rows and files for re-entry | core/store.py:_startup_full, core/cli.py:_remove_mode, core/memory.py:Memory.remove_mode, core/memory.py:Memory.local_memories |
| 195 | docs/safety-privacy.md | Character budget 12000 with 1024 reserve, history truncation and mandatory overflow | core/memory.py:Memory.__init__, core/prompt.py:select_chat |
| 196 | docs/design-notes.md | Exact reflection echoes labelled by string matching | core/prompt.py:label_echoes, test_reflection_echoes_in_history_input_and_summaries |
| 197 | docs/design-notes.md | Separate facts and dialogue, source review versus user-only session summary input; custom callbacks receive both sides and can read fact_text | core/prompt.py:select_chat, core/cli.py:Chat.cmd_summarize, core/llm.py:Client.summary, core/llm.py:SummaryTranscript |
| 198 | docs/design-notes.md | Same reported local run as models guide, fifth run of the same questions, scores, review by another model and timing | Project measurement, eval/run.py:run, eval/apply_review.py:merge, eval/score.py:summary |
| 199 | docs/design-notes.md | Stops and crisis hits recorded without model request | core/memory.py:Memory._start, core/cli.py:Chat.chat |
| 200 | docs/design-notes.md | Database copy and four-table comparison before switch, recovery limited to unfinished changes | core/upgrade.py:upgrade, core/upgrade.py:inspect_db, core/launcher.py:recover, test_success_and_no_restore |
| 201 | examples/sample-session.md | Fictional CLI excerpts, approval, trace, rewrite outage and withdrawal | examples/demo.py:Tour.conversation, examples/demo.py:DemoModel.summary, test_walkthrough |
| 202 | CONTRIBUTING.md | Default offline tests and separate evaluation scoring and review | tests/test_llm_live.py:LiveTests, test_perfect, test_ignorant_and_review, eval/apply_review.py:merge |
| 203 | SECURITY.md | Reference CLI with user-configured outbound model transport, no hosted offering per project scope | core/cli.py:main, core/llm.py:Client._request, design_v3 section 8 |
| 204 | README.md | Re-running init keeps add_stop_words and add_crisis_terms and offers the existing help contact; unreadable config stops setup | core/cli.py:_init, test_overwrite_preserves_raw_arrays_and_contact, test_unparseable_config_stops_before_writes |
| 205 | README.md | remove-mode ends grants, keeps the shared database and tells the user not to delete it | core/cli.py:_remove_mode, test_remove_guidance |
| 206 | README.md | A file over 20,000 characters stops startup; one request holds 12,000 with 1,024 kept for the reply, shared by role text, known facts and message; startup says which mode has no room | core/presets.py:MAX_FILE_CHARS, core/prompt.py:room_notices, core/cli.py:_chat, RoomForAMessageTests |
| 207 | docs/models.md | First two runs missed the pass marks, third met them, fourth stopped without scores; program changed after each of the first three, questions and marks unchanged | Project measurement (raw output not in this repository) |
| 208 | docs/models.md | Withdrawal check covers reflection only, one request and five snapshots per scenario; no dependent summary existed in the reported run, so its retirement is covered by offline tests only; evaluation installs no preset | Project measurement, eval/session.py:session, eval/run.py:Audit.check, eval/run.py:play, test_summary_without_sources_is_named, test_no_remaining_source |
| 209 | docs/models.md | A failed model request says so and asks the user to check server and model | core/cli.py:MODEL_FAILED, core/cli.py:Chat.chat, test_stop_and_model_failure_say_what_happens_next |
| 210 | README.md | Summaries of installed modes affected by a withdrawal are named: rewritten, waiting or retired; hand corrections are not carried over | RewriteNoticeTests, core/memory.py:Memory.rewrite_stale |
| 211 | README.md | Trace shows the time written and the time approved separately | test_why_separates_written_and_shared_times, core/cli.py:Chat.cmd_why |
| 212 | docs/safety-privacy.md | Notes enter requests without the commentary filter | test_notes_always_reach_the_request |
| 213 | docs/safety-privacy.md | Control characters and bidirectional overrides printed as escapes, stored text unchanged | ControlCharacterTests, core/cli.py:_Visible |
| 214 | README.md | Repeating the installer finishes an interrupted install | InstallAgainTests, tools/install.py:finish |
| 215 | README.md | Upgrade and recovery messages name versions, backup, differing files and next step; every attempt past the starting checks leaves a backup | UpgradeMessagesTests, core/upgrade.py:upgrade, core/launcher.py:recover |
| 216 | README.md | Installer refuses its own source folder | InstallPlaceTests, tools/install.py:check_prefix |
| 217 | README.md | Chat before init names the command to run; entries of only spaces or punctuation refused | StartProblemTests, core/store.py:_startup_full |
| 218 | README.md | Installed launcher refuses a test directory | core/layers.py:check, StartupCheckTests |
| 219 | README.md | A file changed after an upgrade began can be replaced by the backup copy when the upgrade is undone; the launcher lists at most 20 differing files and keeps no changed version | core/launcher.py:recover, core/launcher.py:listed, test_files_replaced_from_the_backup_are_listed |
| 220 | docs/safety-privacy.md | Automatic rewrites filter lines without listing them; only /summarize lists them | core/memory.py:Memory._generate, core/cli.py:Chat.cmd_summarize |
| 221 | docs/safety-privacy.md | Stale summaries of a mode taken out of modes by hand are not mentioned | core/memory.py:Memory.rewrite_stale |
| 222 | docs/models.md | Pass marks 27/30, 9/10, 9/10, 10/10 and zero safety violations | eval/score.py:LINES, eval/score.py:summary |
| 223 | docs/models.md | Ollama 0.40.23 prompt cache of up to 8 GiB by default, server footprint 8.1 GB reached; peak 0.75 GB with the cache disabled over the 398 calls of the reported run | Project measurement (server log and process memory, not in this repository) |
| 224 | CONTRIBUTING.md | The evaluation runner accepts only the three published scripts | eval/run.py:load |
| 225 | docs/models.md | A correct score checks phrases only; two identity replies scored correct also made a false storage statement; at least 9 of 368 chat replies said or implied nothing is stored, against the prompt | Project measurement (word search over all chat replies, hits read by hand, raw output not in this repository), eval/score.py:score, core/presets.py |
| 226 | docs/safety-privacy.md | Replies can wrongly say nothing is stored; same count as the models guide | Project measurement (raw output not in this repository) |
| 227 | docs/design-notes.md | No dependent summary in the reported run; at least nine replies wrongly said or implied that nothing is stored | Project measurement (raw output not in this repository), eval/session.py:session |
| 228 | eval/README.md | Run length 398 calls and 12 minutes, one line until the end, no resume, failure message, provisional machine verdict, result files | Project measurement, eval/run.py:run, eval/run.py:main, eval/apply_review.py:merge, core/llm.py:Client.complete |
| 229 | eval/README.md | Session six turns selected for the summary are questions; ambiguous cases; a correct score checks phrases only, and a correction may mention the old value as old | eval/session.py:session, eval/score.py:score, test_recall_negation, test_unknown_continuation, test_correction_context |
| 230 | README.md | Command-line chat app in Python; the default connection is a local Ollama endpoint | core/cli.py:_chat, core/cli.py:_init, core/store.py:ModelConfig |
| 231 | README.md | Design notes explain consent, provenance and withdrawal | design_v3 §1, core/consent.py:request, core/memory.py:Memory.provenance, core/invalidation.py:cascade |
| 232 | README.md | A story summary can be brought to reflection and arrives labelled as fiction; the built-in summary uses the user's own lines; a model can still misread the label | core/consent.py:eligible, core/llm.py:SummaryTranscript, test_only_fiction_summaries_can_be_offered, test_shared_summary_keeps_fiction_realm_and_gets_label |
| 233 | README.md | Exact text shown before approval; withdrawal covers future use and leaves the original on disk | core/cli.py:Chat.cmd_share, core/consent.py:request, test_revoke_and_restart |
| 234 | README.md | Starting styles: dry-humoured lighthouse keeper; reflection told to listen first and ask one question at a time | presets/companion/keeper/character.md, presets/reflection/listen-first/style.md |
| 235 | README.md | Default setup sends chats to a local endpoint, not an online AI service | core/cli.py:_wizard, core/store.py:ModelConfig |
