#!/bin/sh
# Builds the lockstep simulation (needs verilator).  Run as: sh sim/build.sh
# Another thread count: MOIRAI_NT=12 sh sim/build.sh, then run tools/lockstep.py with the same MOIRAI_NT.
cd "$(dirname "$0")" && verilator --cc --exe --build -O3 -CFLAGS -O2 -Wno-fatal -Wno-lint --public-flat-rw \
  -DMOIRAI_BEHAV_RAM ${MOIRAI_NT:+-DMOIRAI_NT=$MOIRAI_NT} --Mdir obj --top-module sys_top -o sys_tb \
  sys_top.v ../src/moirai_sys.v ../src/moirai_core.v ../src/moirai_tape.v ../src/moirai_ram.v sys_tb.cpp
