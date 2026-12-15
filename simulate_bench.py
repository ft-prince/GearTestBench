"""Bench simulator for demos: replays the sample run into a log folder as a NEW run, one file at a time,
the way MMARTE writes them, so the dashboard can be watched updating live.

Usage: python simulate_bench.py [log_folder] [--gap SECONDS] [--skip "Clutch Sequence"] [--ok]
       (default folder demo_logs, gap 8 s). Then run:  LOG_DIR=demo_logs python app.py
"""
import argparse
import datetime
import shutil
import time
from pathlib import Path

from bench_check import STEPS

SAMPLE_DIR = Path(__file__).parent / "sample_logs"
SAMPLE_RUN = "20260810_160925"
OK_VARIANT_DIR = Path(__file__).parent / "demo" / "ok_variant"   # made by demo/make_demo_data.py


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", nargs="?", default="demo_logs")
    ap.add_argument("--gap", type=float, default=8, help="seconds between files")
    ap.add_argument("--skip", action="append", default=[], help="file prefix to leave out (simulate a missing file)")
    ap.add_argument("--ok", action="store_true", help="replay a passing test (needs demo/make_demo_data.py first)")
    args = ap.parse_args()
    out = Path(args.folder)
    out.mkdir(exist_ok=True)
    run_id = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    print(f"Simulating run {run_id} into {out.resolve()}")
    for name, prefix, _, _ in STEPS:
        if prefix in args.skip:
            print(f"  skip  {name}")
            continue
        time.sleep(args.gap)
        # copy to a temp name first so the watcher never sees a half-copied .xls
        tmp = out / f"{prefix}_{run_id}.xls.part"
        src = OK_VARIANT_DIR / f"{prefix}_{SAMPLE_RUN}.xls"
        if not (args.ok and src.exists()):
            src = SAMPLE_DIR / f"{prefix}_{SAMPLE_RUN}.xls"
        shutil.copyfile(src, tmp)
        tmp.rename(out / f"{prefix}_{run_id}.xls")
        print(f"  wrote {name}")
    print("done")


if __name__ == "__main__":
    main()
