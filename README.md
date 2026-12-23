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

## Status

Only sim & synth so far

| Check | Result |
|---|---|
| Protocols at the chip's pins (`test/`) | UART full duplex, SPI controller modes 0-3, SPI target, I2C controller (stretching, NACK, hang) and target (repeated START, abort), 10BASE-T with preamble and FCS both ways, low-speed USB packets with NRZI, stuffing and CRC16 both ways, baud detection, three protocols at once, on-chip self-test |
| Gate level | the first ten of those eleven pass on the synthesized netlist, zero delay |
| Lockstep with the reference model | 48,000 random programs in the last run, 9.9 million cycles, no difference |
| Planted bugs (`tools/mutate.py 40 7`) | 29 of 40 caught by lockstep. Of the 11 missed, 7 are in branch prediction and only change speed; 4 are gaps to close |
| Area | tbd |
| Timing | tbd |

The reference model (`tools/golden.py`) is deliberately not a model of the pipeline. It is an ideal machine that runs every thread instantly. Agreement with it is the claim that scheduling is invisible.

## Known limits

- A pin reacts to a pin in about latency + 4 cycles. The SPI target is tested at 1.9 MHz, the controller at 2.5 MHz.
- 10BASE-T receive outruns the host port on frames longer than about 60 bytes. A frame buffer is planned.
- USB is at packet level. There is no enumeration or handshake logic yet.
- Threads that become ready at the same instant run in thread-number order.

## Run it

```
sim/build.sh && python3 tools/lockstep.py 6000 any-seed     # needs verilator
cd test && pip install -r requirements.txt && make          # needs iverilog
python3 tools/moasm.py fw/uart.s -l                         # listing and latency bound
syn/synth.sh                                                # needs yosys, OpenSTA and the IHP PDK
```

[Instruction set](docs/ISA.md) · [Host port](docs/info.md) · [Plan](PLAN.md)
