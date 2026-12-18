"""Admin-editable settings (watched folder, pass/fail limits, scan timing), stored in the central DB."""
import hashlib
import json
import os
import re
from pathlib import Path

import db
from bench_check import DEFAULT_LIMITS

SENSORS = "Gear & shift sensors (steps 1, 5)"
CYCLES = "Cycles 5_1 · 6_2 · 8_4 (steps 2, 3, 6)"
CLUTCH = "Clutch sequence (step 4)"
DISCHARGE = "Pressure discharge (step 7)"
SCANNING = "Scanning"

# key, label, unit, group, step, lowest allowed, highest allowed
FIELDS = [
    ("gear_raw_min", "Gear position XGbGearRawV, min", "raw", SENSORS, 1, 0, 100000),
    ("gear_raw_max", "Gear position XGbGearRawV, max", "raw", SENSORS, 1, 0, 100000),
    ("shift_raw_min", "Shift position XGbShiftRawV, min", "raw", SENSORS, 1, 0, 100000),
    ("shift_raw_max", "Shift position XGbShiftRawV, max", "raw", SENSORS, 1, 0, 100000),
    ("pressure_min", "Hydraulic pressure PHydFilV, min", "bar", CYCLES, 0.1, 0, 1000),
    ("pressure_max", "Hydraulic pressure PHydFilV, max", "bar", CYCLES, 0.1, 0, 1000),
    ("pressure_dip_max_ms", "Short dip under min allowed for up to", "ms", CYCLES, 10, 0, 60000),
    ("pressure_floor", "Hydraulic pressure never below (even in a dip)", "bar", CYCLES, 0.1, 0, 1000),
    ("max_gear_errors", "Gear errors allowed per cycle", "errors", CYCLES, 1, 0, 1000),
    ("clutch_min", "Clutch position XCltFilV, min", "raw", CLUTCH, 1, 0, 100000),
    ("clutch_max", "Clutch position XCltFilV, max", "raw", CLUTCH, 1, 0, 100000),
    ("discharge_end_max", "Pressure at end of discharge, below", "bar", DISCHARGE, 0.1, 0, 1000),
    ("poll_seconds", "Check the folder every", "s", SCANNING, 1, 1, 60),
    ("settle_seconds", "File counts as written after unchanged for", "s", SCANNING, 1, 1, 120),
    ("missing_after_minutes", "Missing file makes test NOK after", "min", SCANNING, 1, 1, 240),
]
PAIRS = [("gear_raw_min", "gear_raw_max", "Gear position"), ("shift_raw_min", "shift_raw_max", "Shift position"),
         ("pressure_min", "pressure_max", "Pressure"), ("pressure_floor", "pressure_min", "Pressure floor"),
         ("clutch_min", "clutch_max", "Clutch position")]
DEFAULTS = {**DEFAULT_LIMITS, "poll_seconds": float(os.environ.get("POLL_SECONDS", "2")), "settle_seconds": 5,
            "missing_after_minutes": int(os.environ.get("MISSING_AFTER_SECONDS", "900")) / 60}
INTEGER_KEYS = {"max_gear_errors"}
MAX_BENCHES = 30
MAX_NAME = 40
MAX_PATH = 300
BENCH_ID = re.compile(r"[0-9]{1,6}")    # part of every run key: keep it short and URL-safe


class SettingsError(ValueError):
    def __init__(self, message, field):
        super().__init__(message)
        self.field = field


# First start without LOG_DIR: the 8 Marelli bench laptops (in the order their names were sent), MMARTE's folder on
# each. Admin can rename or change them.
BENCH_PCS = ["INGUR01LMCVBX", "INGUR01LM8Z3R", "INGUR01LM3RDR", "INGUR01LM8Z3V",
             "INGUR01LM3RDN", "INGUR01LM8Z3W", "INGUR01LM3RDL", "INGUR01LM3RDK"]
DEFAULT_BENCH_DIR = r"\\{pc}\D$\Gear Box Test Bench\Target"
PLACEHOLDER_DIR = r"\\LAPTOP-{n}\D$\Gear Box Test Bench\Target"   # what the previous version saved


def default_benches():
    return [{"id": str(n), "name": f"Bench {n}", "log_dir": DEFAULT_BENCH_DIR.format(pc=pc)}
            for n, pc in enumerate(BENCH_PCS, 1)]


def load(log_dir=None):
    """{'benches': [{'id', 'name', 'log_dir'}], 'values': {key: number}} — saved values over defaults.
    Until benches are saved in Admin: LOG_DIR (if set) is the one bench, else the 8 default benches."""
    saved = {r["key"]: json.loads(r["value"]) for r in db.query("SELECT key, value FROM settings")}
    values = {k: saved.get(k, DEFAULTS[k]) for k, *_ in FIELDS}
    benches = saved.get("benches") or (
        [{"id": "1", "name": "Bench 1", "log_dir": log_dir}] if log_dir else default_benches())
    return {"benches": [real_laptop(b) for b in benches], "values": values}


def real_laptop(bench):
    """A bench still on the old \\\\LAPTOP-n placeholder gets laptop n's real folder (n = 1..8)."""
    for n, pc in enumerate(BENCH_PCS, 1):
        if bench["log_dir"].lower() == PLACEHOLDER_DIR.format(n=n).lower():
            return {**bench, "log_dir": DEFAULT_BENCH_DIR.format(pc=pc)}
    return bench


def limits(values):
    return {k: values[k] for k in DEFAULT_LIMITS}


def limits_version(values):
    """Short fingerprint of the pass/fail limits, stored with each judged run."""
    return hashlib.sha1(json.dumps(limits(values), sort_keys=True).encode()).hexdigest()[:10]


def validate_benches(benches):
    """[{id?, name, log_dir}] -> cleaned list; new benches get the next free id. A folder that is not
    reachable right now is allowed (that laptop may be off); the dashboard shows it as offline."""
    if not isinstance(benches, list) or not 1 <= len(benches) <= MAX_BENCHES:
        raise SettingsError(f"Add between 1 and {MAX_BENCHES} benches", "benches")
    taken = {b.get("id") for b in benches if isinstance(b, dict) and BENCH_ID.fullmatch(str(b.get("id", "")))}
    next_id = max([int(i) for i in taken] + [0]) + 1
    clean, names, ids = [], set(), set()
    for i, b in enumerate(benches):
        if not isinstance(b, dict) or not all(isinstance(b.get(k, ""), str) for k in ("id", "name", "log_dir")):
            raise SettingsError("Each bench needs a name and a log folder", f"benches.{i}")
        name, folder, bench_id = b.get("name", "").strip(), b.get("log_dir", "").strip(), b.get("id", "")
        if not name or len(name) > MAX_NAME or not name.isprintable():
            raise SettingsError(f"Bench {i + 1}: enter a name (at most {MAX_NAME} characters)", f"benches.{i}.name")
        if name.lower() in names:
            raise SettingsError(f"Two benches are called {name}", f"benches.{i}.name")
        if not folder or len(folder) > MAX_PATH or not folder.isprintable():
            raise SettingsError(f"{name}: choose its log folder", f"benches.{i}.log_dir")
        if not BENCH_ID.fullmatch(bench_id) or bench_id in ids:
            bench_id, next_id = str(next_id), next_id + 1
        names.add(name.lower())
        ids.add(bench_id)
        clean.append({"id": bench_id, "name": name, "log_dir": str(Path(folder).expanduser())})
    return clean


def validate(benches, values):
    """Returns cleaned (benches, values) or raises SettingsError naming the bad field."""
    benches = validate_benches(benches)
    if not isinstance(values, dict):
        raise SettingsError("values must be an object", "values")
    clean = {}
    for key, label, _, _, _, lo, hi in FIELDS:
        v = values.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise SettingsError(f"{label}: enter a number", key)
        if not lo <= v <= hi:
            raise SettingsError(f"{label}: must be between {lo:g} and {hi:g}", key)
        if key in INTEGER_KEYS and v != int(v):
            raise SettingsError(f"{label}: must be a whole number", key)
        clean[key] = int(v) if key in INTEGER_KEYS else float(v)
    for lo_key, hi_key, name in PAIRS:
        if clean[lo_key] >= clean[hi_key]:
            raise SettingsError(f"{name} min must be lower than max", lo_key)
    return benches, clean


def save(benches, values):
    benches, values = validate(benches, values)
    rows = [("benches", json.dumps(benches))] + [(k, json.dumps(v)) for k, v in values.items()]
    for key, value in rows:
        db.query("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    return {"benches": benches, "values": values}


def fields_json(values):
    return [{"key": k, "label": label, "unit": unit, "group": group, "value": values[k], "step": step, "min": lo, "max": hi}
            for k, label, unit, group, step, lo, hi in FIELDS]
