"""Live folder watcher: notices new/changed MMARTE logs on every bench, judges each step as soon as its
file is written, stores the run in the DB and publishes an event for the dashboard (Server-Sent Events).

One thread per bench, so a laptop that is switched off (its share hangs for ~20 s) never delays the others.
ponytail: polls each folder every poll_seconds (admin setting) instead of OS file events, because MMARTE writes to
network shares where file-system notifications are unreliable.
A bench folder can hold hundreds of kit folders (<serial>/AA/), so each poll lists the folder once and re-reads only
kit folders changed in the last RECENT_SECONDS; older kits (history import at first start, re-tests) are swept in
slices of BACKFILL_SECONDS per poll, so live results never wait behind the import. Only kits from this month are
imported (import_since).
"""
import collections
import datetime
import functools
import logging
import os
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
OFFLINE_AFTER_SECONDS = 60   # a bench whose folder was not reached for this long shows as offline; one failed poll
                             # (a share that hiccups on the factory network) does not flip the wall to Offline
OFFLINE_AFTER_POLLS = 5
RECENT_SECONDS = 2 * 86400   # kit folders created/changed within this are re-read every poll
REFRESH_EVERY_SECONDS = 10   # while importing history, dashboards refresh this often
SWEEP_EVERY_SECONDS = 600    # after a full sweep of older kits, wait this long before the next
KIT_DEPTHS = ("", "*/")      # <serial>/file or <serial>/AA/file


def import_since(now):
    """History import starts at the 1st of the current month; older kit folders are never read.
    ponytail: by folder mtime (the test day); a re-test into an old kit folder moves it into the window."""
    return datetime.datetime.fromtimestamp(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def kit_folders(root):
    """[(mtime, folder)] of root's subfolders, newest first. One directory listing (on Windows the mtimes come with it).
    ponytail: a folder's mtime changes when AA/ is created in it, not when files land in AA/, so a re-test into an
    old kit folder is picked up by the sweep (within SWEEP_EVERY_SECONDS + sweep time), not on the next poll."""
    with os.scandir(root) as entries:
        return sorted(((e.stat().st_mtime, Path(e.path)) for e in entries if e.is_dir()), reverse=True)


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
def build_detail(run_id, key, final, limits, charts=True):
    """limits: tuple(sorted(limits.items())) so the cache key changes when an admin edits a limit.
    charts=False for the history import: judged and stored, charts drawn only when someone opens the test."""
    files = {prefix: Path(path) for prefix, path, _, _ in key}
    steps = judge_steps(run_id, files, final, dict(limits), charts)
    if not final:   # a step that already failed can't come good: show red now, keep watching for the rest
        result = "NOK" if any(s["ok"] is False for s in steps) else "INCOMPLETE"
    else:
        result = "OK" if all(s["ok"] for s in steps) else "NOK"
    return {"result": result, "files_present": len(files), "header": run_header(files),
            "steps": steps, "reasons": reasons(steps)}


def without_charts(steps):
    return [{k: v for k, v in s.items() if k != "charts_svg"} for s in steps]


class Bench:
    """Watches one bench laptop's MMARTE log folder. Run keys are "<timestamp>-<bench id>"."""

    def __init__(self, hub, id, name, log_dir):
        self.hub, self.id, self.name, self.log_dir = hub, id, name, Path(log_dir)
        self.error = None
        self.last_scan = None
        self.last_ok = None                               # time.time() of the last scan that reached the folder
        self.runs_in_folder = 0
        self.stopped = False
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._retries = {}                                # run key -> failed read attempts
        self._seen = {}                                   # run key -> (key, final) last stored
        self._files = {}                                  # timestamp -> {prefix: path}, so detail views skip a glob
        self._backlog = None                              # iterator over older kit folders still to sweep
        self._next_sweep = 0.0
        self.importing = None                             # {"done", "total"} during the first history import
        self._imported = False

    def key(self, timestamp):
        return db.run_key(self.id, timestamp)

    def is_online(self, now=None):
        """Folder reached within OFFLINE_AFTER_SECONDS. A scan stuck on an unreachable share also counts as offline;
        a single failed poll does not (self.error is shown once the bench is offline)."""
        stale_after = max(OFFLINE_AFTER_SECONDS, OFFLINE_AFTER_POLLS * self.hub.poll_seconds)
        return self.last_ok is not None and (now or time.time()) - self.last_ok < stale_after

    def run_files(self, timestamp):
        """Files of one run: from the last scan, else from its kit folder (the serial is stored as the QR code).
        Never globs the whole share: with thousands of kits over the network that takes minutes per request."""
        files = self._files.get(timestamp)
        if files is None:
            row = db.get(self.key(timestamp))
            serial = row["qr"] if row else ""
            kit = self.log_dir / serial if serial and Path(serial).name == serial else None
            pattern = f"*_{timestamp}.xls"
            files = (group_runs(kit, pattern, KIT_DEPTHS) if kit else group_runs(self.log_dir, pattern, ("",)))
            files = files.get(timestamp) or {}
        return {k: v for k, v in files.items() if k in KNOWN_PREFIXES}

    def detail(self, timestamp):
        """Live detail (with charts) for a run whose files are in the folder, else None."""
        try:
            files = self.run_files(timestamp)
            if not files:
                return None
            now = time.time()
            key = file_key(files, now, self.hub.settle_seconds)
            if not key:
                return None
            final = is_final(files, key, now, self.hub.missing_after_seconds)
            return build_detail(timestamp, key, final, self.hub.limits)
        except OSError:          # file moved/deleted between glob and stat, or share gone
            return None

    def update(self, timestamp, files, now, quiet=False):
        """Judge one run if its files changed. True when it was (re)stored."""
        hub, run_id = self.hub, self.key(timestamp)
        key = file_key(files, now, hub.settle_seconds)
        if not key:
            return                                        # first file still being written
        final = is_final(files, key, now, hub.missing_after_seconds)
        if self._seen.get(run_id) == (key, final):
            return False
        if run_id not in self._seen and final:            # judged before a restart: trust the DB, skip re-reading
            row = db.get(run_id)
            if (row and row["result"] in ("OK", "NOK") and row["files_present"] == len(key)
                    and row["limits_version"] == hub.limits_version):
                self._seen[run_id] = (key, final)
                self.fill_serial(run_id, files)           # fixes serials stored by older versions
                return False
        d = build_detail(timestamp, key, final, hub.limits, not quiet)
        if has_read_error(d) and self._retries.get(run_id, 0) < READ_RETRIES:
            self._retries[run_id] = self._retries.get(run_id, 0) + 1
            build_detail.cache_clear()                    # don't keep a transient read failure
            return False
        self._retries.pop(run_id, None)
        db.record(run_id, d["result"], d["reasons"], without_charts(d["steps"]), d["files_present"], hub.limits_version)
        self.fill_serial(run_id, files)
        self._seen[run_id] = (key, final)
        log.info("%s run %s: %s (%d/%d files)", self.name, timestamp, d["result"], d["files_present"], len(STEPS))
        if not quiet:
            hub.publish({"run_id": run_id, "bench": self.id, "result": d["result"]})
        return True

    def fill_serial(self, run_id, files):
        """Kit serial from the MMARTE folder name (<serial>/AA/) becomes the QR code, unless one was entered."""
        path = next(iter(files.values()))
        serial, qr = kit_serial(path, self.log_dir), db.get(run_id)["qr"]
        if serial and qr != serial and (not qr or qr == path.parent.name):   # empty, or the attempt folder (AC)
            try:
                db.set_qr(run_id, serial)
            except ValueError:
                log.warning("run %s: folder name %r is not a usable serial", run_id, serial)

    def judge(self, runs, now, quiet=False):
        """Update every run in {timestamp: files}; one bad run never stops the others. True if any was stored."""
        stored = False
        for timestamp, files in sorted(runs.items(), reverse=True):   # newest first
            if self.stopped:
                break
            files = {k: v for k, v in files.items() if k in KNOWN_PREFIXES}
            if not files:
                continue
            self._files[timestamp] = files
            try:
                stored = self.update(timestamp, files, now, quiet) or stored
                self.last_ok = time.time()
            except OSError as exc:                        # file moved/locked mid-scan: retry next poll
                log.warning("%s run %s: %s", self.name, timestamp, exc)
            except Exception:                             # one bad run must not starve the others
                log.exception("%s run %s failed", self.name, timestamp)
        return stored

    def sweep(self, folders, now, budget):
        """Older kit folders, newest first, for at most `budget` seconds (None: all). Resumes where it stopped."""
        if self._backlog is None:
            if now < self._next_sweep:
                return
            cutoff = now - RECENT_SECONDS
            since = import_since(now)
            older = [f for mtime, f in folders if since <= mtime < cutoff]
            self._backlog = iter(older)
            if not self._imported:
                self.importing = {"done": 0, "total": len(older)}
        deadline = None if budget is None else time.time() + budget
        stored, published = False, time.time()
        for folder in self._backlog:
            stored = self.judge(group_runs(folder, depths=KIT_DEPTHS), now, quiet=True) or stored
            if self.importing:
                self.importing = {**self.importing, "done": self.importing["done"] + 1}
            if stored and time.time() - published > REFRESH_EVERY_SECONDS:   # dashboards refresh while importing
                self.hub.publish({"run_id": "", "bench": self.id, "result": "", "type": "bench"})
                stored, published = False, time.time()
            if self.stopped or (deadline is not None and time.time() > deadline):
                break
        else:
            self._backlog, self._next_sweep = None, time.time() + SWEEP_EVERY_SECONDS
            if self.importing is not None:                # history complete: dashboards drop the progress note
                self.importing, self._imported, stored = None, True, True
        if stored:                                        # one refresh per slice, not one per old run
            self.hub.publish({"run_id": "", "bench": self.id, "result": "", "type": "bench"})

    def scan(self, budget=None, sweep=True):
        """One poll. budget: seconds to spend on older kits (None = all). The watcher passes sweep=False: older kits
        are imported by their own thread (backfill_loop), so a long import never delays a live result."""
        was_online = self.is_online()
        if not self.log_dir.is_dir():
            self.error = f"{self.name}: log folder not reachable: {self.log_dir}. Is the laptop on and the folder shared?"
        else:
            self.error = None
            now = time.time()
            folders = kit_folders(self.log_dir)
            self.last_ok = time.time()
            loose = group_runs(self.log_dir, depths=("",))              # logs saved straight into the folder
            self.runs_in_folder = len(folders) + len(loose)
            self.judge(loose, now)
            for mtime, folder in folders:
                if mtime < now - RECENT_SECONDS or self.stopped:
                    break
                self.judge(group_runs(folder, depths=KIT_DEPTHS), now)
            if sweep:
                self.sweep(folders, now, budget)
            self.last_ok = time.time()
        self.last_scan = db.now()
        if self.is_online() != was_online:                # wall shows connected / offline
            self.hub.publish({"run_id": "", "bench": self.id, "result": "", "type": "bench"})

    def loop(self):
        while not self.stopped:
            try:
                self.scan(sweep=False)
            except Exception:                             # never let the watcher die silently
                log.exception("%s: scan failed", self.name)
                self.error = f"{self.name}: folder scan failed - see server log"
            self._wake.wait(self.hub.poll_seconds)
            self._wake.clear()

    def backfill_loop(self):
        """Older kit folders (history import, re-tests into old folders), newest first, then again every
        SWEEP_EVERY_SECONDS. ponytail: one thread per bench; a thread pool if one laptop's import is still too slow."""
        while not self.stopped:
            try:
                if self.log_dir.is_dir():
                    self.sweep(kit_folders(self.log_dir), time.time(), None)
            except Exception:
                log.exception("%s: history import failed", self.name)
            self._stop.wait(SWEEP_EVERY_SECONDS)

    def start(self):
        threading.Thread(target=self.loop, name=f"watch-{self.id}", daemon=True).start()
        threading.Thread(target=self.backfill_loop, name=f"import-{self.id}", daemon=True).start()

    def stop(self):
        self.stopped = True
        self._wake.set()
        self._stop.set()


class Live:
    """All benches plus the shared event stream for the dashboards."""

    def __init__(self, benches, values=None):
        if isinstance(benches, (str, Path)):              # one folder: a single bench
            benches = [{"id": "1", "name": "Bench 1", "log_dir": str(benches)}]
        self.version = 0
        self.benches = {}
        self._started = False
        self._events = collections.deque(maxlen=EVENT_BACKLOG)
        self._cond = threading.Condition()
        self.configure(benches, values or settings.DEFAULTS)

    def configure(self, benches, values):
        """Apply admin settings. New benches or new limits re-check every run in every folder."""
        self.values = dict(values)
        self.limits = tuple(sorted(settings.limits(self.values).items()))
        self.limits_version = settings.limits_version(self.values)
        self.settle_seconds = self.values["settle_seconds"]
        self.missing_after_seconds = self.values["missing_after_minutes"] * 60
        self.poll_seconds = self.values["poll_seconds"]
        for old in self.benches.values():
            old.stop()
        self.benches = {b["id"]: Bench(self, b["id"], b["name"], b["log_dir"]) for b in benches}
        if self._started:
            self.start()

    def bench(self, run_id):
        """(Bench, timestamp) for a run key, Bench None if that bench was removed."""
        timestamp, _, bench_id = run_id.partition("-")
        return self.benches.get(bench_id), timestamp

    @property
    def error(self):
        return "; ".join(b.error for b in self.benches.values() if b.error) or None

    @property
    def last_scan(self):
        return max((b.last_scan for b in self.benches.values() if b.last_scan), default=None)

    def scan(self):
        """Scan every bench fully, in this thread (tests)."""
        for b in list(self.benches.values()):
            b.scan()

    def scan_now(self):
        for b in self.benches.values():
            b._wake.set()

    def run_files(self, run_id):
        b, timestamp = self.bench(run_id)
        return b.run_files(timestamp) if b else {}

    def detail(self, run_id):
        b, timestamp = self.bench(run_id)
        return b.detail(timestamp) if b else None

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

    def start(self):
        self._started = True
        for b in self.benches.values():
            b.start()
