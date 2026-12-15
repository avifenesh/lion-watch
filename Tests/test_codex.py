"""Exercise the observer and delivery paths without touching a real control socket."""

import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Backend"))
import sessions


class Peer:
    def __init__(self):
        self.tid = str(uuid.uuid4())
        self.status = {"type": "active", "activeFlags": []}
        self.turn = {"id": "turn1", "startedAt": 100, "status": "inProgress", "items": []}
        self.thread = {
            "id": self.tid,
            "name": "Test",
            "status": self.status,
            "preview": "Make a title.",
            "canAcceptDirectInput": True,
        }
        self.requests = {}
        self.actions = []
        self.queued = []
        self.jobs = []
        self.goal = {}
        self.loaded_ids = [self.tid]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def loaded(self):
        return iter(self.loaded_ids)

    def send(self, packet):
        self.actions.append(("reply", packet))

    def rpc(self, method, params):
        if params.get("threadId") != self.tid:
            raise AssertionError("Unexpected thread")
        if method == "thread/read":
            return {"thread": self.thread}
        if method == "thread/turns/list":
            return {"data": [self.turn]}
        if method == "thread/goal/get":
            return {"goal": self.goal}
        if method == "thread/queue/list":
            return {"data": self.queued}
        if method == "thread/backgroundTerminals/list":
            return {"data": self.jobs}
        if method == "thread/resume":
            return {}
        if method in ("turn/start", "turn/steer"):
            self.actions.append((method, params))
            return {}
        raise AssertionError(method)

    def form(self, secret=False):
        self.status["activeFlags"] = ["waitingOnUserInput"]
        self.requests[42] = {
            "threadId": self.tid,
            "turnId": self.turn["id"],
            "itemId": "input-1",
            "questions": [
                {
                    "id": "shade",
                    "question": "Which title color?",
                    "isSecret": secret,
                    "options": [{"label": "Blue"}, {"label": "Green"}],
                }
            ],
        }


def owner(ident, text):
    return {"id": ident, "type": "userMessage", "content": [{"type": "text", "text": text}]}


def agent(ident, text, **extra):
    return {"id": ident, "type": "agentMessage", "phase": "commentary", "text": text, **extra}


class CodexRouting(unittest.TestCase):
    def setUp(self):
        self.p = Peer()
        self.p.turn["items"] = [owner("user1", "Make a title.")]
        for fake in [
            patch("sessions.CodexSocket", return_value=self.p),
            patch("sessions.conversation", side_effect=lambda *_: []),
        ]:
            fake.start()
            self.addCleanup(fake.stop)

    def current(self):
        return sessions.thread_entry(self.p, self.p.tid, "local", attach=True)

    def test_running_correction_uses_exact_turn(self):
        ref = self.current()
        sessions.send_codex("local", ref, "Use a green title.")
        op, params = self.p.actions[0]
        self.assertEqual(op, "turn/steer")
        self.assertEqual(params["expectedTurnId"], "turn1")
        self.assertEqual(params["input"][0]["text"], "Use a green title.")

    def test_follow_up_uses_original_thread(self):
        self.p.status["type"] = "idle"
        self.p.turn["status"] = "completed"
        self.p.turn["items"].append(agent("last", "Which title color?", phase="final_answer"))
        ref = self.current()
        self.assertEqual(ref["state"], "question")
        sessions.send_codex("local", ref, "Green")
        op, params = self.p.actions[0]
        self.assertEqual(op, "turn/start")
        self.assertEqual(params["threadId"], self.p.tid)

    def test_closed_thread_is_never_reopened(self):
        ref = self.current()
        self.p.loaded_ids.clear()
        with self.assertRaises(ValueError):
            sessions.send_codex("local", ref, "Green")
        self.assertFalse(self.p.actions)

    def test_pending_question_goes_to_form(self):
        self.p.form()
        ref = self.current()
        self.assertEqual(ref["options"], ["Blue", "Green"])
        self.assertEqual(ref["pending"], "input-1")
        sessions.send_codex("local", ref, "Green")
        self.assertEqual(
            self.p.actions, [("reply", {"id": 42, "result": {"answers": {"shade": {"answers": ["Green"]}}}})]
        )

    def test_approval_and_secret_input_are_never_sent(self):
        self.p.status["activeFlags"] = ["waitingOnApproval"]
        first = self.current()
        self.assertFalse(first["writable"])
        self.p.form(secret=True)
        second = self.current()
        self.assertEqual(second["state"], "approval")
        self.assertFalse(second["writable"])
        for ref in (first, second):
            with self.assertRaises(ValueError):
                sessions.send_codex("local", ref, "green")
        self.assertFalse(self.p.actions)

    def test_unknown_form_is_read_only(self):
        self.p.status["activeFlags"] = ["waitingOnUserInput"]
        self.assertFalse(self.current()["writable"])

    def test_new_owner_message_and_new_turn_invalidate_draft(self):
        ref = self.current()
        self.p.turn["items"].append(owner("user2", "I changed my mind."))
        with self.assertRaises(ValueError):
            sessions.send_codex("local", ref, "Green")
        fresh = self.current()
        self.p.turn["id"] = "turn2"
        with self.assertRaises(ValueError):
            sessions.send_codex("local", fresh, "Green")
        self.assertFalse(self.p.actions)

    def test_new_job_and_other_progress_block_automatic_delivery(self):
        ref = self.current()
        self.p.turn["items"].append(agent("progress", "Still working."))
        with self.assertRaises(ValueError):
            sessions.send_codex("local", ref, "Please review.", automatic=True)
        self.p.jobs.append("background")
        with self.assertRaises(ValueError):
            sessions.send_codex("local", self.current(), "Please review.", automatic=True)
        self.assertFalse(self.p.actions)

    def test_latest_user_and_final_close_async_question(self):
        self.p.turn["items"].append(
            agent("card", "Choose", delivery="async", questions=[{"title": "Color?", "options": ["Green"]}])
        )
        self.assertEqual(self.current()["question"], "Color?")
        self.p.turn["items"].append(owner("user2", "Green"))
        self.assertFalse(self.current()["question"])
        self.p.turn["items"].append(agent("card2", "Choose", delivery="async", questions=[{"title": "Units?"}]))
        self.p.turn["items"].append(agent("end", "Exported the result.", phase="final_answer"))
        self.assertFalse(self.current()["question"])
        self.assertEqual(self.current()["user"][-1], "Green")

    def test_source_filter_and_subtask(self):
        self.p.thread["parentThreadId"] = "parent"
        self.assertFalse(self.current()["writable"])
        self.p.thread["ephemeral"] = True
        self.assertIsNone(self.current())
        self.p.thread.update(ephemeral=False, threadSource="leo")
        self.assertIsNone(self.current())

    def test_interruption_beats_stale_question(self):
        self.p.turn["items"].append(agent("card", "Choose", delivery="async", questions=[{"title": "Color?"}]))
        self.p.turn["status"] = "interrupted"
        self.assertEqual(self.current()["state"], "paused")
        self.assertFalse(self.current()["question"])


class Projection(unittest.TestCase):
    def test_long_turn_retains_unanswered_form_then_a_later_correction_wins(self):
        with tempfile.TemporaryDirectory() as root, patch("sessions.Path.home", return_value=Path(root)):
            directory = Path(root) / ".codex"
            directory.mkdir()
            db = sqlite3.connect(directory / "thread_history_1.sqlite")
            try:
                db.execute(
                    "CREATE TABLE thread_items(thread_id, turn_id, item_type, created_at_ms, rollout_ordinal, item_json)"
                )
                p = Peer()

                def add(n, item):
                    db.execute(
                        "INSERT INTO thread_items VALUES(?,?,?,?,?,?)",
                        (p.tid, "turn1", item["type"], n * 1000, n, json.dumps(item, separators=(",", ":"))),
                    )

                add(1, owner("you", "Make a map."))
                add(2, agent("card", "Question", questions=[{"title": "Which color?"}]))
                for n in range(3, 70):
                    add(n, agent("p" + str(n), "Progress"))
                db.commit()
                self.assertEqual(sessions.thread_entry(p, p.tid, "local")["question"], "Which color?")
                add(70, owner("later", "Green"))
                db.commit()
                row = sessions.thread_entry(p, p.tid, "local")
                self.assertFalse(row["question"])
                self.assertEqual(row["lastUser"], "later")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
