import json, sqlite3, time
from contextlib import contextmanager
from .config import data_dir, redact

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows(id INTEGER PRIMARY KEY, name TEXT, graph TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, workflow_id INTEGER, graph TEXT, input TEXT,
  status TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS node_runs(run_id INTEGER, node_id TEXT, type TEXT, status TEXT, attempts INTEGER DEFAULT 0,
  output TEXT, error TEXT, next_at REAL DEFAULT 0, lease_until REAL DEFAULT 0, worker TEXT,
  started REAL, finished REAL, PRIMARY KEY(run_id,node_id));
CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, run_id INTEGER, node_id TEXT, attempt INTEGER,
  status TEXT, error TEXT, started REAL, finished REAL);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY, run_id INTEGER, node_id TEXT, ts REAL, level TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS approvals(run_id INTEGER PRIMARY KEY, decision TEXT, note TEXT, video_sha TEXT,
  override_qc INTEGER, publish_at TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS uploads(run_id INTEGER PRIMARY KEY, session_url TEXT, video_id TEXT,
  title TEXT, category TEXT, publish_at TEXT, created REAL);
CREATE TABLE IF NOT EXISTS metrics(video_id TEXT, day TEXT, data TEXT, PRIMARY KEY(video_id,day));
CREATE TABLE IF NOT EXISTS insights(id INTEGER PRIMARY KEY, ts REAL, text TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS slots(slot TEXT PRIMARY KEY, run_id INTEGER);
"""


def connect():
    c = sqlite3.connect(data_dir() / "autotube.db", timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


@contextmanager
def db(write=False):
    c = connect()
    try:
        if write:
            c.execute("BEGIN IMMEDIATE")
        yield c
        if write:
            c.execute("COMMIT")
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def init():
    c = connect()
    c.executescript(SCHEMA)
    c.close()


def q(sql, *a):
    with db() as c:
        return [dict(r) for r in c.execute(sql, a).fetchall()]


def one(sql, *a):
    r = q(sql, *a)
    return r[0] if r else None


def x(sql, *a):
    with db(write=True) as c:
        return c.execute(sql, a).lastrowid


def kv_get(k, default=None):
    r = one("SELECT v FROM kv WHERE k=?", k)
    return json.loads(r["v"]) if r else default


def kv_set(k, v):
    x("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, json.dumps(v))


def log(run_id, node_id, level, message):
    x("INSERT INTO logs(run_id,node_id,ts,level,message) VALUES(?,?,?,?,?)",
      run_id, node_id, time.time(), level, redact(message)[:2000])
