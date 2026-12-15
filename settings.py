"""Admin-editable settings (watched folder, pass/fail limits, scan timing), stored in the central DB."""
import hashlib
import json
import os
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


class SettingsError(ValueError):
    def __init__(self, message, field):
        super().__init__(message)
        self.field = field


def load(default_log_dir):
    """{'log_dir': str, 'values': {key: number}} — saved values over defaults."""
    saved = {r["key"]: json.loads(r["value"]) for r in db.query("SELECT key, value FROM settings")}
    values = {k: saved.get(k, DEFAULTS[k]) for k, *_ in FIELDS}
    return {"log_dir": saved.get("log_dir", default_log_dir), "values": values}


def limits(values):
    return {k: values[k] for k in DEFAULT_LIMITS}


def limits_version(values):
    """Short fingerprint of the pass/fail limits, stored with each judged run."""
    return hashlib.sha1(json.dumps(limits(values), sort_keys=True).encode()).hexdigest()[:10]


def validate(log_dir, values):
    """Returns cleaned (log_dir, values) or raises SettingsError naming the bad field."""
    if not isinstance(log_dir, str) or not log_dir.strip():
        raise SettingsError("Choose a log folder", "log_dir")
    folder = Path(log_dir.strip()).expanduser()
    if not folder.is_dir():
        raise SettingsError(f"Folder not found: {log_dir}", "log_dir")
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
    return str(folder.resolve()), clean


def save(log_dir, values):
    log_dir, values = validate(log_dir, values)
    rows = [("log_dir", json.dumps(log_dir))] + [(k, json.dumps(v)) for k, v in values.items()]
    for key, value in rows:
        db.query("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    return {"log_dir": log_dir, "values": values}


def fields_json(values):
    return [{"key": k, "label": label, "unit": unit, "group": group, "value": values[k], "step": step, "min": lo, "max": hi}
            for k, label, unit, group, step, lo, hi in FIELDS]
