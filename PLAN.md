# Plan: 22 December to 18 January (11:59 pm AoE)

| Dates | Goal | Done when |
|---|---|---|
| 22-26 Dec | **First layout.** Push to GitHub, fix what the flow finds | GDS and precheck are green |
| 27 Dec - 2 Jan | **The headline feature: Verilog in, protocol out.** Compile a subset of SystemVerilog testbench code (`fork`, `join_any`, `disable fork`, `@(posedge)`, `#`) to Moirai | The same `.sv` file gives the same waveform in Icarus and on the chip |
| 27 Dec - 5 Jan | **Hardware.** FPGA run at 60 MHz against real parts | UART, SPI flash and an I2C sensor work |
| 3-7 Jan | Use the spare area: receive frame buffer in SRAM, 1024-word program memory if routing allows | Ethernet receives a 1518-byte frame |
| **8 Jan** | **RTL freeze**, tagged | Layout green on the tag |
| 9-13 Jan | Protocols written after the freeze: CAN with arbitration, SWD, 1-Wire, JTAG, PS/2 | Each passes an independent model with no RTL change |
| 9-13 Jan | Proofs: FIFOs, host port, "a killed thread never drives a pin again" | Run in CI |
| 14-16 Jan | Write-up, waveforms, short video | Someone else can follow it cold |
| 17 Jan | Submit, a day early | |

## Risks

1. **Layout.** Pre-layout timing has 6 ns in hand, but the 32-pin history and schedule are wide and may congest. If so: lower the density target, then drop to 12 threads.
2. **SRAM power.** The settings are adapted from Tiny Tapeout's 256x16 example. The 512x32 macro's supply columns start on the same grid, but the flow has not confirmed it.
3. **The compiler slips.** The assembler already covers every program, so the entry stands without it.

## Test gaps to close

- Status flag at exactly the maximum lag (`ev_late` for inputs)
- Ancestry after `usurp` when the usurper has children
- Catch-up while another thread is already in stage D
- Host port at its fastest clock, with an unrelated phase
- Full FIFOs in the random tests
