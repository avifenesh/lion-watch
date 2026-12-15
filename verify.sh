#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
case "${1:-}" in
    ""|--live) ;;
    *) echo "usage: ./verify.sh [--live]" >&2; exit 2 ;;
esac
/usr/bin/python3 -B -m unittest discover -s Tests -v
./build.sh qa
app=.build/qa/Leo.app
/usr/bin/python3 -B Tests/fixture.py > .build/sample.jsonl
"$app/Contents/MacOS/Leo" --ui-test .build/sample.jsonl .build/gallery
"$app/Contents/MacOS/Leo" --render .build/sample.jsonl .build/gallery
if [[ "${1:-}" == --live ]]; then
    /usr/bin/python3 -Bu Tests/service_smoke.py --app "$app"
    /usr/bin/python3 -Bu Tests/live_smoke.py
fi
