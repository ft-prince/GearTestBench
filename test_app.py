import os
import shutil
import time
from pathlib import Path

import pytest

import app
import db
import live
import settings
from report import judge_steps, reasons

SAMPLE = Path(__file__).parent / "sample_logs"
RUN = "20260810_160925"
KEY = f"{RUN}-1"                  # run key = MMARTE timestamp + bench id
HOUR = 3600
STRICT = {**settings.DEFAULTS, "pressure_dip_max_ms": 50}   # the sample's 100 ms dip in step 6 -> NOK


def as_supervisor(client):
    with client.session_transaction() as sess:
        sess["supervisor"] = True
    return client


def setup(tmp_path, monkeypatch, drop=(), age=HOUR, role="supervisor", values=STRICT):
    """Copy the sample run into a temp log folder, files last written `age` seconds ago."""
    if not SAMPLE.is_dir():
        pytest.skip("sample_logs/ not present")
    logs = tmp_path / "logs"
    shutil.copytree(SAMPLE, logs)
    for prefix in drop:
        (logs / f"{prefix}_{RUN}.xls").unlink()
    touch(logs, age)
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "bench.db"))
    monkeypatch.setattr(app, "live", live.Live(logs, values))
    live.build_detail.cache_clear()
    client = app.app.test_client()
    return logs, as_supervisor(client) if role == "supervisor" else client


def one(folder):
    return [{"id": "1", "name": "Bench 1", "log_dir": str(folder)}]


def touch(folder, age):
    t = time.time() - age
    for p in Path(folder).iterdir():
        os.utime(p, (t, t))


def test_reasons_name_file_sheet_and_value():
    steps = judge_steps(RUN, {})
    lines = reasons(steps)
    assert len(lines) == 7
    assert lines[3] == f"Step 4 Clutch sequence | Clutch Sequence_{RUN}.xls | sheet Loop 1 DAQlist 1 | log file missing"


def test_sample_run_is_nok_with_reason(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    app.live.scan()
    run = client.get("/api/runs").get_json()["runs"][0]
    assert run["result"] == "NOK" and run["files_present"] == 7
    assert run["reasons"][0].startswith("Step 6 8_4 cycle |") and "PHydFilV: 2700 readings" in run["reasons"][0]
    detail = client.get(f"/api/runs/{KEY}").get_json()
    assert [s["ok"] for s in detail["steps"]] == [True, True, True, True, True, False, True]
    assert detail["steps"][5]["charts_svg"][0].startswith("<svg")
    assert detail["header"]["EcuType"]


def test_live_run_incomplete_then_nok_when_file_never_arrives(tmp_path, monkeypatch):
    logs, client = setup(tmp_path, monkeypatch, drop=["Clutch Sequence"], age=60, values=settings.DEFAULTS)
    app.live.scan()
    detail = client.get(f"/api/runs/{KEY}").get_json()
    assert detail["result"] == "INCOMPLETE"
    assert detail["steps"][3]["ok"] is None and detail["steps"][3]["present"] is False
    assert detail["steps"][0]["ok"] is True                  # arrived steps are judged live
    version = app.live.version
    touch(logs, app.live.missing_after_seconds + 60)             # the clutch file never came
    app.live.scan()
    run = client.get(f"/api/runs/{KEY}").get_json()
    assert run["result"] == "NOK"
    assert any(f"Clutch Sequence_{RUN}.xls" in r and "log file missing" in r for r in run["reasons"])
    events, _ = app.live.wait(version, timeout=0)
    assert events[-1]["run_id"] == KEY and events[-1]["result"] == "NOK"


def test_file_still_being_written_is_not_judged(tmp_path, monkeypatch):
    logs, client = setup(tmp_path, monkeypatch, age=0)
    app.live.scan()
    assert db.get(KEY) is None                               # everything younger than SETTLE_SECONDS


def test_qr_save_search_and_export(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    app.live.scan()
    resp = client.post(f"/api/runs/{KEY}/qr", json={"qr": "GB-0042"})
    assert resp.status_code == 200 and resp.get_json()["qr"] == "GB-0042"
    assert client.get("/api/runs?q=GB-0042").get_json()["runs"][0]["run_id"] == KEY
    assert client.get("/api/runs?q=GB-9999").get_json()["runs"] == []
    assert client.get("/api/runs?result=OK").get_json()["runs"] == []
    csv_text = client.get("/export.csv?q=GB-0042").data.decode("utf-8-sig")
    assert csv_text.splitlines()[0].startswith("run_id,bench,qr_code,result")
    assert "GB-0042" in csv_text and "PHydFilV" in csv_text
    live.build_detail.cache_clear()                          # rejudging keeps the QR code
    app.live = live.Live(app.live.benches["1"].log_dir)
    db.query("UPDATE runs SET files_present = 0")            # force a re-judge
    app.live.scan()
    assert db.get(KEY)["qr"] == "GB-0042"


def test_bad_qr_rejected_and_formula_escaped(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    assert client.post(f"/api/runs/{KEY}/qr", json={"qr": "x" * 101}).status_code == 400
    assert client.post(f"/api/runs/{KEY}/qr", data="nope").status_code == 400
    client.post(f"/api/runs/{KEY}/qr", json={"qr": "=HYPERLINK(1)"})
    assert "'=HYPERLINK(1)" in client.get("/export.csv").data.decode("utf-8-sig")


def test_summary_and_report(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    app.live.scan()
    s = client.get("/api/summary").get_json()
    assert len(s["daily"]) == app.TREND_DAYS and len(s["nok_by_step"]) == 7
    assert s["latest"]["run_id"] == KEY and s["error"] is None
    assert client.get(f"/run/{KEY}/report.html").status_code == 200
    assert client.get("/api/runs/20990101_000000").status_code == 404
    assert client.get("/api/runs/../etc").status_code == 404


def test_phantom_runs_and_bad_limits_rejected(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    app.live.scan()
    assert client.post("/api/runs/20990101_000000/qr", json={"qr": "X"}).status_code == 404   # no such run
    assert client.post("/api/runs/20261399_999999/qr", json={"qr": "X"}).status_code == 404   # impossible date
    assert client.get("/api/runs/２０２６０８１０_１６０９２５").status_code == 404             # non-ASCII digits
    assert len(client.get("/api/runs?limit=-5").get_json()["runs"]) == 1
    assert client.get("/api/summary").status_code == 200


def test_transient_read_error_is_retried_not_stored(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    real = live.judge_steps
    monkeypatch.setattr(live, "judge_steps", lambda *a, **k: [
        {**s, "ok": False, "checks": [{"ok": False, "text": "cannot read x.xls: locked"}]} for s in real(*a, **k)])
    app.live.scan()
    assert db.get(KEY) is None                                   # first failure: retry, don't store NOK
    monkeypatch.setattr(live, "judge_steps", real)
    app.live.scan()
    assert db.get(KEY)["result"] == "NOK" and db.get(KEY)["reasons"].startswith("Step 6")


def admin_client(tmp_path, monkeypatch, password="s3cret"):
    logs, client = setup(tmp_path, monkeypatch, role="operator")
    monkeypatch.setattr(app, "ADMIN_PASSWORD", password)
    monkeypatch.setattr(app, "LOGIN_FAIL_DELAY_SECONDS", 0)
    return logs, client


def all_values(client):
    return {f["key"]: f["value"] for f in client.get("/api/admin/settings").get_json()["fields"]}


def test_admin_requires_password_when_set(tmp_path, monkeypatch):
    _, client = admin_client(tmp_path, monkeypatch)
    assert client.get("/api/admin/session").get_json() == {"authenticated": False, "password_required": True}
    assert client.get("/api/admin/settings").status_code == 401
    assert client.get("/api/admin/browse").status_code == 401
    assert client.post("/api/admin/login", json={"password": "nope"}).status_code == 401
    assert client.post("/api/admin/login", json={"password": "s3cret"}).status_code == 200
    assert client.get("/api/admin/settings").status_code == 200
    client.post("/api/admin/logout")
    assert client.get("/api/admin/settings").status_code == 401


def test_admin_without_password_is_local_only(tmp_path, monkeypatch):
    _, client = admin_client(tmp_path, monkeypatch, password="")
    assert client.get("/api/admin/settings").status_code == 200                        # test client = 127.0.0.1
    remote = client.get("/api/admin/settings", environ_base={"REMOTE_ADDR": "10.0.0.5"})
    assert remote.status_code == 401


def test_changing_limit_rejudges_runs(tmp_path, monkeypatch):
    logs, client = admin_client(tmp_path, monkeypatch, password="")
    app.live.scan()
    assert db.get(KEY)["result"] == "NOK"                    # 100 ms dip, 50 ms allowed
    values = {**all_values(client), "pressure_dip_max_ms": 300}
    resp = client.put("/api/admin/settings", json={"benches": one(str(logs)), "values": values})
    assert resp.status_code == 200
    app.live.scan()
    assert db.get(KEY)["result"] == "OK"
    assert as_supervisor(client).get(f"/api/runs/{KEY}").get_json()["result"] == "OK"
    assert settings.load("x")["values"]["pressure_dip_max_ms"] == 300


def test_settings_validation(tmp_path, monkeypatch):
    logs, client = admin_client(tmp_path, monkeypatch, password="")
    good = all_values(client)
    bad = client.put("/api/admin/settings", json={"benches": one(str(logs)), "values": {**good, "pressure_min": 60}})
    assert bad.status_code == 400 and bad.get_json()["field"] == "pressure_min"
    bad = client.put("/api/admin/settings", json={"benches": one(str(logs)), "values": {**good, "max_gear_errors": "5"}})
    assert bad.get_json()["field"] == "max_gear_errors"
    bad = client.put("/api/admin/settings", json={"benches": one(""), "values": good})
    assert bad.status_code == 400 and bad.get_json()["field"] == "benches.0.log_dir"
    twins = one(logs) + [{"name": "bench 1", "log_dir": str(logs)}]
    bad = client.put("/api/admin/settings", json={"benches": twins, "values": good})
    assert bad.status_code == 400 and bad.get_json()["field"] == "benches.1.name"
    assert client.put("/api/admin/settings", json={"benches": [], "values": good}).status_code == 400
    off = client.put("/api/admin/settings", json={"benches": one(tmp_path / "laptop-off"), "values": good})
    assert off.status_code == 200                                # a laptop that is off can still be added
    app.live.scan()
    error = client.get("/api/admin/settings").get_json()["benches"][0]["watch"]["error"]
    assert error.startswith("Bench 1: log folder not reachable")


def test_folder_browser_and_switch(tmp_path, monkeypatch):
    logs, client = admin_client(tmp_path, monkeypatch, password="")
    b = client.get(f"/api/admin/browse?path={tmp_path}").get_json()
    assert {"name": "logs", "path": str(logs.resolve())} in b["dirs"]
    b = client.get(f"/api/admin/browse?path={logs}").get_json()
    assert b["runs"] == 1 and b["log_files"] == 7 and b["parent"] == str(tmp_path.resolve())
    assert client.get("/api/admin/browse").get_json()["dirs"]                       # roots
    assert client.get(f"/api/admin/browse?path={tmp_path / 'nope'}").status_code == 400
    empty = tmp_path / "empty"
    empty.mkdir()
    client.put("/api/admin/settings", json={"benches": one(str(empty)), "values": all_values(client)})
    assert app.live.benches["1"].log_dir == empty
    app.live.scan()
    assert app.live.benches["1"].runs_in_folder == 0


DEC = Path(__file__).parent / "samples_dec2026"


def dec_setup(tmp_path, monkeypatch):
    if not DEC.is_dir():
        pytest.skip("samples_dec2026/ (client data) not present")
    logs = tmp_path / "logs"                       # like MMARTE's folder: <serial>/AA/*.xls side by side
    for kit in DEC.glob("*/*"):
        shutil.copytree(kit, logs / kit.name)
    t = time.time() - 2 * HOUR                     # all written long ago: missing files count as missing
    for f in logs.rglob("*.xls"):
        os.utime(f, (t, t))
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "bench.db"))
    monkeypatch.setattr(app, "live", live.Live(logs))
    live.build_detail.cache_clear()
    return logs, as_supervisor(app.app.test_client())


def test_marelli_dec_samples_through_the_live_watcher(tmp_path, monkeypatch):
    _, client = dec_setup(tmp_path, monkeypatch)
    app.live.scan()
    runs = {r["qr"]: r for r in client.get("/api/runs").get_json()["runs"]}
    assert len(runs) == 11
    good = [q for q in runs if q != "94G337111M2ASY0069587"]
    assert all(runs[q]["result"] == "OK" and runs[q]["files_present"] == 7 for q in good)
    bad = runs["94G337111M2ASY0069587"]                 # serial taken from the folder name
    assert bad["result"] == "NOK"
    assert any("Pressure discharge" in r and "end value 2.4" in r for r in bad["reasons"])
    assert client.get("/api/runs?q=94G3370DEM2").get_json()["runs"][0]["qr"] == "94G3370DEM2ASY0069587"


def test_typed_qr_is_not_overwritten_by_folder_serial(tmp_path, monkeypatch):
    _, client = dec_setup(tmp_path, monkeypatch)
    app.live.scan()
    run_id = client.get("/api/runs?q=94G33506F").get_json()["runs"][0]["run_id"]
    client.post(f"/api/runs/{run_id}/qr", json={"qr": "TYPED-1"})
    db.query("UPDATE runs SET files_present = 0")
    app.live = live.Live(app.live.benches["1"].log_dir)
    app.live.scan()
    assert db.get(run_id)["qr"] == "TYPED-1"


VERDICT_ONLY = {"run_id", "bench", "bench_name", "qr", "result", "recorded", "recorded_iso", "files_present", "files_total"}


def test_without_sign_in_only_the_verdict_is_visible(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch, role="operator")
    app.live.scan()
    s = client.get("/api/summary?bench=1").get_json()
    assert set(s) == {"bench", "error", "latest"}
    assert s["latest"]["result"] == "NOK" and set(s["latest"]) == VERDICT_ONLY
    assert set(client.get("/api/benches").get_json()["benches"][0]["latest"]) == VERDICT_ONLY
    for url in ("/api/runs", f"/api/runs/{KEY}", f"/run/{KEY}/report.html", "/export.csv"):
        assert client.get(url).status_code == 401, url
    assert client.post(f"/api/runs/{KEY}/qr", json={"qr": "GB-1"}).status_code == 401
    assert client.post(f"/api/runs/{KEY}/override", json={"result": "OK", "by": "x", "reason": "y"}).status_code == 401
    as_supervisor(client)
    for url in ("/api/runs", f"/api/runs/{KEY}", f"/run/{KEY}/report.html", "/export.csv"):
        assert client.get(url).status_code == 200, url
    assert "daily" in client.get("/api/summary?bench=1").get_json()


def test_supervisor_login(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch, role="operator")
    monkeypatch.setattr(app, "SUPERVISOR_PASSWORD", "sup")
    monkeypatch.setattr(app, "ADMIN_PASSWORD", "adm")
    monkeypatch.setattr(app, "LOGIN_FAIL_DELAY_SECONDS", 0)
    assert client.get("/api/session").get_json() == {"role": "operator", "supervisor_login": True}
    assert client.post("/api/login", json={"password": "nope"}).status_code == 401
    assert client.post("/api/login", json={"password": "sup"}).get_json()["role"] == "supervisor"
    app.live.scan()
    assert client.get(f"/api/runs/{KEY}").get_json()["steps"]
    assert client.get("/api/admin/settings").status_code == 401        # supervisor is not admin
    client.post("/api/logout")
    assert client.get("/api/session").get_json()["role"] == "operator"
    assert client.post("/api/login", json={"password": "adm"}).get_json()["role"] == "admin"
    assert client.get("/api/admin/settings").status_code == 200


def test_supervisor_login_not_set_up(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch, role="operator")
    monkeypatch.setattr(app, "SUPERVISOR_PASSWORD", "")
    monkeypatch.setattr(app, "ADMIN_PASSWORD", "")
    monkeypatch.setattr(app, "LOGIN_FAIL_DELAY_SECONDS", 0)
    resp = client.post("/api/login", json={"password": ""})
    assert resp.status_code == 401 and "SUPERVISOR_PASSWORD" in resp.get_json()["error"]
    assert client.get("/api/session").get_json()["role"] == "operator"   # no local-PC shortcut for details


def test_supervisor_override_and_clear(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch)
    app.live.scan()
    url = f"/api/runs/{KEY}/override"
    assert client.post(url, json={"result": "OK", "by": "", "reason": "x"}).status_code == 400      # name needed
    assert client.post(url, json={"result": "OK", "by": "Test Supervisor", "reason": ""}).status_code == 400
    assert client.post(url, json={"result": "MAYBE", "by": "a", "reason": "b"}).status_code == 400
    resp = client.post(url, json={"result": "OK", "by": "Test Supervisor", "reason": "Dip is sensor noise, retest OK"})
    assert resp.status_code == 200
    run = client.get(f"/api/runs/{KEY}").get_json()
    assert run["result"] == "OK" and run["judged"] == "NOK" and run["override"]["by"] == "Test Supervisor"
    assert client.get("/api/runs?result=OK").get_json()["runs"][0]["run_id"] == KEY
    db.query("UPDATE runs SET files_present = 0")            # re-judge keeps the override
    app.live = live.Live(app.live.benches["1"].log_dir, STRICT)
    app.live.scan()
    assert client.get(f"/api/runs/{KEY}").get_json()["result"] == "OK"
    csv_text = client.get("/export.csv").data.decode("utf-8-sig")
    assert "Test Supervisor" in csv_text and "Dip is sensor noise" in csv_text
    assert "overridden to OK" in client.get(f"/run/{KEY}/report.html").data.decode()
    assert client.post(url, json={"result": ""}).status_code == 200                                # clear
    assert client.get(f"/api/runs/{KEY}").get_json()["result"] == "NOK"


def test_incomplete_run_cannot_be_overridden(tmp_path, monkeypatch):
    _, client = setup(tmp_path, monkeypatch, drop=["Clutch Sequence"], age=60, values=settings.DEFAULTS)
    app.live.scan()
    resp = client.post(f"/api/runs/{KEY}/override", json={"result": "OK", "by": "a", "reason": "b"})
    assert resp.status_code == 409


def test_failed_step_shows_nok_before_the_other_files_arrive(tmp_path, monkeypatch):
    logs, client = dec_setup(tmp_path, monkeypatch)
    t = time.time() - 60                                    # NG kit's discharge file just arrived
    for f in (logs / "94G337111M2ASY0069587").rglob("*.xls"):
        os.utime(f, (t, t))
    app.live.scan()
    run = client.get("/api/runs?q=94G337111M2").get_json()["runs"][0]
    assert run["result"] == "NOK" and run["files_present"] == 1
    assert any("end value 2.4" in r for r in run["reasons"])
    assert not any("log file missing" in r for r in run["reasons"])   # not final yet: others still awaited


def two_benches(tmp_path, monkeypatch):
    """Two laptops with the same Marelli kits: every run timestamp exists on both benches."""
    logs, client = dec_setup(tmp_path, monkeypatch)
    second = tmp_path / "laptop2"
    shutil.copytree(logs, second)
    benches = [{"id": "1", "name": "Bench 1", "log_dir": str(logs)},
               {"id": "2", "name": "Bench 2", "log_dir": str(second)},
               {"id": "3", "name": "Bench 3", "log_dir": str(tmp_path / "laptop3-off")}]
    app.live = live.Live(benches)
    app.live.scan()
    return client


def test_same_timestamp_on_two_benches_stays_two_runs(tmp_path, monkeypatch):
    client = two_benches(tmp_path, monkeypatch)
    assert len(client.get("/api/runs").get_json()["runs"]) == 22
    runs = client.get("/api/runs?bench=2").get_json()["runs"]
    assert len(runs) == 11 and all(r["run_id"].endswith("-2") and r["bench_name"] == "Bench 2" for r in runs)
    assert client.get(f"/api/runs/{runs[0]['run_id']}").get_json()["steps"][0]["charts_svg"]   # live from bench 2
    s = client.get("/api/summary?bench=2").get_json()
    assert s["latest"]["bench"] == "2" and s["today"]["total"] == 0 and s["error"] is None
    assert client.get("/api/summary?bench=9").status_code == 404
    assert "Bench 2" in client.get("/export.csv?bench=2").data.decode("utf-8-sig")


def test_wall_shows_every_bench_with_counts_to_everyone(tmp_path, monkeypatch):
    client = two_benches(tmp_path, monkeypatch)
    wall = {b["name"]: b for b in client.get("/api/benches").get_json()["benches"]}
    assert list(wall) == ["Bench 1", "Bench 2", "Bench 3"]
    assert wall["Bench 1"]["online"] and wall["Bench 2"]["latest"]["result"] in ("OK", "NOK")
    assert not wall["Bench 3"]["online"] and wall["Bench 3"]["latest"] is None and "not reachable" in wall["Bench 3"]["error"]
    assert "today" in wall["Bench 1"]
    operator = app.app.test_client()
    b = operator.get("/api/benches").get_json()["benches"][0]
    assert "today" in b and b["latest"]["result"] in ("OK", "NOK")


def test_runs_from_the_single_bench_version_move_to_bench_1(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "old.db"))
    import sqlite3
    con = sqlite3.connect(db.DB_PATH)
    con.execute(db.SCHEMA)
    con.execute("INSERT INTO runs (run_id, qr, result, checked_at) VALUES ('20261204_084624', 'GB-7', 'NOK', 'x')")
    con.commit()
    con.close()
    db._ready.discard(db.DB_PATH)
    row = db.get("20261204_084624-1")
    assert row["qr"] == "GB-7" and row["bench"] == "1"
    db._ready.discard(db.DB_PATH)
    assert len(db.find()) == 1                                  # migration runs once, not again


def test_big_share_reads_new_kits_every_poll_and_old_kits_in_slices(tmp_path, monkeypatch):
    logs, client = dec_setup(tmp_path, monkeypatch)
    kits = sorted(p for p in logs.iterdir() if p.is_dir())
    old = time.time() - 10 * 24 * HOUR
    for kit in kits[2:]:                                   # 9 kits tested 10 days ago, 2 today
        os.utime(kit, (old, old))
    ancient = time.time() - 60 * 24 * HOUR                 # before the import window: never read
    os.utime(kits[-1], (ancient, ancient))
    monkeypatch.setattr(live, "import_since", lambda now: now - 30 * 24 * HOUR)
    bench = app.live.benches["1"]
    count = lambda: len(client.get("/api/runs").get_json()["runs"])
    bench.scan(budget=0)                                   # the 2 new kits + one slice (1 old kit)
    assert count() == 3 and bench.runs_in_folder == 11
    assert client.get("/api/summary?bench=1").get_json()["bench"]["importing"] == {"done": 1, "total": 8}
    bench.scan(budget=0)
    assert count() == 4
    bench.scan()                                           # rest of the sweep
    assert count() == 10 and bench.importing is None       # history done; the 60-day-old kit skipped
    first = client.get("/api/runs").get_json()["runs"][-1]["run_id"]
    assert client.get(f"/api/runs/{first}").get_json()["steps"][0]["charts_svg"]   # detail found without a glob
    app.live = live.Live(logs)                             # after a restart: found through the kit serial
    assert client.get(f"/api/runs/{first}").get_json()["steps"][0]["charts_svg"]


def test_first_start_without_log_dir_has_8_default_benches(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "bench.db"))
    benches = settings.load()["benches"]
    assert [b["name"] for b in benches] == [f"Bench {n}" for n in range(1, 9)]
    assert benches[2]["log_dir"] == r"\\INGUR01LM3RDR\D$\Gear Box Test Bench\Target"
    assert settings.load("logs")["benches"] == [{"id": "1", "name": "Bench 1", "log_dir": "logs"}]
    settings.save([{"id": "1", "name": "Bench 1", "log_dir": "logs"},          # saved by the previous version
                   {"id": "2", "name": "Line B", "log_dir": r"\\LAPTOP-5\D$\Gear Box Test Bench\Target"}],
                  settings.load()["values"])
    assert [b["log_dir"] for b in settings.load()["benches"]] == ["logs", r"\\INGUR01LM3RDN\D$\Gear Box Test Bench\Target"]


def test_attempt_folder_name_is_replaced_by_the_kit_serial(tmp_path, monkeypatch):
    logs, client = dec_setup(tmp_path, monkeypatch)
    kit = sorted(p for p in logs.iterdir() if p.is_dir())[0]
    (kit / "AA").rename(kit / "AC")
    app.live.scan()
    run = next(r for r in client.get("/api/runs").get_json()["runs"] if r["qr"] in (kit.name, "AC"))
    assert run["qr"] == kit.name
    db.query("UPDATE runs SET qr = 'AC' WHERE run_id = ?", (run["run_id"],))      # stored by the old version
    app.live = live.Live(logs)
    app.live.scan()
    assert client.get(f"/api/runs/{run['run_id']}").get_json()["qr"] == kit.name


def test_register_pages_and_chart_periods(tmp_path, monkeypatch):
    client = two_benches(tmp_path, monkeypatch)
    page = client.get("/api/runs?limit=5&offset=5").get_json()
    assert page["total"] == 22 and len(page["runs"]) == 5 and page["offset"] == 5
    first = client.get("/api/runs?limit=5").get_json()["runs"]
    assert not {r["run_id"] for r in first} & {r["run_id"] for r in page["runs"]}
    assert client.get("/api/runs?limit=5&bench=2&result=OK").get_json()["total"] < 11
    for days, unit, buckets in ((14, "day", 14), (90, "week", (13, 14)), (365, "month", (12, 13))):
        s = client.get(f"/api/summary?days={days}").get_json()
        assert s["unit"] == unit and len(s["daily"]) in ([buckets] if isinstance(buckets, int) else buckets)
    s = client.get("/api/summary?days=365").get_json()
    assert sum(d["ok"] + d["nok"] for d in s["daily"]) == 22                  # Dec kits all inside 12 months
    assert sum(r["count"] for r in s["nok_by_step"]) > 0
    assert client.get("/api/summary?days=7").get_json()["days"] == 14          # unknown period: default
    month = client.get("/api/summary?days=0").get_json()                       # this month, per day
    assert month["unit"] == "day" and month["daily"][0]["date"].endswith("-01") and len(month["daily"]) == time.localtime().tm_mday


def test_register_filters_by_date_range_and_failed_step(tmp_path, monkeypatch):
    logs, client = dec_setup(tmp_path, monkeypatch)
    app.live.scan()
    runs = client.get("/api/runs").get_json()
    days = sorted({r["run_id"][:8] for r in runs["runs"]})
    first = f"{days[0][:4]}-{days[0][4:6]}-{days[0][6:]}"
    on_first = client.get(f"/api/runs?from={first}&to={first}").get_json()
    assert 0 < on_first["total"] <= runs["total"] and all(r["run_id"].startswith(days[0]) for r in on_first["runs"])
    assert client.get("/api/runs?from=1999-01-01&to=1999-01-31").get_json()["total"] == 0
    assert client.get("/api/runs?from=junk").get_json()["total"] == runs["total"]      # bad date ignored
    clutch = client.get("/api/runs?step=4 Clutch sequence").get_json()
    assert clutch["steps"][3] == "4 Clutch sequence"
    nok = client.get("/api/runs?result=NOK").get_json()["runs"]
    expected = {r["run_id"] for r in nok if "4 Clutch sequence" in (db.get(r["run_id"])["failed"] or "").split("\n")}
    assert {r["run_id"] for r in clutch["runs"]} == expected
    csv_text = client.get("/export.csv?from=1999-01-01&to=1999-01-31").get_data(as_text=True)
    assert len(csv_text.strip().splitlines()) == 1                                      # header only


def test_one_failed_poll_does_not_flip_a_bench_to_offline(tmp_path, monkeypatch):
    client = two_benches(tmp_path, monkeypatch)
    bench = app.live.benches["1"]
    folder, bench.log_dir = bench.log_dir, tmp_path / "share-hiccup"     # the share misses one poll
    bench.scan(sweep=False)
    assert bench.error and bench.is_online()                             # still Connected on the wall
    assert not bench.is_online(now=bench.last_ok + live.OFFLINE_AFTER_SECONDS + 1)   # gone for a minute: Offline
    bench.log_dir = folder
    assert client.post("/api/benches/recheck").get_json() == {"ok": True}


def test_wall_lists_benches_by_name_number():
    names = ["Bench 8", "Bench 10", "Bench 2", "bench 1", "Line B"]
    assert sorted(names, key=app.bench_order) == ["bench 1", "Bench 2", "Bench 8", "Bench 10", "Line B"]


def test_bench_opens_by_its_laptop_name(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "bench.db"))
    monkeypatch.setattr(app, "live", live.Live([
        {"id": "1", "name": "Bench 8", "log_dir": r"\\PC-10\D$\Target"}, {"id": "2", "name": "Bench 2", "log_dir": r"\\PC-1\D$\Target"}]))
    client = app.app.test_client()
    assert client.get("/api/summary?bench=pc-1").get_json()["bench"]["id"] == "2"
    assert client.get("/api/summary?bench=PC-10").get_json()["bench"]["name"] == "Bench 8"
    assert client.get("/api/summary?bench=PC-9").status_code == 404


def test_pdi_allows_a_kit_only_when_its_newest_test_is_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "bench.db"))
    client = app.app.test_client()                                  # PDI needs no sign-in

    def test_of(run_id, result):
        db.record(run_id, result, ["secret reason"], [], 7)
        db.set_qr(run_id, "KIT-1")
        return client.get("/api/pdi?kit=%20kit-1%20").get_json()

    assert test_of("20261201_080000-1", "NOK")["allowed"] is False
    retest = test_of("20261201_090000-2", "OK")                     # retest on another bench
    assert retest["allowed"] is True and set(retest) == {"kit", "allowed", "result", "bench_name", "recorded"}
    assert test_of("20261201_100000-1", "INCOMPLETE")["allowed"] is False
    assert test_of("20261201_100000-1", "NOK")["allowed"] is False
    db.set_override("20261201_100000-1", "OK", "Supervisor", "retest fine")
    assert client.get("/api/pdi?kit=KIT-1").get_json()["allowed"] is True
    for part in ("KIT", "KIT-10", "KIT-_", "%25"):                  # whole serial only, never a partial match
        assert client.get(f"/api/pdi?kit={part}").get_json() == {"kit": part.replace("%25", "%"), "allowed": False, "result": None}
    assert client.get("/api/pdi?kit=").status_code == 400
