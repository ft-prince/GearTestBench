"""Live folder watcher: notices new/changed MMARTE logs, judges each step as soon as its file is
written, stores the run in the DB and publishes an event for the dashboard (Server-Sent Events).

ponytail: polls the folder every poll_seconds (admin setting) instead of OS file events, because MMARTE may write to a
network share where file-system notifications are unreliable. One folder scan is a single glob.
"""
import collections
import functools
import logging
import threading
import time
from pathlib import Path

import db
from bench_check import STEPS, group_runs, kit_serial
import settings
from report import judge_steps, reasons, run_header

# Timing comes from the admin settings:
#  settle_seconds         a file is "arrived" once unchanged this long (raise if half-written files read as NOK)
#  missing_after_minutes  a run with fewer than 7 files is INCOMPLETE until its newest file is this old, then NOK
#                         "file missing". Marelli quotes ~10 min per full test; calibrate to the longest real gap.
EVENT_BACKLOG = 200

log = logging.getLogger("bench.live")


KNOWN_PREFIXES = {prefix for _, prefix, _, _ in STEPS}
READ_RETRIES = 3        # polls to retry a file that fails to read before judging it NOK


def is_readable(path):
    """False while another program (MMARTE, Excel, antivirus) holds the file locked (Windows)."""
    try:
        with open(path, "rb"):
            return True
    except OSError:
        return False


def file_key(files, now, settle_seconds):
    """Hashable snapshot of the step files that finished writing: ((prefix, path, mtime, size), ...).
    ponytail: compares share mtime with local clock; if the share clock drifts, settle on 'unchanged across polls'."""
    out = []
    for prefix, path in sorted(files.items()):
        st = path.stat()
        if now - st.st_mtime >= settle_seconds and is_readable(path):
            out.append((prefix, str(path), st.st_mtime, st.st_size))
    return tuple(out)


def has_read_error(detail):
    return any(c["text"].startswith("cannot read") for s in detail["steps"] for c in s["checks"])


def is_final(files, key, now, missing_after_seconds):
    """Judge for good when all 7 are in, or when the rest never came (and nothing is still being written)."""
    if len(key) == len(STEPS):
        return True
    newest = max(p.stat().st_mtime for p in files.values())
    return len(key) == len(files) and now - newest >= missing_after_seconds


@functools.lru_cache(maxsize=32)   # ponytail: charts are ~100 kB per run; 32 recent runs kept in memory
def build_detail(run_id, key, final, limits):
    """limits: tuple(sorted(limits.items())) so the cache key changes when an admin edits a limit."""
    files = {prefix: Path(path) for prefix, path, _, _ in key}
    steps = judge_steps(run_id, files, final, dict(limits))
    if not final:   # a step that already failed can't come good: show red now, keep watching for the rest
        result = "NOK" if any(s["ok"] is False for s in steps) else "INCOMPLETE"
    else:
        result = "OK" if all(s["ok"] for s in steps) else "NOK"
    return {"result": result, "files_present": len(files), "header": run_header(files),
            "steps": steps, "reasons": reasons(steps)}


def without_charts(steps):
    return [{k: v for k, v in s.items() if k != "charts_svg"} for s in steps]


class Live:
    def __init__(self, log_dir, values=None):
        self.version = 0
        self._wake = threading.Event()
        self.configure(log_dir, values or settings.DEFAULTS)
        self.last_scan = None
        self.error = None
        self._retries = {}                                # run_id -> failed read attempts
        self._seen = {}                                   # run_id -> (key, final) last stored
        self._events = collections.deque(maxlen=EVENT_BACKLOG)
        self._cond = threading.Condition()

    def configure(self, log_dir, values):
        """Apply admin settings. A new folder or new limits re-checks every run in the folder."""
        self.log_dir = Path(log_dir)
        self.values = dict(values)
        self.limits = tuple(sorted(settings.limits(self.values).items()))
        self.limits_version = settings.limits_version(self.values)
        self.settle_seconds = self.values["settle_seconds"]
        self.missing_after_seconds = self.values["missing_after_minutes"] * 60
        self.poll_seconds = self.values["poll_seconds"]
        self._seen = {}
        self.runs_in_folder = 0
        self.scan_now()

    def scan_now(self):
        self._wake.set()

    # ---------- events ----------
    def publish(self, event):
        with self._cond:
            self.version += 1
            self._events.append((self.version, {**event, "version": self.version}))
            self._cond.notify_all()

    def wait(self, after, timeout):
        """Events newer than version `after` (blocks up to timeout). Returns (events, latest version)."""
        with self._cond:
            self._cond.wait_for(lambda: self.version > after, timeout)
            return [e for v, e in self._events if v > after], self.version

    # ---------- judging ----------
    def run_files(self, run_id):
        files = group_runs(self.log_dir, f"*_{run_id}.xls").get(run_id) or {}
        return {k: v for k, v in files.items() if k in KNOWN_PREFIXES}

    def detail(self, run_id):
        """Live detail (with charts) for a run whose files are in the folder, else None."""
        try:
            files = self.run_files(run_id)
            if not files:
                return None
            now = time.time()
            key = file_key(files, now, self.settle_seconds)
            if not key:
                return None
            return build_detail(run_id, key, is_final(files, key, now, self.missing_after_seconds), self.limits)
        except OSError:          # file moved/deleted between glob and stat
            return None

    def update(self, run_id, files, now):
        key = file_key(files, now, self.settle_seconds)
        if not key:
            return                                        # first file still being written
        final = is_final(files, key, now, self.missing_after_seconds)
        if self._seen.get(run_id) == (key, final):
            return
        if run_id not in self._seen and final:            # judged before a restart: trust the DB, skip re-reading
            row = db.get(run_id)
            if (row and row["result"] in ("OK", "NOK") and row["files_present"] == len(key)
                    and row["limits_version"] == self.limits_version):
                self._seen[run_id] = (key, final)
                return
        d = build_detail(run_id, key, final, self.limits)
        if has_read_error(d) and self._retries.get(run_id, 0) < READ_RETRIES:
            self._retries[run_id] = self._retries.get(run_id, 0) + 1
            build_detail.cache_clear()                    # don't keep a transient read failure
            return
        self._retries.pop(run_id, None)
        db.record(run_id, d["result"], d["reasons"], without_charts(d["steps"]), d["files_present"], self.limits_version)
        self.fill_serial(run_id, files)
        self._seen[run_id] = (key, final)
        log.info("run %s: %s (%d/%d files)", run_id, d["result"], d["files_present"], len(STEPS))
        self.publish({"run_id": run_id, "result": d["result"]})

    def fill_serial(self, run_id, files):
        """Kit serial from the MMARTE folder name (<serial>/AA/) becomes the QR code, unless one was entered."""
        serial = kit_serial(next(iter(files.values())), self.log_dir)
        if serial and not db.get(run_id)["qr"]:
            try:
                db.set_qr(run_id, serial)
            except ValueError:
                log.warning("run %s: folder name %r is not a usable serial", run_id, serial)

    def scan(self):
        log_dir = self.log_dir                            # admin may switch folders mid-scan
        if not log_dir.is_dir():
            self.error = f"Log folder not found: {log_dir}. Admin: choose the folder MMARTE saves its logs to."
            return
        self.error = None
        now = time.time()
        runs = group_runs(log_dir)
        self.runs_in_folder = len(runs)
        for run_id, files in sorted(runs.items(), reverse=True):   # newest first
            if log_dir != self.log_dir:
                return
            files = {k: v for k, v in files.items() if k in KNOWN_PREFIXES}
            if not files:
                continue
            try:
                self.update(run_id, files, now)
            except OSError as exc:                        # file moved/locked mid-scan: retry next poll
                log.warning("run %s: %s", run_id, exc)
            except Exception:                             # one bad run must not starve the others
                log.exception("run %s failed", run_id)
        self.last_scan = db.now()

    def loop(self):
        while True:
            try:
                self.scan()
            except Exception:                             # never let the watcher die silently
                log.exception("scan failed")
                self.error = "Folder scan failed - see server log"
            self._wake.wait(self.poll_seconds)
            self._wake.clear()

    def start(self):
        threading.Thread(target=self.loop, name="log-watcher", daemon=True).start()
