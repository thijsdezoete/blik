#!/bin/bash
# Checks what depends on the image and not on the Python code: the container starts,
# cron runs the scheduled commands, and a report PDF renders.
# Not part of the test suite. Run it after a change to Dockerfile or docker-entrypoint.sh:
#   scripts/test_image.sh
# It waits for the next 5-minute mark of the clock, so it can take 6 minutes.
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=blik-image-test
run() { docker exec "$NAME" "$@" </dev/null; }
fail() { echo "FAIL: $*" >&2; docker logs --tail 20 "$NAME" >&2 || true; exit 1; }
trap 'docker rm -f "$NAME" >/dev/null 2>&1; docker rmi "$NAME" >/dev/null 2>&1 || true' EXIT

echo "Building the image..."
docker build -q -t "$NAME" . >/dev/null
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -e SECRET_KEY=image-test-only "$NAME" >/dev/null

echo "Waiting for the app..."
up() { run python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/landing/')" 2>/dev/null; }
for _ in $(seq 60); do up && break; sleep 2; done
up || fail "the app does not answer on port 8000"

echo "Running each cron command by hand, with an empty environment as cron does..."
# Without the schedule, the log redirect and the lock: the lock files are the proof for the next step.
run crontab -l | sed -E 's/^([^ ]+ +){5}//; s/ *>>.*$//; s/flock -n [^ ]+ //' | while read -r cmd; do
  out=$(run env -i /bin/sh -c "$cmd" 2>&1) || fail "cron command failed: $cmd"$'\n'"$out"
done

echo "Waiting for crond to start the 5-minute jobs..."
for _ in $(seq 110); do run test -e /tmp/finalize_reports.lock && break; sleep 3; done
run test -e /tmp/finalize_reports.lock || fail "crond did not start finalize_reports"
run test -e /tmp/send_queued_invitations.lock || fail "crond did not start send_queued_invitations"
# flock waits here until each job has released its lock, so the log is complete.
run flock /tmp/finalize_reports.lock true
run flock /tmp/send_queued_invitations.lock true
if run grep -iE "traceback|not found|denied" /var/log/cron.log; then fail "a cron job logged an error"; fi

echo "Rendering a report PDF..."
run python manage.py export_sample_pdf /tmp/sample.pdf >/dev/null 2>&1 || fail "the PDF did not render"
run sh -c 'head -c 4 /tmp/sample.pdf | grep -q %PDF' || fail "the output is not a PDF"

echo "OK: the app starts, cron runs the scheduled commands, a PDF renders"
