"""SQLite sessions and durable, idempotent jobs."""

import hashlib
from contextlib import contextmanager
import json
import secrets
import sqlite3
import time
from uuid import uuid4


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS jobs(
                    id TEXT PRIMARY KEY, campaign TEXT NOT NULL, action TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0,
                    total INTEGER NOT NULL DEFAULT 0, result TEXT, error TEXT,
                    created REAL NOT NULL, updated REAL NOT NULL,
                    UNIQUE(campaign, idempotency_key)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_job_per_campaign
                    ON jobs(campaign) WHERE status IN ('queued', 'running');
                CREATE TABLE IF NOT EXISTS cycle_cursors(search_key TEXT PRIMARY KEY, position INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS campaign_settings(
                    campaign TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL
                );
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def login_allowed(self, ip):
        now = time.time()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM login_attempts WHERE created < ?", (now - 900,))
            count = db.execute("SELECT count(*) FROM login_attempts WHERE ip=?", (ip,)).fetchone()[0]
            if count >= 10:
                return False
            db.execute("INSERT INTO login_attempts VALUES (?,?)", (ip, now))
        return True

    def email_settings(self, campaign):
        with self.connect() as db:
            row = db.execute("SELECT value FROM campaign_settings WHERE campaign=?", (campaign,)).fetchone()
        return json.loads(row["value"]) if row else {}

    def save_email_settings(self, campaign, settings):
        encoded = json.dumps(settings, allow_nan=False)
        with self.connect() as db:
            db.execute("INSERT INTO campaign_settings(campaign,value,updated) VALUES (?,?,?) "
                       "ON CONFLICT(campaign) DO UPDATE SET value=excluded.value,updated=excluded.updated",
                       (campaign, encoded, time.time()))
        print('DEV: api says: "Saved the campaign email lookup setting. It applies to new jobs."')
        return settings

    def create_session(self, seconds):
        token = secrets.token_urlsafe(32)
        expires = time.time() + seconds
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES (?,?)", (self.digest(token), expires))
        return token, expires

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def valid_session(self, token):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM sessions WHERE token=? AND expires>?", (self.digest(token), time.time())).fetchone() is not None

    def revoke_session(self, token):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token=?", (self.digest(token),))

    @staticmethod
    def public_job(row):
        if row is None:
            return None
        result = dict(row)
        result.pop("payload", None)
        result.pop("idempotency_key", None)
        result["result"] = json.loads(result["result"]) if result["result"] else None
        return result

    def enqueue(self, campaign, action, payload, key):
        encoded = json.dumps(payload, sort_keys=True, allow_nan=False)
        now = time.time()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM jobs WHERE campaign=? AND idempotency_key=?", (campaign, key)).fetchone()
            if old:
                if old["payload"] != encoded or old["action"] != action:
                    raise Conflict("Idempotency key was already used for a different request.")
                return self.public_job(old)
            if db.execute("SELECT 1 FROM jobs WHERE campaign=? AND status IN ('queued','running')", (campaign,)).fetchone():
                raise Conflict("This campaign already has an active job. Wait for it to finish.")
            identity = uuid4().hex
            db.execute("INSERT INTO jobs(id,campaign,action,idempotency_key,payload,status,created,updated) VALUES (?,?,?,?,?,'queued',?,?)",
                       (identity, campaign, action, key, encoded, now, now))
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identity,)).fetchone()
        print(f'DEV: api says: "Queued {action} job {identity} for {campaign}."')
        return self.public_job(row)

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET status='running', updated=? WHERE id=?", (time.time(), row["id"]))
            job = dict(row)
            job["payload"] = json.loads(job["payload"])
            return job

    def cycle_offset(self, key):
        with self.connect() as db:
            row = db.execute("SELECT position FROM cycle_cursors WHERE search_key=?", (key,)).fetchone()
        return row["position"] if row else 0

    def cycle_advance(self, key, old, new):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO cycle_cursors VALUES(?,0)", (key,))
            if db.execute("UPDATE cycle_cursors SET position=? WHERE search_key=? AND position=?", (new,key,old)).rowcount != 1:
                raise Conflict("Sourcing position changed. Saved candidates retained.")

    def cycle_progress(self, identity, completed, total, result):
        with self.connect() as db:
            db.execute("UPDATE jobs SET completed=?,total=?,result=?,updated=? WHERE id=?",
                       (completed,total,json.dumps(result),time.time(),identity))

    def progress(self, identity, completed, total):
        with self.connect() as db:
            db.execute("UPDATE jobs SET completed=?, total=?, updated=? WHERE id=?", (completed, total, time.time(), identity))

    def finish(self, identity, status, result=None, error=None):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status=?, result=COALESCE(?,result), error=?, updated=? WHERE id=?",
                       (status, json.dumps(result, allow_nan=False) if result is not None else None, error, time.time(), identity))

    def recover(self):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='interrupted', error=?, updated=? WHERE status='running'",
                       ("Server stopped during this job. Check saved responses before starting another live request.", time.time()))

    def get_job(self, identity):
        with self.connect() as db:
            return self.public_job(db.execute("SELECT * FROM jobs WHERE id=?", (identity,)).fetchone())

    def list_jobs(self, campaign=None):
        with self.connect() as db:
            if campaign:
                rows = db.execute("SELECT * FROM jobs WHERE campaign=? ORDER BY created DESC LIMIT 100", (campaign,)).fetchall()
            else:
                rows = db.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 100").fetchall()
            return [self.public_job(row) for row in rows]

    def cancel(self, identity):
        with self.connect() as db:
            changed = db.execute("UPDATE jobs SET status='cancelled', updated=? WHERE id=? AND status='queued'", (time.time(), identity)).rowcount
        return bool(changed)
