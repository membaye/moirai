#!/bin/sh
# Run the Tiny Tapeout layout flow and say every five minutes where it is.
# The detailed router prints nothing for long stretches; this keeps the log alive
# and shows the violation count falling (or not) pass by pass.
PDK=${PDK:-ihp-sg13cmos5l}
./tt/tt_tool.py --harden --pdk "$PDK" &
pid=$!
while kill -0 $pid 2>/dev/null; do
  n=0
  while [ $n -lt ${BEAT:-300} ] && kill -0 $pid 2>/dev/null; do sleep 5; n=$((n + 5)); done
  if kill -0 $pid 2>/dev/null; then
    echo "[flow $(date -u +%H:%M)] $(python3 flow/report.py runs/wokwi --brief 2>/dev/null)"
  fi
done
wait $pid
