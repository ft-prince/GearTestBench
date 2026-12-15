#!/bin/sh
# Builds the two demo videos: dummy bench data -> demo server -> recorded + edited videos (captions, no audio).
# Usage: sh demo/make_videos.sh            Output: demo_videos/1-Live-bench-monitoring.mp4, 2-Admin-panel.mp4
set -eu
cd "$(dirname "$0")/.."
PORT=8030
BASE="http://127.0.0.1:$PORT"
LOG_ROOT=/tmp/demo_bench
LOG_DIR="$LOG_ROOT/SOP_Recordings"
NEW_LINE="$LOG_ROOT/New_Line"      # empty folder the admin video starts from
DB=/tmp/demo_bench.db
PY=.venv/bin/python

[ -d demo/node_modules/playwright-core ] || (cd demo && npm i --silent --no-audit --no-fund playwright-core@1)

# 1. dummy data: a week of bench tests (+ earlier today), mixed OK / NOK, one with a missing log
rm -rf "$LOG_ROOT" "$DB" && mkdir -p "$NEW_LINE"
$PY demo/make_demo_data.py "$LOG_DIR"
RUNS=$(ls "$LOG_DIR" | sed 's/.*_\([0-9]\{8\}_[0-9]\{6\}\)\.xls/\1/' | sort -u | wc -l | tr -d ' ')

# 2. demo server: judge the history, give every gearbox a QR code, then point it at the empty folder
lsof -ti :$PORT | xargs kill 2>/dev/null || true
LOG_DIR="$LOG_DIR" DB_PATH="$DB" PORT=$PORT $PY app.py > /tmp/demo_bench_server.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
sleep 3
$PY demo/demo_server.py "$BASE" wait-scan "$RUNS"
$PY demo/demo_server.py "$BASE" qr-codes
$PY demo/demo_server.py "$BASE" watch "$NEW_LINE"

rm -f demo_videos/*.mp4
# 3. admin video (switches to the real folder and changes a limit)
DEMO_BASE="$BASE" DEMO_LOG_DIR="$LOG_DIR" node demo/record_demo.mjs admin
# 4. back to Marelli's default limits, then the live video
$PY demo/demo_server.py "$BASE" watch "$LOG_DIR" --defaults
sleep 8
DEMO_BASE="$BASE" DEMO_LOG_DIR="$LOG_DIR" node demo/record_demo.mjs live
echo "Videos in $PWD/demo_videos"
