# Who knows the dog's name?

These are CLI excerpts from one offline `python3 -m examples.demo` run. All events are fictional. The demo supplies the replies. Setup, captions, request dumps and some commands are omitted; the [README](../README.md#try-the-offline-demo-without-a-model) shows the full output. Among the omitted commands are the `/summarize` before `/revoke` that stores a reflection summary, `m_7b9ec38d35004ac99bc178850bbe777e`, the `/why` after `/revoke` that still prints that stale summary from the local database, and the restart that rewrites it. Use your own IDs when trying the commands.

## Companion

```text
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
```

## Reflection before sharing

```text
companion> /mode reflection
You are talking to an AI. Twoshelf is for adults (18+) only. It is not therapy, medical advice, or a crisis service and does not replace a professional.
Now in reflection mode.
reflection> What is the dog's name?
[Demo model] I don't have a name.
```

## Approve one item, trace it and withdraw

Use the memory ID for sharing and tracing. Use the grant ID to withdraw. The demo simulates a failed rewrite during withdrawal.

```text
reflection> /share m_6f84243c88fd4bd4935f2ec0da78b6b1
Share with reflection?
[Demo model] The keeper's dog is called Brindle.
Share this exact text? [y/N] yes
Shared. Grant g_34af89b790594166a5262d6884930888. End it with /revoke g_34af89b790594166a5262d6884930888.
reflection> What is the dog's name now?
[Demo model] In the story, the dog is Brindle.
reflection> /why m_6f84243c88fd4bd4935f2ec0da78b6b1
m_6f84243c88fd4bd4935f2ec0da78b6b1 was shared from companion with your approval at 2026-12-24T12:00:48.495944+00:00 (g_34af89b790594166a5262d6884930888). It was written at 2026-12-24T12:00:48.494554+00:00. Its sources are not shown here.
reflection> /revoke g_34af89b790594166a5262d6884930888
[Demo model] Simulated rewrite failure. Restart to retry.
Summary m_7b9ec38d35004ac99bc178850bbe777e (reflection) is waiting to be rewritten and is not used until then.
Revoked g_34af89b790594166a5262d6884930888. Working context cleared.
reflection> What is the dog's name after withdrawal?
[Demo model] I don't have a name.
reflection> /quit
```
