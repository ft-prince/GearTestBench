#!/bin/sh
# Builds demo video 3 from Marelli's real Dec 2026 kits (samples_dec2026/): operator view, live OK + NOK kit,
# supervisor sign-in, reason, override. Usage: sh demo/make_marelli_video.sh
# Output: demo_videos/3-Marelli-kits-operator-supervisor.mp4
set -eu
cd "$(dirname "$0")/.."
PORT=8031
BASE="http://127.0.0.1:$PORT"
LOG_DIR=/tmp/demo_marelli/SOP_Recordings
DB=/tmp/demo_marelli.db
PY=.venv/bin/python
SUP=$($PY -c "import secrets; print(secrets.token_urlsafe(8))")   # throwaway password, typed (masked) in the video

[ -d demo/node_modules/playwright-core ] || (cd demo && npm i --silent --no-audit --no-fund playwright-core@1)

# history: Marelli's good kits, except the one replayed live, with their original run ids
rm -rf /tmp/demo_marelli "$DB" && mkdir -p "$LOG_DIR"
for kit in samples_dec2026/OK/*; do
  [ "$(basename "$kit")" = 94G3370EDM1ASY0069587 ] || cp -Rp "$kit" "$LOG_DIR/"
done
t=$(date -v-1H +%Y%m%d%H%M 2>/dev/null || date -d '-1 hour' +%Y%m%d%H%M)
find "$LOG_DIR" -name '*.xls' -exec touch -t "$t" {} +    # long written: judged as finished tests

lsof -ti :$PORT | xargs kill 2>/dev/null || true
LOG_DIR="$LOG_DIR" DB_PATH="$DB" PORT=$PORT SUPERVISOR_PASSWORD="$SUP" $PY app.py > /tmp/demo_marelli_server.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
sleep 3
$PY demo/demo_server.py "$BASE" wait-scan 9

rm -f demo_videos/3-Marelli-kits-operator-supervisor.mp4
DEMO_BASE="$BASE" DEMO_LOG_DIR="$LOG_DIR" DEMO_SUP_PASSWORD="$SUP" node demo/record_demo.mjs marelli || { echo "recording failed"; exit 1; }
echo "Video in $PWD/demo_videos"
