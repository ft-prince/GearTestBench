"""Demo data for the 8-bench wall video (not used by the app).

Builds <root>/Bench1..Bench7/Target in MMARTE's layout (<serial>/AA/<step>_<run id>.xls) with this month's tests,
from Marelli's real kits in samples_dec2026/OK, hard-linked (no copies). Bench 8's folder is left out, so it shows
as a laptop that is switched off. A few kits miss a step file (NOK "log file missing").

Usage: python demo/make_wall_data.py <root>      Prints the number of tests written.
"""
import datetime
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KITS = sorted((ROOT / "samples_dec2026" / "OK").iterdir())
BENCHES = 7                      # Bench 8: no folder (offline)
TESTS_PER_DAY = (2, 6)
DAYS_OFF = 2                     # random days without tests per bench (maintenance, weekends)
MISSING_FILE_SHARE = 0.04
LIVE_GAP_MINUTES = 40            # today's tests end this long before the recording
SEED = 18


def run_times(day, count, rng, latest):
    start = datetime.datetime.combine(day, datetime.time(6, 0))
    times = sorted({start + datetime.timedelta(minutes=rng.randrange(0, 15 * 60)) for _ in range(count)})   # unique run ids
    return [t for t in times if t < latest]


def write_kit(target, kit, run_time, rng):
    serial = f"94G35{rng.randrange(0x1000, 0xFFFF):04X}M{rng.choice('12')}ASY0069587"
    folder = target / serial / "AA"
    folder.mkdir(parents=True, exist_ok=True)
    run_id = run_time.strftime("%Y%m%d_%H%M%S")
    files = sorted((kit / "AA").glob("*.xls"))
    if rng.random() < MISSING_FILE_SHARE:
        files.pop(rng.randrange(len(files)))
    for src in files:
        prefix = src.name.rsplit("_", 2)[0]
        os.link(src, folder / f"{prefix}_{run_id}.xls")
    stamp = run_time.timestamp()
    for path in (folder, folder.parent):
        os.utime(path, (stamp, stamp))


def main(root):
    rng = random.Random(SEED)
    now = datetime.datetime.now()
    latest = now - datetime.timedelta(minutes=LIVE_GAP_MINUTES)
    days = [now.date().replace(day=d) for d in range(1, now.day + 1)]
    total = 0
    for bench in range(1, BENCHES + 1):
        target = Path(root) / f"Bench{bench}" / "Target"
        target.mkdir(parents=True)
        off = set(rng.sample(days[:-1], min(DAYS_OFF, len(days) - 1)))
        for day in days:
            if day in off:
                continue
            for run_time in run_times(day, rng.randint(*TESTS_PER_DAY), rng, latest):
                write_kit(target, rng.choice(KITS), run_time, rng)
                total += 1
    print(total)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
