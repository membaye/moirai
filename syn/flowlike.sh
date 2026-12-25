#!/bin/sh
# Map the design the way the Tiny Tapeout flow does (one of its ABC recipes), then time it at one corner with
# the flow's own constraints: 20 % I/O delay, 0.25 ns uncertainty, 5 % derate.  The reset tree is left out:
# it is built during layout, and before that it is one net with 4,215 loads.
# AREA0 leaves every net unbuffered (the flow buffers after placement), so its slack here means little;
# AREA3 and DELAY4 buffer in ABC and show the logic's real depth.
# usage: syn/flowlike.sh <AREA0|AREA3|DELAY4> [typ|slow] [paths]     env: PDK, STA, NS, DEFS, OUT
cd "$(dirname "$0")/.." || exit 1
PDK=${PDK:-../ext/pdk}; STA=${STA:-../ext/OpenSTA/build/sta}; NS=${NS:-16.6}
STRAT=${1:-AREA3}; CORNER=${2:-typ}; NP=${3:-1}; OUT=${OUT:-/tmp/fl}; mkdir -p $OUT
case $CORNER in typ) C=typ_1p20V_25C;; slow) C=slow_1p08V_125C;; esac
LT=$PDK/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
L=$PDK/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_$C.lib
S=$PDK/ihp-sg13g2/libs.ref/sg13g2_sram/lib/RM_IHPSG13_1P_512x32_c2_bm_bist_$C.lib
D=$(python3 -c "print(int($NS*1000))")
R2="balance;rewrite;refactor;balance;rewrite;rewrite -z;balance;refactor -z;rewrite -z;balance"
CH2="fraig_store;balance;fraig_store;$R2;fraig_store;$R2;fraig_store;$R2;fraig_store;fraig_restore"
case $STRAT in
AREA0)  SCR="fx;mfs;strash;refactor;$R2;scleanup;$CH2;amap -m -Q 0.1 -F 20 -A 20 -C 5000;&get -n;&st;&dch;&nf;&put;stime -p";;
AREA3)  SCR="strash;dch;map -B 0.9;topo;stime -c;buffer -c;upsize -c;dnsize -c;stime -p";;
DELAY4) X="&get -n;&st;&syn2;&if -g -K 6;&synch2;&nf;&put"
        SCR="&get -n;&st;&dch;&nf;&put;$X;$X;$X;$X;$X;buffer -c -N 10;topo;stime -c;upsize -c;dnsize -c;stime -p";;
esac
N=$OUT/$STRAT.v
if [ ! -s $N ] || [ -n "$FORCE" ]; then
printf 'set_driving_cell sg13cmos5l_buf_1\nset_load 6.0 [all_outputs]\n' > $OUT/abc.constr
cat > $OUT/$STRAT.ys <<Y
read_verilog $DEFS src/project.v src/moirai_sys.v src/moirai_core.v src/moirai_tape.v src/moirai_ram.v src/moirai_host.v src/moirai_fifo.v src/sram_bb.v
synth -top tt_um_moirai -flatten
dfflibmap -liberty $LT
abc -D $D -constr $OUT/abc.constr -liberty $LT -script "+read_constr -v $OUT/abc.constr;$SCR"
opt_clean -purge
hilomap -hicell sg13cmos5l_tiehi L_HI -locell sg13cmos5l_tielo L_LO
write_verilog -noattr $N
tee -o $OUT/$STRAT.stat stat -liberty $LT
Y
yosys -q -l $OUT/$STRAT.log $OUT/$STRAT.ys 2>&1 | grep -E "ERROR" 
fi
grep -E "Chip area|Number of cells" $OUT/$STRAT.stat | tail -2
grep -E "ABC:.*Area =" $OUT/$STRAT.log | tail -1
cat > $OUT/sta.tcl <<T
read_liberty $L
read_liberty $S
read_verilog $N
link_design tt_um_moirai
create_clock -name clk -period $NS [get_ports clk]
set_clock_uncertainty 0.25 clk
set_clock_transition 0.15 clk
set io [expr $NS * 0.2]
set ins [lsearch -inline -all -not -exact [all_inputs] [get_ports clk]]
set_input_delay \$io -clock clk \$ins
set_output_delay \$io -clock clk [all_outputs]
set_load 0.006 [all_outputs]
set_driving_cell -lib_cell sg13cmos5l_buf_1 -pin X \$ins
set_timing_derate -early 0.95
set_timing_derate -late 1.05
set_false_path -to [get_pins */RESET_B]
report_checks -path_delay max -fields {fanout slew} -digits 2 -group_path_count $NP -unique_paths_to_endpoint
report_worst_slack -max
report_tns
exit
T
$STA -no_splash -exit $OUT/sta.tcl > $OUT/$STRAT.$CORNER.rpt 2>&1
grep -E "^worst slack|^tns" $OUT/$STRAT.$CORNER.rpt
