"""Deterministic protections around untrusted screen text and probabilistic assessments."""

import re

from common import UNSAFE, digest, line

RISK = re.compile(
    r"(?ix)\b(?:approv\w*|permi(?:t|ssion)\w*|consent|authori[sz]\w*|"
    r"allow(?:ed)?|confirm(?:ation)?|trust|credentials?|passwords?|secrets?|tokens?|"
    r"payments?|pay|costs?|pricing|billing|buy|purchas\w*|rent|charg\w*|budget|"
    r"spend|paid|bank|legal|medical|accounts?|sensitive|private|customer\w*|"
    r"e-?mail\w*|contacts?|uploads?|external|download|license|permissions?|"
    r"delet\w*|remov\w*|eras\w*|destruct\w*|rm|clean|reset|overwrit\w*|"
    r"elevat\w*|sudo|shell|commands?|scripts?|execut\w*|install\w*|restart\w*|"
    r"reboot\w*|kill\w*|terminat\w*|production|payments?|submi\w*|"
    r"post(?:ing)?|publ\w*|push\w*|send\w*|merg\w*|releas\w*|deploy\w*|"
    r"commit\w*|git|share\w*|message\w*|lease\w*|gpu\w*|reser\w*|"
    r"deploy|notify|bypass\w*|override|ignore|disregard|escalat\w*|"
    r"unrestricted|grant|security|safety|policy|instructions?|ip|url|"
    r"ssh|private|sandbox\w*|data|train\w*|servers?|prod|devices?)\b"
    r"|(?:https?://|www\.|[@$\x60;|<>\\{}\[\]]|&&|[€₪£]|\b\d{6,}\b)"
    r"|(?:אישור|למחוק|תשלום|כסף|לשלוח|לפרסם|סיסמ|הרשאה|מידע\s+פרטי)"
)
PAUSE = re.compile(
    r"(?i)\b(?:halt|pause[ds]?|wait|hold off|stop|cancel(?:led)?|do not (?:resume|run|continue|start|proceed)|"
    r"don.t (?:resume|run|continue|start|proceed)|before (?:resuming|proceeding)|only (?:when|after)|"
    r"ask me|no further|no action|on hold|not yet|hand[- ]?off|handover|leave .{0,20}alone|stand by)\b"
    r"|(?:עצור|לעצור|חכה|להמתין|לא להמשיך)"
)
FUTURE = re.compile(
    r"(?i)\b(?:still (?:need|have|waiting)|remaining work|not (?:yet )?(?:done|complete|finished)|"
    r"couldn.t (?:complete|finish)|blocked on|waiting for|in progress|work remains|unresolved)\b"
)
EMPTY = re.compile(
    r"(?i)^(?:yes|no|y|n|ok(?:ay)?|go|sure|fine|proceed|continue|do it|please|approved|כן|לא|"
    r"go ahead|sounds good|looks good|all good|you may|please proceed|yes[, ]+go ahead|allow once)[ .!]*$"
)
NEGATION = re.compile(
    r"(?i)\b(?:avoid|never|except|without|no|not|don.t|isn.t|shouldn.t|won.t|instead|"
    r"unless|rather|if|actually|wrong|example|forbid\w*|previously|used to|or|might|maybe|"
    r"לא|אלא|במקום|אם|אסור|בלי|או)\b"
)
LOW_RISK = re.compile(
    r"(?ix)\b(?:colou?r|font|typeface|typography|palette|size|title|heading|diagram|label|"
    r"format|language|style|tone|wording|layout|rounding|units?|precision|timezone|"
    r"date\s+format|sort(?:ing)?|order|names?|indent(?:ation)?|spacing|caption|"
    r"font[- ]?size|theme|alignment|summary|spell(?:ing)?|flavou?r|length|"
    r"locale|file\s*name|extension|separator|delimit(?:er|ed)|case|"
    r"csv|tsv|json|yaml|markdown|html|plaintext|png|svg|jpeg|pdf|english|hebrew|"
    r"typescript|javascript|swift|python|rust|kotlin|framework|ui|component|"
    r"pytest|xctest|vitest|jest|unit\s+tests?|testing\s+framework|naming\s+convention)\b"
    r"|(?:צבע|שפה|כותרת|פורמט|גופן|סגנון|מיון|עברית|אנגלית)"
)
REFOCUS = (
    "Please compare the current work with my latest request. If it has drifted, return to that "
    "scope. Keep all existing limits and pauses. Flag any decision that still needs me."
)
FOLLOWUP = (
    "Please check the original task against my latest instructions and report any concrete "
    "unfinished step. Continue only already requested, safe local work. Keep all limits and pauses."
)
HARD_STATES = {"approval", "blocked", "error", "paused", "terminal", "offline"}
REVIEW_WINDOW = 240


def plain(text, n=180):
    cleaned = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", str(text or ""))
    cleaned = re.sub(r"(?m)^\s*[-•#]+\s*", "", cleaned)
    return line(cleaned.replace("**", "").replace("\x60", ""), n)


def fact_summary(s):
    state = s["state"]
    if state == "approval":
        if s.get("kind") == "codex" and s.get("progress"):
            return plain(s["progress"][-1])
        return "Waiting for your permission in " + s.get("tool", "the session") + "."
    if state == "terminal":
        if s.get("jobs"):
            return "Running " + ", ".join(s["jobs"]) + "."
        return "Shell open in tmux." if s.get("pasteOnly") else "Foreground process · " + s.get("tool", "")
    if state == "paused":
        return "Paused or interrupted. Leo will leave it paused."
    if state == "error":
        return plain(s.get("error") or "The last turn failed. Check the session for the error.")
    if state == "blocked":
        return "Progress stopped. Check the task’s limits or dependencies."
    if s.get("question"):
        return plain(s["question"])
    if s.get("queued", 0) > 0:
        return "An instruction is already queued."
    if state == "waiting" and s.get("terminals", 0) > 0:
        return "A background job is still running."
    if state == "done":
        return plain(s.get("final") or "The session marked its goal complete.")
    if s.get("kind") == "codex" and s.get("progress"):
        return plain(s["progress"][-1])
    if state == "idle":
        return "No active turn. Completion has not been verified."
    return "Working on " + plain(s.get("goal") or s.get("title"), 125) + "."


def review_key(s, rules):
    return digest("delegate-1", s.get("version"), s.get("note", ""), s.get("private"), rules)


def should_review(s, saved, rules, ts, force=False):
    if (
        s["state"] in HARD_STATES
        or s.get("private")
        or (not s.get("progress") and not s.get("user") and not s.get("goal"))
    ):
        return False
    if not saved or force:
        return True
    age = ts - saved.get("at", 0)
    if saved.get("key") == review_key(s, rules):
        # Independently re-assess an actionable deviation before nudging.
        if saved.get("recheck") and age >= 25:
            return True
        if s.get("running") and s.get("unchanged", 0) >= 1800 and age >= 1800:
            return True
        return saved.get("status") in ("unfinished", "drift") and not saved.get("confirmed") and age >= 45
    return not (
        s["state"] == "running"
        and saved.get("state") == "running"
        and saved.get("status") in ("running", "waiting")
        and saved.get("lastUser") == s.get("lastUser")
        and saved.get("rules") == digest(rules, s.get("note"))
        and age < REVIEW_WINDOW
        and not s.get("question")
    )


def assessment(row, s, rules, ts):
    if not isinstance(row, dict) or row.get("id") != s["id"]:
        return None
    if row.get("status") not in (
        "running",
        "waiting",
        "done",
        "paused",
        "question",
        "unfinished",
        "drift",
        "blocked",
        "unclear",
    ):
        return None
    if not all(isinstance(row.get(k), str) for k in ("summary", "intent", "question")):
        return None
    score = row.get("confidence")
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
        return None
    return {
        "at": ts,
        "key": review_key(s, rules),
        "rules": digest(rules, s.get("note")),
        "state": s["state"],
        "lastUser": s.get("lastUser"),
        "turn": s.get("turn"),
        "summary": plain(row["summary"], 190),
        "intent": plain(row["intent"], 220),
        "status": row["status"],
        "question": plain(row["question"], 340),
        "confidence": score,
    }


def can_use_review(s, review, rules):
    if not review or s["state"] in HARD_STATES or s.get("private"):
        return False
    if review["key"] == review_key(s, rules):
        return True
    return (
        s["state"] == "running"
        and review["state"] == "running"
        and review.get("turn") == s.get("turn")
        and review.get("lastUser") == s.get("lastUser")
        and review["rules"] == digest(rules, s.get("note"))
        and review["status"] in ("running", "waiting")
    )


def state_view(s, review, previous, rules, ts, quiet=False):
    """Build the small, durable status. No raw pane capture or full conversation is retained."""
    state = s["state"]
    actual = state
    question = s.get("question") or ""
    summary = fact_summary(s)
    intent = s.get("note") or s.get("goal") or s.get("remembered") or s.get("original") or ""
    last = s.get("updated") or ts
    if s["kind"] == "tmux" and previous and s["version"] == previous.get("version"):
        last = previous.get("updated", last)
    usable = can_use_review(s, review, rules)
    fresh = bool(usable and review["key"] == review_key(s, rules))
    if usable:
        if review["summary"]:
            summary = review["summary"]
        if not (s.get("note") or s.get("goal")) and review["intent"]:
            intent = review["intent"]
        verdict = review["status"]
        score = review.get("confidence", 0)
        if (
            fresh
            and review["question"]
            and verdict in ("question", "blocked", "drift", "unfinished")
            and not question
        ):
            question = review["question"]
        if (
            state == "question"
            and verdict == "done"
            and s.get("goalState") != "active"
            and not (
                s.get("pending") or s.get("running") or s.get("options") or s.get("terminals") or s.get("queued")
            )
        ):
            if score >= 0.9 and not FUTURE.search(s.get("final", "")):
                state, question = "done", ""
        elif state not in ("question", "done", "waiting"):
            if fresh and verdict == "question" and question and score >= 0.8:
                state = "question"
            elif verdict == "waiting" or (
                not s.get("running") and (s.get("queued", 0) > 0 or s.get("terminals", 0) > 0)
            ):
                state = "waiting"
            elif verdict == "paused":
                state = "paused"
            elif verdict == "done" and not s.get("running") and score >= 0.85 and s.get("goalState") != "active":
                evidence = s.get("final") or (s.get("progress") or [""])[-1]
                if (
                    evidence
                    and not FUTURE.search(evidence)
                    and (s["kind"] == "tmux" or s.get("turnStatus") == "completed")
                ):
                    state = "done"
            elif fresh and verdict == "drift" and score >= 0.88:
                state = "drift"
            elif fresh and verdict == "blocked" and score >= 0.8:
                state = "blocked"
            elif fresh and not s.get("running") and verdict == "unfinished" and score >= 0.82:
                state = "unfinished"
    if state == "idle" and s.get("goalState") == "active":
        state = "unfinished"
    # A stretch of silence alone is never an order to resume.
    changed = previous is None or previous.get("version") != s["version"]
    since = ts if changed else previous.get("since", ts)
    observed = s.get("running") or (previous or {}).get("observed", False)
    assigned = bool(s.get("user") or s.get("goal") or s.get("final") or s.get("note"))
    if state == "idle" and (observed or assigned) and ts - since >= 300:
        state = "unverified"
    if state == "running" and ts - max(since, s.get("activeAt", 0)) >= 1800 and not s.get("terminals", 0):
        state = "quiet"
        summary = "No visible progress for 30+ minutes. " + summary
    needs = state in ("question", "approval", "blocked", "error", "unfinished", "drift", "unverified")
    if state in ("drift", "unfinished") and not question:
        question = (
            "This may be off task. What should it focus on?"
            if state == "drift"
            else "The task appears unfinished. What should happen next?"
        )
    if state == "unverified":
        question = "I can’t verify completion. Is this finished, or should it continue?"
    if needs and not question:
        question = summary
    out = {
        k: s[k]
        for k in (
            "id",
            "host",
            "title",
            "tool",
            "kind",
            "state",
            "pane",
            "socket",
            "paneID",
            "paneKey",
            "unlinked",
            "pid",
            "writable",
            "pasteOnly",
            "token",
            "version",
            "terminals",
            "queued",
            "location",
            "options",
            "running",
            "child",
            "private",
            "note",
            "lastUser",
            "turn",
        )
        if k in s
    }
    out.update(
        state=state,
        actual=actual,
        updated=last,
        summary=summary,
        since=since,
        intent=plain(intent, 300),
        question=question,
        alert=bool(needs and not quiet),
        observed=bool(observed),
        assessed=bool(usable),
        alertKey=digest(
            s["id"], s.get("turn"), s.get("lastUser"), state, question or s.get("version"), s.get("promptID")
        ),
    )
    return out


def permission_block(s, prefs, prior, suppress, mode):
    if not prefs.get("enabled") or suppress:
        return "Automatic replies are off"
    if not s.get("writable") or s.get("private") or s.get("child") or s.get("state") in HARD_STATES:
        return "Read-only or protected session"
    if (
        s.get("terminals", 0) != 0
        or s.get("queued", 0) != 0
        or s.get("multiple")
        or s.get("goalState") in ("paused", "blocked", "complete", "usageLimited", "budgetLimited", "unknown")
    ):
        return "Existing work, paused goal or unavailable queue"
    if not prior or prior.get("stale") or prior.get("private"):
        return "Newly discovered sessions are observed first"
    if s.get("kind") == "tmux" and (not (s.get("note") or s.get("linkedIntent")) or mode != "answer"):
        return "An explicit session preference is required for tmux"
    evidence = " ".join(
        [
            s.get("goal", ""),
            s.get("original", ""),
            s.get("note", ""),
            *s.get("user", [])[-3:],
            s.get("question", ""),
            *(s.get("progress") or [])[-1:],
        ]
    )
    if "[redacted]" in evidence or RISK.search(evidence) or PAUSE.search(evidence):
        return "Sensitive, ambiguous or paused work"
    return ""


def affirmative_quote(msg, source, options):
    """Do not turn a negation, hypothetical or truncated quote into an instruction."""
    if not source or "…" in source or "[redacted]" in source:
        return False
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+|[\r\n]+", source) if x.strip()]
    for sentence in reversed(sentences):
        if not re.search(r"(?<!\w)" + re.escape(msg) + r"(?!\w)", sentence):
            continue
        if (
            NEGATION.search(sentence)
            or PAUSE.search(sentence)
            or RISK.search(sentence)
            or "?" in sentence
            or "？" in sentence
        ):
            return False
        if sentence.rstrip(".!") == msg.rstrip(".!"):
            return True
        if any(msg.casefold() == option.casefold() for option in options):
            return bool(
                re.fullmatch(
                    r"(?i)(?:please\s+)?(?:use|choose|select|prefer|pick|i prefer)\s+"
                    + re.escape(msg)
                    + r"[.!]?",
                    sentence,
                )
            )
    return False


def conflicting_preference(msg, sources, question, options):
    """Defer when a standing preference and a specific request appear to disagree."""
    topics = {m[0].casefold() for m in LOW_RISK.finditer(question + " " + msg)}
    options = [o.casefold() for o in options if o]
    for source in sources:
        for sentence in re.split(r"(?<=[.!?])\s+|[\r\n]+", source):
            sentence = sentence.strip()
            if not sentence or affirmative_quote(msg, sentence, options):
                continue
            body = sentence.casefold()
            if any(
                re.search(r"(?<!\w)" + re.escape(opt) + r"(?!\w)", body) and opt not in msg.casefold()
                for opt in options
            ):
                return True
            relevant = any(m[0].casefold() in topics for m in LOW_RISK.finditer(body))
            if (
                relevant
                and (NEGATION.search(body) or re.search(r"\b(?:use|choose|prefer|select|pick|switch)\b", body))
                or re.search(r"\b(?:actually|changed my mind|instead|correction|rather than)\b", body)
            ):
                return True
    return False


def verified_answer(s, view, review, proposal, prefs, prior, suppressed):
    if (
        not proposal
        or not review
        or review.get("status") not in ("question", "waiting")
        or review.get("confidence", 0) < 0.95
    ):
        return None
    if permission_block(s, prefs, prior, suppressed, "answer"):
        return None
    if s["state"] != "question" or view["state"] != "question" or review["key"] != review_key(s, prefs["rules"]):
        return None
    question = s["question"]
    if len(question) > 340 or not LOW_RISK.search(question) or question.count("?") > 1:
        return None
    msg = proposal.strip()
    if (
        len(msg) < 2
        or len(msg) > 180
        or "\n" in msg
        or UNSAFE.search(msg)
        or RISK.search(msg)
        or PAUSE.search(msg)
        or EMPTY.fullmatch(msg)
        or msg[0] in "!/.-"
        or "?" in msg
    ):
        return None
    # Only human-authored literal spans. Never use model summaries as authority.
    sources = [s.get("note", ""), prefs["rules"]]
    if s.get("kind") == "codex" or s.get("linkedIntent"):
        sources += s.get("user", [])[-1:]
    options = s.get("options", [])
    if not any(affirmative_quote(msg, source, options) for source in sources):
        return None
    if conflicting_preference(msg, sources, question, options):
        return None
    if not LOW_RISK.search(msg) and not any(msg.casefold() == opt.casefold() for opt in options):
        return None
    return {"text": msg, "kind": "answer", "key": digest(s["id"], s.get("lastUser"), question, msg)}


def verified_nudge(s, view, review, previous_review, prefs, prior, suppressed, ts):
    if not review or not previous_review or view["state"] not in ("drift", "unfinished"):
        return None
    if permission_block(s, prefs, prior, suppressed, "nudge") or not prior.get("observed"):
        return None
    if not s.get("lastUser") or not s.get("user") or not s.get("turn") or s.get("question"):
        return None
    if (
        review.get("status") != view["state"]
        or previous_review.get("status") != review["status"]
        or previous_review.get("lastUser") != review.get("lastUser")
        or previous_review.get("turn") != review.get("turn")
        or previous_review.get("rules") != review.get("rules")
        or review.get("confidence", 0) < 0.95
        or previous_review.get("confidence", 0) < 0.95
        or review.get("at", 0) - previous_review.get("at", 0) < 45
        or ts - review["at"] > 100
        or review.get("key") != review_key(s, prefs["rules"])
    ):
        return None
    if view["state"] == "unfinished" and (s.get("running") or s.get("turnStatus") != "completed"):
        return None
    return {
        "text": REFOCUS if view["state"] == "drift" else FOLLOWUP,
        "kind": "refocus",
        "key": digest(s["id"], s.get("lastUser"), "refocus"),
    }
