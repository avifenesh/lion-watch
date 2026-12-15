"""Small synchronous client for the owner's local Codex Unix-domain socket."""

import base64
import contextlib
import hashlib
import json
import os
import socket
import stat
import struct
import time
from pathlib import Path


class ProtocolError(Exception):
    pass


def handshake_key(key):
    digest = hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()
    return base64.b64encode(digest)


def initialize(name="leo_observer"):
    return {
        "clientInfo": {"name": name, "version": "1.1.1", "title": "Leo"},
        "capabilities": {"experimentalApi": True, "requestAttestation": False},
    }


class CodexSocket:
    """Never opens a TCP listener. All messages are bounded, masked RFC 6455 frames."""

    MAX = 20 * 1024 * 1024

    def __init__(self, path=None, timeout=2.5):
        self.path = Path(path or Path.home() / ".codex/app-server-control/app-server-control.sock")
        self.timeout = timeout
        self.sock = None
        self.file = None
        self.requests = {}
        self.approvals = {}
        self.seq = 0

    def __enter__(self):
        info = self.path.stat()
        if info.st_uid != os.getuid() or not stat.S_ISSOCK(info.st_mode):
            raise ProtocolError("Unexpected Codex socket owner or file type")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.settimeout(self.timeout)
            self.sock.connect(str(self.path))
            key = base64.b64encode(os.urandom(16))
            self.sock.sendall(
                b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                b"Sec-WebSocket-Key: " + key + b"\r\n\r\n"
            )
            self.file = self.sock.makefile("rb")
            if self.file.readline(1024).split()[1:2] != [b"101"]:
                raise ProtocolError("Codex refused the local connection")
            accepted = False
            for _ in range(64):
                line = self.file.readline(4096).strip()
                if not line:
                    break
                name, _, value = line.partition(b":")
                if name.lower() == b"sec-websocket-accept":
                    accepted = value.strip() == handshake_key(key)
            if not accepted:
                raise ProtocolError("Invalid Codex handshake")
            self.rpc("initialize", initialize())
            self.send({"method": "initialized"})
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        if self.sock:
            with contextlib.suppress(OSError):
                self.frame(8, b"\x03\xe8")
            if self.file:
                self.file.close()
            self.sock.close()

    def frame(self, opcode, body):
        n = len(body)
        prefix = bytes((128 | opcode,))
        if n < 126:
            prefix += bytes((128 | n,))
        elif n < 65536:
            prefix += b"\xfe" + struct.pack("!H", n)
        else:
            prefix += b"\xff" + struct.pack("!Q", n)
        mask = os.urandom(4)
        self.sock.sendall(prefix + mask + bytes(v ^ mask[i % 4] for i, v in enumerate(body)))

    def send(self, data):
        self.frame(1, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())

    def _take(self, n):
        data = self.file.read(n)
        if len(data) != n:
            raise ProtocolError("Codex disconnected")
        return data

    def receive(self, deadline):
        chunks = bytearray()
        while True:
            wait = deadline - time.monotonic()
            if wait <= 0:
                raise TimeoutError("Codex response timed out")
            self.sock.settimeout(wait)
            h, length = self._take(2)
            op = h & 15
            if length & 128 or h & 112:
                raise ProtocolError("Unexpected socket flags")
            if length == 126:
                length = struct.unpack("!H", self._take(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._take(8))[0]
            if length + len(chunks) > self.MAX:
                raise ProtocolError("Oversize socket response")
            payload = self._take(length)
            if op == 8:
                raise ProtocolError("Codex closed the connection")
            if op == 9:
                self.frame(10, payload)
                continue
            if op == 10:
                continue
            if op not in (0, 1, 2):
                raise ProtocolError("Unexpected socket opcode")
            chunks.extend(payload)
            if h & 128:
                return json.loads(chunks)

    def rpc(self, method, params):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            msg = self.receive(deadline)
            if "method" in msg:
                if "id" in msg and msg["method"] == "item/tool/requestUserInput":
                    self.requests[msg["id"]] = msg["params"]
                if "id" in msg and (
                    msg["method"].endswith("/requestApproval") or msg["method"] == "mcpServer/elicitation/request"
                ):
                    self.approvals[msg["id"]] = (msg["method"], msg["params"])
                if msg["method"] == "serverRequest/resolved":
                    self.requests.pop(msg["params"].get("requestId"), None)
                    self.approvals.pop(msg["params"].get("requestId"), None)
                continue
            if msg.get("id") == self.seq:
                if "error" in msg:
                    err = msg["error"]
                    raise ProtocolError("{}: {}".format(method, err.get("message", "request failed")[:180]))
                return msg["result"]

    def loaded(self):
        params = {"limit": 100}
        seen = set()
        while True:
            page = self.rpc("thread/loaded/list", params)
            for ident in page["data"]:
                if ident not in seen:
                    seen.add(ident)
                    yield ident
            nxt = page.get("nextCursor")
            if not nxt or nxt == params.get("cursor"):
                return
            params["cursor"] = nxt
