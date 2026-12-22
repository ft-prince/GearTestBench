"""Gear Test Monitoring server: live dashboard + JSON API over the MMARTE log folder.

Usage:  LOG_DIR="D:\\Gear Box Test Bench\\SOP_Recordings" python app.py
        then open http://127.0.0.1:8000
Env:    LOG_DIR (one bench watching this folder until benches are saved in Admin; unset: 8 default benches), DB_PATH (default bench.db),
        ADMIN_PASSWORD (required for admin from other PCs; unset = admin only on this PC), SECRET_KEY,
        SUPERVISOR_PASSWORD (supervisor login: reasons, steps, charts, register, exports, overrides),
        HOST (default 127.0.0.1; 0.0.0.0 to serve the shop-floor LAN), PORT (default 8000)
"""
import csv
import datetime
import functools
import hmac
import html
import io
import json
import logging
import os
import re
import secrets
import string
import threading
import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, redirect, request, session

import db
import settings
from bench_check import STEPS, group_runs
from live import Live
from report import CSS, section_html

STEP_NAMES = [s[0] for s in STEPS]   # "4 Clutch sequence": the names the failed-step filter accepts

LOG_DIR = os.environ.get("LOG_DIR")
SSE_HEARTBEAT_SECONDS = 15
TREND_DAYS = 14                     # default chart period
PERIODS = {0: "day", 14: "day", 30: "day", 90: "week", 180: "month", 365: "month"}   # ?days= choices (0 = this month)
MAX_LIST = 500
RUN_ID = re.compile(r"[0-9]{8}_[0-9]{6}-[0-9]{1,6}")     # "<MMARTE timestamp>-<bench id>"
MAX_STREAMS = 24        # live dashboards at once; waitress threads are sized above this

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
SUPERVISOR_PASSWORD = os.environ.get("SUPERVISOR_PASSWORD", "")
LOGIN_FAIL_DELAY_SECONDS = 1     # ponytail: slows password guessing; add lockout if the admin page is exposed wider
MAX_BROWSE_DIRS = 500

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)   # unset: admins sign in again after restart
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")
_saved = settings.load(LOG_DIR)
live = Live(_saved["benches"], _saved["values"])


# ---------- helpers ----------
def check_run_id(run_id):
    try:
        if RUN_ID.fullmatch(run_id) and recorded_at(run_id):
            return
    except ValueError:
        pass
    abort(404)


def recorded_at(run_id):
    return datetime.datetime.strptime(run_id[:15], "%Y%m%d_%H%M%S")


def recorded(run_id):
    return recorded_at(run_id).strftime("%d-%m-%Y %H:%M:%S")


def bench_name(bench_id):
    b = live.benches.get(bench_id)
    return b.name if b else f"Bench {bench_id} (removed)"


def override_of(row):
    keys = row.keys() if hasattr(row, "keys") else row
    if "override_result" not in keys or not row["override_result"]:
        return None
    return {"result": row["override_result"], "by": row["override_by"], "reason": row["override_reason"],
            "at": row["override_at"]}


def summary(row):
    run_id, override = row["run_id"], override_of(row)
    bench_id = run_id.partition("-")[2]
    return {"run_id": run_id, "bench": bench_id, "bench_name": bench_name(bench_id), "qr": row["qr"],
            "result": override["result"] if override else row["result"],
            "judged": row["result"], "override": override, "recorded": recorded(run_id),
            "recorded_iso": recorded_at(run_id).isoformat(),
            "checked_at": row["checked_at"], "files_present": row["files_present"], "files_total": len(STEPS),
            "reasons": [r for r in row["reasons"].splitlines() if r]}


def run_detail(run_id):
    """Full detail: live from the log files when present, else as stored in the DB. None if unknown."""
    d, row = live.detail(run_id), db.get(run_id)
    if d is None and row is None:
        return None
    base = summary(row or {"run_id": run_id, "qr": "", "result": "INCOMPLETE", "checked_at": None,
                           "files_present": 0, "reasons": ""})
    if d is None:   # files gone from the folder: stored judgement, no charts
        return {**base, "header": {}, "steps": [{**s, "charts_svg": []} for s in json.loads(row["steps"])]}
    override = base["override"]
    return {**base, "result": override["result"] if override else d["result"], "judged": d["result"],
            "files_present": d["files_present"], "reasons": d["reasons"], "header": d["header"], "steps": d["steps"]}


def error(message, status):
    return jsonify({"error": message}), status


def is_supervisor():
    """Explicit sign-in only (no 'local PC' shortcut): the bench PC is the operator's screen."""
    return session.get("supervisor") is True or session.get("admin") is True


def supervisor_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not is_supervisor():
            return error("Supervisor login required", 401)
        return view(*args, **kwargs)
    return wrapper


def for_viewer(run):
    """Without sign-in only the verdict is shown (Marelli, 22 Dec 2026): no reasons, steps, header or override note."""
    if run is None or is_supervisor():
        return run
    shown = ("run_id", "bench", "bench_name", "qr", "result", "recorded", "recorded_iso", "files_present", "files_total")
    return {k: run[k] for k in shown}


# ---------- pages ----------
@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/run/<run_id>")
def old_run_link(run_id):
    check_run_id(run_id)
    return redirect(f"/#/run/{run_id}")


# ---------- API ----------
def day_arg(name):
    """?from= / ?to= as YYYY-MM-DD (what <input type=date> sends) -> 'YYYYMMDD'; anything else is ignored."""
    value = request.args.get(name, "")
    return value.replace("-", "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else ""


def list_filters():
    """Date range and failed step of the register / export."""
    step = request.args.get("step", "")
    return {"since": day_arg("from"), "until": day_arg("to"), "step": step if step in STEP_NAMES else ""}


def bench_arg():
    """?bench=<id or laptop name> filter: '' = all benches; an unknown one is a 404."""
    wanted = request.args.get("bench", "")
    if not wanted or wanted in live.benches:
        return wanted
    share = f"\\\\{wanted}\\".lower()       # \\LAPTOP\... : each laptop opens its own bench by its Windows name
    for bench in live.benches.values():
        if str(bench.log_dir).lower().startswith(share):
            return bench.id
    abort(404)


@app.get("/api/summary")
def api_summary():
    bench_id = bench_arg()
    bench = live.benches.get(bench_id)
    err = bench.error if bench else live.error
    latest = db.find(limit=1, bench=bench_id)
    about = {"bench": {"id": bench.id, "name": bench.name, "online": bench.is_online(),
                       "importing": bench.importing}} if bench else {}
    if not is_supervisor():      # operator screen: this bench's verdict only
        return jsonify({**about, "error": err, "latest": for_viewer(summary(latest[0])) if latest else None})
    days = request.args.get("days", TREND_DAYS, type=int)
    days = days if days in PERIODS else TREND_DAYS
    today = datetime.date.today()
    first = today.replace(day=1) if days == 0 else today - datetime.timedelta(days=days - 1)
    by_day = db.counts_by_day(first.strftime("%Y%m%d"), bench_id)
    t = by_day.get(today.strftime("%Y%m%d"), {})
    ok, nok, inc = t.get("OK", 0), t.get("NOK", 0), t.get("INCOMPLETE", 0)
    pareto = db.nok_steps(first.strftime("%Y%m%d"), bench_id)
    return jsonify({
        **about,
        "log_dir": str(bench.log_dir) if bench else "", "last_scan": bench.last_scan if bench else live.last_scan,
        "error": err,
        "today": {"total": ok + nok + inc, "ok": ok, "nok": nok, "incomplete": inc,
                  "yield_pct": round(100 * ok / (ok + nok), 1) if ok + nok else None},
        "latest": run_detail(latest[0]["run_id"]) if latest else None,
        "nok_by_step": [{"step": name, "count": pareto.get(name, 0)} for name, *_ in STEPS],
        "days": days, "unit": PERIODS[days], "daily": trend(by_day, first, today, PERIODS[days]),
    })


def bucket_start(day, unit):
    if unit == "week":
        return day - datetime.timedelta(days=day.weekday())
    return day.replace(day=1) if unit == "month" else day


def trend(by_day, first, today, unit):
    """[{date, ok, nok}] per day / week (from Monday) / month, oldest first, empty buckets included."""
    buckets, day = {}, first
    while day <= today:
        buckets.setdefault(bucket_start(day, unit).isoformat(), {"ok": 0, "nok": 0})
        day += datetime.timedelta(days=1)
    for key, counts in by_day.items():
        start = bucket_start(datetime.datetime.strptime(key, "%Y%m%d").date(), unit).isoformat()
        if start in buckets:
            buckets[start]["ok"] += counts.get("OK", 0)
            buckets[start]["nok"] += counts.get("NOK", 0)
    return [{"date": d, **c} for d, c in buckets.items()]


@app.get("/api/runs")
@supervisor_required
def api_runs():
    limit = max(1, min(request.args.get("limit", MAX_LIST, type=int) or MAX_LIST, MAX_LIST))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)
    q, result, bench_id = request.args.get("q", ""), request.args.get("result", ""), bench_arg()
    filters = list_filters()
    rows = db.find(q, result, limit, bench_id, offset, **filters)
    return jsonify({"runs": [summary(r) for r in rows], "total": db.count(q, result, bench_id, **filters),
                    "offset": offset, "limit": limit, "steps": STEP_NAMES})


@app.get("/api/benches")
def api_benches():
    """The wall: every bench with its connection state and current / latest verdict and today's counts."""
    today = datetime.date.today().strftime("%Y%m%d")
    out = []
    for b in live.benches.values():
        latest = db.find(limit=1, bench=b.id)
        item = {"id": b.id, "name": b.name, "online": b.is_online(), "error": b.error, "last_scan": b.last_scan,
                "latest": for_viewer(summary(latest[0])) if latest else None}
        t = db.counts_by_day(today, b.id).get(today, {})
        item["today"] = {"ok": t.get("OK", 0), "nok": t.get("NOK", 0), "incomplete": t.get("INCOMPLETE", 0)}
        out.append(item)
    return jsonify({"benches": sorted(out, key=lambda b: bench_order(b["name"]))})


def bench_order(name):
    """Bench 2 before Bench 10: numbers in the name compare as numbers."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


@app.post("/api/benches/recheck")
def api_recheck():
    """Wall's "Check connections": every bench polls its folder now (harmless, so anyone may press it)."""
    live.scan_now()
    return jsonify({"ok": True})


@app.get("/api/pdi")
def api_pdi():
    """PDI scan: may this kit go ahead? Only when its newest bench test is OK. Open to everyone, verdict only."""
    kit = request.args.get("kit", "").strip()
    if not kit or len(kit) > db.MAX_QR_LEN:
        return error("Scan the kit serial number", 400)
    row = db.latest_of_kit(kit)
    if row is None:
        return jsonify({"kit": kit, "allowed": False, "result": None})
    s = summary(row)
    return jsonify({"kit": s["qr"], "allowed": s["result"] == "OK", "result": s["result"],
                    "bench_name": s["bench_name"], "recorded": s["recorded"]})


@app.get("/api/runs/<run_id>")
@supervisor_required
def api_run(run_id):
    check_run_id(run_id)
    d = run_detail(run_id)
    return jsonify(d) if d else error(f"Run {run_id} not found", 404)


@app.post("/api/runs/<run_id>/qr")
@supervisor_required
def api_set_qr(run_id):
    check_run_id(run_id)
    if db.get(run_id) is None and not live.run_files(run_id):
        return error(f"Run {run_id} not found", 404)
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("qr"), str):
        return error('Send JSON {"qr": "<code>"}', 400)
    try:
        db.set_qr(run_id, body["qr"])
    except ValueError as exc:
        return error(str(exc), 400)
    live.publish({"run_id": run_id, "result": summary(db.get(run_id))["result"]})
    return jsonify(summary(db.get(run_id)))


_streams = threading.BoundedSemaphore(MAX_STREAMS)


@app.get("/api/events")
def api_events():
    if not _streams.acquire(blocking=False):
        return error("Too many live dashboards open; this one falls back to polling", 503)

    def stream():
        try:
            last = live.version
            yield "retry: 3000\n\n"
            while True:
                events, last = live.wait(last, SSE_HEARTBEAT_SECONDS)
                if not events:
                    yield ": ping\n\n"
                for e in events:
                    yield f"event: update\ndata: {json.dumps(e)}\n\n"
        finally:                    # client gone (detected at next write) -> free the slot
            _streams.release()
    return Response(stream(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- admin ----------
def is_admin():
    if ADMIN_PASSWORD:
        return session.get("admin") is True
    return request.remote_addr in ("127.0.0.1", "::1")      # no password set: only on the bench PC itself


def admin_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            return error("Admin login required", 401)
        return view(*args, **kwargs)
    return wrapper


@app.get("/api/session")
def user_session():
    role = "admin" if session.get("admin") else "supervisor" if is_supervisor() else "operator"
    return jsonify({"role": role, "supervisor_login": bool(SUPERVISOR_PASSWORD or ADMIN_PASSWORD)})


@app.post("/api/login")
def user_login():
    """One sign-in box: the supervisor password gives supervisor rights, the admin password both."""
    body = request.get_json(silent=True) or {}
    password = body.get("password") if isinstance(body, dict) else None
    if isinstance(password, str) and password:
        if ADMIN_PASSWORD and hmac.compare_digest(password, ADMIN_PASSWORD):
            session["admin"] = True
            return user_session()
        if SUPERVISOR_PASSWORD and hmac.compare_digest(password, SUPERVISOR_PASSWORD):
            session["supervisor"] = True
            return user_session()
    time.sleep(LOGIN_FAIL_DELAY_SECONDS)
    if not (SUPERVISOR_PASSWORD or ADMIN_PASSWORD):
        return error("Supervisor login is not set up: start the server with SUPERVISOR_PASSWORD", 401)
    return error("Wrong password", 401)


@app.post("/api/logout")
def user_logout():
    session.clear()
    return user_session()


@app.post("/api/runs/<run_id>/override")
@supervisor_required
def api_override(run_id):
    check_run_id(run_id)
    row = db.get(run_id)
    if row is None or row["result"] not in ("OK", "NOK"):
        return error("Only a finished test (OK or NOK) can be overridden", 409)
    body = request.get_json(silent=True)
    fields = ("result", "by", "reason")
    if not isinstance(body, dict) or not all(isinstance(body.get(k, ""), str) for k in fields):
        return error('Send JSON {"result": "OK"|"NOK"|"", "by": "<name>", "reason": "<why>"}', 400)
    try:
        db.set_override(run_id, *(body.get(k, "") for k in fields))
    except ValueError as exc:
        return error(str(exc), 400)
    logging.getLogger("bench.override").info("run %s: judged %s, override %r by %r: %r", run_id, row["result"],
                                             body.get("result"), body.get("by"), body.get("reason"))
    after = summary(db.get(run_id))
    live.publish({"run_id": run_id, "result": after["result"]})
    return jsonify(after)


@app.get("/api/admin/session")
def admin_session():
    return jsonify({"authenticated": is_admin(), "password_required": bool(ADMIN_PASSWORD)})


@app.post("/api/admin/login")
def admin_login():
    body = request.get_json(silent=True) or {}
    password = body.get("password") if isinstance(body, dict) else None
    if not ADMIN_PASSWORD or not isinstance(password, str) or not hmac.compare_digest(password, ADMIN_PASSWORD):
        time.sleep(LOGIN_FAIL_DELAY_SECONDS)
        return error("Wrong password" if ADMIN_PASSWORD else "Admin is only available on the bench PC", 401)
    session["admin"] = True
    return jsonify({"authenticated": True})


@app.post("/api/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return jsonify({"authenticated": False})


def settings_json():
    return {"benches": [{"id": b.id, "name": b.name, "log_dir": str(b.log_dir),
                         "watch": {"online": b.is_online(), "last_scan": b.last_scan, "error": b.error,
                                   "runs_in_folder": b.runs_in_folder, "importing": b.importing}}
                 for b in live.benches.values()],
            "fields": settings.fields_json(live.values)}


@app.get("/api/admin/settings")
@admin_required
def admin_settings():
    return jsonify(settings_json())


@app.put("/api/admin/settings")
@admin_required
def admin_save_settings():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return error('Send JSON {"benches": [{"id", "name", "log_dir"}], "values": {...}}', 400)
    try:
        saved = settings.save(body.get("benches"), body.get("values"))
    except settings.SettingsError as exc:
        return jsonify({"error": str(exc), "field": exc.field}), 400
    live.configure(saved["benches"], saved["values"])
    live.publish({"run_id": "", "result": "", "type": "settings"})
    logging.getLogger("bench.admin").info("settings saved: %s", ", ".join(f"{b['name']}={b['log_dir']}" for b in saved["benches"]))
    return jsonify(settings_json())


def roots():
    if os.name == "nt":
        return [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    return ["/", str(Path.home())]


@app.get("/api/admin/browse")
@admin_required
def admin_browse():
    raw = request.args.get("path", "").strip()
    if not raw:
        return jsonify({"path": "", "parent": None, "dirs": [{"name": r, "path": r} for r in roots()],
                        "log_files": 0, "runs": 0})
    folder = Path(raw).expanduser()
    try:
        folder = folder.resolve()
        if not folder.is_dir():
            raise NotADirectoryError
        all_dirs = sorted((d for d in folder.iterdir() if d.is_dir() and not d.name.startswith(".")),
                          key=lambda d: d.name.lower())
        dirs = all_dirs[:MAX_BROWSE_DIRS]
        runs = group_runs(folder, depths=("",))   # ponytail: only this folder; kit folders are counted, not opened
    except OSError:                      # missing, not a folder, or no permission
        return error(f"Not a folder (or no access): {raw}", 400)
    return jsonify({"path": str(folder), "parent": str(folder.parent) if folder.parent != folder else "",
                    "dirs": [{"name": d.name, "path": str(d)} for d in dirs],
                    "log_files": sum(len(f) for f in runs.values()), "runs": len(runs), "kits": len(all_dirs)})


@app.post("/api/admin/scan")
@admin_required
def admin_scan():
    live.scan_now()
    return jsonify({"ok": True})


# ---------- exports ----------
@app.get("/run/<run_id>/report.html")
@supervisor_required
def download_report(run_id):
    check_run_id(run_id)
    d = run_detail(run_id)
    if d is None:
        abort(404)
    qr = html.escape(d["qr"]) or "not set"
    o = d["override"]
    override = (f"<p class='meta'><b>Result overridden to {o['result']}</b> by {html.escape(o['by'])} on "
                f"{html.escape(o['at'])} (judged {d['judged']}): {html.escape(o['reason'])}</p>") if o else ""
    why = "".join(f"<li class='nok'>{html.escape(r)}</li>" for r in d["reasons"]) if d["result"] == "NOK" else ""
    doc = (f"<!doctype html><meta charset='utf-8'><title>Bench report {run_id}</title><style>{CSS}</style>"
           f"<h1>Gear Test Monitoring &middot; bench test report</h1><p class='meta'>QR code: <b>{qr}</b> &middot; "
           f"{html.escape(d['bench_name'])} &middot; Run {run_id} &middot; Recorded {recorded(run_id)}</p>{override}{f'<h3>Why NOK</h3><ul>{why}</ul>' if why else ''}"
           f"{section_html(run_id, d['result'], d['steps'], d['header'])}")
    return Response(doc, mimetype="text/html",
                    headers={"Content-Disposition": f"attachment; filename=bench_report_{run_id}.html"})


def safe_cell(value):
    """Stop Excel treating QR text like '=cmd' as a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@app.get("/export.csv")
@supervisor_required
def export_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["run_id", "bench", "qr_code", "result", "judged_result", "override_by", "override_reason", "override_at",
                "recorded", "checked_at", "files", "reasons"] + [s[0] for s in STEPS])
    for r in db.find(request.args.get("q", ""), request.args.get("result", ""), bench=bench_arg(), **list_filters()):
        steps = {f"{s['no']} {s['name']}": {True: "OK", False: "; ".join(c["text"] for c in s["checks"]), None: "waiting"}[s["ok"]]
                 for s in json.loads(r["steps"])}
        w.writerow([safe_cell(v) for v in [r["run_id"], bench_name(r["bench"]), r["qr"], summary(r)["result"], r["result"], r["override_by"],
                                           r["override_reason"], r["override_at"], recorded(r["run_id"]), r["checked_at"],
                                           f"{r['files_present']}/{len(STEPS)}", r["reasons"]]]
                   + [safe_cell(steps.get(s[0], "")) for s in STEPS])
    # utf-8-sig so Excel opens it with the right encoding
    return Response(out.getvalue().encode("utf-8-sig"), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=bench_results.csv"})


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not SUPERVISOR_PASSWORD:
        logging.warning("SUPERVISOR_PASSWORD not set: nobody can see step details except via ADMIN_PASSWORD")
    live.start()
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    try:
        from waitress import serve     # production server on the factory PC
    except ImportError:
        logging.warning("waitress not installed; using Flask dev server")
        app.run(host=host, port=port, threaded=True)
        return
    # every open dashboard holds one thread for its live event stream
    serve(app, host=host, port=port, threads=MAX_STREAMS + 16)


if __name__ == "__main__":
    main()
