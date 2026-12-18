"""Visual OK/NOK report: one HTML page with a chart per step.

Usage: python report.py <log_folder> [report.html]
Open the HTML file in any browser. No extra installs (plain SVG charts).
"""
import html
import logging
import sys
import webbrowser
from pathlib import Path

import xlrd

from bench_check import STEPS, apply_rule, file_name, resolve, gear_error_segments, group_runs, judge_step, read_daq

log = logging.getLogger("bench.report")

W, H, PAD = 980, 230, 45
RIGHT = 80                 # room for limit labels
MAX_POINTS = 1500          # ponytail: min/max bucketing keeps spikes visible; raise if charts look coarse
COLORS = ["#25619a", "#FD8253", "#2a9d8f"]   # deck colours: blue actual, orange target


def pairs(times, values):
    return [(t, v) for t, v in zip(times, values) if isinstance(t, float) and isinstance(v, float)]


def downsample(points):
    if len(points) <= MAX_POINTS:
        return points
    size = len(points) / (MAX_POINTS / 2)
    out = []
    for b in range(MAX_POINTS // 2):
        chunk = points[int(b * size): int((b + 1) * size)]
        if chunk:
            lo, hi = min(chunk, key=lambda p: p[1]), max(chunk, key=lambda p: p[1])
            out.extend(sorted({lo, hi}))
    return out


def svg_chart(title, series, lo=None, hi=None, bands=()):
    """series: [(name, [(t, v)])]; lo/hi: limit lines; bands: [(t0, t1)] shaded red."""
    pts = [p for _, s in series for p in s]
    if not pts:
        return f"<p class='warn'>{html.escape(title)}: no data</p>"
    t_max = max(p[0] for p in pts) or 1
    ys = [p[1] for p in pts] + [y for y in (lo, hi) if y is not None]
    y_min, y_max = min(ys), max(ys)
    span = (y_max - y_min) or 1
    y_min, y_max = y_min - span * 0.08, y_max + span * 0.08

    def x(t):
        return PAD + (W - PAD - RIGHT) * t / t_max

    def y(v):
        return H - PAD + (v - y_min) / (y_max - y_min) * (2 * PAD - H)

    parts = [f"<svg viewBox='0 0 {W} {H}' class='chart'><text x='{W/2}' y='16' class='title'>{html.escape(title)}</text>"]
    for t0, t1 in bands:
        parts.append(f"<rect x='{x(t0):.1f}' y='{PAD/2}' width='{max(x(t1)-x(t0), 2):.1f}' height='{H-1.5*PAD}' fill='#e63946' opacity='0.25'/>")
    for i in range(5):  # y grid + labels
        v = y_min + (y_max - y_min) * i / 4
        parts.append(f"<line x1='{PAD}' x2='{W-RIGHT}' y1='{y(v):.1f}' y2='{y(v):.1f}' class='grid'/>"
                     f"<text x='{PAD-4}' y='{y(v)+4:.1f}' class='lbl' text-anchor='end'>{v:.0f}</text>")
    for i in range(6):  # x labels (seconds)
        t = t_max * i / 5
        parts.append(f"<text x='{x(t):.1f}' y='{H-PAD+16}' class='lbl' text-anchor='middle'>{t:.0f}s</text>")
    for name, value, color in (("min", lo, "#d62828"), ("max", hi, "#d62828")):
        if value is not None:
            parts.append(f"<line x1='{PAD}' x2='{W-RIGHT}' y1='{y(value):.1f}' y2='{y(value):.1f}' stroke='{color}' stroke-dasharray='6 4'/>"
                         f"<text x='{W-RIGHT+4}' y='{y(value)+4:.1f}' class='lbl' fill='{color}'>{name} {value:g}</text>")
    for k, (name, s) in enumerate(series):
        path = " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in downsample(s))
        parts.append(f"<polyline points='{path}' fill='none' stroke='{COLORS[k % 3]}' stroke-width='1.3'/>")
        parts.append(f"<text x='{PAD + 150*k}' y='{H-6}' class='lbl' fill='{COLORS[k % 3]}'>&#9632; {html.escape(name)}</text>")
    if lo is not None and hi is not None:  # mark every out-of-limit sample
        for name, s in series:
            for t, v in s:
                if not lo <= v <= hi:
                    parts.append(f"<circle cx='{x(t):.1f}' cy='{y(v):.1f}' r='3.5' fill='#e63946'/>")
    parts.append("</svg>")
    return "".join(parts)


def step_charts(daq, rules):
    times, charts = daq.get("Time", []), []
    for kind, *args in rules:
        if kind == "gear_follow":
            if "GearRefV" not in daq or "GearActV" not in daq:
                continue
            ref, act = daq["GearRefV"], daq["GearActV"]
            bands = [(times[i], times[j - 1]) for i, j in gear_error_segments(ref, act)]
            charts.append(svg_chart("Gear: target (GearRefV) vs actual (GearActV) - red bands = gear not reached",
                                    [("GearRefV target", pairs(times, ref)), ("GearActV actual", pairs(times, act))], bands=bands))
        elif args[0] in daq:
            lo = None if kind == "end_below" else args[1]
            hi = args[1] if kind == "end_below" else args[2]
            charts.append(svg_chart(f"{args[0]}", [(args[0], pairs(times, daq[args[0]]))], lo=lo, hi=hi))
    return charts


def header_info(path):
    try:
        sheet = xlrd.open_workbook(str(path)).sheet_by_name("Seq Header")
        return {str(r[0]).strip(): str(r[1]).strip() for r in (sheet.row_values(i) for i in range(sheet.nrows)) if str(r[0]).strip()}
    except Exception:
        return {}


HEADER_KEYS = ("Date", "Time", "PC name", "User", "EcuType")


def check(detail):
    """'OK  msg' / 'NOK msg' / 'log file missing' -> {'ok', 'text'}."""
    if detail.startswith("OK"):
        return {"ok": True, "text": detail[2:].strip()}
    return {"ok": False, "text": detail.removeprefix("NOK").strip()}


def judge_steps(run_id, files, final=True, limits=None, charts=True):
    """One dict per step. final=False: steps whose file has not arrived yet are pending (ok None).
    Each file is read once; charts=False (history import) skips drawing them."""
    steps = []
    for no, (name, prefix, list_no, rules) in enumerate(STEPS, 1):
        rules = resolve(rules, limits)
        path = files.get(prefix)
        step = {"no": no, "name": name.split(" ", 1)[1], "file": path.name if path else file_name(prefix, run_id),
                "present": path is not None, "sheet": f"Loop 1 DAQlist {list_no}", "ok": None, "checks": [], "charts_svg": []}
        if path is None:
            if final:
                ok, details = judge_step(None, list_no, rules)
                step.update(ok=ok, checks=[check(d) for d in details])
            steps.append(step)
            continue
        try:
            daq = read_daq(path, list_no)
        except Exception as exc:   # corrupt/locked/half-written file reads as NOK, never crashes the watcher
            step.update(ok=False, checks=[check(f"cannot read {path.name}: {exc}")])
            steps.append(step)
            continue
        results = [apply_rule(daq, r) for r in rules]
        step.update(ok=all(ok for ok, _ in results), checks=[check(f"{'OK ' if ok else 'NOK'} {msg}") for ok, msg in results])
        if charts:
            try:
                step["charts_svg"] = step_charts(daq, rules)
            except Exception:
                log.exception("charts for %s failed", path.name)
        steps.append(step)
    return steps


def reasons(steps):
    """One line per failed step: step | Excel file | sheet | what failed."""
    return [f"Step {s['no']} {s['name']} | {s['file']} | sheet {s['sheet']} | "
            + "; ".join(c["text"] for c in s["checks"] if not c["ok"])
            for s in steps if s["ok"] is False]


def run_header(files):
    return {k: v for k, v in header_info(next(iter(files.values()))).items() if k in HEADER_KEYS} if files else {}


def section_html(run_id, verdict, steps, header):
    cards = []
    for s in steps:
        state = {True: "ok", False: "nok", None: "pending"}[s["ok"]]
        items = "".join(f"<li class='{'ok' if c['ok'] else 'nok'}'>{html.escape(c['text'])}</li>" for c in s["checks"])
        cards.append(f"<div class='card {state}'><h3>{ {'ok': '&#10004;', 'nok': '&#10008;', 'pending': '&#8987;'}[state]}"
                     f" Step {s['no']} {html.escape(s['name'])} <span class='file'>{html.escape(s['file'])}"
                     f"{'' if s['present'] else ' (MISSING)'} &middot; sheet {s['sheet']}</span></h3>"
                     f"<ul>{items}</ul>{''.join(s['charts_svg'])}</div>")
    meta = " &middot; ".join(f"{k}: {html.escape(header.get(k, '?'))}" for k in HEADER_KEYS)
    return (f"<section><div class='banner {verdict.lower()}'>Run {run_id}: {verdict}</div>"
            f"<p class='meta'>{meta}</p>{''.join(cards)}</section>")


def run_section(run_id, files):
    """(all_ok, html, steps) for a finished run."""
    steps = judge_steps(run_id, files)
    all_ok = all(s["ok"] for s in steps)
    return all_ok, section_html(run_id, "OK" if all_ok else "NOK", steps, run_header(files)), steps


CSS = """body{font-family:"Open Sans","Segoe UI",Arial,sans-serif;margin:24px;background:#f5f6f8;color:#4D4F51}
.banner{font-size:34px;font-weight:700;color:#fff;padding:18px 24px;border-radius:8px}
.banner.ok{background:#1e8e4e}.banner.nok{background:#c62828}.banner.incomplete{background:#b7791f}.meta{color:#555}
.card{background:#fff;border-left:8px solid;border-radius:6px;padding:10px 18px;margin:14px 0}
.card.ok{border-color:#1e8e4e}.card.nok{border-color:#c62828}.card.pending{border-color:#b7791f}.card h3{margin:6px 0}
.file{font-weight:400;color:#777;font-size:13px}li.ok{color:#2a7d3f}li.nok{color:#d62828;font-weight:600}
.chart{width:100%;max-width:1000px;display:block}.title{font-size:13px;text-anchor:middle;font-weight:600}
.lbl{font-size:11px;fill:#555}.grid{stroke:#e3e3e3}.warn{color:#d62828}"""


def main(argv):
    if len(argv) < 2 or not Path(argv[1]).is_dir():
        sys.exit("usage: python report.py <log_folder> [report.html]")
    runs = group_runs(argv[1])
    if not runs:
        sys.exit(f"no MMARTE logs found in {argv[1]}")
    out = Path(argv[2] if len(argv) > 2 else "report.html").resolve()
    body = "".join(run_section(run_id, files)[1] for run_id, files in sorted(runs.items()))
    out.write_text(f"<!doctype html><meta charset='utf-8'><title>Bench test report</title><style>{CSS}</style>"
                   f"<h1>Gearbox bench test - OK/NOK report</h1>{body}", encoding="utf-8")
    print(f"Report written: {out}")
    webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main(sys.argv)
