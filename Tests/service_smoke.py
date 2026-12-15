"""Exercise the installed Python worker against local, read-only live samples."""

import argparse
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Backend"))


class Worker:
    def __init__(self, path, home):
        self.replies = queue.Queue()
        self.p = subprocess.Popen(
            ["/usr/bin/python3", "-EsBu", str(path), "--home", str(home), "--local-only"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={
                k: v for k, v in os.environ.items() if k in ("HOME", "USER", "TMPDIR", "LOGNAME", "LANG", "PATH")
            },
        )
        threading.Thread(target=self.consume, daemon=True).start()

    def consume(self):
        for raw in self.p.stdout:
            self.replies.put(json.loads(raw))
        self.replies.put(None)

    def send(self, **command):
        self.p.stdin.write((json.dumps(command) + "\n").encode())
        self.p.stdin.flush()

    def expect(self, test, timeout=12):
        end = time.monotonic() + timeout
        while True:
            event = self.replies.get(timeout=max(0.1, end - time.monotonic()))
            if event is None:
                raise RuntimeError("Unexpected exit " + self.p.stderr.read().decode()[:300])
            if event["type"] == "error":
                raise RuntimeError(event["error"])
            if test(event):
                return event

    def state(self, test=lambda r: True):
        return self.expect(lambda r: r["type"] == "state" and test(r))

    def quit(self):
        try:
            if self.p.poll() is None:
                self.send(op="quit")
                self.p.stdin.close()
                self.p.wait(timeout=8)
        finally:
            if self.p.poll() is None:
                self.p.kill()
                self.p.wait()
            assert self.p.returncode == 0, self.p.stderr.read().decode()[:300]


def test(path):
    with tempfile.TemporaryDirectory() as home:
        a = Worker(path, home)
        try:
            first = a.state()
            assert first["snapshot"] is None and not first["prefs"]["enabled"]
            assert set(first["prefs"]) == {"enabled", "hosts", "rules", "interval", "notify"}
            assert not first["activated"] and first["prefs"]["hosts"] == ["local"]
            print("PASS Clean install starts off and knows only this Mac")
            conflict = subprocess.run(
                ["/usr/bin/python3", "-EsBu", str(path), "--home", home],
                input=b"",
                capture_output=True,
                timeout=6,
                check=False,
            )
            assert conflict.returncode == 2 and b"already running" in conflict.stdout
            print("PASS Single monitor per journal")
            a.send(op="prefs", values={"enabled": True})
            a.expect(lambda r: r["type"] == "phase")
            a.send(op="prefs", values={"enabled": False})
            off = a.state(lambda r: not r["prefs"]["enabled"])
            assert not off["history"] and not off["actions"] and not off["next"]
            print("PASS Power off while checking")
            a.send(op="prefs", values={"enabled": True})
            result = a.state(lambda r: bool(r["snapshot"]))
            snap = result["snapshot"]
            assert len(snap["machines"]) == 1 and snap["machines"][0]["online"]
            m = snap["machines"][0]
            assert m["cpu"] is not None and m["gpus"] and m.get("memoryTotal")
            print(
                "PASS Local-only check, {:.0f}% CPU, {}°C, {} W, GPU {}%".format(
                    m["cpu"], m.get("cpuTemp"), m.get("systemWatts"), m["gpus"][0]["util"]
                )
            )
            assert not result["actions"] and not snap["reviewed"]
            assert first["prefs"]["interval"] == 120
            assert result["next"] == snap["started"] + first["prefs"]["interval"]
            a.send(op="prefs", values={"interval": 175})
            after = a.state(lambda r: r["prefs"]["interval"] == 175)
            assert after["next"] == snap["started"] + 175
            print("PASS Interval update")
            a.send(op="prefs", values={"enabled": False})
            a.state(lambda r: not r["prefs"]["enabled"])
            a.send(op="load", id=snap["id"])
            old = a.expect(lambda r: r["type"] == "past")
            assert old["snapshot"] == snap
            print("PASS History available while off")
        finally:
            a.quit()
        b = Worker(path, home)
        try:
            state = b.state()
            assert not state["prefs"]["enabled"] and state["prefs"]["interval"] == 175
            assert state["snapshot"] == snap and len(state["history"]) == 1 and not state["actions"]
            print("PASS Saved power, interval, summary and readings after restart")
        finally:
            b.quit()
        print("PASS Clean exit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=ROOT / "build/Leo.app")
    test(parser.parse_args().app / "Contents/Resources/Backend/service.py")
