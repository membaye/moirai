# How Moirai is verified

The claim to check is unusual, so the method is too. The claim: **when and in what order threads are issued cannot be seen from outside.** A program's pins, its records and its memory depend on the program and its inputs, and on nothing else.

## 1. Lockstep against a machine that has no scheduling

`tools/golden.py` is the reference. It is deliberately not a model of the chip. It has no pipeline, no history buffer, no output schedule and no lag: at each instant it runs every thread whose time has come, lowest number first, until that thread moves on. It is about 250 lines.

`tools/lockstep.py` makes random programs out of every instruction, runs them on the RTL (Verilator) and on the model with the same pin stimulus, and compares:

- **the pins, every cycle**, both level and direction;
- **every instruction executed**: which thread, at which pc, at what logical time, with which flag and loop count, and a hash of every register, CRC and pointer as it stood just before. A wrong result anywhere in the datapath shows at the very next instruction;
- **every record a thread writes**, with its time stamp, in order;
- **every store to data memory** in order, and then the memory itself;
- for half of the cases, **the contents of the trace ring**: the pin edges it should have seen from the stimulus, the drive changes the model says the chip made, the thread starts and the thread records, each with its full 40-bit time.

The comparison stops where the RTL itself says it fell behind (lag reached the latency), since from there on the chip does not promise exact timing. Falling behind is itself checked: the late flag must go up when an output misses its slot or a read reaches past the history, and must not go up otherwise; no instruction may run ahead of its own time; none may be retried without end.

The simulation also checks two invariants on every cycle: the word the host port holds ready, and the word in the thread's memory cache, must equal what is in the memory behind them.

Cases start from random register, CRC and polynomial contents, and with the clock near 2^12, 2^16 and beyond, so that time stamps cross their wrap points. The host port reads memory at random moments during every case to keep the memory port contended.

A failure prints its seed; `python3 tools/lockstep.py 1 seed` reruns it.

This found real bugs in this round of work, each of which no directed test would have looked for:

| Found by | Bug |
|---|---|
| ring comparison, clock near 2^16 | a drive record stamped three cycles ahead got the previous epoch when it should have got the next |
| record order | after a retried instruction, a different thread's instruction at the same pc was accepted as the retry's refetch, and two threads swapped places |
| earlier rounds | a join that missed a child forked by the same instruction; an overrun noticed a cycle late by the test itself |

## 2. Does lockstep notice bugs? Plant some

`tools/mutate.py` changes one operator in the kernel or the trace memory (`&` to `|`, `==` to `!=`, an off-by-one), rebuilds, and runs lockstep. A planted bug that survives is a gap in the tests.

The first run of this on the present design caught 24 of 40. Most of what it missed was not bad luck but blind spots, and each one became a check: results were only visible if a program happened to export them (now every instruction is compared, with a state hash); a thread that hung looked like a thread that was late (now a retry may not go on without end, and nothing may run ahead of its time); the trace's bookkeeping was only checked loosely (now the epoch records, the freeze count and the flags are checked exactly); a missing late flag went unnoticed (now it is owed).

The latest run, `python3 tools/mutate.py 20 31 1200` and `20 32 1200`, caught **28 of 40**. The 12 that survived:

| Survivors | Kind |
|---|---|
| 5 | cannot change behaviour: three in branch prediction, one reset value that is always overwritten, one `>` for `>=` on a running maximum |
| 1 | changes only what the chip does after it has already reported being late |
| 1 | a status flag (`edge lost`) for drive records |
| 5 | real gaps: wide I/O at widths 8 and 16; `cut` and `join` in one instruction; catching up while another thread is ready; two in pipeline control that have not been analysed yet |

So of the planted bugs that matter, lockstep caught 28 of 34. The five gaps are listed in [PLAN.md](../PLAN.md).

## 3. Protocols at the pins, against independent models

`test/test.py` drives the whole chip through its pins, host port included, in cocotb. The far end of each link is a Python model written from the protocol's rules, not from the firmware: a UART, an SPI device for all four modes, an I2C master and an I2C device that stretches the clock and hangs, a Manchester line with an FCS from `zlib`, a USB bit stream with stuffing and a CRC16 written from the USB 2.0 text, a quad SPI flash.

| Test | What it shows |
|---|---|
| `uart_full_duplex`, `spi_all_modes`, `spi_target`, `i2c_target`, `i2c_controller` | the three required protocols, both roles, with aborts, repeated START, NACK, a stretched and a stuck clock |
| `ethernet_10base_t` | preamble, SFD and FCS made and checked on chip; a 1518-byte frame received into data memory |
| `usb_low_speed` | NRZI, bit stuffing, CRC16 both ways; clock recovery with the far end 1.5 % off |
| `autobaud_by_race` | four receivers race; the one with the right baud rate kills the rest |
| `three_at_once` | UART, SPI and I2C at the same time on one issue slot, no late flag |
| `self_test_on_internal_wires` | the unmodified I2C controller talks to the unmodified I2C target inside the chip |
| `eeprom_emulator` | an I2C EEPROM backed by data memory, with the host reading and writing beside it |
| `quad_spi_flash` | four-bit-wide I/O |
| `jtag_controller` | reads the IDCODE of an IEEE 1149.1 TAP model, then BYPASS |
| `ps2_host` | bytes from a device model, a parity error, and a host-to-device byte that cuts off the receiver |
| `trace_with_a_program_as_trigger` | the ring wraps, a sniffer thread freezes it on an I2C NACK, the time stamps are exact |
| `record_on_chip_replay_in_model` | see below |

Every test ends by checking that no late flag was raised.

## 4. Record on the chip, replay in the model

Lockstep shows that the model predicts the chip for random programs. `tools/replay.py` turns that around and uses it on real firmware: it takes a trace recorded by the chip (pins, thread starts, what threads found in the FIFOs), runs the model from it, and requires the model to write the same records at the same times and to drive the pins in the same cycles. The test does this for a UART session and an EEPROM session.

This is a check, and it is also a debugger: after a replay the model holds every instruction and every register of a run that happened on the chip.

## 5. The same tests on gates

The protocol tests run unchanged on the synthesized netlist with IHP's cell models and IHP's SRAM model (`make GATES=yes` in `test/`; the Tiny Tapeout flow runs this on the laid-out netlist). All 17 pass on the netlist from `syn/synth.sh`.

## 6. Static checks

- Verilator `-Wall` is clean on the whole design.
- Yosys `check` after `proc` reports no problems. (An earlier version shared loop variables between a clocked and a combinational block; the layout flow rejects that, rightly.)
- `syn/synth.sh` maps to the IHP cells and runs OpenSTA at the slow corner. This is before layout, so without wire delay.
- `tools/moasm.py -l` gives, for each program, the smallest latency at which it cannot be late when running alone. It also refuses a loop that never lets time pass.

## What is not verified

- Nothing has run on an FPGA or against real parts.
- There are no formal proofs yet. The small blocks (FIFO, trace pointers) are the candidates.
- Several threads busy at the same instant can exceed the latency. The chip reports it (late flag, largest-lag register), but nothing predicts it ahead of time for a mix of programs.
- The host port is tested at one SCK rate and phase.
