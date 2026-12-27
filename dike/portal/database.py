"""One writer per transaction, one isolated room per four-role rehearsal."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from ..llm import Unavailable
from . import intake, running
from .allocation import advance_month, reconcile
from .models import ROLES, Space, period_now, require, token

SCHEMA = """
CREATE TABLE IF NOT EXISTS spaces (
 room TEXT PRIMARY KEY, version INTEGER NOT NULL, body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (
 login TEXT PRIMARY KEY, member TEXT UNIQUE NOT NULL, salt BLOB NOT NULL, verifier BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 digest TEXT PRIMARY KEY, csrf TEXT NOT NULL, room TEXT NOT NULL, member TEXT NOT NULL,
 expires INTEGER NOT NULL, flash TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS submitted (
 digest TEXT REFERENCES sessions(digest) ON DELETE CASCADE,
 nonce TEXT NOT NULL, PRIMARY KEY(digest,nonce)
);
CREATE TABLE IF NOT EXISTS attempts (name TEXT, at INTEGER);
CREATE TABLE IF NOT EXISTS clocks(room TEXT PRIMARY KEY REFERENCES spaces(room) ON DELETE CASCADE, due REAL NOT NULL);
"""
LIFETIME = 12 * 3600
MANAGER = "@read-only"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def verifier(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64 * 1024**2)


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600, exist_ok=True)
        self.manager_file = path.with_suffix(".manager-access.txt")
        # The local operator holds the observer credential. It is never served
        # by the assets route, accepted as a signup role or shown on-screen.
        try:
            fd = os.open(self.manager_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="ascii") as stream:
                stream.write(secrets.token_urlsafe(32) + "\n")
        with self.transaction() as db:
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO spaces VALUES('shared',0,?)", (Space().model_dump_json(),))

    @contextmanager
    def transaction(self, write=True):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    @staticmethod
    def read(db, room):
        row = db.execute("SELECT * FROM spaces WHERE room=?", (room,)).fetchone()
        return Space.model_validate_json(row["body"]), row["version"]

    @staticmethod
    def save(db, room, s):
        reconcile(s)
        db.execute("UPDATE spaces SET version=version+1, body=? WHERE room=?", (s.model_dump_json(), room))
        if s.live and room != "shared":
            if s.live.running:
                db.execute("INSERT OR REPLACE INTO clocks VALUES(?,?)", (room, s.live.next_tick))
            else:
                db.execute("DELETE FROM clocks WHERE room=?", (room,))

    def run_private(self, now=None):
        now = time.time() if now is None else now
        with self.transaction(False) as db:
            rooms = db.execute(
                "SELECT room FROM clocks WHERE due<=? AND room IN (SELECT room FROM sessions WHERE expires>?)",
                (now, now),
            ).fetchall()
        for row in rooms:
            with self.transaction() as db:
                room = row["room"]
                if not db.execute("SELECT 1 FROM clocks WHERE room=? AND due<=?", (room, now)).fetchone():
                    continue
                s, _ = self.read(db, room)
                if s.demo and s.live and s.live.running and s.live.next_tick <= now:
                    running.pulse(s, now)
                    self.save(db, room, s)

    @staticmethod
    def session(db, raw):
        return db.execute(
            "SELECT * FROM sessions WHERE digest=? AND expires>?", (digest(raw), int(time.time()))
        ).fetchone()

    @staticmethod
    def new_session(db, old="", room="", member=""):
        now = int(time.time())
        db.execute("DELETE FROM sessions WHERE expires<=? OR digest=?", (now, digest(old)))
        raw = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO sessions(digest,csrf,room,member,expires) VALUES(?,?,?,?,?)",
            (digest(raw), secrets.token_urlsafe(32), room, member, now + LIFETIME),
        )
        # A rehearsal belongs to its session alone. A role switch rotates that session.
        db.execute("DELETE FROM spaces WHERE room <> 'shared' AND room NOT IN (SELECT room FROM sessions)")
        return raw

    @staticmethod
    def consume(db, session, csrf, nonce):
        require(
            session and secrets.compare_digest(session["csrf"].encode(), csrf.encode()),
            "会话已变化，请重新打开页面。",
            "Session changed. Reload this page.",
            403,
        )
        require(re.fullmatch(r"[0-9a-f]{32}", nonce))
        require(
            db.execute("INSERT OR IGNORE INTO submitted VALUES(?,?)", (session["digest"], nonce)).rowcount
            == 1,
            "这笔操作已经处理过了。",
            "This action was already processed.",
            409,
        )

    def limit(self, login):
        # Failed sign-ins are counted independently of the rejected transaction.
        now = int(time.time())
        with self.transaction() as db:
            db.execute("DELETE FROM attempts WHERE at<?", (now - 60,))
            count = db.execute("SELECT count(*) FROM attempts WHERE name=?", (login,)).fetchone()[0]
            require(
                count < 10, "尝试次数过多，请稍后再试。", "Too many attempts. Try again in a minute.", 429
            )
            db.execute("INSERT INTO attempts VALUES(?,?)", (login, now))

    def authenticate(self, db, login, password, role, register):
        require(
            re.fullmatch(r"[\w.-]{3,32}", login) and 8 <= len(password) <= 128,
            "账号需要 3 至 32 个字符，密码需要 8 至 128 个字符。",
            "Use 3–32 characters for your handle and 8–128 for your password.",
        )
        row = db.execute("SELECT * FROM accounts WHERE login=?", (login,)).fetchone()
        if register:
            require(role in ROLES)
            require(not row, "此账号名已被使用。", "This handle is already in use.", 409)
            s, _ = self.read(db, "shared")
            member = token("M")
            salt = secrets.token_bytes(16)
            db.execute(
                "INSERT INTO accounts VALUES(?,?,?,?)", (login, member, salt, verifier(password, salt))
            )
            s.members[member] = role
            s.notify(
                member,
                "欢迎加入。这里仅使用虚构资料和模拟资产。",
                "Welcome. Use only fictional information and simulated assets.",
            )
            self.save(db, "shared", s)
        else:
            candidate = verifier(password, row["salt"] if row else secrets.token_bytes(16))
            require(
                row and secrets.compare_digest(candidate, row["verifier"]),
                "账号或密码不正确。",
                "Incorrect handle or password.",
                401,
            )
            member = row["member"]
        db.execute("DELETE FROM attempts WHERE name=?", (login,))
        return member

    def authenticate_manager(self, db, access):
        try:
            if self.manager_file.is_symlink():
                raise ValueError
            secret = self.manager_file.read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            secret = ""
        require(
            len(secret) >= 40 and secrets.compare_digest(secret.encode(), access.strip().encode()),
            "管理访问码无效。",
            "Invalid manager access code.",
            401,
        )
        db.execute("DELETE FROM attempts WHERE name=?", (MANAGER,))
        return MANAGER

    @staticmethod
    def demo(db):
        s = Space(demo=True)
        room = token("T")
        for role in ROLES:
            s.members[token("M")] = role
        db.execute("INSERT INTO spaces VALUES(?,0,?)", (room, s.model_dump_json()))
        return room, next(iter(s.members))

    def tick(self, planner=None, live_reviews=False):
        """Called on server time. The model call always runs outside the write transaction."""
        now = period_now()
        job = None
        room = "shared"
        with self.transaction() as db:
            state, _ = self.read(db, "shared")
            before = state.model_dump_json()
            while state.period < now:
                advance_month(state)
            intake.recover_interrupted(state)
            available = planner and not planner.stopped and planner.calls < planner.settings.max_calls
            if available:
                job = intake.lease(state)
            if before != state.model_dump_json():
                self.save(db, "shared", state)
            if not job and live_reviews and planner:
                # A paused, expired or closed room must not start a billable review.
                rooms = db.execute(
                    "SELECT DISTINCT c.room FROM clocks c JOIN sessions s ON c.room=s.room WHERE s.expires>?",
                    (time.time(),),
                ).fetchall()
                for row in rooms:
                    room = row["room"]
                    private, _ = self.read(db, room)
                    if not (private.demo and private.live and private.live.running):
                        continue
                    if not any(
                        r.external_review and r.state in ("queued", "reviewing")
                        for r in private.requests.values()
                    ):
                        continue
                    before = private.model_dump_json()
                    intake.recover_interrupted(private)
                    if available:
                        job = intake.lease(private)
                    if before != private.model_dump_json():
                        self.save(db, room, private)
                    if job:
                        break
        if job:
            try:
                result = intake.decision(job, planner)
            except (Unavailable, ValueError, TypeError):
                result = None
            with self.transaction() as db:
                if not db.execute("SELECT 1 FROM spaces WHERE room=?", (room,)).fetchone():
                    return True
                state, _ = self.read(db, room)
                intake.resolve(state, job, result)
                self.save(db, room, state)
        return bool(job)
