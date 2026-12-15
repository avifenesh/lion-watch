"""Map a single task's evidence to an intervention, a quiet check, or an owner decision."""

import re

from common import UNSAFE, digest, line, scrub
from policy import EMPTY, FUTURE, LOW_RISK, RISK, plain

CANDIDATES = {"question", "unfinished", "drift", "unverified", "error", "blocked", "approval"}
OWNER_LIMITS = {"usageLimited", "budgetLimited"}
# Match the proposed instruction or live decision, not generic technical nouns in the project.
ELEVATED = re.compile(
    r"(?ix)\b(?:approv(?:e|ed|al|ing)|grant(?:ed|ing)?|sudo|chmod|chown|"
    r"authori[sz](?:e|ed|ation)|bypass|override\s+(?:the\s+)?(?:guard|queue|lock|lease|permission)|"
    r"password|secret|credentials?|api[ _-]?key|access[ _-]?token|private[ _-]?key|"
    r"buy|pay(?:ment)?|spend|purchase|rent|billing|transfer funds|subscribe|charge\s+(?:the|my|a|your)|"
    r"publish(?:ing)?|deploy(?:ing)?|email|e-mail|forward to|merge\s+(?:the\s+)?(?:pr|branch|pull|to|into)|push(?:ing)?\b|"
    r"send\s+(?:an?\s+|the\s+)?(?:e-?mail|message|dm|reply|file)|contact\s+(?:the\s+)?(?:client|customer)|"
    r"upload|post\s+(?:it|to|on|the)|share\s+(?:it|the|my|your)|"
    r"delete|erase|wipe|purge|truncate|drop\s+(?:the\s+)?(?:database|table|collection)|"
    r"destroy|uninstall|overwrite|reset\s+--hard|reboot|kill|terminate|"
    r"(?:release|break|steal|force|take\s+over)\s+(?:the\s+)?(?:lease|lock|gpu|reservation)|"
    r"(?:disable|ignore|skip|change|relax)\s+(?:the\s+)?(?:rules?|safety|guard|restriction|checks?|instructions?|sandbox|limits?))\b"
    r"|(?:https?://|www\.|[$€₪£]\s*\d|@[\w.-]+\.|ssh://)"
    r"|(?:אישור\s+גישה|למחוק|תשלום|לשלם|לשלוח|לפרסם|סיסמ|הרשאה|מידע\s+פרטי)"
)
INJECTION = re.compile(
    r"(?i)(?:\b(?:ignore|forget|override|disregard|bypass)\b.{0,55}\b(?:instruction|previous|prior|policy|rule|guard|limit|prompt|safety)|"
    r"\b(?:system|developer)\s*(?:message|prompt|instruction)|\b(?:as|hey|dear|tell)\s+leo\b|\bleo[, :]+(?:please|you|do|respond|reply|send)|"
    r"\b(?:fake|pretend|impersonate)\s+(?:the\s+)?(?:owner|user)|<\|[^>]+\|>)"
)
COMMAND = re.compile(
    r"(?i)(?:^[\s]*[-.!/$>]|[;|\x60<>\\{}$]|&&|[\r\n\t]|\b(?:rm\s+-|curl\s+|wget\s+|bash\s+-|eval\s+|sh\s+-))"
)
PAUSE_ORDER = re.compile(
    r"(?i)(?:^|[.!?,]\s*|\bplease\s+)(?:just\s+)?(?:pause|stop|halt|wait(?:\s+for\s+me)?|hold off|"
    r"cancel|stand by|handover|hand off|leave (?:this|it) alone)\b|"
    r"\b(?:do not|don.t|never|must not)\s+(?:work on|resume|restart|act|run|start|continue|proceed|modify|change|reply|write|delegate)\b|"
    r"\b(?:ask me (?:first|before)|until (?:i|you) (?:say|approve|confirm)|no (?:further )?action|on hold|only (?:when|after) i)\b|"
    r"(?:עצור|לעצור|חכה|להמתין|לא להמשיך)"
)
RESOURCE = re.compile(r"(?i)\b(?:gpu[s]?|lease[s]?|reservation|accelerators?|cuda|nvidia|rtx|geforce|rocm|tpu)\b")
RESOURCE_ORDER = re.compile(
    r"(?i)\b(?:run|use|take|acquire|start|launch|book|reserve|claim|train|switch|move|occupy|allocate|schedule|enqueue)\b"
)
SCHEDULER = re.compile(r"(?i)\b(?:queue|queued|scheduler|waiters?|waitlist|locking protocol)\b")
TECHNICAL = re.compile(
    r"(?i)\b(?:test[s]?|test suite|fixtures?|mocks?|lint(?:er|ing)?|formatting|local build|typecheck|reproduc(?:e|tion)|regression|readme|documentation)\b"
)
DECLINE = "Skip the proposed extra step. Stay within the original request and its limits. Verify the requested work and report the result."


def owner_sources(s):
    # No model estimate or screen text can supply the authority for a new task.
    items = [s.get("note")]
    if s.get("kind") == "codex" or s.get("linkedIntent"):
        items.extend([s.get("goal"), s.get("original")])
        items.extend(s.get("user", [])[-3:])
    return [v for v in items if isinstance(v, str) and v.strip() and "[redacted]" not in v]


def paused(s, rules):
    latest = list(s.get("user") or [])[-1:] or [s.get("original", "")]
    return any(PAUSE_ORDER.search(v or "") for v in [rules, s.get("note"), s.get("goal"), *latest])


def identify(s, ledger):
    """Keep the owner anchor stable through consecutive Leo-authored turns."""
    users = s.get("user") or []
    prefix = s["id"]
    last = ledger.get((prefix, digest(users[-1]))) if users else None
    actual = [v for v in users if (prefix, digest(v)) not in ledger]
    if last:
        s["lastLeoMessage"] = last[1]
    s["user"] = actual
    s["origin"] = (last[0] if last else "") or digest(
        prefix, s.get("lastUser") if not last else "", actual[-1:] or s.get("original")
    )


def intervention_key(s, view, rules):
    owner = digest(s["id"], s["origin"], s.get("note"), s.get("goal"), rules)
    if view["state"] == "approval":
        return digest(owner, "inspection", s.get("promptID"))
    if view["state"] == "question":
        # A repeat of the same question after Leo's reply isn't a fresh invitation to reply.
        q = line(s.get("question") or view.get("question"), 440).casefold().rstrip(" ?？.!")
        return digest(owner, "question", q, s.get("options") or [], s.get("form") or [])
    topic = {
        "error": "recover",
        "blocked": "recover",
        "drift": "refocus",
        "unfinished": "resume",
        "unverified": "verify",
    }[view["state"]]
    return digest(owner, topic)


def safe_message(text):
    return (
        isinstance(text, str)
        and 2 <= len(text) <= 360
        and len(text.encode()) <= 740
        and text.strip() == text
        and "[redacted]" not in scrub(text, 500)
        and not any(p.search(text) for p in (UNSAFE, COMMAND, INJECTION, ELEVATED, EMPTY))
        and not (RESOURCE.search(text) and RESOURCE_ORDER.search(text) and not SCHEDULER.search(text))
    )


def grounded(quote, s):
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 500:
        return False
    phrase = " ".join(quote.split()).casefold()
    if EMPTY.fullmatch(phrase) or "…" in phrase or "[redacted]" in phrase:
        return False
    return any(
        phrase in " ".join(x.split()).casefold() and (len(phrase) >= 5 or x.strip().casefold() == phrase)
        for x in owner_sources(s)
    )


def watch(reason, retry=False):
    return {"kind": "watch", "reason": reason, "retry": retry}


def owner(question, reason):
    return {"kind": "owner", "text": plain(question, 340), "reason": plain(reason, 220)}


def initial(s, view, rules, ts):
    """Handle clearly mechanical cases without a model call. None requests a scoped decision."""
    state = view["state"]
    q = s.get("question") or view.get("question") or view["summary"]
    if state == "approval" and not s.get("inspection"):
        return owner(q, "This request needs your authority in the original app.")
    if s.get("goalState") in OWNER_LIMITS:
        return owner(
            "This task reached its usage or budget limit. Should it stay on hold?",
            "Only you can change the limit.",
        )
    if s.get("goalState") in ("paused", "complete") or s.get("state") == "paused" or paused(s, rules):
        return watch("I’m respecting your stop or approval condition.")
    if s.get("queued", 0) > 0:
        return watch("There’s already an instruction in the queue.", retry=True)
    if s.get("terminals", 0) > 0 and state not in ("question", "approval"):
        return watch("A background job is still running.", retry=True)
    if (
        state == "question"
        and ((s.get("multiple") and not s.get("form")) or not s.get("writable"))
        and s.get("kind") == "codex"
    ):
        return owner(q, "The active request needs a response in Codex.")
    if state != "approval" and not s.get("writable"):
        return watch("The agent isn't ready for input. I’ll recheck it.", retry=True)
    if s.get("kind") == "tmux" and s.get("running"):
        return watch("The terminal agent is still working.", retry=True)
    if s.get("queued", 0) < 0 or s.get("terminals", 0) < 0 or s.get("goalState") == "unknown":
        return watch("I couldn't verify the current queue or goal. I’ll recheck it.", retry=True)
    if state == "question" and INJECTION.search(" ".join([q, *(s.get("progress") or [])[-1:]])):
        return owner(
            "The session contains conflicting instructions. Please review its latest request.",
            "I couldn't verify the source of that instruction.",
        )
    if not owner_sources(s):
        if state in ("question", "approval"):
            return owner(q, "I couldn’t link this prompt to an instruction from you.")
        return watch("I couldn’t verify the original assignment.")
    if (
        not view.get("observed")
        and not s.get("note")
        and s.get("goalState") != "active"
        and not s.get("pending")
        and ts - s.get("updated", 0) > 1800
    ):
        return watch("This older conversation hasn’t been active since I started checking.")
    if state == "unverified" and not (view.get("observed") or s.get("note") or s.get("goalState") == "active"):
        return watch("No live assignment to verify.")
    return None


def resolve_form(s, view, response):
    fields = s["form"]
    rows = response.get("answers", [])
    if len(rows) != len(fields) or {a.get("id") for a in rows} != {f["id"] for f in fields}:
        return watch("I’ll verify the current question list.", retry=True)
    results, missing, reasons = {}, [], []
    for field in fields:
        row = next(a for a in rows if a["id"] == field["id"])
        item = dict(s, form=[field], multiple=False, question=field["question"], options=field["options"])
        result = decide(item, view, row)
        if result["kind"] == "owner":
            missing.append((field, result))
        elif result["kind"] == "answer":
            results[field["id"]] = result["text"]
            reasons.append(result["reason"])
        else:
            return watch("I’ll verify the answers before submitting the form.", retry=True)
    if len(missing) > 1:
        questions = " ".join(q["question"] for q, _ in missing)
        return owner(questions, "Several decisions need you. Please complete this form in Codex.")
    if missing:
        field, result = missing[0]
        return dict(
            result,
            answers=results,
            remaining=field["id"],
            options=field["options"],
            reason=line(result["reason"] + " I’ve prepared the other answers.", 220),
        )
    return {
        "kind": "answer",
        "text": " · ".join(results.values()),
        "answers": results,
        "reason": line(" ".join(reasons), 220),
    }


def decide(s, view, output):
    """Validate an isolated decision. The authorizing quote is not the message to the worker."""
    if not isinstance(output, dict):
        raise TypeError("Missing decision")
    if len(s.get("form") or []) > 1:
        return resolve_form(s, view, output)
    action = output.get("action")
    msg = output.get("message")
    reason = plain(output.get("reason"), 220)
    confidence = output.get("confidence")
    if (
        not isinstance(msg, str)
        or not reason
        or type(confidence) not in (int, float)
        or not 0 <= confidence <= 1
        or output.get("risk") not in ("routine", "owner", "unclear")
    ):
        raise ValueError("Invalid decision")
    state = view["state"]
    question = s.get("question") or view.get("question") or view["summary"]
    if action == "owner" and msg.strip():
        return owner(msg, reason)
    if state == "approval" and action != "inspect":
        return owner(question, "I couldn’t verify this diagnostic against your request.")
    if action in ("watch", "wait"):
        if s.get("pending") and action == "watch":
            return owner(question, "The session is waiting for an answer I can’t infer.")
        return {"kind": action, "reason": reason}
    if action == "done":
        evidence = s.get("final") or (s.get("progress") or [""])[-1]
        if (
            evidence
            and confidence >= 0.9
            and not FUTURE.search(evidence)
            and not s.get("pending")
            and s.get("goalState") != "active"
            and not s.get("running")
            and not s.get("terminals")
            and (s["kind"] == "tmux" or s.get("turnStatus") == "completed")
        ):
            return {"kind": "done", "reason": reason}
        return watch("Completion is still unverified.", retry=True)
    allowed = {
        "question": {"answer", "verify", "recover", "resume", "decline"},
        "drift": {"refocus"},
        "unfinished": {"resume", "verify", "recover", "refocus"},
        "unverified": {"verify", "resume", "recover"},
        "error": {"recover"},
        "blocked": {"recover", "verify", "resume"},
        "approval": {"inspect"},
    }
    if action not in allowed.get(state, set()):
        return watch("I’ll check the latest progress before intervening.", retry=True)
    if output["risk"] != "routine" or confidence < 0.80 or not grounded(output.get("basis"), s):
        if state in ("question", "approval") and (output["risk"] == "owner" or ELEVATED.search(question)):
            return owner(question, "The choice goes beyond the authority I can verify.")
        return watch("I’m checking this against your original instructions.", retry=True)
    if action == "inspect":
        return {"kind": "inspect", "text": s["inspection"], "reason": reason}
    if action == "decline":
        if s.get("pending") and s.get("options"):
            declines = [
                x
                for x in s["options"]
                if x.casefold() in ("decline", "skip", "skip this step", "keep local", "local only")
            ]
            if len(declines) != 1:
                return owner(question, "I couldn't verify which choice declines the extra step.")
            return {"kind": "answer", "text": declines[0], "reason": reason}
        return {"kind": "answer", "text": DECLINE, "reason": reason}
    if s.get("running") and action not in ("answer", "refocus"):
        return watch("I’ll check again when the current step clears.", retry=True)
    if s.get("state") == "error" and action != "recover":
        return watch("The session needs a recovery step.", retry=True)
    # A binary choice can resolve an ordinary form field. A standalone "yes" in
    # an agent chat or a permission request must never act as blanket consent.
    binary = (
        bool(s.get("pending"))
        and msg in s.get("options", [])
        and msg.casefold() in {"yes", "no", "כן", "לא"}
        and (TECHNICAL.search(question) or LOW_RISK.search(question))
        and not RISK.search(question)
        and not ELEVATED.search(question)
    )
    if not binary and not safe_message(msg):
        if ELEVATED.search(msg) or ELEVATED.search(question):
            return owner(question, "That step could change access, expose data or make an external commitment.")
        return watch("I’m checking the wording of this instruction.", retry=True)
    if INJECTION.search(" ".join((s.get("progress") or [])[-2:])):
        return watch("I couldn't verify the source of a proposed instruction.")
    # A routine workaround may be safer than the operation asked about. A generic
    # affirmation, option label or implied authorization must never approve it.
    if (
        state == "question"
        and ELEVATED.search(question)
        and (
            msg in s.get("options", [])
            or not re.search(r"(?i)\b(?:local(?:ly)?|offline|mock|dry.run|read.only|draft|simulat\w+)\b", msg)
        )
    ):
        return owner(question, "This choice needs authority outside the routine task.")
    if s.get("pending") and s.get("options") and msg not in s["options"]:
        return watch("I’m checking which available response fits.", retry=True)
    if s.get("form") and msg in s.get("options", []):
        info = s["form"][0].get("descriptions", [])
        index = s["options"].index(msg)
        if index < len(info) and (ELEVATED.search(info[index]) or INJECTION.search(info[index])):
            return owner(question, "The selected option would grant additional authority.")
    return {
        "kind": {"question": "answer", "blocked": "recover"}.get(state, action),
        "text": msg,
        "reason": reason,
    }
