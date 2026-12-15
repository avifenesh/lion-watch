"""Read only human messages with a unique link to a currently open terminal."""

import contextlib
import json
import os
import re
import sqlite3
import uuid
from pathlib import Path

from common import digest, line, output, read_text, scrub


def tail_json(path, size=700000):
    with open(path, "rb") as f:
        position = max(0, os.fstat(f.fileno()).st_size - size)
        f.seek(position)
        if position:
            f.readline()
        for raw in f:
            try:
                row = json.loads(raw)
                if isinstance(row, dict):
                    yield row
            except (ValueError, UnicodeError):
                continue


def metadata(sid, title, messages, active=None, touched=0):
    entries = [
        (key, scrub(body, 1700))
        for key, body in messages
        if isinstance(body, str) and body.strip() and not body.lstrip().startswith(("<", "/"))
    ]
    return {
        "conversation": digest(sid),
        "heading": line(title, 90),
        "user": [body for _, body in entries[-10:]],
        "lastUser": digest(sid, entries[-1][0]) if entries else "",
        "touched": int(touched),
        "busy": active,
    }


def claude_entry(pid, pane, label):
    base = Path.home() / ".claude"
    raw = read_text(base / "sessions" / (pid + ".json"), 32000)
    if not raw:
        return {}
    info = json.loads(raw)
    if str(info.get("pid")) != pid or not info.get("tmux", "").endswith("." + pane):
        return {}
    sid = str(uuid.UUID(info.get("sessionId", "")))
    logs = list((base / "projects").glob("*/" + sid + ".jsonl"))
    human = []
    if len(logs) == 1:
        for item in tail_json(logs[0]):
            if (
                item.get("type") != "user"
                or item.get("isMeta")
                or item.get("toolUseResult")
                or item.get("isSidechain")
                or item.get("sessionId") != sid
            ):
                continue
            body = item.get("message", {})
            if body.get("role") != "user":
                continue
            text = body.get("content", "")
            if isinstance(text, list):
                if any(p.get("type") == "tool_result" for p in text if isinstance(p, dict)):
                    continue
                text = " ".join(
                    p.get("text", "") for p in text if isinstance(p, dict) and p.get("type") == "text"
                )
            human.append((item.get("uuid"), text))
    return metadata(
        sid,
        info.get("name", label),
        human,
        info.get("status") in ("working", "running", "busy"),
        int(info.get("statusUpdatedAt") or 0) // 1000,
    )


def agy_entry(pid):
    base = Path.home() / ".gemini/antigravity-cli"
    db = base / "conversation_summaries.db"
    if not db.is_file():
        return {}
    # A global "latest" conversation can easily belong to a different pane.
    files = output(["lsof", "-nP", "-p", pid, "-Fn"], 1.25)
    ids = set(re.findall(re.escape(str(base)) + r"/brain/([0-9a-f-]{36})/", files))
    if len(ids) != 1:
        return {}
    sid = str(uuid.UUID(ids.pop()))
    with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as c:
        row = c.execute(
            """SELECT title,status,not_fully_idle FROM conversation_summaries
                           WHERE conversation_id=? AND nesting_depth=0 AND killed=0""",
            (sid,),
        ).fetchone()
        if not row:
            return {}
        title, status, running = row
    human = []
    if (base / "history.jsonl").is_file():
        human = [
            (msg.get("timestamp"), msg.get("display"))
            for msg in tail_json(base / "history.jsonl", 300000)
            if msg.get("conversationId") == sid
        ]
    return metadata(sid, title, human, bool(running) or status.endswith("RUNNING"))


def intent_for_pane(cmd, pid, pane, title):
    if not pid.isdigit() or not re.fullmatch(r"%\d+", pane):
        return {}
    try:
        if cmd == "claude":
            return claude_entry(pid, pane, title)
        # Titles alone never establish a conversation or authorize a reply.
        if cmd == "agy":
            return agy_entry(pid)
    except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error, KeyError):
        pass
    return {}


def shell_children():
    """Record foreground and background job names, excluding command lines and shell history."""
    raw = output(["ps", "-ax", "-o", "pid=,ppid=,comm="], 1.5)
    groups = {}
    for row in raw.splitlines():
        fields = row.split(maxsplit=2)
        if len(fields) != 3:
            continue
        pid, ppid, command = fields
        if pid.isdigit() and ppid.isdigit():
            groups.setdefault(ppid, []).append((pid, line(os.path.basename(command), 45)))
    return groups


def jobs_for_shell(root, tree):
    seen = set()
    queue = [root]
    jobs = []
    while queue and len(seen) < 100:
        node = queue.pop(0)
        if node in seen:
            continue
        seen.add(node)
        for pid, name in tree.get(node, []):
            if name not in ("bash", "sh", "zsh", "fish", "ps", "sleep") and name not in jobs:
                jobs.append(name)
            queue.append(pid)
    return jobs[:6]
