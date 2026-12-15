# Leo

I built Leo because a quiet terminal tells me very little. The tests might have passed, the agent might be waiting for an answer, or the job might still be queued for a GPU. Finding out meant opening every session on every machine.

**Leo is an always-on-top lion for macOS who follows up on your Codex and tmux sessions.** He answers routine questions from your instructions, checks unfinished work and brings you the decisions he can’t make.

[![Leo floats above a mountain landscape and asks which entrance the group booked for a trail map. The widget shows one question, the last check, Status, GPUs and chat.](docs/leo.png)](docs/leo.png)

*The Mac app running with fictional sessions and readings. [Reproduce the screenshots](Tests/UIHarness.swift) with `./verify.sh`.*

## What I want Leo to handle

| What happens | What Leo does |
| --- | --- |
| I asked for an offline test. An agent asks whether it should wait for a real GPU. | Leo can tell it to use a mock and check that missing readings stay distinct from zero. |
| An agent stops after writing the code. I also asked it to run the tests. | Leo checks the original request and the latest result. He can ask that session to run the outstanding tests and then check back. |
| A render is still queued. The GPU reads 0%. | Leo shows activity, reservations and waiting jobs separately. A lease can explain why the job hasn’t started. |
| A map is ready, but the meeting point is missing. | Leo asks me which entrance I booked. I can answer beside the lion without switching windows. |

The first example is a [live integration test](Tests/live_smoke.py). It uses a disposable tmux pane. The other examples illustrate the decisions Leo is designed to make. He can misread the task, so every delivery has a [receipt](docs/decisions.png).

## Get started

Use an Apple silicon Mac running macOS 14 or later, Xcode Command Line Tools, `/usr/bin/python3` 3.9 or newer and a signed-in Codex CLI. Install tmux for terminal sessions. Linux machines are optional.

```sh
git clone https://github.com/avifenesh/lion-watch.git
cd lion-watch
./build.sh install
open "$HOME/Applications/Leo.app"
```

This builds and signs the app locally. Quit an older copy before installing an update.

1. **[Leo starts off.](docs/welcome.png)** Click the lion, then **Choose sessions** to list open agents and exclude any you want to keep out of review. A fresh install knows only this Mac.
2. **Turn Leo on** when you’re ready. He can send short excerpts to your signed-in Codex account and reply to eligible sessions automatically. New sessions on enabled machines join automatically. [Read the privacy and delivery rules](docs/HowLeoWorks.md) before using him with sensitive work.
3. **Drag the lion** to move him. Click **Status** for the latest saved report or the speech bubble to chat. Right-click for settings. Checks start two minutes apart by default, adjustable from 30 seconds to an hour.

## One click from the work

| [Status](docs/sessions.png) | [Machines](docs/machines.png) |
| --- | --- |
| [![Saved summaries of a question, running tasks and a queued render](docs/sessions.png)](docs/sessions.png) | [![Five example machines with GPU loads, reservations, a waiting job and an offline host](docs/machines.png)](docs/machines.png) |

- **Status** opens the last completed check immediately. [Open a session](docs/session.png) to read the latest text, set its intent or reply. Use **Set intent** to leave an instruction such as “Wait for me before resuming.”
- **Chat** handles requests such as “What’s waiting for me?” and “Tell Audio cleanup to check the final two recordings for clipping.” Ask for a draft if you want to edit it first.
- **GPUs** shows which machines are online. Open a [machine](docs/machine-render.png) for processes, CPU and GPU load, memory, temperatures, power and queues. [Add a Linux host over SSH](docs/Machines.md).
- **History** keeps past checks and the messages Leo sent, why he sent them and whether delivery was confirmed. The power button stops new checks and replies. Saved reports remain available.

## Verify it yourself

```sh
./verify.sh          # Offline tests, private tmux fixtures and native Mac windows
./verify.sh --live   # Also exercises your Codex login and samples local hardware
```

The live checks use disposable conversations and an isolated tmux socket for delivery. They can consume Codex usage. [Read the test boundaries](docs/HowLeoWorks.md#testing) or inspect the [first-run privacy tests](Tests/test_release.py).

[Apache License 2.0](LICENSE) · [How Leo works](docs/HowLeoWorks.md) · [Machine configuration](docs/Machines.md)
