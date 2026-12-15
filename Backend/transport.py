"""Sample owner-configured routes. The remote collector runs from stdin and writes no files."""

import base64
import concurrent.futures
import contextlib
import functools
import json
import shlex
import subprocess
import threading
import zlib
from pathlib import Path

from common import Deferred, line, now
from fleet import Fleet
from fleet import route as checked_route
from metrics import machine
from sessions import deliver, local_sessions, read_session

ROOT = Path(__file__).resolve().parent
SSH = [
    "/usr/bin/ssh",
    "-T",
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=4",
    "-o",
    "ConnectionAttempts=1",
    "-o",
    "ServerAliveInterval=3",
    "-o",
    "ServerAliveCountMax=1",
    "-o",
    "ForwardAgent=no",
    "-o",
    "ForwardX11=no",
    "-o",
    "PermitLocalCommand=no",
    "-o",
    "ClearAllForwardings=yes",
    "-o",
    "ControlMaster=no",
    "-o",
    "ControlPath=none",
    "-o",
    "LogLevel=ERROR",
]
HELPER = (
    ROOT.parents[1] / "MacOS/leo-sensors"
    if ROOT.parent.name == "Resources"
    else ROOT.parent / ".build/leo-sensors"
)


def collect_host(host, request, helper="", before_submit=None):
    if request["op"] == "read":
        return {"detail": read_session(host, request["ref"])}
    if request["op"] == "send":
        return {
            "message": deliver(
                host,
                request["ref"],
                request["text"],
                request.get("automatic", False),
                request.get("paste", False),
                before_submit,
            )
        }
    if request["op"] not in ("check", "sessions"):
        raise ValueError("Unknown operation.")
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        work = pool.submit(local_sessions, host)
        warnings = []
        info = {"host": host, "online": True, "sampled": now(), "gpus": []}
        if request["op"] == "check":
            try:
                info = machine(host, helper, request.get("sensors", {}), local=bool(helper))
            except Exception as exc:  # noqa: BLE001 - isolate errors per host and data source
                warnings.append("Sensor error · " + line(exc, 120))
        try:
            sessions, extra = work.result()
            warnings.extend(extra)
            info["sessionsAvailable"] = not extra
        except Exception as exc:  # noqa: BLE001 - isolate errors per host and data source
            sessions = []
            info["sessionsAvailable"] = False
            warnings.append("Session error · " + line(exc, 120))
        return {"machine": info, "sessions": sessions, "warnings": warnings}


@functools.lru_cache(maxsize=1)
def remote_source():
    import inspect

    modules = ["common", "wire", "metrics", "adapters", "sessions"]
    src = "import sys, types, concurrent.futures, json\n"
    for module in modules:
        code = (ROOT / (module + ".py")).read_text()
        src += (
            f"m = types.ModuleType({module!r})\nsys.modules[m.__name__] = m\n"
            f"exec(compile({code!r}, m.__name__, 'exec'), m.__dict__)\n"
        )
    src += (
        "from common import Deferred, line, now\nfrom metrics import machine\n"
        "from sessions import deliver, local_sessions, read_session\n"
    )
    src += inspect.getsource(collect_host)
    src += """
try:
    result = collect_host(host, request)
    print('LEO1 ' + json.dumps(result, ensure_ascii=True, allow_nan=False))
except Deferred as exc:
    print('LEO1 ' + json.dumps({'deferred': line(exc, 240)}))
except Exception as exc:  # noqa: BLE001 - isolate errors per host and data source
    print('LEO1 ' + json.dumps({'error': line(exc, 240)}))
"""
    return base64.b64encode(zlib.compress(src.encode(), 6)).decode()


def payload(host, request):
    # Code and user data occupy separate values. Quotes and shell characters in messages stay JSON.
    data = base64.b64encode(json.dumps([host, request], ensure_ascii=True).encode()).decode()
    return (
        f"import base64, zlib, json\nhost, request = json.loads(base64.b64decode({data!r}))\n"
        f"exec(compile(zlib.decompress(base64.b64decode({remote_source()!r})), 'leo_probe', 'exec'))\n"
    ).encode()


def route_command(route):
    route = checked_route(route)
    command = "python3 -I -B -"
    for h in reversed(route[1:]):
        command = shlex.join(SSH + [h, command])
    return SSH + [route[0], command]


def error_message(raw):
    msg = raw.lower()
    if "verification failed" in msg or "identification has changed" in msg:
        return "SSH host key could not be verified"
    if "permission denied" in msg:
        return "SSH access denied"
    if "timed out" in msg:
        return "SSH timed out"
    if "route to host" in msg or "network is unreachable" in msg:
        return "No route to host"
    if "refused" in msg:
        return "SSH connection refused"
    if "python3" in msg:
        return "Remote Python is unavailable"
    return "No response over SSH"


class Transport:
    def __init__(self, fleet=None):
        self.fleet = fleet or Fleet()
        self.active = set()
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.routes = {}
        self.composing = None

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            for p in list(self.active):
                if p.poll() is None:
                    with contextlib.suppress(ProcessLookupError):
                        p.terminate()

    def _remote(self, host, request, route):
        with self.lock:
            if self.cancelled.is_set():
                raise ValueError("Monitoring cancelled.")
            proc = subprocess.Popen(
                route_command(route), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            self.active.add(proc)
        try:
            try:
                out, err = proc.communicate(payload(host, request), timeout=11 if len(route) > 1 else 8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise ConnectionError("SSH timed out") from None
            data = [s[5:] for s in out.splitlines() if s.startswith(b"LEO1 ")]
            if proc.returncode or not data:
                raise ConnectionError(error_message(err.decode("utf-8", "replace")))
            result = json.loads(data[-1])
            if "deferred" in result:
                raise Deferred(line(result["deferred"], 230))
            if "error" in result:
                raise ValueError(line(result["error"], 230))
            return result
        finally:
            with self.lock:
                self.active.discard(proc)

    def call(self, host, request):
        def before_submit():
            if self.cancelled.is_set():
                raise ValueError("Monitoring cancelled.")
            if request.get("automatic") and self.composing and self.composing(request["ref"]["id"]):
                raise Deferred("You have a draft in progress.")

        before_submit()
        if host not in self.fleet.names:
            raise ValueError("Unrecognized host.")
        if request["op"] == "check":
            request = dict(request, sensors=self.fleet.sensors[host])
        if host == self.fleet.local:
            return collect_host(host, request, str(HELPER), before_submit)
        routes = self.fleet.routes[host]
        preferred = self.routes.get(host, routes[0])
        for route in [preferred] + [other for other in routes if other != preferred]:
            before_submit()
            try:
                result = self._remote(host, request, route)
            except ConnectionError as exc:
                if request["op"] == "send":
                    raise ValueError("Delivery uncertain. Verify the session before retrying.") from exc
                if route != preferred or len(routes) == 1 or "key" in str(exc):
                    raise
                continue
            if request["op"] in ("check", "sessions"):
                self.routes[host] = route
            return result
        raise ConnectionError("No configured route responded.")

    @staticmethod
    def validate_sample(host, result):
        # Bind remote claims to the machine that was actually contacted.
        if result["machine"]["host"] != host:
            raise ValueError("Mismatched machine identity.")
        ids = set()
        for row in result["sessions"]:
            if (
                row["host"] != host
                or row["kind"] not in ("tmux", "codex")
                or not row["id"].startswith(host + ":" + row["kind"] + ":")
                or (row.get("paneKey") and not row["paneKey"].startswith(host + ":pane:"))
                or row["id"] in ids
            ):
                raise ValueError("Mismatched session identity.")
            ids.add(row["id"])
        return result

    def snapshot(self, hosts, cancel=None, *, sessions_only=False):
        def sample(host):
            try:
                op = "sessions" if sessions_only else "check"
                return self.validate_sample(host, self.call(host, {"op": op}))
            except Exception as exc:  # noqa: BLE001 - isolate errors per host and data source
                return {
                    "machine": {
                        "host": host,
                        "online": False,
                        "sampled": now(),
                        "error": line(exc, 160),
                        "gpus": [],
                    },
                    "sessions": [],
                    "warnings": [],
                }

        machines, sessions, notices = [], [], []
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            work = [(h, pool.submit(sample, h)) for h in self.fleet.names if h in hosts]
            for h, task in work:
                result = task.result()
                if cancel and cancel.is_set():
                    self.cancel()
                    return [], [], []
                machines.append(result["machine"])
                sessions.extend(result["sessions"])
                notices.extend([self.fleet.names[h] + " · " + line(w, 150) for w in result["warnings"]])
        return machines, sessions, notices
