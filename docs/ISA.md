# Instruction set

32-bit instructions, 512 words. `tools/moasm.py` assembles; `src/moirai_core.v` and `tools/golden.py` are the two independent definitions.

Every instruction has an **effect**, which happens at the thread's logical time `t`, and an **advance**, which moves `t`.

| 31:28 | 27:25 | 24:18 | 17:0 |
|---|---|---|---|
| op | advance mode | advance argument | operands |

## Advance

| Syntax | Meaning |
|---|---|
| (none) | stay at the same instant |
| `#n` | `t += n`, 0 to 127 |
| `#rN` `#rN/2` `#rN/4` `#rN*1.5` | `t +=` register |
| `@pos p` `@neg p` `@any p` | `t` = time of the next edge strictly after `t` |
| `@hi p` `@lo p` | `t` = first time at or after `t` with that level |
| `end` | thread finishes |
| `join` | wait until every descendant has finished |

## Instructions

| | |
|---|---|
| `pin a=v, b=v` | drive one or two pins: `0`, `1`, `z` |
| `out p, r, flags` | shift a bit out of `r` to `p` |
| `in p, r, flags` | shift a bit from `p` into `r`; flag T = the bit |
| `outc p, flags` / `inc p, flags` | send the next CRC bit / compare it (T is set on mismatch) |
| `outs p, flags` | send the complement of the last bit (a stuff bit) |
| `outw p, r, w [msb] [hold]` | shift `w` = 2, 4, 8 or 16 bits out of `r` to pins `p` .. `p+w-1` |
| `inw p, r, w [msb] [hold]` | shift `w` bits from those pins into `r` |
| `relw p, w` | release `w` pins |
| `spin label [, frame]` | fork a thread at the same instant |
| `cut [label]` | kill all my descendants |
| `usurp [label]` | kill my parent and its other descendants, and take its place |
| `pop r, ch [, try]` | take a byte from host FIFO `ch`; waits unless `try` |
| `push r, ch [, hi]` / `pushw r, ch` | send a byte / a 16-bit word to the host, stamped with `t` |
| `seek r` / `tget r` / `tput r` | data memory: set the pointer / load and step / store and step |
| `sig n` | raise host flags; with marks on, also a trace record with the pc |
| `freeze` / `arm` | stop the trace (after the configured number of further records) / start it again |
| `setn n` | loop counter for `loop0`, `loop1`, `loop3` (repeat from 0, 1 or 3 instructions back) |
| `ldi r, imm16` | load; cannot advance time |
| `mov add sub and or xor shl shr since swap crchi crclo` | ALU; `since r, x` gives `t - x` |
| `teq tlt tbit par` | set T: equal, less than, bit test, parity of AND |
| `jmp jz jnz jb0 jneg djnz jhi jlo jt jnt jrun jnrun jempty jlast call jr` | branches; `jrun 6h` = the last six bits were all ones |
| `crc0 crc1 polyh polyl line pinx frame sett` | per-frame state |

Bit flags for `out` and `in`: `msb` (else LSB first), `inv`, `hold` (do not shift), `pair` (also drive the complement on pin^1; for `in`, T = both lines equal), `nrzi`, `crc`, `run` (feed the run-length monitor).

Wide I/O puts bit `d` of the group on pin `p + d`. With `msb` the group comes from the top of the register and the register shifts left; without it, from the bottom, shifting right. A width of 16 copies and does not shift.

## State

- 16 threads: pc, time, loop counter, T, frame, ancestry. The count is a build option (9 to 16); the layout currently in the flow has 12, see LAYOUT.md.
- 4 frames, each with registers `r0`-`r7`, CRC, polynomial, run monitor, line level, a pin remap (`pinx`, XORed onto pin numbers) and a data memory pointer. `g0`-`g7` are frame 0's registers. FIFO channel numbers are XORed with the frame, so the same program can run in several frames.
- Data memory: 1024 halves of 16 bits, in the same SRAM as the trace (see [TRACE.md](TRACE.md)). The host reads and writes it too, so it is also the way to hand a thread a table or a frame, or to take one back.
- CRC polynomials are left-aligned; the lowest set bit marks the width.
- Pins 0-7 `uio`, 8-15 `ui` when read and `uo` when driven, 16-19 and 20-23 the two ends of four internal wires (wired-AND).

## Order and latency

Ready threads run in order of (time, thread number), each until it moves time. Output reaches the pin `LAT` cycles after its logical time (host register 1, maximum 16). An instruction runs at lag 3 or more. If the lag reaches `LAT`, or an input is asked for that is older than the 16-cycle history, the late flag is set.

`moasm.py -l` prints the smallest `LAT` for a program running alone. It assumes the thread starts each instant on time; with several busy threads, allow for the sum of what can coincide. Host register 7 gives the largest lag seen since the flags were last cleared, so the margin can be measured.

A `tget`, `tput` or `push` that finds the memory port busy is simply fetched again a cycle or two later. No logical time passes and no other thread can run in between, so this shows only as lag.

## Encoding

| op | | operands, bits 17:0 |
|---|---|---|
| 0 | `pin` | loop[17:16], second {value[13:12], pin[11:7]}, first {value[6:5], pin[4:0]}; value 3 = none |
| 1, 2 | `out`, `in` | loop, pin[15:11], reg[10:7], msb, inv, hold, pair, nrzi, crc, run [6:0] |
| 3 | branches | condition[17:14], reg[12:9] or pin[13:9], target[8:0] |
| 4 | ALU | function[17:14], reg[13:10], immediate flag[9], immediate[8:0] or reg[3:0] |
| 5 | `ldi` | reg in bits 27:24, immediate[15:0] |
| 6 | `spin` | frame[15:14], use frame[13], target[8:0] |
| 7 | `cut`, `usurp` | usurp[16], jump[9], target[8:0] |
| 8 | `pop`, `push` | push[17], hi[16], reg[15:12], channel[11:10], word[9], try[8] |
| 9 | `setn` | from reg[5], reg[13:10] or count[4:0] |
| 10 | per-frame state | function[17:14], reg[13:10], argument[4:0] |
| 11-13 | `outc`, `inc`, `outs` | as `out` |
| 14 | wide I/O | loop, pin[15:11], reg[10:7], msb[6], in[5], hold[4], width[3:2], release[1] |
| 15 | `nop` and others | function[17:14]: 0 nop, 1 sig, 2 seek, 3 tget, 4 tput, 5 freeze/arm; reg[13:10]; argument[3:0] |
