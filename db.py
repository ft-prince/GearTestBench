"""Central run database: one row per bench run, searchable by QR code.

Run key = "<YYYYMMDD_HHMMSS>-<bench id>": the MMARTE timestamp alone collides when two of the benches
start a test in the same second. Timestamp first, so ORDER BY run_id is still newest-first.

ponytail: SQLite file (DB_PATH), written by this one server for all benches. Several servers sharing one register -> move to a server DB
(Postgres/MSSQL) behind the same functions.
"""
import datetime
import json
import os
import sqlite3

DB_PATH = os.environ.get("DB_PATH", "bench.db")
MAX_QR_LEN = 100
RESULTS = ("OK", "NOK", "INCOMPLETE")

SCHEMA = """CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    qr            TEXT NOT NULL DEFAULT '',
    result        TEXT NOT NULL,
    checked_at    TEXT NOT NULL,
    reasons       TEXT NOT NULL DEFAULT '',
    steps         TEXT NOT NULL DEFAULT '[]',
    files_present INTEGER NOT NULL DEFAULT 0
)"""
MIGRATIONS = ["ALTER TABLE runs ADD COLUMN files_present INTEGER NOT NULL DEFAULT 0",
              "ALTER TABLE runs ADD COLUMN limits_version TEXT NOT NULL DEFAULT ''",
              "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
              "ALTER TABLE runs ADD COLUMN override_result TEXT NOT NULL DEFAULT ''",
              "ALTER TABLE runs ADD COLUMN override_by TEXT NOT NULL DEFAULT ''",
              "ALTER TABLE runs ADD COLUMN override_reason TEXT NOT NULL DEFAULT ''",
              "ALTER TABLE runs ADD COLUMN override_at TEXT NOT NULL DEFAULT ''",
              "ALTER TABLE runs ADD COLUMN bench TEXT NOT NULL DEFAULT ''",
              # runs from the single-bench version belonged to the first bench
              "UPDATE runs SET bench = '1', run_id = run_id || '-1' WHERE bench = '' AND run_id NOT LIKE '%-%'"]
EFFECTIVE = "COALESCE(NULLIF(override_result, ''), result)"   # a supervisor override wins over the judged result
MAX_OVERRIDE_REASON = 500


def run_key(bench_id, timestamp):
    return f"{timestamp}-{bench_id}"


def bench_of(run_id):
    return run_id.partition("-")[2]


_ready = set()      # DB paths already migrated in this process


def _connect():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    if DB_PATH in _ready:
        return con
    _ready.add(DB_PATH)
    con.execute(SCHEMA)
    for sql in MIGRATIONS:      # ponytail: idempotent ALTERs; switch to versioned migrations if this list grows
        try:
            con.execute(sql)
        except sqlite3.OperationalError:
            pass                # column already there
    return con


def query(sql, args=()):
    con = _connect()
    try:
        with con:
            return con.execute(sql, args).fetchall()
    finally:
        con.close()


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def record(run_id, result, reasons, steps, files_present, limits_version=""):
    """Insert or refresh a judged run. Never touches the QR code. steps: JSON-able, without charts."""
    query("""INSERT INTO runs (run_id, bench, result, checked_at, reasons, steps, files_present, limits_version)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?)
             ON CONFLICT(run_id) DO UPDATE SET result=excluded.result, checked_at=excluded.checked_at,
             reasons=excluded.reasons, steps=excluded.steps, files_present=excluded.files_present,
             limits_version=excluded.limits_version""",
          (run_id, bench_of(run_id), result, now(), "\n".join(reasons), json.dumps(steps), files_present, limits_version))


def set_qr(run_id, qr):
    qr = qr.strip()
    if len(qr) > MAX_QR_LEN or not qr.isprintable():
        raise ValueError(f"QR code must be printable text, at most {MAX_QR_LEN} characters")
    query("""INSERT INTO runs (run_id, bench, qr, result, checked_at) VALUES (?, ?, ?, 'INCOMPLETE', ?)
             ON CONFLICT(run_id) DO UPDATE SET qr=excluded.qr""", (run_id, bench_of(run_id), qr, now()))


def set_override(run_id, result, by, reason):
    """Supervisor sets the final result (OK/NOK) with name and reason; result '' clears the override.
    The judged result stays stored next to it. Raises ValueError on bad input."""
    if result not in ("", "OK", "NOK"):
        raise ValueError("Override result must be OK or NOK")
    by, reason = by.strip(), reason.strip()
    if result:
        if not by or len(by) > MAX_QR_LEN or not by.isprintable():
            raise ValueError(f"Enter the supervisor name (at most {MAX_QR_LEN} characters)")
        if not reason or len(reason) > MAX_OVERRIDE_REASON:
            raise ValueError(f"Enter the reason for the override (at most {MAX_OVERRIDE_REASON} characters)")
    else:
        by = reason = ""
    query("UPDATE runs SET override_result=?, override_by=?, override_reason=?, override_at=? WHERE run_id=?",
          (result, by, reason, now() if result else "", run_id))


def find(text="", result="", limit=None, bench=""):
    """Runs whose run id, QR code or result contains text (optionally one result / one bench), newest first."""
    like = "%" + text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    sql = (f"SELECT * FROM runs WHERE (run_id LIKE ?1 ESCAPE '\\' OR qr LIKE ?1 ESCAPE '\\' OR {EFFECTIVE} LIKE ?1 ESCAPE '\\')"
           f" AND (?2 = '' OR {EFFECTIVE} = ?2) AND (?3 = '' OR bench = ?3) ORDER BY run_id DESC")
    args = [like, result if result in RESULTS else "", bench]
    if limit:
        sql += " LIMIT ?4"
        args.append(int(limit))
    return query(sql, args)


def get(run_id):
    rows = query("SELECT * FROM runs WHERE run_id = ?", (run_id,))
    return rows[0] if rows else None


def counts_by_day(first_day, bench=""):
    """{'YYYYMMDD': {'OK': n, 'NOK': n, 'INCOMPLETE': n}} for runs recorded on/after first_day (YYYYMMDD)."""
    out = {}
    for r in query(f"SELECT substr(run_id, 1, 8) AS day, {EFFECTIVE} AS eff, COUNT(*) AS n FROM runs "
                   "WHERE run_id >= ? AND (? = '' OR bench = ?) GROUP BY day, eff", (first_day, bench, bench)):
        out.setdefault(r["day"], {})[r["eff"]] = r["n"]
    return out


def nok_steps(first_day, bench=""):
    """Count of NOK per step name for runs on/after first_day. ponytail: scans JSON in Python; fine to ~100k runs."""
    counts = {}
    for r in query(f"SELECT steps FROM runs WHERE {EFFECTIVE} = 'NOK' AND run_id >= ? AND (? = '' OR bench = ?)",
                   (first_day, bench, bench)):
        for s in json.loads(r["steps"]):
            if s.get("ok") is False:
                key = f"{s['no']} {s['name']}"
                counts[key] = counts.get(key, 0) + 1
    return counts
