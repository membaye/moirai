# Moirai

**A discrete-event kernel in silicon.** An entry for the Jane Street protocol emulator ASIC competition (Tiny Tapeout, IHP CMOS5L, 8x4 tiles).

Hardware folks emulate protocols every day, in testbenches. They fork a thread, wait for an edge, wait some time, race a timeout against a response, and kill the loser. Moirai is a chip whose instruction set is exactly that. It is named after the three Fates, who by myth spin, measure, and cut the threads of life.

```
idle:   nop              @neg CS      // SPI target, mode 0: the whole program
        spin shift                    // start shifting beside me
        nop              @pos CS
        cut                           // CS rose: whatever the shifter was doing, it is over
        pin  MISO=z
        jmp  idle
shift:  pop  r0, 0, try
        setn 8
        out  MISO, r0, msb   @pos SCK
        in   MOSI, r1, msb   @neg SCK   loop1
        push r1, 0
        jmp  shift
```

## The idea

Most programmable I/O engines get exact timing by giving every thread its own hardware or its own fixed slot. Moirai's 16 threads share one issue slot and still have exact timing, because time is part of the program, not a side effect of running it.

- Each thread has its own logical time; `@neg p` sets it to the moment of the edge. `#n` adds to it. Nothing else changes it.
- The past is addressable, inputs go into a 16-cycle history. A thread that runs a little late still reads each pin as it was at its logical time, and still finds an edge that has already gone by.
- The future is writable, Outputs go into a 16-slot schedule and appear a fixed latency after their logical time.

So while a thread stays within the latency, when it was issued cannot be seen at the pins. If it ever falls behind, a flag says so.

## What "races" do for the system

| Problem | Usual answer | Here |
|---|---|---|
| I2C START and STOP in mid-byte | checks inside the bit loop | a watcher thread kills the byte thread |
| Timeout on a stretched clock | a counter in every wait | a parent that waits, and a child that `usurp`s it on success |
| USB clock recovery | a digital PLL | every edge kills the sampler and starts a new one |
| Unknown baud rate | measure, divide | four receivers with four beliefs; framing errors kill the wrong ones |

## It remembers

A second memory writes down what happens: pin edges, what the chip drove, and what the threads made of it, all on one clock. A record that a thread writes carries the thread's logical time, so a decoded byte is stamped with the edge it came from, not with the moment the program got round to reporting it.

```
53585  pins   uio=11111110 ui=10011111
53616  pins   uio=11111111 ui=10011111      <- ninth clock, SDA high: nobody answered
53616  ch1     0084                         <- the sniffer thread's reading of the address
53616  freeze by thread 1 at pc 0x06a       <- and its decision to stop the trace
```

- **A trigger is a program.** The trace runs as a ring until a thread says `freeze`. The twelve-instruction sniffer in `fw/trig_nack.s` follows an I2C bus and stops the trace when an address goes unanswered. What led up to it is still there.
- **A run on the chip can be replayed in the model.** Scheduling cannot be seen, so the program, the pins, the thread starts and the FIFO contents fix everything. The trace records those, and `tools/replay.py` reruns the session off line, checks that the model does exactly what the chip did, and then shows every instruction and register of it.
- **Threads have memory.** The same SRAM is 2 KB of data for threads, which the host can read and write too. That is what turns an I2C target into an I2C EEPROM (`fw/eeprom.s`) and lets Ethernet take a full-size frame.

More in [docs/TRACE.md](docs/TRACE.md).

## One chip, these programs

| Program | Words | |
|---|---|---|
| `uart.s` | 19 | full duplex |
| `spi.s`, `spi_target.s` | 16, 13 | all four modes; a target that CS can cut off at any bit |
| `i2c.s`, `i2c_target.s` | 61, 39 | clock stretching with a timeout; repeated START, abort in mid-byte |
| `eeprom.s` | 51 | a 24C02-style EEPROM, contents in data memory |
| `eth.s` | 88 | 10BASE-T: Manchester, preamble, FCS made and checked, 1518-byte frames |
| `usb_ls.s` | 94 | low-speed USB packets: NRZI, bit stuffing, CRC16, clock recovery |
| `qspi.s` | 32 | quad SPI flash read, four data lines |
| `jtag.s` | 14 | JTAG controller: any TMS/TDI sequence, TDO back |
| `ps2.s` | 41 | PS/2 host, both directions, parity checked |
| `autobaud.s` | 34 | finds the baud rate by racing four receivers |
| `trig_nack.s` | 12 | a trace trigger |

Together they are 514 words, two more than the 512 the program memory holds, so all but any one of them are resident at once.

## Status

Only sim & synth so far

| Check | Result |
|---|---|
| Protocols at the chip's pins (`test/`) | 17 tests, all passing: the programs above against independent models, three protocols at once, on-chip self-test, trace trigger, record and replay |
| Gate level | all 17 pass on the synthesized netlist, zero delay |
| Lockstep with the reference model | 150,000 random programs in the last run, six seeds: 6.9 million instructions compared one by one, 83 million cycles of pins, 6.1 million trace records, no difference. A CI run on 25 December did find a difference, a real bug in how an ending thread wakes a joining parent; it is fixed and the test was rebuilt around what it had missed ([docs/VERIFICATION.md](docs/VERIFICATION.md)) |
| Planted bugs, random (`tools/mutate.py`) | 28 of 40 caught by lockstep on 22 December. Of the 12 missed, 5 cannot change behaviour, 2 touch only a status flag or what happens after a late flag, 5 were gaps. Not rerun since the test was rebuilt |
| Planted bugs, aimed at fork, cut, join and end (`tools/planted.py`) | 17 of 17 caught, each within 400 random programs |
| Cells | 4,217 flip-flops and two 512x32 SRAMs. 453,330 um2 as the layout flow mapped it for area in its first run; 499,338 um2 mapped for speed by `syn/synth.sh` |
| Timing before layout | +6.1 ns at 60 MHz, slow corner, mapped for speed, no wires |
| Layout | No GDS yet, after three full runs. The second routed the 16-thread chip down to 9 violations; the third, with almost the same settings, stopped at 7,850, nearly all in two blocks: the matrix that records which thread descends from which, and the per-thread timers. So 16 threads is on the edge of what routes in this tile, and the layout now being pushed through the flow is the **12-thread build**, while a sweep keeps trying 16 and 14 in parallel. [docs/LAYOUT.md](docs/LAYOUT.md) has the measurements |

The reference model (`tools/golden.py`) is deliberately not a model of the pipeline. It is an ideal machine that runs every thread instantly. Agreement with it is the claim that scheduling is invisible. [docs/VERIFICATION.md](docs/VERIFICATION.md) has the method and what it found.

**On area.** The two SRAMs take 13 % of the tile. At 16 threads the cells fill 44 % of what is left after synthesis and 54 % once the layout flow has added its buffers. That sounds like room, and on average it is: signals have three routing layers, one of them horizontal, and that one is a little over half used. What does not fit is local. Two blocks, the thread family matrix and the thread timers, are crossbars that need far more wire per cell than the rest, and they grow with the number of threads (the matrix with its square). So the thread count is a build option: 12 threads are 10 % smaller overall, 44 % smaller in the matrix, and pass every test.

## Known limits

- A pin reacts to a pin in about latency + 4 cycles. The SPI target is tested at 1.9 MHz, the controller at 2.5 MHz.
- USB is at packet level. There is no enumeration or handshake logic yet.
- Threads that become ready at the same instant run in thread-number order.
- The trace memory is 512 records. A fast bus is captured as a ring and read out afterwards.

## Run it

```
sh sim/build.sh && python3 tools/lockstep.py 6000 any-seed  # needs verilator
cd test && pip install -r requirements.txt && make          # needs iverilog
python3 tools/moasm.py fw/uart.s -l                         # listing and latency bound
sh syn/synth.sh                                             # needs yosys, OpenSTA and the IHP PDK
```

[Instruction set](docs/ISA.md) · [Trace and data memory](docs/TRACE.md) · [Verification](docs/VERIFICATION.md) · [Host port](docs/info.md) · [Plan](PLAN.md)
