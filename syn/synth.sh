#!/bin/sh
# Another build size: DEFS=-DMOIRAI_NT=12 sh syn/synth.sh
# Mapped area and pre-layout timing at the slow corner. Needs yosys, OpenSTA (STA=path) and the IHP PDK (PDK=path).
# Pre-layout means no wires: treat the slack as an upper bound.
cd "$(dirname "$0")/.." || exit 1
PDK=${PDK:-../ext/pdk}; STA=${STA:-../ext/OpenSTA/build/sta}; NS=${NS:-16.6}
L=$PDK/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
S=$PDK/ihp-sg13g2/libs.ref/sg13g2_sram/lib/RM_IHPSG13_1P_512x32_c2_bm_bist_slow_1p08V_125C.lib
printf 'set_driving_cell sg13cmos5l_buf_2\nset_load 20.0 [all_outputs]\n' > /tmp/abc.constr
cat > /tmp/syn.ys <<Y
read_verilog $DEFS src/project.v src/moirai_sys.v src/moirai_core.v src/moirai_tape.v src/moirai_ram.v src/moirai_host.v src/moirai_fifo.v src/sram_bb.v
synth -top tt_um_moirai -flatten
dfflibmap -liberty $L
abc -D $(python3 -c "print(int($NS*1000*0.55))") -constr /tmp/abc.constr -liberty $L
opt_clean -purge
write_verilog -noattr syn/netlist.v
stat -liberty $L
Y
yosys -q -l /tmp/syn.log /tmp/syn.ys 2>&1 | grep -E "ERROR"
grep -E "Chip area|dfrbp" /tmp/syn.log | tail -3
cat > /tmp/sta.tcl <<T
read_liberty $L
read_liberty $S
read_verilog syn/netlist.v
link_design tt_um_moirai
create_clock -name clk -period $NS [get_ports clk]
set_clock_uncertainty 0.25 clk
set_input_delay 4 -clock clk [all_inputs]
set_output_delay 4 -clock clk [all_outputs]
# the reset tree is built during layout; before that it is one net with 4,215 loads
set_false_path -from [get_ports rst_n]
set_false_path -to [get_pins */RESET_B]
report_checks -path_delay max -fields {fanout slew} -digits 2 -group_path_count ${N:-1}
report_worst_slack -max
report_tns
exit
T
$STA -no_splash -exit /tmp/sta.tcl
