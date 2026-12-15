"""Private stdio service owned by the widget. Does not listen on the network."""

import argparse
import fcntl
import json
import os
import queue
import signal
import sys
import threading
import time
from pathlib import Path

from common import line, now
from engine import Engine


def emit(data):
    sys.stdout.write(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def serve(engine):
    commands = queue.Queue()
    shutdown = threading.Event()
    barrier = threading.RLock()
    pending = set()

    def stop(*_):
        if shutdown.is_set():
            return
        shutdown.set()
        engine.cancel()
        commands.put({"op": "quit"})

    def reader():
        try:
            for raw in sys.stdin:
                try:
                    msg = json.loads(raw)
                    if not isinstance(msg, dict):
                        continue
                    op = msg.get("op")
                    if op == "quit":
                        break
                    if op == "hold" and isinstance(msg.get("id"), str):
                        engine.hold(msg["id"], bool(msg.get("active")))
                        continue
                    if op == "send" and isinstance(msg.get("id"), str):
                        engine.hold(msg["id"], True)
                    # An in-flight check may have older instructions. Invalidate it before
                    # acknowledging a change in authority, visibility or routing.
                    if op == "choice" or (
                        op == "prefs" and set(msg.get("values", {})).intersection({"enabled", "hosts", "rules"})
                    ):
                        with barrier:
                            pending.add(id(msg))
                        engine.cancel()
                    commands.put(msg)
                except (TypeError, ValueError):
                    continue
        finally:
            stop()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threading.Thread(target=reader, daemon=True).start()
    engine.publish()
    while True:
        due = not engine.cancelled.is_set() and engine.prefs["enabled"] and now() >= engine.next_check
        try:
            msg = commands.get(timeout=0 if due else 0.75)
        except queue.Empty:
            if not due:
                if (
                    engine.brain.last_use
                    and time.monotonic() - engine.brain.last_use >= 180
                    and engine.brain.proc
                ):
                    engine.brain.stop()
                continue
            msg = {"op": "check"}
        if msg["op"] == "quit":
            break
        if shutdown.is_set() and msg["op"] not in ("prefs", "choice"):
            continue
        try:
            engine.command(msg)
            if engine.active:
                engine.active = ""
                if not engine.cancelled.is_set():
                    engine.publish()
        except Exception as exc:  # noqa: BLE001 - isolate every UI command and return an error frame
            engine.active = ""
            if msg.get("op") == "check":
                engine.next_check = now() + min(60, engine.prefs["interval"])
            if not shutdown.is_set() and (not engine.cancelled.is_set() or msg["op"] != "check"):
                engine.publish()
                cause = (
                    "Cancelled. Check the session before retrying."
                    if engine.cancelled.is_set() and msg["op"] in ("send", "chat")
                    else line(exc, 280)
                )
                emit(
                    {
                        "type": "error",
                        "error": cause or "Could not complete this action.",
                        "op": msg.get("op", ""),
                    }
                )
        finally:
            with barrier:
                if id(msg) in pending:
                    pending.remove(id(msg))
                    if not pending and not shutdown.is_set():
                        engine.cancelled.clear()
    return 0


def main():
    os.umask(0o077)
    os.environ["PATH"] = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + str(Path.home() / ".local/bin")
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default=str(Path.home() / "Library/Application Support/Leo"))
    parser.add_argument("--once", action="store_true", help="Read-only snapshot, never send messages")
    parser.add_argument(
        "--local-only", action="store_true", help="Skip Codex review, sends and all SSH connections"
    )
    args = parser.parse_args()
    home = Path(args.home)
    home.mkdir(mode=0o700, exist_ok=True, parents=True)
    with open(home / "watch.lock", "a") as keep:
        try:
            fcntl.flock(keep, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            emit({"type": "error", "error": "Another Leo monitor is already running."})
            return 2
        engine = Engine(home, emit, local_only=args.local_only)
        try:
            if args.once:
                if engine.config_error:
                    emit({"type": "error", "error": engine.config_error})
                    return 2
                engine.prefs.update(enabled=True)
                engine.check(allow_writes=False)
                return 0
            return serve(engine)
        finally:
            engine.close()


if __name__ == "__main__":
    raise SystemExit(main())
