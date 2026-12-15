"""Private, bounded history. SQLite transactions protect review and send receipts across restarts."""

import json
import os
import sqlite3
import zlib
from pathlib import Path

from common import digest, line, now, scrub


class Journal:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, exist_ok=True, parents=True)
        os.chmod(self.root, 0o700)
        self.path = self.root / "watch.sqlite3"
        self.db = sqlite3.connect(self.path, timeout=3)
        os.chmod(self.path, 0o600)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            PRAGMA busy_timeout=3000;
            CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reviews (session TEXT PRIMARY KEY, updated INTEGER, body TEXT);
            CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, note TEXT DEFAULT '',
              hidden INTEGER DEFAULT 0, dismissed TEXT DEFAULT '', finished TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS checks (id INTEGER PRIMARY KEY, at INTEGER, agents INTEGER,
              attention INTEGER, online INTEGER, body BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS checks_by_time ON checks(at);
            CREATE TABLE IF NOT EXISTS actions (key TEXT PRIMARY KEY, target TEXT, mode TEXT,
              at INTEGER, status TEXT, title TEXT, message TEXT, outcome TEXT);
            CREATE INDEX IF NOT EXISTS actions_by_time ON actions(target, at);
            CREATE TABLE IF NOT EXISTS chat (id INTEGER PRIMARY KEY, at INTEGER, who TEXT, body TEXT);
        """)
        columns = {c[1] for c in self.db.execute("PRAGMA table_info(actions)")}
        with self.db:
            for field in ("reason", "origin", "fingerprint"):
                if field not in columns:
                    self.db.execute("ALTER TABLE actions ADD COLUMN " + field + " TEXT NOT NULL DEFAULT ''")

    def close(self):
        self.db.close()

    def get(self, name, default=None):
        r = self.db.execute("SELECT body FROM config WHERE key=?", (name,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, name, obj):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO config(key,body) VALUES(?,?)", (name, json.dumps(obj)))

    def reviews(self):
        return {k: json.loads(v) for k, v in self.db.execute("SELECT session,body FROM reviews")}

    def choices(self):
        return {
            i: {"note": n, "private": bool(h), "dismissed": d, "finished": f}
            for i, n, h, d, f in self.db.execute("SELECT id,note,hidden,dismissed,finished FROM sessions")
        }

    def choice(self, ident, key, value):
        if key not in ("note", "hidden", "dismissed", "finished"):
            raise ValueError("Unknown setting")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO sessions(id) VALUES(?)", (ident,))
            self.db.execute("UPDATE sessions SET " + key + "=? WHERE id=?", (value, ident))
            if key in ("note", "hidden"):
                self.db.execute("DELETE FROM reviews WHERE session=?", (ident,))

    def save(self, snapshot, reviews=None):
        rows = snapshot["sessions"]
        at = snapshot["checked"]
        data = zlib.compress(json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode(), 5)
        with self.db:
            if reviews:
                self.db.executemany(
                    "INSERT OR REPLACE INTO reviews(session,updated,body) VALUES(?,?,?)",
                    [(k, v["at"], json.dumps(v)) for k, v in reviews.items()],
                )
            seq = self.db.execute(
                "INSERT INTO checks(at,agents,attention,online,body) VALUES(?,?,?,?,?)",
                (
                    at,
                    sum(r.get("state") != "terminal" for r in rows),
                    sum(bool(r.get("alert")) for r in rows),
                    sum(m.get("online", False) for m in snapshot["machines"]),
                    data,
                ),
            ).lastrowid
            cutoff = now() - 14 * 86400
            self.db.execute("DELETE FROM checks WHERE at<? OR id<=?", (cutoff, seq - 10000))
            self.db.execute("DELETE FROM reviews WHERE updated<?", (cutoff,))
            self.db.execute("DELETE FROM actions WHERE at<?", (now() - 30 * 86400,))
            self.db.execute("DELETE FROM chat WHERE at<? OR id<=(SELECT MAX(id)-120 FROM chat)", (cutoff,))
        snapshot["id"] = seq
        return seq

    def load(self, key=None):
        if key is None:
            row = self.db.execute("SELECT id,body FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = self.db.execute("SELECT id,body FROM checks WHERE id=?", (key,)).fetchone()
        if not row:
            return None
        result = json.loads(zlib.decompress(row[1]))
        result["id"] = row[0]
        return result

    def history(self, before=None):
        items = self.db.execute(
            "SELECT id,at,agents,attention,online FROM checks WHERE id<? ORDER BY id DESC LIMIT 60",
            (before or 2**62,),
        )
        return [{"id": i, "at": t, "agents": n, "attention": a, "online": o} for i, t, n, a, o in items]

    def previous_messages(self):
        """Own replies are context, never new owner instructions, including after a restart."""
        results = {}
        for target, fingerprint, origin, message in self.db.execute(
            """SELECT target,fingerprint,origin,message FROM actions
            WHERE mode NOT IN ('manual','paste','inspect','delegate') AND status != 'skipped'
            ORDER BY at,rowid"""
        ):
            results[(target, fingerprint or digest(message))] = (origin, message)
        return results

    def receipt(self, key):
        row = self.db.execute(
            "SELECT at,status,mode,message,outcome,reason FROM actions WHERE key=?", (key,)
        ).fetchone()
        return dict(zip(("at", "status", "mode", "message", "outcome", "reason"), row)) if row else None

    def reserve(self, row, key, mode, message, at, reason="", origin=""):
        # A durable reservation goes in before any network write, including after a crash.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            # Dedupe by task and specific question or intervention. A different question
            # must be answerable immediately, including after a previous automatic reply.
            self.db.execute("DELETE FROM actions WHERE key=? AND status='skipped'", (key,))
            res = self.db.execute(
                """INSERT OR IGNORE INTO actions
                (key,target,mode,at,status,title,message,outcome,reason,origin,fingerprint)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    row["id"],
                    mode,
                    at,
                    "uncertain",
                    line(row["title"], 90),
                    scrub(message, 480),
                    "Awaiting confirmation. Check the session before retrying.",
                    line(reason, 250),
                    origin,
                    digest(message),
                ),
            )
            return res.rowcount == 1

    def finish(self, key, status, note):
        with self.db:
            self.db.execute("UPDATE actions SET status=?,outcome=? WHERE key=?", (status, line(note, 200), key))

    def actions(self, limit=50):
        records = self.db.execute(
            "SELECT key,target,mode,at,status,title,message,outcome,reason FROM actions ORDER BY at DESC, rowid DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "id": i,
                "target": s,
                "mode": m,
                "at": t,
                "status": v,
                "title": n,
                "message": b,
                "outcome": o,
                "reason": r,
            }
            for i, s, m, t, v, n, b, o, r in records
        ]

    def add_chat(self, who, body):
        with self.db:
            self.db.execute("INSERT INTO chat(at,who,body) VALUES(?,?,?)", (now(), who, scrub(body, 2800)))

    def chat(self, count=40):
        rows = self.db.execute("SELECT id,at,who,body FROM chat ORDER BY id DESC LIMIT ?", (count,)).fetchall()
        return [{"id": i, "at": t, "who": w, "body": b} for i, t, w, b in reversed(rows)]
