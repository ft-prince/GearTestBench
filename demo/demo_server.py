"""Prepares the demo server between recordings through its own API (no direct DB access).

Usage: python demo/demo_server.py <base_url> wait-scan <expected_runs>
       python demo/demo_server.py <base_url> qr-codes
       python demo/demo_server.py <base_url> watch <folder> [--defaults]
"""
import json
import sys
import time
import urllib.request

sys.path.insert(0, __file__.rsplit("/demo/", 1)[0])
from settings import DEFAULTS  # noqa: E402

QR_PREFIX = "MAR-GB-26-"
QR_START = 301
SCAN_TIMEOUT_SECONDS = 120


def call(base, path, body=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def wait_scan(base, expected):
    deadline = time.time() + SCAN_TIMEOUT_SECONDS
    while time.time() < deadline:
        runs = call(base, "/api/runs")["runs"]
        if len([r for r in runs if r["result"] in ("OK", "NOK")]) >= expected:
            print(f"{len(runs)} tests judged")
            return
        time.sleep(1)
    sys.exit(f"timed out waiting for {expected} judged tests")


def qr_codes(base):
    runs = sorted(call(base, "/api/runs")["runs"], key=lambda r: r["run_id"])
    for i, run in enumerate(runs):
        call(base, f"/api/runs/{run['run_id']}/qr", {"qr": f"{QR_PREFIX}{QR_START + i:04d}"})
    print(f"QR codes set on {len(runs)} tests")


def watch(base, folder, defaults):
    current = {f["key"]: f["value"] for f in call(base, "/api/admin/settings")["fields"]}
    values = {**current, **({k: DEFAULTS[k] for k in current if k in DEFAULTS and k != "missing_after_minutes"}
                            if defaults else {})}
    print("watching", call(base, "/api/admin/settings", {"log_dir": folder, "values": values}, "PUT")["log_dir"])


if __name__ == "__main__":
    base, cmd, *rest = sys.argv[1:]
    if cmd == "wait-scan":
        wait_scan(base, int(rest[0]))
    elif cmd == "qr-codes":
        qr_codes(base)
    elif cmd == "watch":
        watch(base, rest[0], "--defaults" in rest)
    else:
        sys.exit(__doc__)
