"""One owner-controlled loop. Sampling and decisions are serialized, with immediate cancellation."""

import threading
import uuid
from pathlib import Path

import decisions
import policy
from brain import Brain
from common import Deferred, digest, line, now, scrub
from fleet import Fleet
from journal import Journal
from transport import Transport

DEFAULTS = {
    "enabled": False,
    "interval": 120,
    "rules": "",
    "hosts": ["local"],
    "notify": True,
}
ORDERS = [
    "approval",
    "question",
    "blocked",
    "error",
    "drift",
    "unfinished",
    "unverified",
    "running",
    "quiet",
    "waiting",
    "idle",
    "paused",
    "done",
    "offline",
    "terminal",
]


def preferences(existing, updates, fleet=None):
    fleet = fleet or Fleet()
    val = {k: existing.get(k, v) for k, v in DEFAULTS.items()}
    val["hosts"] = [h for h in fleet.names if h == fleet.local or h in existing.get("hosts", [])]
    for k, v in updates.items():
        if k not in DEFAULTS:
            continue
        if k == "interval":
            val[k] = max(30, min(3600, int(v)))
        elif k == "hosts" and isinstance(v, list):
            val[k] = [h for h in fleet.names if h in v or h == fleet.local]
        elif k == "rules" and isinstance(v, str):
            val[k] = scrub(v, 1800)
        elif k in ("enabled", "notify") and isinstance(v, bool):
            val[k] = v
    return val


class Engine:
    def __init__(self, root, emit, transport=None, brain=None, local_only=False):
        self.journal = Journal(root)
        self.emit = emit
        self.config_error = ""
        self.candidates = {}
        try:
            self.fleet = getattr(transport, "fleet", None) or Fleet.load(root)
        except (OSError, ValueError, RecursionError):
            self.config_error = (
                "Check machines.json in the Leo data folder, then restart Leo. Monitoring remains off."
            )
            self.fleet = Fleet()
        self.transport = transport or Transport(self.fleet)
        old = self.journal.get("prefs", {})
        # An explicit former opt-out never silently enables the expanded delegate.
        if any(old.get(k) is False for k in ("auto", "codex", "nudge")):
            old["enabled"] = False
        self.prefs = preferences({}, old, self.fleet)
        self.activated = self.prefs["enabled"] or self.journal.get("activated", False)
        if self.config_error:
            self.prefs["enabled"] = False
        elif old and old != self.prefs:
            self.journal.put("prefs", self.prefs)
        self.local_only = local_only
        if self.local_only:
            self.prefs["hosts"] = [self.fleet.local]
        self.cancelled = getattr(self.transport, "cancelled", None) or threading.Event()
        self.brain = brain or Brain(Path(root) / "Session", self.cancelled)
        self.current = self.journal.load()
        self.raw = {}
        self.forms = {}
        self.next_check = 0
        self.next_model = 0
        self.failures = 0
        self.last_error = ""
        self.active = ""
        self._drafts = set()
        self._draft_lock = threading.Lock()
        if isinstance(self.transport, Transport):
            self.transport.composing = self.composing

    def hold(self, ident, active):
        """Let the input reader suppress automatic replies even while a review runs."""
        with self._draft_lock:
            if active:
                self._drafts.add(ident)
            else:
                self._drafts.discard(ident)

    def composing(self, ident):
        with self._draft_lock:
            return ident in self._drafts

    def cancel(self):
        self.cancelled.set()
        self.transport.cancel()
        self.brain.stop()

    def close(self):
        self.cancel()
        self.journal.close()

    def phase(self, text):
        self.active = text
        self.emit({"type": "phase", "phase": text})

    def publish(self):
        self.emit(
            {
                "type": "state",
                "prefs": self.prefs,
                "catalog": self.fleet.catalog,
                "activated": self.activated,
                "configError": self.config_error,
                "snapshot": self.current,
                "history": self.journal.history(),
                "actions": self.journal.actions(),
                "chat": self.journal.chat(),
                "next": self.next_check,
                "phase": self.active,
            }
        )

    def set_preferences(self, update):
        was = self.prefs
        if self.config_error:
            raise ValueError(self.config_error)
        self.prefs = preferences(self.prefs, update, self.fleet)
        if self.local_only:
            self.prefs["hosts"] = [self.fleet.local]
        if self.prefs["enabled"]:
            self.candidates.clear()
            if not self.activated:
                self.journal.put("activated", True)
            self.activated = True
        if was["hosts"] != self.prefs["hosts"]:
            self.candidates.clear()
            self.raw.clear()
        self.journal.put("prefs", self.prefs)
        if not self.prefs["enabled"]:
            self.brain.stop()
            self.raw.clear()
            self.forms.clear()
            self.next_check = 0
        elif not was["enabled"] or any(was[x] != self.prefs[x] for x in ("rules", "hosts")):
            self.next_check = 0
            self.next_model = 0
            self.forms.clear()
            self.brain.stop()
        elif was["interval"] != self.prefs["interval"]:
            self.next_check = (self.current or {}).get("started", now()) + self.prefs["interval"]
        self.publish()

    @staticmethod
    def excluded(row, choices):
        return bool(
            row.get("unlinked")
            or any(choices.get(key, {}).get("private") for key in (row["id"], row.get("paneKey")) if key)
        )

    def privacy(self, row, value):
        self.journal.choice(row["id"], "hidden", int(value))
        if row.get("paneKey"):
            # A temporarily missing history adapter must not restore review of the same pane.
            self.journal.choice(row["paneKey"], "hidden", int(value))

    def discover(self):
        """Owner-requested list before activation. No model, delivery or persisted sample."""
        if self.config_error:
            raise ValueError(self.config_error)
        if self.prefs["enabled"]:
            raise ValueError("Use Status to choose sessions while Leo is on.")
        self.candidates.clear()
        machines, rows, notices = self.transport.snapshot(self.prefs["hosts"], self.cancelled, sessions_only=True)
        if self.cancelled.is_set():
            return
        choices = self.journal.choices()
        for row in rows:
            if row["state"] == "terminal" or row.get("unlinked"):
                continue
            self.candidates[row["id"]] = {
                "id": row["id"],
                "title": line(row["title"], 82),
                "tool": line(row["tool"], 32),
                "machine": self.fleet.names[row["host"]],
                "paneKey": row.get("paneKey"),
                "excluded": self.excluded(row, choices),
            }
        for m in machines:
            if not m.get("online"):
                notices.append(self.fleet.names[m["host"]] + " is offline.")
        self.emit({"type": "scope", "candidates": list(self.candidates.values()), "message": " ".join(notices)})

    def find(self, ident, token=None):
        row = next((s for s in (self.current or {}).get("sessions", []) if s["id"] == ident), None)
        if not row or row.get("stale") or row["host"] not in self.prefs["hosts"]:
            raise ValueError("This session is no longer live. Check again.")
        if token and row["token"] != token:
            raise ValueError("This conversation changed. Read the latest question first.")
        return row

    def choice(self, ident, key, value, token=None):
        row = next((s for s in (self.current or {}).get("sessions", []) if s["id"] == ident), None)
        if not row or (token and row.get("token") != token):
            raise ValueError("This session has changed. Open it again.")
        if key == "note":
            row["note"] = value = scrub(value, 900)
            row["intent"] = value
        elif key == "hidden":
            row["private"] = bool(value)
            if value:
                row.update(
                    summary="Excluded from Codex review.",
                    intent="",
                    question="",
                    options=[],
                    alert=False,
                    assessed=False,
                )
            value = int(bool(value))
            self.brain.stop()
            self.raw.pop(ident, None)
        elif key == "dismissed":
            value = row["alertKey"]
            row["alert"] = False
        elif key == "finished":
            value = row["version"] if value else ""
            if value:
                row.update(alert=False, state="done", summary="Marked complete by you.", question="")
        else:
            raise ValueError("Unknown session setting")
        if key == "hidden":
            self.privacy(row, bool(value))
        else:
            self.journal.choice(ident, key, value)
        self.forms.pop(ident, None)
        if key != "dismissed":
            self.next_check = 0
        self.publish()

    def _review(self, rows, machines, saved, ts, notices, force):
        updates, proposed = {}, {}
        if self.local_only:
            return updates, proposed
        if ts < self.next_model and not force:
            notices.append(self.last_error)
            return updates, proposed
        rules = self.prefs["rules"]
        todo = [s for s in rows if policy.should_review(s, saved.get(s["id"]), rules, ts, force)]
        todo.sort(key=lambda s: 0 if s["state"] == "question" else 1 if s["state"] == "idle" else 2)
        for offset in range(0, len(todo), 8):
            if self.cancelled.is_set():
                return {}, {}
            batch = todo[offset : offset + 8]
            self.phase(f"Reviewing {len(batch)} session{'s' if len(batch) != 1 else ''}")
            try:
                outputs, proposals = self.brain.review(batch, machines, rules)
                for s in batch:
                    match = [a for a in outputs if isinstance(a, dict) and a.get("id") == s["id"]]
                    assessment = policy.assessment(match[0], s, rules, ts) if len(match) == 1 else None
                    if assessment:
                        old = saved.get(s["id"], {})
                        if (
                            assessment["status"] in ("unfinished", "drift")
                            and assessment["status"] == old.get("status")
                            and assessment["key"] == old.get("key")
                            and ts - old.get("at", ts) >= 45
                        ):
                            assessment["confirmed"] = True
                        updates[s["id"]] = assessment
                        if s["id"] in proposals:
                            proposed[s["id"]] = proposals[s["id"]]
                    else:
                        notices.append("Local status only for " + s["title"] + ".")
                self.failures, self.next_model, self.last_error = 0, 0, ""
            except Exception as exc:  # noqa: BLE001 - a failed review must not drop the local sample
                if self.cancelled.is_set():
                    return {}, {}
                self.failures += 1
                self.next_model = now() + min(1800, 60 * 2 ** min(5, self.failures - 1))
                self.last_error = "Local status only. Codex · " + line(exc, 175)
                notices.append(self.last_error)
                break
        return updates, proposed

    def _send(self, row, text, key, mode, automatic=False, paste=False, reason="", origin="", answers=None):
        if self.cancelled.is_set() or not self.prefs["enabled"] or self.local_only:
            raise ValueError("Leo is off. Nothing sent.")
        if automatic and self.composing(row["id"]):
            return None
        if not self.journal.reserve(row, key, mode, text, now(), reason, origin):
            if automatic:
                return None
            raise ValueError("This message was already handled. Check the delivery log.")
        try:
            if self.cancelled.is_set() or (automatic and self.composing(row["id"])):
                raise Deferred("Cancelled before sending.")
            ref = dict(self.reference(row), mode=mode, scoped=bool(row.get("note") or mode == "delegate"))
            if answers:
                ref["answers"] = answers
            result = self.transport.call(
                row["host"],
                {"op": "send", "ref": ref, "text": text, "automatic": automatic, "paste": paste},
            )
            note = result["message"]
            self.journal.finish(key, "sent", note)
            return note
        except Deferred as exc:
            self.journal.finish(key, "skipped", line(exc, 190))
            raise
        except Exception as exc:
            note = line(exc, 190) or "Delivery could not be verified. Check the session."
            self.journal.finish(key, "unconfirmed", note)
            raise ValueError(note) from exc

    @staticmethod
    def reference(row):
        return {
            key: row[key] for key in ("id", "host", "kind", "paneID", "socket", "version", "token") if key in row
        }

    def _resolve(self, s, view, old, current_review, earlier_review, proposal, machines, key, ts, notices):
        rules = self.prefs["rules"]
        fixed = decisions.initial(s, view, rules, ts)
        if fixed:
            return fixed
        receipt = self.journal.receipt(key)
        if receipt and receipt["status"] != "skipped":
            if receipt["status"] != "sent":
                return decisions.owner(
                    "I couldn’t confirm delivery. Please check the session before trying again.",
                    receipt["outcome"],
                )
            # A delivery is not completion. Wait for the agent to make progress rather than
            # telling it the same thing in a loop, even if it rephrases its progress.
            if ts - receipt["at"] < 300 or s.get("running") and view["state"] != "question":
                return decisions.watch("I already followed up. I’m checking for progress.", retry=True)
            if view["state"] in ("question", "approval"):
                return decisions.owner(s["question"], "I already responded, but this decision is still open.")
            return decisions.owner(
                "The same step is still unresolved after my follow-up. Should the session change course?",
                "I stopped repeating the instruction. " + view["summary"],
            )
        if self.next_model > ts:
            return decisions.watch("I’ll retry when Codex is available.", retry=True)
        # A direct answer or a well-established correction can avoid a second model call.
        answer = policy.verified_answer(s, view, current_review, proposal, self.prefs, old, False)
        if answer and not s.get("form") and decisions.safe_message(answer["text"]):
            return dict(answer, reason="You already specified this preference.")
        nudge = policy.verified_nudge(s, view, current_review, earlier_review, self.prefs, old, False, ts)
        if nudge:
            return dict(nudge, reason="Two checks found the same gap between the work and your request.")
        self.phase("Resolving a question" if view["state"] == "question" else "Checking the next step")
        try:
            choice = self.brain.decide(s, machines, rules)
            return decisions.decide(s, view, choice)
        except Exception as exc:  # noqa: BLE001 - one unavailable decision must not drop the fleet snapshot
            if not self.cancelled.is_set():
                notices.append("I’ll retry " + line(view["title"], 80) + " · " + line(exc, 120))
            return decisions.watch("I couldn’t confirm the next step yet.", retry=True)

    def _supervise(
        self, s, view, old, current_review, earlier_review, proposal, machines, ts, notices, force, allow_writes
    ):
        if view["state"] not in decisions.CANDIDATES or self.local_only:
            return
        # Only the owner disposition produces a notification. Uncertainty alone is status.
        view["alert"] = False
        key = decisions.intervention_key(s, view, self.prefs["rules"])
        view["decisionKey"] = key
        grouped = len(s.get("form") or []) > 1
        if grouped:
            view["writable"] = False
            prepared = self.forms.get(s["id"])
            if prepared and prepared["token"] == s["token"] and prepared["key"] == key:
                self._show_field(view, prepared["action"])
                return
        if self.composing(s["id"]):
            view["decision"] = "I’ll leave this reply to you while you're typing."
            return
        if now() - ts > 100:
            view["decision"] = "I’ll recheck the latest messages before acting."
            view["retry"] = True
            return
        if (
            not force
            and not grouped
            and old
            and old.get("decisionKey") == key
            and old.get("version") == s["version"]
            and old.get("verdict") in ("owner", "watch", "wait", "done")
            and not old.get("retry")
            and old.get("decisionAt", 0) + 1800 > ts
        ):
            action = {"kind": old["verdict"], "text": old.get("question", ""), "reason": old["decision"]}
            view["decisionAt"] = old["decisionAt"]
        else:
            action = self._resolve(
                s, view, old, current_review, earlier_review, proposal, machines, key, ts, notices
            )
            view["decisionAt"] = ts
        if self.cancelled.is_set():
            return
        if action.get("retry"):
            attempts = 1 + (old.get("attempts", 0) if old and old.get("decisionKey") == key else 0)
            view.update(retry=True, attempts=attempts)
            if (
                attempts >= 3
                and view["state"] in ("question", "approval", "blocked", "error")
                and not s.get("queued")
                and not self.composing(s["id"])
                and (s.get("writable") or s.get("pending"))
            ):
                action = decisions.owner(
                    s.get("question") or view.get("question") or view["summary"],
                    "I couldn’t resolve this after several checks. " + action["reason"],
                )
                view["retry"] = False
        kind = action["kind"]
        view.update(verdict=kind, decision=action["reason"])
        if kind == "owner":
            view.update(alert=True, question=action["text"])
            if grouped and action.get("remaining"):
                self.forms[s["id"]] = {"key": key, "token": s["token"], "action": action}
                self._show_field(view, action)
            return
        if kind in ("wait", "watch", "done"):
            if kind != "watch":
                view["state"] = "waiting" if kind == "wait" else "done"
                view["summary"] = action["reason"]
            if kind == "watch" and view["state"] == "question" and not action.get("retry"):
                view["state"] = "running" if s.get("running") else "idle"
            if view["state"] not in ("question", "approval"):
                view.update(question="", options=[])
            return
        if not allow_writes:
            view["decision"] = "Would send · " + action["text"]
            return
        if now() - ts > 100:
            view.update(retry=True, decision="I’ll recheck the conversation before sending.")
            return
        self.phase("Delegating" if kind != "answer" else "Answering")
        try:
            result = self._send(
                view,
                action["text"],
                key,
                kind,
                automatic=True,
                reason=action["reason"],
                origin=s["origin"],
                answers=action.get("answers"),
            )
            if result:
                label = {
                    "answer": "Replied",
                    "refocus": "Redirected",
                    "recover": "Asked for a fix",
                    "resume": "Delegated",
                    "verify": "Asked for verification",
                    "inspect": "Allowed once",
                }[kind]
                view.update(
                    state="waiting",
                    question="",
                    options=[],
                    writable=False,
                    summary=label + " · " + line(action["text"], 155),
                    sentAt=now(),
                )
        except Deferred as exc:
            view.update(retry=True, decision="I’ll check again. " + line(exc, 170))
        except ValueError as exc:
            view.update(
                alert=True,
                question="I couldn’t confirm delivery. " + line(exc, 160),
                decision="I won't send a duplicate.",
            )

    @staticmethod
    def _show_field(view, action):
        view.update(
            alert=True,
            question=action["text"],
            options=action["options"],
            writable=True,
            verdict="owner",
            decision=action["reason"],
        )

    def check(self, force=False, allow_writes=True):
        if not self.prefs["enabled"] or self.cancelled.is_set():
            return
        self.phase("Checking machines")
        started = now()
        machines, rows, notices = self.transport.snapshot(self.prefs["hosts"], self.cancelled)
        if self.cancelled.is_set():
            return
        prior = {s["id"]: s for s in (self.current or {}).get("sessions", [])}
        choices = self.journal.choices()
        saved = self.journal.reviews()
        ts = now()
        # Never turn an earlier automatic message into a new user instruction.
        ledger = self.journal.previous_messages()
        for s in rows:
            ident = s["id"]
            pick = choices.get(ident, {})
            s.update(note=pick.get("note", ""), private=self.excluded(s, choices))
            if ident in prior and not s["private"] and not prior[ident].get("private"):
                s["previous"] = prior[ident]["summary"]
                s["remembered"] = prior[ident].get("intent", "")
                if s["version"] == prior[ident].get("version"):
                    s["unchanged"] = max(0, ts - prior[ident].get("since", ts))
            decisions.identify(s, ledger)
        updates, proposals = self._review(rows, machines, saved, ts, notices, force)
        if self.cancelled.is_set():
            return
        display = []
        self.raw = {r["id"]: r for r in rows if not r.get("private")}
        self.forms = {k: v for k, v in self.forms.items() if k in self.raw and self.raw[k]["token"] == v["token"]}
        seen_ids = {r["id"] for r in rows}
        linked_panes = {
            (s["host"], s.get("socket"), s["pane"]) for s in rows if s["kind"] == "codex" and s.get("pane")
        }
        for s in rows:
            ident = s["id"]
            old = prior.get(ident)
            assessment = updates.get(ident, saved.get(ident)) if not self.local_only else None
            choice = choices.get(ident, {})
            view = policy.state_view(s, assessment, old, self.prefs["rules"], ts)
            if len(s.get("form") or []) > 1:
                view["writable"] = False
            if choice.get("finished") == view["version"] and view["state"] not in ("approval", "running"):
                view.update(state="done", alert=False, question="", summary="Marked complete by you.")
            dismissed = choice.get("dismissed") == view["alertKey"]
            if choice.get("dismissed") and not dismissed:
                # A resolved prompt must not silence a later occurrence in the same turn.
                self.journal.choice(ident, "dismissed", "")
            if dismissed or s["private"] or s.get("child"):
                view["alert"] = False
            if s["private"]:
                view.update(
                    summary="Excluded from Codex review.", question="", intent="", options=[], assessed=False
                )
            if not (dismissed or s["private"] or s.get("child") or self.local_only):
                self._supervise(
                    s,
                    view,
                    old,
                    updates.get(ident),
                    saved.get(ident),
                    proposals.get(ident),
                    machines,
                    ts,
                    notices,
                    force,
                    allow_writes,
                )
            display.append(view)
            if self.cancelled.is_set():
                return
        # Keep closed or unreachable sessions visible long enough to check the last outcome.
        online = {m["host"] for m in machines if m.get("online") and m.get("sessionsAvailable", True)}
        for ident, old in prior.items():
            if ident in seen_ids or old["host"] not in self.prefs["hosts"] or old["state"] == "terminal":
                continue
            if (
                old["kind"] == "tmux"
                and old.get("tool") == "codex"
                and (old["host"], old.get("socket"), old.get("pane")) in linked_panes
            ):
                continue
            missing = old.get("missing", ts)
            if ts - missing > 3600 * 12:
                continue
            state = old.get("lastState", old["state"])
            finished = state in ("done", "paused")
            disappeared = old["host"] in online
            warning = (
                disappeared
                and not finished
                and not old.get("child")
                and old.get("observed", False)
                and state in ("unfinished", "drift", "error", "blocked", "question", "approval")
                and ts - missing > 90
            )
            view = dict(
                old,
                state=state if finished else "offline",
                stale=True,
                lastState=state,
                missing=missing,
                writable=False,
                alert=False,
                pasteOnly=False,
                options=[],
                question="",
            )
            if not finished:
                view["summary"] = ("Session closed · " if disappeared else "Offline · ") + old.get(
                    "lastSummary", old["summary"]
                )
                view["lastSummary"] = old.get("lastSummary", old["summary"])
            if warning:
                view["question"] = "The session closed before I could verify completion."
                view["alertKey"] = digest(ident, missing, "closed")
                view["alert"] = (
                    not view.get("private") and choices.get(ident, {}).get("dismissed") != view["alertKey"]
                )
            display.append(view)
        display.sort(
            key=lambda r: (not r.get("alert"), ORDERS.index(r["state"]), r["host"], r["title"].casefold())
        )
        for item in machines + display:
            item.update(
                hostName=self.fleet.names.get(item["host"], item["host"]), local=item["host"] == self.fleet.local
            )
        completed = now()
        snapshot = {
            "started": started,
            "checked": completed,
            "sessions": display,
            "machines": machines,
            "notices": notices,
            "model": self.brain.model if not self.local_only else "",
            "reviewed": len(updates),
            "duration": completed - started,
        }
        self.journal.save(snapshot, updates)
        self.current = snapshot
        self.next_check = max(completed + 5, started + self.prefs["interval"])
        if any(
            s.get("sentAt") or (s.get("retry") and s.get("attempts", 0) <= 1)
            for s in display
            if not s.get("stale")
        ):
            self.next_check = min(self.next_check, completed + 30)
        self.active = ""
        self.publish()
        return snapshot

    def manual(self, command):
        if not self.prefs["enabled"] or self.cancelled.is_set():
            raise ValueError("Leo is off. Nothing sent.")
        if not command.get("token"):
            raise ValueError("Read the latest question first.")
        row = self.find(command["id"], command.get("token"))
        text = command["text"].strip()
        if not text:
            raise ValueError("Enter a message first.")
        if "[redacted]" in scrub(text, 4000):
            raise ValueError("Please handle credentials in the original app.")
        paste = bool(command.get("paste"))
        if not (row.get("pasteOnly") if paste else row.get("writable")):
            raise ValueError("The destination isn't ready for input.")
        self.phase("Delivering")
        answers = None
        prepared = self.forms.get(row["id"])
        if prepared and prepared["token"] == row["token"]:
            field = prepared["action"]
            answers = {**field["answers"], field["remaining"]: text}
            text = " · ".join(answers.values())
        receipt = self._send(
            row,
            text,
            command.get("request") or str(uuid.uuid4()),
            "paste" if paste else "manual",
            paste=paste,
            answers=answers,
        )
        self.forms.pop(row["id"], None)
        row.update(alert=False, writable=False, question="", summary=receipt)
        self.journal.choice(row["id"], "dismissed", row["alertKey"])
        self.hold(row["id"], False)
        self.emit({"type": "sent", "message": receipt, "target": row["id"]})
        self.next_check = 0

    def chat(self, text):
        if self.cancelled.is_set() or not self.prefs["enabled"] or self.local_only:
            raise ValueError("Turn Leo on to ask a question.")
        if not text.strip() or len(text) > 4000 or "[redacted]" in scrub(text, 4000):
            raise ValueError("Enter a message without credentials, up to 4,000 characters.")
        self.phase("Thinking")
        samples = []
        for view in (self.current or {}).get("sessions", []):
            if view.get("private") or view.get("stale") or view["host"] not in self.prefs["hosts"]:
                continue
            row = self.raw.get(view["id"])
            if row:
                samples.append(dict(row, summary=view["summary"]))
        history = self.journal.chat(6)
        self.journal.add_chat("You", text)
        try:
            answer, proposals, delegations = self.brain.chat(
                samples,
                (self.current or {}).get("machines", []),
                self.prefs["rules"],
                text,
                history,
                self.journal.actions(),
            )
        except Exception:
            self.journal.add_chat("Leo", "I couldn’t complete the request. Nothing was sent.")
            raise
        if self.cancelled.is_set():
            raise ValueError("Chat cancelled. Nothing was sent.")
        if delegations:
            reports = []
            for ident in delegations:
                if self.cancelled.is_set():
                    break
                row = self.find(ident)
                label = row["title"] + " · "
                try:
                    self.phase("Checking the assignment")
                    if (
                        not row.get("writable")
                        or row.get("private")
                        or row.get("child")
                        or self.raw.get(ident, {}).get("pending")
                        or row["state"] in ("paused", "approval", "terminal", "blocked")
                        or self.composing(ident)
                    ):
                        raise Deferred("I can’t safely route this instruction. Open the session to review it.")
                    check = self.brain.route(samples, text, ident)
                    if check.get("approve") is not True:
                        raise Deferred(line(check.get("reason") or "I couldn’t verify this assignment.", 180))
                    message = check.get("instruction")
                    if not decisions.safe_message(message) or message not in text:
                        raise Deferred("I couldn’t isolate the assignment in your message.")
                    self.phase("Delegating")
                    key = digest("chat", ident, row["token"], text)
                    receipt = self._send(
                        row,
                        message,
                        key,
                        "delegate",
                        automatic=True,
                        reason="You requested this in chat.",
                        origin=digest(ident, text),
                    )
                    if not receipt:
                        raise Deferred("Already handled or a draft is in progress. Check History.")
                    row.update(
                        alert=False,
                        writable=False,
                        question="",
                        state="waiting",
                        summary="Delegated · " + line(message, 155),
                        decision="You requested this in chat.",
                    )
                    reports.append(label + "Sent · " + message)
                    self.next_check = 0
                except Deferred as exc:
                    reports.append(label + "Not sent. " + line(exc, 180))
                except Exception as exc:  # noqa: BLE001 - never misreport a partial delivery
                    reports.append(label + "I couldn’t confirm delivery. " + line(exc, 180))
            answer = "\n".join(reports) or "Cancelled before delivery."
        self.journal.add_chat("Leo", answer)
        draft = None
        if len(proposals) == 1:
            target, message = next(iter(proposals.items()))
            row = self.find(target)
            draft = {"target": target, "text": message, "token": row["token"]}
        self.emit({"type": "answer", "draft": draft, "chat": self.journal.chat()})

    def command(self, c):
        op = c["op"]
        if op == "discover":
            self.discover()
        elif op == "exclude":
            target = self.candidates.get(c.get("id"))
            if not target or self.prefs["enabled"] or type(c.get("excluded")) is not bool:
                raise ValueError("List sessions again before changing this setting.")
            self.privacy(target, c["excluded"])
            target["excluded"] = c["excluded"]
            self.emit({"type": "scope", "candidates": list(self.candidates.values())})
        elif op == "prefs":
            self.set_preferences(c["values"])
        elif op == "check":
            self.check(force=c.get("review", False))
        elif op == "choice":
            self.choice(c["id"], c["key"], c.get("value"), c.get("token"))
        elif op == "history":
            self.emit({"type": "history", "history": self.journal.history(c.get("before"))})
        elif op == "load":
            self.emit({"type": "past", "snapshot": self.journal.load(c["id"])})
        elif op == "send":
            self.manual(c)
        elif op == "chat":
            self.chat(c["text"])
        elif op == "read":
            if not self.prefs["enabled"]:
                raise ValueError("Watching is off. Only saved summaries are available.")
            row = self.find(c["id"])
            self.phase("Reading session")
            data = self.transport.call(row["host"], {"op": "read", "ref": self.reference(row)})
            self.emit({"type": "detail", "target": row["id"], "detail": data["detail"]})
        else:
            raise ValueError("Unknown action")
