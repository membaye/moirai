#!/bin/sh
# Stop a layout that is not going to finish, hours before the job limit would.
# Started in the background before the flow.  Once a minute it asks flow/report.py
# whether the detailed router is converging (the thresholds and their reasons are
# in hopeless() there); if not, it stops the flow's container and leaves the
# reason in watchdog.txt for the report step.  A run that is converging is never
# touched.   usage: nohup sh flow/watchdog.sh > watchdog.log 2>&1 &
RUN=${1:-runs/wokwi}
while :; do
  sleep ${WATCH_EVERY:-60}
  why=$(python3 flow/report.py "$RUN" --hopeless 2>/dev/null)
  if [ $? -eq 3 ]; then
    echo "Stopped by flow/watchdog.sh at $(date -u +%H:%M) UTC: $why." > watchdog.txt
    cat watchdog.txt
    ids=$(docker ps -q 2>/dev/null)
    [ -n "$ids" ] && docker kill $ids
    exit 0
  fi
done
