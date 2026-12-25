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

Done on 23 December, third round: read the first full layout log (docs/LAYOUT.md). The run was cancelled in detailed routing, not failed, but it carried 4,582 avoidable hold buffers and 13,690 global-routing overflows. Flow settings changed, reset synchronised, thread count and FIFO depth made build options, and a `sweep` workflow added that lays the chip out twelve ways in parallel and reports on each.

Done on 22 December, second round: trace and data memory, replay, wide I/O, full-size Ethernet receive, EEPROM emulator, quad SPI, JTAG, PS/2; receive FIFOs moved into SRAM; the two faults the first layout run and the lockstep job reported.

## Risks

1. **Routing.** This is the one that can sink the entry. After the 23 December changes the cells should fill about half of the area outside the memories, with Metal3 (the only horizontal signal layer) a little over half used. Another entry has routed at that level; this one has longer wires per cell. Run the sweep, then take the largest build that routes: 16 threads, else 12 threads (10 % smaller, every test passes), else 12 threads with 8-byte FIFOs (needs Ethernet transmit moved to data memory first).
2. **SRAM power.** The settings are adapted from Tiny Tapeout's 256x16 example, and the placement of two 512x32 macros from the PRISM entry, which uses the same pair. The flow has not confirmed either here.
3. **Timing after layout.** At the typical corner the first run met 60 MHz after the clock tree with 0.02 ns to spare; the slow corner will not make it. The logic is shallow (5 ns of gates), so the time is in loads and wire: the `td` and `grtfix` sweep variants test the two flow options that address that. Report the measured figure per corner in the write-up, whatever it is.
4. **The compiler slips.** The assembler already covers every program, so the entry stands without it.

## Test gaps to close

From the planted-bug run (see docs/VERIFICATION.md):

- Wide I/O at widths 8 and 16, most significant bits first
- `cut` and `join` in the same instruction
- Catching up (`step_ok`) while another thread is ready or already fetched
- Two survivors in pipeline control (`wrong`, `joins`) that may be equivalent; analyse or kill them
- What the chip does once it is late: a late output should still come out, one cycle on

Others:

- Ethernet transmit from data memory, so a slow host can send a frame and FIFO depth stops mattering
- Host port at its fastest clock, with an unrelated phase
- A thread reading the trace ring while it is being written
- Full host FIFOs in the random tests
