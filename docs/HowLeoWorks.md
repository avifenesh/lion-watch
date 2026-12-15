# How Leo works

[Leo](../README.md) runs a SwiftUI companion above your other windows and a Python worker under your Mac account. The two communicate over pipes. The worker schedules checks, reads sessions, asks Codex for decisions and saves the results. Quitting the app stops the worker. Opening at login is optional.

## Before the first check

A fresh install starts off with only the local Mac selected. **Choose sessions** connects to the selected machines to find open agents. Leo shows the titles and lets you exclude individual sessions. This step uses no model and saves no check. He remembers your exclusions. New sessions on enabled machines join automatically after activation.

**Turn Leo on** gives Leo authority to check sessions and send routine replies. The widget shows the time since the last completed check. **Off** stops new checks, chat and replies and persists across restarts. A reply already accepted by another session can’t be recalled.

## From a request to a reply

1. **Collect.** Leo lists loaded, non-ephemeral Codex threads using the owner’s local control socket and inspects live panes on owned tmux sockets. He reads recent messages, goals, corrections, queue state, pending questions and available background job information. An optional read-only lookup of recent Codex history fills gaps in turn summaries.
2. **Compare.** Leo compares progress with your written goal, **Set intent** note and standing instructions. He checks for paused work, active jobs, questions, missing verification and changes of direction. An idle prompt alone is insufficient evidence of completion.
3. **Decide.** A direct preference can resolve a routine question. For an inferred response a fresh Codex thread receives that session’s evidence, your standing instructions and a limited resource summary. Leo checks the decision against the source instructions and the current state. He can ask an agent to verify a result, resume unfinished work or return to scope.
4. **Deliver.** Before sending, Leo checks the session identity, version, input state and queue again. If you’re typing a reply in Leo, he holds automatic replies to that session. He reserves a receipt before sending to reduce duplicate deliveries across restarts.
5. **Check back.** A successful send establishes delivery. Leo checks the next result for progress. If a session repeatedly needs the same answer, Leo can bring it to you. Status opens the saved report without starting a new review.

Leo tries to leave a running job alone. It can take several checks to classify ambiguous work. Closed or unreachable sessions can remain visible with their last known status for up to 12 hours. Click **Mark complete** to resolve a specific observed version. New work invalidates that choice.

## What reaches you

A question appears beside Leo without taking keyboard focus. Click the reply field to type, then use the arrow or Command-Return. You can also open a session from Status. A changed prompt blocks an old draft until you review it.

Routine fields in a form can be answered together. If one fact is missing, Leo can ask you for it and submit the set after rechecking the form. Secret fields, multiple personal decisions and requests for broader privileges stay in the original app. **Open in Codex** is available for local Codex threads. Closing a banner leaves the decision in Status. **Dismiss** acknowledges that occurrence.

Open **History → Messages sent** to see the instruction, the reason and the delivery result. **Skipped** means a precondition changed. **Verify** means Leo could not confirm delivery. Check the original conversation before retrying.

## Session boundaries

- **Codex.** Leo can steer a running turn, start a follow-up on a loaded thread or answer a pending non-secret request. Linked subtasks are read-only. Changes in the local app-server protocol or history schema can reduce coverage.
- **tmux.** Leo checks the socket owner, pane identity, foreground program and prompt. He verifies the pasted text before pressing Return in a supported agent. Automatic responses require linked instructions or explicit scope. Claude and Antigravity adapters use process-linked records when available. For OpenCode, use **Set intent** since a title alone cannot establish ownership of a conversation. An unmatched Codex pane stays out of automatic review, even if a control socket disappears.
- **Shells.** Automatic checks use program names. **Read latest** requests a bounded capture for you. A selected ordinary shell accepts a deliberate, single-line manual paste without Return.
- **Permission requests.** For a pending Codex command, Leo can approve one recognized read-only diagnostic such as `/usr/bin/uname -m` if it fits the assignment. The thread, turn, command, working directory and pending request must still match. See the [literal allowlist and request checks](../Backend/sessions.py). Shell wrappers, network grants and persistent permission changes are outside this path.

An instruction to another agent can cause that agent to use its own permissions. Leo’s checks are conservative heuristics and model judgments. They can be wrong. Keep the underlying sessions’ own approvals and access controls in place. Use only trusted accounts, local tools and SSH destinations.

## What the model can use

Leo uses your signed-in Codex CLI and its usage allowance. Background review can group short excerpts from several eligible sessions. The review thread can stage a proposed message. The separate decision and routing threads have no Leo tools. Chat exposes nine scoped tools.

| Tools | Purpose |
| --- | --- |
| `list_sessions`, `list_tmux` | Find sessions and agent panes in the current sample. |
| `read_session`, `read_tmux` | Read bounded information about an eligible session. |
| `read_machines`, `read_actions` | Inspect machine readings, reservation information and recent delivery receipts. |
| `write_session`, `write_tmux` | Prepare a draft for review. |
| `delegate_task` | Propose an assignment to a named session. A separate check verifies the destination and extracts the instruction from your chat message before delivery. |

The reviewer runs in an ephemeral, read-only Codex thread. The worker requests disabled shell, web search and connector features. This restriction applies to Leo’s own reasoning process. It does not limit what an existing destination agent can do. Review [the model bridge](../Backend/brain.py), [the decision checks](../Backend/decisions.py) and [the delivery path](../Backend/engine.py).

## Data and retention

Leo uses written instructions and does not record audio. Session titles, selected messages, excerpts of visible agent output, your notes, chat and relevant machine details may go to Codex. Filters catch common credential patterns and can miss private information. Exclude sensitive sessions before activation and avoid putting secrets in notes, chat or machine labels.

The private directory at `~/Library/Application Support/Leo/` contains `watch.sqlite3`, local settings and optional machine configuration. The directory uses mode `0700` and the journal uses `0600`. It is not separately encrypted. Saved checks contain summaries and machine readings. Full terminal logs stay out of the journal. Previous reports remain unchanged when you exclude a session.

On completed checks, Leo retains up to 10,000 snapshots or 14 days, whichever is shorter. Delivery receipts last 30 days. Chat retains up to 120 entries or 14 days. Settings, explicit exclusions and notes persist. Keep this directory, exported diagnostics and real session screenshots out of public issues.

## Testing

`./verify.sh` runs offline Python tests, a private tmux fixture and native macOS interaction checks. The gallery renders the production views over a [test backdrop](../Tests/Showcase.swift) using [fictional data](../Tests/fixture.py). The images land in `.build/gallery/`. No screenshot of your desktop is needed.

`./verify.sh --live` also samples the local Mac with a temporary journal, exercises a disposable Codex conversation, tests chat against a recording transport and answers a temporary terminal agent. It requires a working Codex login and can consume usage. The live test checks behavior on those examples. It cannot establish how often decisions will be correct on different work.

For a one-time sample of this Mac with no SSH, model review or messages, run the following from the repository. Treat the output as private.

```sh
umask 077
mkdir -p .build
/usr/bin/python3 -EsBu Backend/service.py --once --local-only \
  --home .build/diagnostics > .build/check.jsonl
```
