#!/bin/sh
# Builds the lockstep simulation (needs verilator).  Run as: sh sim/build.sh
cd "$(dirname "$0")" && verilator --cc --exe --build -O3 -CFLAGS -O2 -Wno-fatal -Wno-lint --public-flat-rw \
  -DMOIRAI_BEHAV_RAM --Mdir obj --top-module sys_top -o sys_tb \
  sys_top.v ../src/moirai_sys.v ../src/moirai_core.v ../src/moirai_tape.v ../src/moirai_ram.v sys_tb.cpp
