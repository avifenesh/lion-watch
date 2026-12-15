"""Read the live server first. Never reopen old threads as a consequence of polling."""

import contextlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import time
import uuid
from pathlib import Path

from adapters import intent_for_pane, jobs_for_shell, shell_children
from common import UNSAFE, Deferred, digest, line, output, scrub
from wire import CodexSocket, ProtocolError

# Plain-text input is only submitted to known interactive agent binaries.
AGENTS = {
    "codex",
    "claude",
    "agy",
    "opencode",
    "gemini",
    "aider",
    "kimi",
    "muse",
    "grok",
    "hermes",
    "vibe",
    "amp",
}
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh"}
APPROVAL = re.compile(
    r"(?i)(?:waiting (?:on|for) approval|do you want to (?:run|allow|trust|proceed)|"
    r"approve (?:this|the) (?:command|action|request)|allow (?:once|always)|esc to reject|"
    r"(?:permission|approval) (?:required|needed|requested)|enter to (?:accept|approve)|"
    r"press (?:return|enter) to (?:allow|confirm)|yes,? and don.t ask|would you like to run|"
    r"enter (?:your )?password|password:|confirm (?:the )?(?:payment|permission)|\[y/n\])"
)
BUSY = re.compile(
    r"(?i)(?:esc (?:to )?(?:interrupt|stop|cancel)|ctrl\+c to (?:cancel|interrupt)|"
    r"(?:timer|task|tool|command) running|working…|thinking…|generating…|generating\.\.\.)"
)
QUESTION = re.compile(
    r"(?i)(?:\b(?:which|what|should|shall|can|would|could|where|how|do|is|are|when|who|did|need|please|want|may|prefer)\b.{1,320}[?？]|[?？]\s*$)"
)
PROMPT_LINE = re.compile(r"^(?:.*?[│┃]\s*)?([❯›>])[\s\u00a0]*(.*)$")
BARS = re.compile(r"^[\s─━│┃┌┐└┘╰╯╭╮╹▀▔▁═•·]+$")
NO_TERMINAL = "No recent conversation available."

# This is a one-call consent for a literal, non-mutating system utility. A shell
# wrapper, argument, pipe, extra grant, or ambiguous callback invalidates it.
INSPECTIONS = frozenset(
    {
        "/bin/pwd",
        "/usr/bin/pwd",
        "/bin/ls",
        "/bin/ls -l",
        "/usr/bin/ls",
        "/usr/bin/ls -l",
        "/usr/bin/uname -m",
        "/usr/bin/uname -s",
        "/usr/bin/arch",
        "/usr/bin/sw_vers",
        "/usr/bin/sw_vers -productVersion",
        "/bin/df -h .",
        "/usr/bin/df -h .",
    }
)


def connector_question(params):
    """Describe the operation without retaining its arguments, URLs, or verification challenge."""
    if params.get("mode") in ("url", "openai/userVerification"):
        return "This connection needs you to verify your identity in Codex."
    meta = params.get("_meta")
    if not isinstance(meta, dict) or meta.get("codex_approval_kind") != "mcp_tool_call":
        return "An app needs your input in Codex."
    tool = meta.get("tool_name") or ""
    args = meta.get("tool_params")
    if tool == "github.update_pull_request" and isinstance(args, dict):
        number = str(args.get("pr_number") or args.get("pull_number") or "")
        if re.fullmatch(r"[1-9]\d{0,9}", number):
            target = "PR #" + number
            changes = set(args) - {"pr_number", "pull_number", "repository_full_name", "repo", "owner"}
            if changes == {"body"}:
                return "Allow GitHub to update the description of " + target + "?"
            if changes == {"title"}:
                return "Allow GitHub to change the title of " + target + "?"
            return "Allow GitHub to update " + target + "?"
    label = line(meta.get("connector_name"), 40)
    title = line(meta.get("tool_title"), 80).replace("_", " ")
    if label and title and re.fullmatch(r"[\w .&()/+-]+", label + title):
        return "Allow " + label + " to " + title + "?"
    return "Review this app request in Codex."


def approval_request(client, thread, turn):
    matches = [
        (rid, method, p)
        for rid, (method, p) in getattr(client, "approvals", {}).items()
        if p.get("threadId") == thread["id"] and p.get("turnId") == turn["id"]
    ]
    if len(matches) != 1:
        return {}
    rid, method, p = matches[0]
    result = {"key": digest(method, p), "request": rid}
    if method == "mcpServer/elicitation/request":
        result["description"] = connector_question(p)
    elif method == "item/fileChange/requestApproval":
        result["description"] = "Allow the proposed file changes in this session?"
    elif method == "item/permissions/requestApproval":
        result["description"] = "Codex is requesting additional access. Review the permissions."
    if method != "item/commandExecution/requestApproval":
        return result
    cmd = p.get("command")
    if p.get("networkApprovalContext"):
        result["description"] = "Network access needs your decision in Codex."
    elif isinstance(cmd, str) and cmd:
        result["description"] = "Codex requests permission to run " + line(cmd, 150)
    if (
        p.get("kind") == "command"
        and p.get("itemId")
        and p.get("startedAtMs")
        and p.get("cwd")
        and p.get("cwd") == thread.get("cwd")
        and isinstance(cmd, str)
        and cmd in INSPECTIONS
        and not any(
            p.get(k)
            for k in (
                "approvalId",
                "environmentId",
                "networkApprovalContext",
                "additionalPermissions",
                "proposedNetworkPolicyAmendments",
                "proposedExecpolicyAmendment",
            )
        )
        and "accept" in (p.get("availableDecisions") or [])
        and turn.get("status") == "inProgress"
    ):
        result["inspection"] = cmd
    return result


def human_text(item):
    return scrub("\n".join(v.get("text", "") for v in item.get("content", []) if v.get("type") == "text"), 2400)


def conversation(tid, turn_ids):
    """Narrow, read-only history projection keeps latest steering missing in turn summaries."""
    home = Path.home() / ".codex"
    db = home / "thread_history_1.sqlite"
    if not db.is_file():
        return []
    con = None
    try:
        con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.12)
        con.execute("PRAGMA query_only=ON")
        items = []
        for turn in turn_ids[:2]:
            # Keep the latest question card across long stretches of progress. A later
            # owner response or a final answer supersedes it during projection.
            seen = set()
            for typ in ("userMessage", "agentMessage"):
                rows = con.execute(
                    """SELECT rollout_ordinal, created_at_ms, item_json
                    FROM thread_items WHERE thread_id=? AND turn_id=? AND item_type=?
                    ORDER BY rollout_ordinal DESC LIMIT 6""",
                    (tid, turn, typ),
                )
                for ordinal, stamp, payload in rows:
                    obj = json.loads(payload)
                    if obj.get("type") == typ:
                        seen.add(ordinal)
                        items.append((ordinal, stamp // 1000, turn, obj))
            form = con.execute(
                """SELECT rollout_ordinal, created_at_ms, item_json
                FROM thread_items WHERE thread_id=? AND turn_id=? AND item_type='agentMessage'
                AND item_json LIKE '%"questions":[{%' ORDER BY rollout_ordinal DESC LIMIT 1""",
                (tid, turn),
            ).fetchone()
            if form and form[0] not in seen:
                items.append((form[0], form[1] // 1000, turn, json.loads(form[2])))
        # Leo's follow-ups can occupy both recent turns. Keep the actual owner's last
        # correction reachable without duplicating their transcript in Leo's database.
        if items:
            seen = {row[0] for row in items}
            for ordinal, stamp, tid_turn, payload in con.execute(
                """SELECT rollout_ordinal,created_at_ms,turn_id,item_json FROM thread_items
                WHERE thread_id=? AND item_type='userMessage' AND rollout_ordinal<=?
                ORDER BY rollout_ordinal DESC LIMIT 10""",
                (tid, max(seen)),
            ):
                if ordinal not in seen:
                    items.append((ordinal, stamp // 1000, tid_turn, json.loads(payload)))
        return sorted(items, key=lambda row: row[0])
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return []
    finally:
        if con:
            con.close()


def thread_entry(c, tid, host, attach=False):
    t = c.rpc("thread/read", {"threadId": tid, "includeTurns": False})["thread"]
    if t.get("ephemeral") or t.get("threadSource") == "leo" or t.get("status", {}).get("type") == "notLoaded":
        return None
    rt = t.get("status") or {}
    flags = rt.get("activeFlags", [])
    running = rt.get("type") == "active"
    try:
        turns = c.rpc(
            "thread/turns/list", {"threadId": tid, "limit": 2, "sortDirection": "desc", "itemsView": "summary"}
        )["data"]
    except ProtocolError as e:
        if not running and ("not materialized" in str(e) or not t.get("preview")):
            return None
        raise
    if not turns:
        return None
    turn = turns[0]
    goal = {}
    queued, terminals = -1, -1
    try:
        goal = c.rpc("thread/goal/get", {"threadId": tid}).get("goal") or {}
    except ProtocolError:
        goal = {"status": "unknown"}
    with contextlib.suppress(ProtocolError):
        queued = len(c.rpc("thread/queue/list", {"threadId": tid, "limit": 50})["data"])
    with contextlib.suppress(ProtocolError):
        terminals = len(c.rpc("thread/backgroundTerminals/list", {"threadId": tid, "limit": 50})["data"])
    messages = conversation(tid, [u["id"] for u in turns])
    if not messages:
        for u in reversed(turns):
            for item in u["items"]:
                messages.append((0, u.get("completedAt") or u.get("startedAt") or 0, u["id"], item))
    latest_user = []
    progress = []
    question, options, final, last_id, last_user_id = "", [], "", "", ""
    multiple = False
    last_update = turn.get("startedAt") or 0
    for _, stamp, turn_id, item in messages:
        if item.get("type") == "userMessage":
            raw = human_text(item)
            if raw:
                latest_user.append(raw)
                last_user_id = item["id"]
            question, options, final, multiple = "", [], "", False
        elif item.get("type") == "agentMessage":
            raw = scrub(item.get("text"), 1800)
            if raw:
                progress.append(raw)
            if turn_id == turn["id"]:
                if item.get("questions"):
                    question = line(" ".join(q.get("title", "") for q in item["questions"]), 440)
                    multiple = len(item["questions"]) != 1
                    options = (
                        []
                        if multiple
                        else [line(opt, 160) for opt in (item["questions"][0].get("options") or [])][:6]
                    )
                elif item.get("phase") == "final_answer" and item.get("delivery") != "async":
                    question, options, multiple = "", [], False
                    final = raw
                    if QUESTION.search(raw.split("\n")[-1][-350:]):
                        question = line(raw.split("\n")[-1], 440)
        if turn_id == turn["id"]:
            last_id = item["id"]
            last_update = max(last_update, stamp)
    title = line(t.get("name") or t.get("preview") or "Codex thread", 82)
    blocked = "waitingOnApproval" in flags
    needs_input = "waitingOnUserInput" in flags
    waiting_id = ""
    approval = {}
    form = []
    if (needs_input or blocked) and attach and running:
        # Join only the already active thread, with its existing settings and restrictions.
        c.rpc("thread/resume", {"threadId": tid, "excludeTurns": True})
        c.rpc("thread/read", {"threadId": tid, "includeTurns": False})
        if blocked and not needs_input:
            approval = approval_request(c, t, turn)
        pending = [p for p in c.requests.values() if p.get("threadId") == tid and p.get("turnId") == turn["id"]]
        if len(pending) == 1 and not blocked:
            qs = pending[0].get("questions", [])
            if (
                1 <= len(qs) <= 6
                and len({q.get("id") for q in qs}) == len(qs)
                and all(q.get("id") and q.get("question") and not q.get("isSecret") for q in qs)
            ):
                for q in qs:
                    opts = (q.get("options") or [])[:12]
                    form.append(
                        {
                            "id": q["id"],
                            "question": line(q["question"], 440),
                            "options": [line(o.get("label"), 160) for o in opts],
                            "descriptions": [line(o.get("description"), 260) for o in opts],
                        }
                    )
                multiple = len(qs) > 1
                question = line(" ".join(q["question"] for q in form), 440)
                options = [] if multiple else form[0]["options"]
                waiting_id = pending[0].get("itemId") or ""
            else:
                blocked = True
        elif len(pending) > 1:
            blocked = True
    goal_status = goal.get("status") or ""
    if blocked:
        state, question = "approval", approval.get("description", "This request needs your decision in Codex.")
        options = []
    elif turn.get("status") == "interrupted" or goal_status == "paused":
        state, question, options = "paused", "", []
    elif turn.get("status") == "failed" or rt.get("type") == "systemError":
        state, question, options = "error", "", []
    elif goal_status in ("blocked", "usageLimited", "budgetLimited"):
        state = "blocked"
    elif needs_input or question:
        state = "question"
        question = question or "Codex needs your input. Open the session to see the request."
    elif running:
        state = "running"
    elif queued > 0 or terminals > 0:
        state = "waiting"
    elif goal_status == "complete":
        state = "done"
    else:
        state = "idle"
    source = t.get("source")
    linked = bool(
        t.get("parentThreadId")
        or t.get("attachedToThreadId")
        or (isinstance(source, dict) and "subAgent" in source)
    )
    writable = bool(t.get("canAcceptDirectInput")) and not linked and not blocked
    if needs_input and not waiting_id:
        writable = False
    basis = [
        tid,
        turn["id"],
        turn["status"],
        rt,
        last_user_id,
        goal_status,
        goal.get("objective"),
        queued,
        waiting_id,
        form,
    ]
    return {
        "id": host + ":codex:" + tid,
        "kind": "codex",
        "host": host,
        "title": title,
        "tool": "Codex",
        "state": state,
        "running": running,
        "writable": writable,
        "turn": turn["id"],
        "turnStatus": turn.get("status"),
        "child": linked,
        "goal": line(goal.get("objective"), 850),
        "goalState": goal_status,
        "original": line(t.get("preview"), 1050),
        "user": latest_user[-10:],
        "lastUser": last_user_id,
        "progress": progress[-3:],
        "final": final,
        "question": question,
        "options": options,
        "pending": waiting_id,
        "form": form,
        "promptID": waiting_id or approval.get("key") or (last_id if blocked else ""),
        "inspection": approval.get("inspection", ""),
        "approvalRequest": approval.get("request"),
        "multiple": multiple,
        "queued": queued,
        "terminals": terminals,
        "updated": max(last_update, turn.get("completedAt") or 0),
        "activeAt": t.get("updatedAt") or last_update,
        "token": digest(*basis, question, options),
        "version": digest(*basis, last_id, question, options, final, terminals, approval.get("key")),
        "error": line((turn.get("error") or {}).get("message"), 200),
        "location": Path(t.get("cwd") or "").name,
    }


def codex_sessions(host):
    rows, errors = [], []
    sock = Path.home() / ".codex/app-server-control/app-server-control.sock"
    if not sock.exists():
        return rows, errors
    try:
        with CodexSocket(sock) as c:
            for tid in list(c.loaded()):
                try:
                    item = thread_entry(c, tid, host, attach=True)
                    if item:
                        rows.append(item)
                except (OSError, ValueError, KeyError, ProtocolError) as exc:
                    errors.append("Codex " + tid[:8] + " · " + line(exc, 120))
    except (OSError, ValueError, KeyError, ProtocolError) as exc:
        errors.append("Codex connection · " + line(exc, 150))
    return rows, errors


def send_codex(host, ref, text, automatic=False, before_submit=None):
    tid = ref["id"].split(":", 2)[-1]
    uuid.UUID(tid)
    with CodexSocket() as c:
        if tid not in set(c.loaded()):
            raise Deferred("Session closed. No message sent.")
        current = thread_entry(c, tid, host, attach=True)
        if not current or current["id"] != ref["id"]:
            raise Deferred("This session is no longer live.")
        compare = "version" if automatic else "token"
        if current[compare] != ref.get(compare):
            raise Deferred("The conversation changed. Check the latest message first.")
        mode = ref.get("mode")
        if automatic and mode == "inspect":
            rid = current.get("approvalRequest")
            if (
                not current.get("inspection")
                or current["inspection"] != text
                or rid is None
                or rid not in c.approvals
                or current["child"]
                or current["queued"] != 0
                or not current["running"]
                or current["state"] != "approval"
                or current["goalState"] not in ("", "active")
            ):
                raise Deferred("The diagnostic request changed.")
            if before_submit:
                before_submit()
            c.send({"id": rid, "result": {"decision": "accept"}})
            c.rpc("thread/read", {"threadId": tid, "includeTurns": False})
            if rid in c.approvals:
                raise ValueError("Codex has not confirmed the diagnostic request.")
            return "Codex resolved this one diagnostic request"
        if not current["writable"]:
            raise Deferred("This session now requires your attention in Codex.")
        if automatic and (
            current["queued"] != 0
            or (
                current["terminals"] != 0
                and not (mode == "answer" and current["state"] == "question" and current["terminals"] > 0)
            )
            or current["state"] in ("approval", "paused", "done")
            or (current["state"] in ("error", "blocked") and mode != "recover")
            or current["goalState"] not in (("", "active", "blocked") if mode == "recover" else ("", "active"))
        ):
            raise Deferred("Session already has work or requires you.")
        if automatic and ref.get("paneID"):
            socket_path = next((p for p in tmux_sockets() if p.name == ref.get("socket")), None)
            pane = (
                next((r for r in pane_list(socket_path) if r["pane_id"] == ref["paneID"]), None)
                if socket_path
                else None
            )
            if (
                not pane
                or pane["pane_current_command"] != "codex"
                or pane["pane_in_mode"] != "0"
                or not input_ready("codex", capture(socket_path, ref["paneID"]))
            ):
                raise Deferred("The linked Codex pane is busy or has a draft.")
        if before_submit:
            before_submit()
        if current["pending"]:
            for rid, params in list(c.requests.items()):
                if (
                    params.get("threadId") == tid
                    and params.get("turnId") == current["turn"]
                    and params.get("itemId") == current["pending"]
                ):
                    questions = params["questions"]
                    if any(q.get("isSecret") for q in questions):
                        raise ValueError("Use Codex to complete this request.")
                    answers = ref.get("answers") if len(questions) > 1 else {questions[0]["id"]: text}
                    if (
                        not isinstance(answers, dict)
                        or set(answers) != {q["id"] for q in questions}
                        or any(
                            not isinstance(v, str) or not v.strip() or UNSAFE.search(v) for v in answers.values()
                        )
                    ):
                        raise Deferred("The input form changed or has an unanswered field.")
                    c.send({"id": rid, "result": {"answers": {k: {"answers": [v]} for k, v in answers.items()}}})
                    c.rpc("thread/read", {"threadId": tid})
                    return "Answered the input request"
            raise Deferred("That input request is no longer pending.")
        args = {
            "threadId": tid,
            "clientUserMessageId": str(uuid.uuid4()),
            "input": [{"type": "text", "text": text, "text_elements": []}],
        }
        if current["running"]:
            args["expectedTurnId"] = current["turn"]
            c.rpc("turn/steer", args)
            return "Sent to the running turn"
        if current["state"] == "waiting" and current["queued"] > 0:
            raise ValueError("There is already a message queued. Open Codex to manage it.")
        c.rpc("turn/start", args)
        return "Started a follow-up"


def tmux_sockets():
    directory = Path("/tmp") / (f"tmux-{os.getuid()}")
    if not directory.is_dir() or directory.stat().st_uid != os.getuid():
        return []
    results = []
    for path in directory.iterdir():
        try:
            st = path.lstat()
            if stat.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid():
                results.append(path)
        except OSError:
            pass
    return sorted(results, key=lambda p: (p.name != "default", p.name))


def pane_list(path):
    cli = ["tmux", "-S", str(path)]
    fields = [
        "pane_id",
        "pane_pid",
        "pane_current_command",
        "pane_dead",
        "pane_in_mode",
        "window_activity",
        "window_index",
        "pane_index",
        "cursor_x",
        "cursor_y",
        "session_name",
        "pane_title",
    ]
    fmt = "\t".join("#{" + f + "}" for f in fields)
    raw = output(cli + ["list-panes", "-a", "-F", fmt], 1.5)
    result = []
    for row in raw.splitlines():
        parts = row.split("\t", len(fields) - 1)
        if len(parts) != len(fields) or not re.fullmatch(r"%\d+", parts[0]) or not parts[1].isdigit():
            continue
        item = dict(zip(fields, parts))
        if item["pane_dead"] != "1":
            result.append(item)
    return result


def pane_label(row):
    return line(row["session_name"], 70) + ":" + row["window_index"] + "." + row["pane_index"]


def capture(path, pane, scroll=False):
    args = ["tmux", "-S", str(path), "capture-pane", "-p", "-t", pane]
    if scroll:
        args += ["-S", "-60", "-J"]
    return output(args)


def input_ready(cmd, captured):
    lines = [s.strip() for s in captured.splitlines()[-12:]]
    if not lines or APPROVAL.search("\n".join(lines)):
        return False
    if cmd == "opencode":
        return opencode_input(lines) == ""
    for s in reversed(lines):
        m = PROMPT_LINE.match(s)
        if m:
            return not m[2].strip() or (cmd == "codex" and m[2].startswith("Ask Codex to"))
    return False


def opencode_input(lines):
    for i, row in enumerate(lines):
        if row.startswith("┃") and ("Build ·" in row or "Plan ·" in row) and i >= 2:
            content = []
            for previous in reversed(lines[:i]):
                if not previous.startswith("┃"):
                    break
                content.append(previous[1:].strip())
            if len(content) >= 2:
                return "".join(reversed(content)).strip()
    return None


def pasted_exactly(cmd, captured, text):
    """Only the actual input prompt may acknowledge the paste. Ignore conversation echoes."""
    lines = [s.strip() for s in captured.splitlines()[-15:]]
    if cmd == "opencode":
        value = opencode_input(lines)
        return value is not None and value == text.strip()
    for i in range(len(lines) - 1, -1, -1):
        m = PROMPT_LINE.match(lines[i])
        if not m:
            continue
        value = m[2].strip()
        if value == text.strip():
            return True
        # Some TUIs wrap at the visible pane width. Only accept the exact draft.
        for continuation in lines[i + 1 :]:
            if not continuation or BARS.fullmatch(continuation):
                break
            value += continuation.strip()
            if "".join(value.split()) == "".join(text.split()):
                return True
        return False
    return False


def pane_text(captured):
    """Keep the conversation, dropping status lines, active prompt and input text."""
    rows = captured.splitlines()
    for i in range(len(rows) - 1, max(-1, len(rows) - 13), -1):
        if re.match(r"^┃\s*(?:Build|Plan) ·", rows[i].strip()):
            while i > 0 and rows[i - 1].strip().startswith("┃"):
                i -= 1
            rows = rows[:i]
            break
        if PROMPT_LINE.match(rows[i].strip()):
            rows = rows[:i]
            break
    result = []
    for s in rows:
        clean = s.strip().strip("│┃ ").strip()
        if not clean or BARS.fullmatch(clean) or len(clean) > 1200:
            continue
        if re.search(
            r"(?i)(?:esc (?:to )?interrupt|for shortcuts|tokens? left|bypass permissions|ctrl\+p commands|tool fails since last fix)",
            clean,
        ):
            continue
        result.append(clean)
    return scrub("\n".join(result[-24:]), 2350, end=True)


def pane_entry(path, row, host, matched=None, children=None):
    pane = row["pane_id"]
    cmd = os.path.basename(row["pane_current_command"]).lower().lstrip("-")
    label = pane_label(row)
    title = line(row["pane_title"], 110)
    stable = re.sub("^[⠀-⣿◐◒◑◓●◉⏺✳✻✶✽✢✴✷✸✹✺✼✾✿❀❁ ]+", "", title)
    recognized = cmd in AGENTS and cmd != "codex"
    if matched is not None and cmd == "codex":
        components = {v.strip().casefold() for v in stable.split(" | ") if v.strip()}
        likely = [x for x in matched if x.get("kind") == "codex" and x["title"].casefold() in components]
        if len(likely) == 1:
            likely[0]["pane"] = label
            likely[0]["socket"] = path.name
            likely[0]["paneID"] = pane
            return None
    # Losing the control socket or the unique link must never bypass a thread exclusion.
    metadata = intent_for_pane(cmd, row["pane_pid"], pane, stable) if recognized else {}
    pane_key = host + ":pane:" + digest(path.name, path.stat().st_ino, pane, row["pane_pid"])
    ident = (
        host
        + ":tmux:"
        + digest(path.name, path.stat().st_ino, pane, row["pane_pid"], cmd, metadata.get("conversation"))
    )
    jobs = jobs_for_shell(row["pane_pid"], children or {}) if cmd in SHELLS else []
    raw = capture(path, pane) if recognized else ""
    tail = raw[-1500:]
    busy = bool(BUSY.search(tail)) or bool(metadata.get("busy"))
    blocked = bool(APPROVAL.search(tail))
    ready = recognized and row["pane_in_mode"] == "0" and input_ready(cmd, raw)
    context = pane_text(raw) if recognized else ""
    question = ""
    state = "terminal"
    if recognized:
        if blocked:
            state, question = "approval", "A permission prompt needs you in " + label + "."
        elif busy:
            state = "running"
        elif context and QUESTION.search(context.splitlines()[-1][-340:]) and ready:
            question, state = line(context.splitlines()[-1], 340), "question"
        else:
            state = "idle"
    name = stable if stable and stable not in (host, "localhost", Path.home().name, cmd) else row["session_name"]
    if cmd == "opencode":
        name = name.removeprefix("OC | ")
    if metadata.get("heading"):
        name = metadata["heading"]
    version = digest(ident, cmd, state, context, ready, question, metadata.get("lastUser"), jobs)
    # A linked running task can stream progress while the owner types. A different
    # prompt, conversation, user correction or program must still invalidate a draft.
    token = (
        digest(ident, state, ready, question, metadata["lastUser"])
        if busy and metadata.get("lastUser")
        else version
    )
    return {
        "id": ident,
        "host": host,
        "kind": "tmux",
        "title": line(name if recognized else label, 90),
        "pane": label,
        "socket": path.name,
        "paneID": pane,
        "paneKey": pane_key,
        "unlinked": cmd == "codex",
        "pid": row["pane_pid"],
        "tool": cmd,
        "state": state,
        "running": busy,
        "writable": bool(ready and not blocked),
        "pasteOnly": not recognized and cmd in SHELLS and row["pane_in_mode"] == "0",
        "token": token,
        "version": version,
        "updated": metadata.get("touched") or int(row["window_activity"] or 0),
        "linkedIntent": bool(metadata.get("lastUser")),
        "jobs": jobs,
        "user": metadata.get("user", []),
        "progress": [context] if context else [],
        "question": question,
        "options": [],
        "terminals": 0,
        "queued": 0,
        "goal": "",
        "original": "",
        "final": "",
        "location": label,
        "lastUser": metadata.get("lastUser", ""),
        "goalState": "",
    }


def local_sessions(host):
    sessions, warnings = codex_sessions(host)
    known = [x for x in sessions if x["kind"] == "codex"]
    if shutil.which("tmux"):
        children = shell_children()
        for path in tmux_sockets():
            try:
                for row in pane_list(path):
                    pane = pane_entry(path, row, host, known, children)
                    if pane:
                        sessions.append(pane)
            except (ValueError, OSError, subprocess.SubprocessError):
                warnings.append("Could not inspect tmux " + line(path.name, 60))
    return sessions, warnings


def resolve_pane(host, ref):
    for path in tmux_sockets():
        if path.name != ref.get("socket"):
            continue
        for row in pane_list(path):
            if row["pane_id"] != ref.get("paneID"):
                continue
            current = pane_entry(path, row, host, children=shell_children())
            if current and current["id"] == ref.get("id"):
                return path, current
    raise ValueError("The tmux pane closed or was replaced.")


def read_session(host, ref):
    if ref["kind"] == "codex":
        with CodexSocket() as c:
            tid = ref["id"].split(":", 2)[-1]
            if tid not in set(c.loaded()):
                raise ValueError("The session closed.")
            fresh = thread_entry(c, tid, host)
            if not fresh:
                raise ValueError("No attached conversation.")
            return (
                "\n\n".join(
                    ["You\n" + scrub(v, 1100) for v in fresh["user"][-2:]]
                    + ["Codex\n" + scrub(v, 1400) for v in fresh["progress"][-3:]]
                )
                or NO_TERMINAL
            )
    path, current = resolve_pane(host, ref)
    return scrub(capture(path, current["paneID"], True), 5200, end=True) or NO_TERMINAL


def send_tmux(host, ref, text, automatic=False, paste=False, before_submit=None):
    if "\n" in text or "\r" in text or "\t" in text or UNSAFE.search(text) or len(text.encode()) > 800:
        raise ValueError("A tmux message must be one line, under 800 bytes.")
    path, current = resolve_pane(host, ref)
    compare = "version" if automatic else "token"
    if current[compare] != ref.get(compare):
        raise Deferred("The pane changed. Check its latest prompt.")
    if paste:
        if automatic or not current["pasteOnly"]:
            raise ValueError("Paste is available only for a selected shell.")
    elif not current["writable"] or text.lstrip().startswith(("/", "!", "$", ">")):
        raise ValueError("Use a plain message at an empty agent prompt.")
    if automatic and not (current.get("linkedIntent") or ref.get("scoped")):
        raise Deferred("Automatic input needs a linked conversation or your explicit intent.")
    if (
        automatic
        and current["state"] != "question"
        and not (
            current["state"] == "idle"
            and ref.get("mode") in ("verify", "recover", "resume", "refocus", "delegate", "answer")
        )
    ):
        raise Deferred("The agent is busy or this conversation could not be verified.")
    cmd = current["tool"]
    pane = current["paneID"]
    if cmd not in (SHELLS if paste else AGENTS):
        raise ValueError("Unexpected command.")
    cli = ["tmux", "-S", str(path)]
    buf = "leo_" + uuid.uuid4().hex
    # Only a validated program name, pid, unique buffer name and numeric pane reach the tmux parser.
    # Text goes through stdin as a literal buffer. Never issue Return to a shell.
    guard = (
        "#{&&:#{==:#{pane_pid},"
        + current["pid"]
        + "},#{&&:#{==:#{pane_current_command},"
        + cmd
        + "},#{==:#{pane_in_mode},0}}}"
    )

    def guarded(action):
        if before_submit:
            before_submit()
        ret = output(
            cli
            + [
                "if-shell",
                "-F",
                "-t",
                pane,
                guard,
                action + " ; display-message -p LEO_OK",
                "display-message -p LEO_STALE",
            ]
        )
        if "LEO_OK" not in ret:
            raise ValueError("The foreground app changed. Check the pane before retrying.")

    try:
        subprocess.run(
            cli + ["load-buffer", "-b", buf, "-"],
            input=text,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        guarded("paste-buffer -p -d -b " + buf + " -t " + pane)
        if paste:
            return "Pasted as a draft without pressing Return"
        time.sleep(0.18)
        after = capture(path, pane)
        if APPROVAL.search(after[-850:]) or not pasted_exactly(cmd, after, text):
            raise ValueError("Could not verify the pasted text. Left it unsubmitted for review.")
        guarded("send-keys -t " + pane + " Enter")
        return "Submitted to " + current["pane"]
    finally:
        output(cli + ["delete-buffer", "-b", buf])


def deliver(host, ref, text, automatic=False, paste=False, before_submit=None):
    if not text.strip() or len(text) > 4000 or UNSAFE.search(text) or ref.get("host") != host:
        raise ValueError("Invalid target or message.")
    if ref["kind"] == "codex" and not paste:
        return send_codex(host, ref, text, automatic, before_submit)
    if ref["kind"] == "tmux":
        return send_tmux(host, ref, text, automatic, paste, before_submit)
    raise ValueError("Unknown destination.")
