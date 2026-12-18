"""Judge a gearbox bench-test run OK/NOK from the 7 MMARTE .xls logs.

Usage: python bench_check.py <log_folder> [results.csv]
Every run found in the folder (grouped by the _YYYYMMDD_HHMMSS suffix) is judged
and appended to results.csv.
"""
import csv
import datetime
import re
import sys
from pathlib import Path

import xlrd

# Default limits from Marelli's RFQ deck. Admins override them at runtime (settings.py); keys used in STEPS.
DEFAULT_LIMITS = {
    "gear_raw_min": 135.0, "gear_raw_max": 884.0,
    "shift_raw_min": 212.0, "shift_raw_max": 816.0,
    "pressure_min": 36.0, "pressure_max": 52.0,   # bar. ponytail: deck text says 53, their sheets/charts say 52 -> confirm
    # Marelli's 10 good kits (Dec 2026) all dip briefly under 36 bar: longest 160 ms, lowest 35.1 bar.
    # ponytail: calibration knobs from 10 kits; re-tune when more good/bad kits arrive.
    "pressure_dip_max_ms": 300.0,                  # a dip under pressure_min shorter than this is tolerated
    "pressure_floor": 35.0,                        # bar; any reading below this is NOK, however short
    "max_gear_errors": 5,                          # "we mostly allow 4~5 errors in one cycle"
    "clutch_min": 50.0, "clutch_max": 1200.0,
    "discharge_end_max": 2.0,                      # bar at end of cycle
}

CYCLE_RULES = [("pressure", "PHydFilV", "pressure_min", "pressure_max", "pressure_floor", "pressure_dip_max_ms"),
               ("gear_follow", "max_gear_errors")]

# (step name, file-name prefix, DAQ list number, rules) in the order MMARTE creates them.
# Rule args after the column name are DEFAULT_LIMITS keys, turned into numbers by resolve().
STEPS = [
    ("1 Grid self-learning", "_GRID SELFLEARNING LOG", 2,
     [("range", "XGbGearRawV", "gear_raw_min", "gear_raw_max"), ("range", "XGbShiftRawV", "shift_raw_min", "shift_raw_max")]),
    ("2 5_1 cycle", "5_1 CYCLE OF THE 400 GS CYCLE", 1, CYCLE_RULES),
    ("3 6_2 cycle", "6_2 CYCLE OF THE 400 GS CYCLE", 1, CYCLE_RULES),
    ("4 Clutch sequence", "Clutch Sequence", 1, [("range", "XCltFilV", "clutch_min", "clutch_max")]),
    ("5 Shift sequence", "Shift Sequence", 1, [("range", "XGbShiftRawV", "shift_raw_min", "shift_raw_max")]),
    ("6 8_4 cycle", "8_4 CYCLE OF THE 400 GS CYCLE", 1, CYCLE_RULES),
    ("7 Pressure discharge", "15_PRESSURE DISCHARGE", 1, [("end_below", "PHydFilV", "discharge_end_max")]),
]


def resolve(rules, limits=None):
    """Replace limit keys in rules by their values: ("range", "PHydFilV", "pressure_min", ...) -> (..., 36.0, ...)."""
    limits = {**DEFAULT_LIMITS, **(limits or {})}
    out = []
    for kind, *args in rules:
        if kind == "gear_follow":
            out.append((kind, limits[args[0]]))
        else:
            out.append((kind, args[0], *(limits[k] for k in args[1:])))
    return out


RUN_ID = re.compile(r"_(\d{8}_\d{6})\.xls$", re.IGNORECASE)


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def numbers(values):
    return [v for v in values if isinstance(v, float)]


def check_range(values, lo, hi):
    vals = numbers(values)
    if not vals:
        return False, "no data"
    bad = sum(1 for v in vals if not lo <= v <= hi)
    return bad == 0, f"{len(vals)} readings, min {min(vals):g} max {max(vals):g} (limit {lo:g}-{hi:g}), {bad} out of limit"


def dip_stretches(times, values, lo):
    """(start, end) times of each stretch below lo; end = first reading back in limit (or the last reading)."""
    out, start = [], None
    for t, v in zip(times, values):
        if v < lo and start is None:
            start = t
        elif v >= lo and start is not None:
            out.append((start, t))
            start = None
    if start is not None:
        out.append((start, times[-1]))
    return out


def check_pressure(times, values, lo, hi, floor, dip_max_ms):
    """Range check that tolerates short dips under lo, but never a reading under floor or over hi."""
    pts = [(float(t), float(v)) for t, v in zip(times, values) if is_number(t) and is_number(v)]
    if not pts:
        return False, "no data"
    ts, vs = [t for t, _ in pts], [v for _, v in pts]
    dips = [round((b - a) * 1000) for a, b in dip_stretches(ts, vs, lo)]
    longest = max(dips, default=0)
    over, under_floor = sum(v > hi for v in vs), sum(v < floor for v in vs)
    ok = not over and not under_floor and longest <= dip_max_ms
    return ok, (f"{len(vs)} readings, min {min(vs):g} max {max(vs):g} (limit {lo:g}-{hi:g}); "
                f"{len(dips)} dips under {lo:g}, longest {longest} ms (allowed {dip_max_ms:g} ms); "
                f"{under_floor} under floor {floor:g}, {over} over {hi:g}")


def gear_error_segments(ref, act):
    """Row ranges (start, end) of target-gear periods in which the actual gear never reached the target."""
    segments, i = [], 0
    while i < len(ref):
        j = i
        while j < len(ref) and ref[j] == ref[i]:
            j += 1
        if ref[i] not in act[i:j]:
            segments.append((i, j))
        i = j
    return segments


def gear_errors(ref, act):
    return len(gear_error_segments(ref, act))


def check_gear_follow(daq, max_errors):
    errors = gear_errors(daq["GearRefV"], daq["GearActV"])
    return errors <= max_errors, f"gear errors {errors} (max {max_errors})"


def check_end_below(values, limit):
    vals = numbers(values)
    if not vals:
        return False, "no data"
    return vals[-1] < limit, f"{len(vals)} readings, end value {vals[-1]:g} (must be < {limit:g})"


def read_daq(path, list_no):
    book = xlrd.open_workbook(str(path))
    sheet = next((s for s in book.sheets() if re.fullmatch(rf"Loop 1 DAQlist\s+{list_no}", s.name)), None)
    if sheet is None:
        raise ValueError(f"sheet 'Loop 1 DAQlist {list_no}' not found")
    header = [str(h).strip() for h in sheet.row_values(0)]
    return {name: sheet.col_values(col, start_rowx=1) for col, name in enumerate(header)}


def apply_rule(daq, rule):
    kind, *args = rule
    if kind == "gear_follow":
        needed = ["GearRefV", "GearActV"]
    elif kind == "pressure":
        needed = [args[0], "Time"]
    else:
        needed = [args[0]]
    missing = [c for c in needed if c not in daq]
    if missing:
        return False, f"column missing: {', '.join(missing)}"
    if kind == "range":
        ok, msg = check_range(daq[args[0]], args[1], args[2])
    elif kind == "end_below":
        ok, msg = check_end_below(daq[args[0]], args[1])
    elif kind == "pressure":
        ok, msg = check_pressure(daq["Time"], daq[args[0]], *args[1:])
        needed = needed[:1]
    else:
        ok, msg = check_gear_follow(daq, args[0])
    return ok, f"{' vs '.join(needed)}: {msg}"


def judge_step(path, list_no, rules):
    if path is None:
        return False, ["log file missing"]
    try:
        daq = read_daq(path, list_no)
    except Exception as exc:  # corrupt/locked/half-written file must read as NOK, never crash the station
        return False, [f"cannot read {path.name}: {exc}"]
    results = [apply_rule(daq, r) for r in rules]
    return all(ok for ok, _ in results), [f"{'OK ' if ok else 'NOK'} {msg}" for ok, msg in results]


def judge_run(files, limits=None):
    """files: {prefix: Path}. Returns (overall_ok, [(step, ok, details)])."""
    steps = []
    for name, prefix, list_no, rules in STEPS:
        ok, details = judge_step(files.get(prefix), list_no, resolve(rules, limits))
        steps.append((name, ok, details))
    return all(ok for _, ok, _ in steps), steps


def file_name(prefix, run_id):
    return f"{prefix}_{run_id}.xls"


def kit_serial(path, root):
    """MMARTE saves each kit as <root>/<serial>/<attempt>/<file> (attempt AA, AB, AC...) or <root>/<serial>/<file>:
    the serial is the folder right under root. Files straight in root have no serial ('')."""
    try:
        parts = Path(path).relative_to(root).parts
    except ValueError:
        parts = Path(path).resolve().relative_to(Path(root).resolve()).parts
    return parts[0] if len(parts) >= 2 else ""


def group_runs(folder, pattern="*.xls", depths=("", "*/", "*/*/")):
    """{run_id: {prefix: path}} for logs in folder, <serial>/ or <serial>/AA/ (MMARTE layout). Not deeper, so
    pointing it at a drive root stays cheap. The live watcher passes one kit folder at a time (depths "" and "*/")."""
    runs = {}
    root = Path(folder)
    paths = [p for depth in depths for p in root.glob(depth + pattern)]
    for path in sorted(paths):
        m = RUN_ID.search(path.name)
        if not m:
            continue
        prefix = path.name[: m.start()]
        runs.setdefault(m.group(1), {})[prefix] = path
    return runs


def save(results_csv, run_id, overall, steps):
    is_new = not Path(results_csv).exists()
    with open(results_csv, "a", newline="") as f:
        w = csv.writer(f)
        if is_new:
            w.writerow(["checked_at", "run_id", "result"] + [s[0] for s in STEPS])
        w.writerow([datetime.datetime.now().isoformat(timespec="seconds"), run_id, "OK" if overall else "NOK"]
                   + ["OK" if ok else "; ".join(d) for _, ok, d in steps])


def main(argv):
    if len(argv) < 2 or not Path(argv[1]).is_dir():
        sys.exit("usage: python bench_check.py <log_folder> [results.csv]")
    results_csv = argv[2] if len(argv) > 2 else "results.csv"
    runs = group_runs(argv[1])
    if not runs:
        sys.exit(f"no MMARTE logs (*_YYYYMMDD_HHMMSS.xls) found in {argv[1]}")
    for run_id, files in runs.items():
        overall, steps = judge_run(files)
        print(f"\nRun {run_id}: {'OK' if overall else 'NOK'}")
        for name, ok, details in steps:
            print(f"  [{'OK ' if ok else 'NOK'}] {name}")
            for d in details:
                print(f"        {d}")
        save(results_csv, run_id, overall, steps)
    print(f"\nResults appended to {results_csv}")


if __name__ == "__main__":
    main(sys.argv)
