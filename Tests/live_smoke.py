"""Optional Codex integration. Uses synthetic text and disposable targets exclusively."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Backend"))
import policy
from brain import Brain, Tools, server_command
from common import now
from engine import Engine, Transport
from sessions import pane_entry, pane_list
from test_tmux import TmuxTests
from test_watch import Collector, example
from wire import CodexSocket


def test_conversation(root):
    # An ephemeral server supports turn/start and turn/steer without persisting a test thread.
    path = root / "test.sock"
    cmd = server_command(shutil.which("codex"))
    cmd[2:3] = ["--listen", "unix://" + str(path)]
    p = subprocess.Popen(
        cmd, cwd=root, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        for _i in range(80):
            if path.exists():
                break
            time.sleep(0.08)
        with CodexSocket(path, timeout=15) as owner:
            setup = owner.rpc(
                "thread/start",
                {
                    "ephemeral": True,
                    "sandbox": "read-only",
                    "approvalPolicy": "never",
                    "threadSource": "leo_test",
                    "cwd": str(root),
                    "environments": [],
                    "selectedCapabilityRoots": [],
                    "baseInstructions": "Answer only these synthetic test prompts with one word. No tools.",
                },
            )
            tid = setup["thread"]["id"]

            def message(text):
                return {
                    "threadId": tid,
                    "clientUserMessageId": str(uuid.uuid4()),
                    "input": [{"type": "text", "text": text, "text_elements": []}],
                }

            with CodexSocket(path, timeout=10) as peer:
                assert tid in set(peer.loaded())
                turn = peer.rpc("turn/start", dict(message("Reply BLUE"), effort="low"))["turn"]
                sent = peer.rpc("turn/steer", dict(message("Correction. Reply GREEN"), expectedTurnId=turn["id"]))
                assert sent["turnId"] == turn["id"]
                deadline = time.monotonic() + 55
                answer = ""
                while time.monotonic() < deadline:
                    m = owner.receive(deadline)
                    if m.get("method") == "item/completed" and m["params"]["item"].get("type") == "agentMessage":
                        answer = m["params"]["item"].get("text", "")
                    if m.get("method") == "turn/completed":
                        break
                assert answer.strip() == "GREEN", answer[:80]
                print("PASS Live Codex peer listed, started, steered and read a disposable thread")
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()


def test_dynamic_tools(root):
    agent = Brain(root / "private")
    fixture = [
        {
            "id": "local:codex:fixture",
            "kind": "codex",
            "title": "Export chart",
            "tool": "Codex",
            "state": "question",
            "user": ["Use a blue title."],
            "writable": True,
            "question": "Which color for the title?",
            "progress": ["The chart is ready."],
        }
    ]
    try:
        tools = Tools(fixture, [])
        agent.run(
            "chat",
            "Call list_sessions, then read_session on the first id. Use write_session "
            "to draft the exact words 'Use a blue title.' for that id.",
            tools,
        )
        assert all(k in tools.calls for k in ("list_sessions", "read_session", "write_session")), tools.calls
        assert tools.proposals == {"local:codex:fixture": "Use a blue title."}, tools.proposals
        print("PASS Chat staged an owner-reviewable draft using list, read and write")
    finally:
        agent.stop()


def test_delegation(root):
    # Use the real routing model, with a recorder that cannot reach a user's session.
    row = example(
        title="Fleet checks",
        state="running",
        running=True,
        question="",
        options=[],
        original="Build and test a dashboard.",
        user=["Build and test a dashboard."],
        progress=["Implementing the GPU usage pane."],
    )
    target = Collector(row)
    events = []
    service = Engine(root / "chat", events.append, target)
    try:
        service.set_preferences({"enabled": True})
        sample = service.check(allow_writes=False)
        assert not sample["notices"]
        service.chat("Tell the Fleet checks session to run its offline display tests now.")
        assert len(target.deliveries) == 1, service.journal.chat()[-1]
        delivery = target.deliveries[0]
        assert delivery["ref"]["id"] == row["id"] and delivery["ref"]["mode"] == "delegate"
        assert "offline" in delivery["text"].lower()
        assert "Sent" in service.journal.chat()[-1]["body"]
        print("PASS Named chat assignment reached the isolated delivery recorder")
        service.chat("What did you just tell the Fleet checks session?")
        assert "offline" in service.journal.chat()[-1]["body"].lower()
        assert len(target.deliveries) == 1
        print("PASS Chat read the receipt without a second delivery")
    finally:
        service.close()


def test_automatic_reply(inferred=False):
    test = TmuxTests()
    test.setUp()

    class PrivateTransport(Transport):
        def snapshot(self, hosts, cancel):
            meta = [{"host": "local", "online": True, "gpus": [], "sampled": now()}]
            return meta, [pane_entry(test.path, pane_list(test.path)[0], "local")], []

        def call(self, host, request):
            assert host == "local" and request["op"] == "send"
            assert request["ref"]["socket"] == test.label
            return super().call(host, request)

    try:
        prompts = (
            [
                "Should I mock missing telemetry or wait for a real GPU?",
                "For missing wattage, should the test expect a dash or zero?",
            ]
            if inferred
            else []
        )
        row = test.launch(str(test.bin), str(test.dest), *prompts)
        assert row["state"] == "question" and row["writable"]
        service = Engine(test.root / "Leo", lambda event: None, PrivateTransport())
        try:
            service.set_preferences({"enabled": True})
            before = dict(row, state="running", question="", version="prior", running=True)
            service.current = {"sessions": [policy.state_view(before, None, None, "", now() - 120)]}
            intent = (
                "Test how the dashboard handles offline hosts. Unknown measurements must stay distinct from true zero."
                if inferred
                else "Use a blue title."
            )
            service.journal.choice(row["id"], "note", intent)
            check = service.check()
            assert not check["notices"], check["notices"]
            for _ in range(20):
                if test.dest.exists():
                    break
                time.sleep(0.05)
            if inferred:
                assert test.dest.exists(), check["sessions"][0]
                assert not check["sessions"][0]["alert"]
                assert "mock" in test.dest.read_text().lower(), test.dest.read_text()
                again = service.check()
                assert not again["notices"], again["notices"]
                assert not again["sessions"][0]["alert"], again["sessions"][0]
                messages = test.dest.read_text().splitlines()
                assert len(messages) == 2 and ("dash" in messages[1].lower() or "—" in messages[1]), messages
                assert all(a["reason"] and a["status"] == "sent" for a in service.journal.actions())
                print("PASS Two different inferred decisions reached a temporary agent, no owner interruption")
                return
            assert test.dest.exists() and test.dest.read_text().strip() == "Use a blue title.", (
                "No matching reply"
            )
            assert len(service.journal.actions()) == 1 and service.journal.actions()[0]["status"] == "sent"
            print("PASS A saved preference reached only the temporary tmux pane and has a receipt")
        finally:
            service.close()
    finally:
        test.tearDown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        test_conversation(Path(tmp))
        test_dynamic_tools(Path(tmp))
        test_delegation(Path(tmp))
        test_automatic_reply()
        test_automatic_reply(inferred=True)
