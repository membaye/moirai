# Trace and data memory

The second SRAM (512 words of 32 bits) does three jobs. It is the path from threads to the host, it is a logic analyser whose trigger is a program, and it is data memory for threads.

## Records

Everything the chip reports is a 32-bit record in one ring:

| 31:28 kind | 27:16 | 15:0 |
|---|---|---|
| 0 pins | time | `ui[7:0]`, `uio[7:0]` as threads read them |
| 1 drive | time | two internal wires, `uo[5:0]`, the eight `uio` output enables |
| 2 epoch | upper 28 bits of time, for the records that follow | |
| 3 event | time | thread start (pc, frame), `sig` (value, pc), or freeze (thread, pc) |
| 4-7 byte | time | `push` on channel 0-3 |
| 8-11 word | time | `pushw` on channel 0-3 |
| 12-15 FIFO | time | what a thread found in host FIFO 0-3: a byte, empty, or not empty |

Time is a 40-bit count of clock cycles. A record holds its low 12 bits; an epoch record supplies the rest and is written whenever they change, and at least every 32 records.

**The time of a thread record is the thread's logical time.** A UART receiver that pushes a byte stamps it with the moment of the edge it last waited for, not with the moment the push happened to be issued. Pin records use the same clock: a pin record at time 100 is the edge a thread sees with `@pos` at `t` = 100. A drive record is stamped with the time at which a thread would see that change if the pin were wired straight back in. So a trace reads as one consistent timeline of what the bus did and what the program made of it.

The host chooses which pins and which driven signals cause records (two masks), whether FIFO observations and `sig` are recorded, and where the ring starts. Words below the start are left alone for data.

## Two ways to run the ring

- **Stream.** The host reads records as they come and moves the read pointer. This is how received data reaches the host. A full ring drops new records and sets a flag.
- **Trace.** With `wrap`, the ring overwrites its oldest record and runs for as long as you like. `freeze`, from any thread or from the host, stops it after a set number of further records. What is left is what led up to the trigger.

The trigger is a program, so it can be as specific as the fault. `fw/trig_nack.s` follows an I2C bus without touching it and freezes when an address goes unanswered; it is twelve instructions. Its test ends with these four records, all carrying the time of the ninth clock edge:

```
53585  pins   uio=11111110 ui=10011111
53616  pins   uio=11111111 ui=10011111
53616  ch1     0084
53616  freeze by thread 1 at pc 0x06a
```

`tools/tape.py` decodes a ring (`decode`, `describe`) and writes a VCD file for a waveform viewer (`to_vcd`), with the pushed bytes as buses beside the pins.

## Replay

What a Moirai program does depends on four things only: the program, the pins, when threads were started, and what they found in the host FIFOs. Scheduling is not on the list; that is the property the lockstep tests establish. The trace can record all four.

So a session recorded on the chip can be run again in the reference model, off line, and the model will do exactly what the chip did. `tools/replay.py` does this and checks it: the model must produce the same thread records with the same times, and drive the pins the same way in the same cycles. After that, the model can show what the chip cannot: every instruction executed, with its time, and every register.

```python
from replay import Session
s = Session(program_words, records, lat=12)
s.run()        # raises Mismatch if the model and the chip disagree
s.log          # (time, thread, pc, instruction) for the whole session
```

The test `record_on_chip_replay_in_model` does this for a UART session and for the I2C EEPROM, including the memory the EEPROM ends up with.

For a replay to be exact, start the trace before the threads, record every pin the program reads, and start from reset (registers are not cleared by a kill).

## Data memory

Threads see the same SRAM as 1024 halves of 16 bits, through a pointer per frame: `seek r`, `tget r`, `tput r`. The host reads and writes it as words. Uses so far:

- `fw/eeprom.s` is an I2C EEPROM whose 256 bytes live there. The host can load it beforehand and inspect it afterwards.
- `fw/eth.s` receives a frame into it, two bytes per half, so a 1518-byte frame fits and the host fetches it at its own pace.

A one-word cache sits between threads and the SRAM. A load that hits it costs nothing. One that misses, or a store or push that finds the port busy, is fetched again a cycle or two later with no logical time passing.

## Limits

- 512 words in all. A ring of 512 records holds about 20 I2C bytes with every edge, more if only one line is recorded.
- A thread can point its memory pointer into the ring. What it reads there while the trace is recording depends on the physical cycle each record was written in, so it is not repeatable the way everything else a thread sees is. Keep thread data below the ring's first word, or freeze the trace before reading it from a thread.
- One record can be written per cycle. An edge that arrives while the previous one from the same source is still waiting replaces it and sets the `edge lost` flag. This takes edges on consecutive cycles together with other traffic.
- The host port reads about 0.2 million records a second with a 7.5 MHz SCK, so a fast bus is captured in trace mode and read out afterwards.
