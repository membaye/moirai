#!/bin/sh
cd "$(dirname "$0")" && verilator --cc --exe --build -O3 -CFLAGS -O2 -Wno-fatal -Wno-lint --public-flat-rw --Mdir obj --top-module moirai_core -o core_tb ../src/moirai_core.v core_tb.cpp
