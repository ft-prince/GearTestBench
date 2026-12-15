"""Demo data for the videos (not used by the app).

1. demo/ok_variant/: copy of the sample 8_4 cycle log with PHydFilV clamped into the pressure window,
   so the sample run replays as an OK test.
2. Seeds a log folder with past tests (last 6 days + earlier today, mixed OK/NOK, one with a missing
   file) so the dashboard trend and register look like a working bench.

Usage: python demo/make_demo_data.py <log_folder>
Needs: pip install xlwt (demo only).
"""
import datetime
import os
import random
import shutil
import sys
from pathlib import Path

import xlrd
import xlwt

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bench_check import DEFAULT_LIMITS, STEPS  # noqa: E402

SAMPLE_DIR = ROOT / "sample_logs"
SAMPLE_RUN = "20260810_160925"
OK_DIR = Path(__file__).resolve().parent / "ok_variant"
CYCLE_8_4 = "8_4 CYCLE OF THE 400 GS CYCLE"
PRESSURE_FLOOR = DEFAULT_LIMITS["pressure_min"] + 0.4
HISTORY_DAYS = 6
TESTS_PER_DAY = (3, 6)
TODAY_CUTOFF_MINUTES = 30      # today's seeded tests end this long before the recording starts
NOK_SHARE = 0.2
SEED = 7


def make_ok_variant():
    """Rewrite the 8_4 log with every PHydFilV reading at least PRESSURE_FLOOR (keeps all sheets)."""
    OK_DIR.mkdir(exist_ok=True)
    src = SAMPLE_DIR / f"{CYCLE_8_4}_{SAMPLE_RUN}.xls"
    book = xlrd.open_workbook(str(src))
    out = xlwt.Workbook()
    for sheet in book.sheets():
        ws = out.add_sheet(sheet.name, cell_overwrite_ok=True)
        header = [str(h).strip() for h in sheet.row_values(0)] if sheet.nrows else []
        p_col = header.index("PHydFilV") if "DAQlist" in sheet.name and "PHydFilV" in header else None
        for r in range(sheet.nrows):
            for c, v in enumerate(sheet.row_values(r)):
                if c == p_col and r > 0 and isinstance(v, float):
                    v = max(v, PRESSURE_FLOOR)
                ws.write(r, c, v)
    out.save(str(OK_DIR / src.name))
    print(f"OK variant written: {OK_DIR / src.name}")


def source(prefix, ok):
    if ok and prefix == CYCLE_8_4:
        return OK_DIR / f"{prefix}_{SAMPLE_RUN}.xls"
    return SAMPLE_DIR / f"{prefix}_{SAMPLE_RUN}.xls"


def seed_history(folder):
    rng = random.Random(SEED)
    folder.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today()
    cutoff = datetime.datetime.now() - datetime.timedelta(minutes=TODAY_CUTOFF_MINUTES)
    count = 0
    for back in range(HISTORY_DAYS, -1, -1):
        day = today - datetime.timedelta(days=back)
        start = datetime.datetime.combine(day, datetime.time(9, 0))
        for i in range(rng.randint(*TESTS_PER_DAY)):
            run = start + datetime.timedelta(minutes=55 * i + rng.randint(0, 20))
            if run > cutoff:
                break
            run_id = run.strftime("%Y%m%d_%H%M%S")
            ok = rng.random() > NOK_SHARE
            skip = "Clutch Sequence" if (back == 3 and i == 1) else None
            mtime = run.timestamp() + 600
            for _, prefix, _, _ in STEPS:
                if prefix == skip:
                    continue
                dst = folder / f"{prefix}_{run_id}.xls"
                shutil.copyfile(source(prefix, ok), dst)
                os.utime(dst, (mtime, mtime))
            count += 1
    print(f"Seeded {count} past tests into {folder}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python demo/make_demo_data.py <log_folder>")
    make_ok_variant()
    seed_history(Path(sys.argv[1]))
