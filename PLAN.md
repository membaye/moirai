# Plan: 22 December to 18 January (11:59 pm AoE)

| Dates | Goal | Done when |
|---|---|---|
| 22-26 Dec | **First layout.** Push, fix what the flow finds | GDS and precheck are green |
| 27 Dec - 2 Jan | **Verilog in, protocol out.** Compile a subset of SystemVerilog testbench code (`fork`, `join_any`, `disable fork`, `@(posedge)`, `#`) to Moirai | The same `.sv` file gives the same waveform in Icarus and on the chip |
| 27 Dec - 5 Jan | **Hardware.** FPGA run at 60 MHz against real parts | UART, SPI flash and an I2C sensor work |
| 27 Dec - 7 Jan | The last two named protocols, as firmware only: CAN with arbitration, SWD | Each passes an independent model with no RTL change |
| **8 Jan** | **RTL freeze**, tagged | Layout green on the tag |
| 9-13 Jan | Proofs: FIFO, trace pointers, "a killed thread never drives a pin again" | Run in CI |
| 9-13 Jan | Host tools: trace viewer, replay with single-stepping | A recorded session can be stepped through from the command line |
| 14-16 Jan | Write-up, waveforms, short video | Someone else can follow it cold |
| 17 Jan | Submit, a day early | |

Done on 25 December, fifth round: the third layout run came back with its report artifact, which shows where routing fails: 86 % of 7,850 violations are in the thread family matrix and the thread timers. With the same settings the second run had got to 9, so 16 threads is on the edge here. The layout is now the 12-thread build with the planner steered off Metal2; a watchdog stops hopeless runs early; the sweep starts on every push and tries 16 and 14 threads in seven ways (docs/LAYOUT.md).

Done on 25 December, fourth round: two results came back. The layout routed down to 9 violations, all on Metal2, and sat there until the six-hour limit; the cause is probably wires crossing the memories on Metal2, which is now blocked (docs/LAYOUT.md). And CI's lockstep found a real kernel bug: an instruction that forks and ends at once woke a joining parent too early. Fixing it showed that most random programs had been compared for only a few instructions, so the generator was rebuilt and a set of aimed, planted bugs added (docs/VERIFICATION.md).

Done on 23 December, third round: read the first full layout log (docs/LAYOUT.md). The run was cancelled in detailed routing, not failed, but it carried 4,582 avoidable hold buffers and 13,690 global-routing overflows. Flow settings changed, reset synchronised, thread count and FIFO depth made build options, and a `sweep` workflow added that lays the chip out twelve ways in parallel and reports on each.

Done on 22 December, second round: trace and data memory, replay, wide I/O, full-size Ethernet receive, EEPROM emulator, quad SPI, JTAG, PS/2; receive FIFOs moved into SRAM; the two faults the first layout run and the lockstep job reported.

## Risks

1. **Routing.** The 16-thread layout is on the edge: one run reached 9 violations and the next, with the same settings, 7,850. The failures are in two crossbar blocks that scale with the thread count. Plan: get the 12-thread build through the whole pipeline first, then take the largest thread count the sweep shows to route (16, else 14, else stay at 12). If 12 does not route either, the next step is restructuring those two blocks in RTL, not more flow settings.
2. **SRAM power.** The settings are adapted from Tiny Tapeout's 256x16 example, and the placement of two 512x32 macros from the PRISM entry, which uses the same pair. The flow has not confirmed either here.
3. **Timing after layout.** The flow repairs at all three corners. After the clock tree its own estimate had the slow corner at +0.12 ns at 60 MHz, and after global routing the typical corner had 5.4 ns in hand. That is too thin at the slow corner to know the answer before a routed run, and this flow version fails a build for any miss, so for now setup is enforced at the typical corner only and hold at all three. If the routed slow corner meets, enforce all three again. Report the measured slack per corner in the write-up.
4. **The compiler slips.** The assembler already covers every program, so the entry stands without it.

## Test gaps to close

From the planted-bug run (see docs/VERIFICATION.md):

- Wide I/O at widths 8 and 16, most significant bits first
- ~~`cut` and `join` in the same instruction~~ closed on 25 December: family programs and `tools/planted.py`
- Catching up (`step_ok`) while another thread is ready or already fetched
- Two survivors in pipeline control (`wrong`, `joins`) that may be equivalent; analyse or kill them
- Rerun `tools/mutate.py` on the rebuilt generator; the 28 of 40 is from before it
- The yield of the general generator: a third of its programs still end within 30 cycles
- What the chip does once it is late: a late output should still come out, one cycle on

Others:

- Ethernet transmit from data memory, so a slow host can send a frame and FIFO depth stops mattering
- Host port at its fastest clock, with an unrelated phase
- A thread reading the trace ring while it is being written
- Full host FIFOs in the random tests
