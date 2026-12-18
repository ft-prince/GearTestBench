from bench_check import check_end_below, check_range, gear_errors, judge_run


def test_gear_errors_counts_targets_never_reached():
    ref = [10, 10, 1, 1, 2, 2, 3, 3]
    act = [10, 10, 10, 1, 1, 1, 2, 2]   # gear 2 and gear 3 never reached
    assert gear_errors(ref, act) == 2


def test_range_fails_on_single_sample_outside():
    assert check_range([40.0, 35.9, 45.0], 36, 52)[0] is False
    assert check_range([36.0, 52.0], 36, 52)[0] is True
    assert check_range(["", "x"], 36, 52)[0] is False   # no numeric data -> NOK


def test_end_below_uses_last_sample():
    assert check_end_below([46.0, 10.0, 0.1], 2)[0] is True
    assert check_end_below([0.0, 2.5], 2)[0] is False


def test_missing_files_make_run_nok():
    overall, steps = judge_run({})
    assert overall is False
    assert all(not ok for _, ok, _ in steps)


from pathlib import Path

import pytest

from bench_check import check_pressure, group_runs, kit_serial

T = [i * 0.02 for i in range(10)]   # MMARTE samples every 20 ms


def test_short_pressure_dip_is_tolerated():
    p = [40, 40, 35.5, 35.4, 40, 40, 40, 40, 40, 40]          # 40 ms below 36
    assert check_pressure(T, p, 36, 52, 35, 300)[0] is True


def test_long_pressure_dip_is_nok():
    p = [40] + [35.5] * 8 + [40]                             # 160 ms below 36
    ok, msg = check_pressure(T, p, 36, 52, 35, 100)
    assert ok is False and "160 ms" in msg


def test_pressure_below_floor_is_nok_even_if_short():
    p = [40, 34.9, 40, 40, 40, 40, 40, 40, 40, 40]
    assert check_pressure(T, p, 36, 52, 35, 300)[0] is False


def test_pressure_above_max_is_strict():
    p = [40, 52.1, 40, 40, 40, 40, 40, 40, 40, 40]
    assert check_pressure(T, p, 36, 52, 35, 300)[0] is False


def test_kit_serial_is_the_folder_above_AA(tmp_path):
    f = tmp_path / "94G3370DEM2ASY0069587" / "AA" / "Clutch Sequence_20261203_202446.xls"
    assert kit_serial(f, tmp_path) == "94G3370DEM2ASY0069587"
    assert kit_serial(tmp_path / "Clutch Sequence_20261203_202446.xls", tmp_path) == ""   # flat folder: no serial
    retest = tmp_path / "94G3370DEM2ASY0069587" / "AC" / "Clutch Sequence_20261218_063708.xls"
    assert kit_serial(retest, tmp_path) == "94G3370DEM2ASY0069587"                       # 3rd attempt folder


SAMPLES = Path(__file__).parent / "samples_dec2026"
OK_KITS = sorted((SAMPLES / "OK").glob("*/AA")) if SAMPLES.is_dir() else []


@pytest.mark.parametrize("folder", OK_KITS, ids=lambda p: p.parent.name)
def test_every_marelli_good_kit_is_ok(folder):
    (run_id, files), = group_runs(folder).items()
    overall, steps = judge_run(files)
    assert overall, [(n, d) for n, ok, d in steps if not ok]


@pytest.mark.skipif(not SAMPLES.is_dir(), reason="sample logs not present")
def test_marelli_bad_kit_is_nok_on_pressure_discharge():
    (run_id, files), = group_runs(SAMPLES / "NG").items()
    overall, steps = judge_run(files)
    step7 = steps[-1]
    assert overall is False
    assert step7[1] is False and "end value 2.4" in step7[2][0]
