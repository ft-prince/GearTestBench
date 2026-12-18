#!/bin/sh
# Builds demo video 4: the 8-bench wall, a live test arriving, bench graphs, register filters, admin.
# Data: this month's tests on 7 bench folders from Marelli's real kits (Bench 8 offline). Clutch max is set to 1085
# for the demo so the two kits whose clutch peaks at 1089/1091 fail step 4, as at Marelli.
# Usage: sh demo/make_wall_video.sh      Output: demo_videos/4-All-benches-wall-tour.mp4
set -eu
cd "$(dirname "$0")/.."
PORT=8032
BASE="http://127.0.0.1:$PORT"
ROOT=/tmp/demo_wall
DB=/tmp/demo_wall.db
PY=.venv/bin/python

[ -d demo/node_modules/playwright-core ] || (cd demo && npm i --silent --no-audit --no-fund playwright-core@1)

rm -rf "$ROOT" "$DB"
RUNS=$($PY demo/make_wall_data.py "$ROOT")

lsof -ti :$PORT | xargs kill 2>/dev/null || true
DB_PATH="$DB" PORT=$PORT ADMIN_PASSWORD= SUPERVISOR_PASSWORD= $PY app.py > /tmp/demo_wall_server.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
sleep 3
$PY - "$BASE" "$ROOT" <<'PY'
import json, sys, urllib.request
base, root = sys.argv[1:]
def call(path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None,
                                 method="PUT" if body else "GET", headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))
values = {f["key"]: f["value"] for f in call("/api/admin/settings")["fields"]}
benches = [{"id": str(n), "name": f"Bench {n}", "log_dir": f"{root}/Bench{n}/Target"} for n in range(1, 9)]
call("/api/admin/settings", {"benches": benches, "values": {**values, "clutch_max": 1085}})
PY
# wait until the whole month is imported
until [ "$(curl -s "$BASE/api/runs?limit=1" | $PY -c 'import json,sys; print(json.load(sys.stdin)["total"])')" -ge "$RUNS" ]; do sleep 5; done
echo "$RUNS tests imported"

rm -f demo_videos/4-All-benches-wall-tour.mp4
DEMO_BASE="$BASE" DEMO_WALL_ROOT="$ROOT" node demo/record_demo.mjs wall
echo "Video in $PWD/demo_videos"
