# Layout: what the flow has told us so far

Nothing here is a result on silicon, and no run has produced a GDS yet. This
page records what each layout run measured, what was changed because of it, and
how to run the next experiment.

## The run of 23 December (cancelled)

The gds job passed lint, synthesis, floorplan, placement, clock tree, timing
repair and global routing, then entered detailed routing and was cancelled 50
seconds into the router's first pass. It had not failed. That pass prints
nothing until it ends, which on a design this size takes tens of minutes; the
warnings above it (`DRT-0349`, `PSM-0038`) are printed by every IHP SRAM build.

It would very probably not have routed, though. What the log shows:

| | cells | area, um2 | of the area outside the memories |
|---|---|---|---|
| after synthesis (`AREA 0`) | 28,479 | 453,330 | 44 % |
| + buffers for slew, load, fanout | 33,856 | 492,646 | 48 % |
| + clock tree | 34,648 | 514,148 | 50 % |
| + **4,582 hold buffers** | 39,250 | 589,286 | **57 %** |

Global routing, with the default 30 % of tracks held back:

| layer | direction | used, of what was offered | used, of all tracks | overflow |
|---|---|---|---|---|
| Metal2 | vertical | 80 % | 53 % | 1,016 |
| Metal3 | horizontal | **86 %** | 56 % | **12,120** |
| Metal4 | vertical | 42 % | 28 % | 554 |

Three things follow.

1. **Metal3 is the limit.** Signals may use Metal2 to Metal4, and Metal3 is the
   only horizontal layer among them on a die 2.4 times wider than it is tall.
2. **The hold buffers were avoidable.** With 0.25 ns of clock uncertainty and a
   0.1 ns margin, the hold check asks for 0.35 ns on every path. A flop feeding
   a mux feeding a flop takes 0.25 to 0.35 ns at the typical corner, so 4,062 of
   4,215 flops were given a delay cell: 75,000 um2, an eighth of all cells.
   Timed here with OpenSTA on the same netlist (ideal clock, typical corner,
   same 5 % derate), the number of endpoints below each threshold is:

   | required | 0.10 | 0.15 | 0.20 | 0.25 | 0.30 | 0.35 |
   |---|---|---|---|---|---|---|
   | endpoints short | 120 | 120 | 120 | 439 | 1,728 | 3,350 |

   The 120 are the memories' own inputs, which need about 0.5 ns. So 0.1 ns of
   uncertainty with the hold margins left at 0.1 / 0.05 keeps 0.2 ns in hand and
   removes nearly all of the delay cells. Clock skew will add some back.
3. **Setup is met at the typical corner, with nothing to spare.** After the
   clock tree 286 endpoints failed by up to 3.3 ns; repair brought the worst to
   +0.02 ns against a 0.05 ns target. The logic is not deep (the same netlist
   with light loads has 5.2 ns of gate delay on its longest path); the time goes
   into loads and wire. The slow-corner library is about 1.6 times slower, so
   that corner cannot be expected to make 60 MHz; the write-up should give the
   measured figure per corner once a run finishes.

Also seen: all 43 pins enter on the top edge between x = 30 and 191 um, above
the upper memory, so that corner has to stay free of macros.

## What changed

`src/config.json`:

| setting | was | is | why |
|---|---|---|---|
| `CLOCK_UNCERTAINTY_CONSTRAINT` | 0.25 | 0.1 | point 2 |
| `GRT_ADJUSTMENT` | 0.3 | 0.1 | overflow the detailed router cannot undo; see below |
| `GRT_OVERFLOW_ITERS` | 50 | 100 | let the global router try longer |
| `PL_TARGET_DENSITY_PCT` | 60 | 56 | with fewer buffers the cells fill half the free area; spread them over it |
| `DRT_SAVE_DRC_REPORT_ITERS` | off | 1 | violation list after every pass |
| `RUN_IRDROP_REPORT` | on | off | a report step that can stop the flow on the SRAM grid warning |

Two of these values come from another public entry on the same process and
tile, Brian Teh's `proc_emu`, whose config file documents some forty layout
runs: lowering the clock uncertainty cut their hold buffers from 2,297 to 243,
and they found that global-routing overflow turns into permanent violations
where guides cross a memory, which lower `GRT_ADJUSTMENT` avoids. Their design
routed with about 506,000 um2 of cells and 59 % of all Metal3 tracks in use.
After the change above this design should sit near 518,000 um2 and a little
under that Metal3 figure, with longer wires per cell. That is inside what has
been shown to route here, not comfortably inside.

RTL:

- **Reset synchroniser** in `src/project.v`. Reset still takes hold at once but
  is released on a clock edge, so all 4,215 flops leave reset in the same cycle.
  Before, the pad drove them directly.
- **Thread count and FIFO depth are build options** (`MOIRAI_NT`, 9 to 16, and
  `MOIRAI_FIFO_AW`), so a layout run can trade them for area without editing
  the source. The thread-pick tree now deals thread ids to its leaves so that
  "lowest id first" holds for any count. Defaults are unchanged: 16 and 16.

Mapped area by build option (this machine, area recipe, before buffers):

| build | um2 | change |
|---|---|---|
| 16 threads, 16-slot schedule | 450,272 | |
| 12 threads | 405,152 | -10.0 % |
| 8-slot schedule (not offered as an option: it halves the latency budget) | 420,501 | -6.6 % |

A thread costs about 11,300 um2: 64 flops, its timer and pin-wait logic, a leaf
of the pick tree and a row and column of the family matrix.

## The sweep

`Actions -> sweep -> Run workflow` lays the chip out once per entry of
`flow/variants.json`, in parallel, with the same commands the gds action runs.
Every job writes a summary (the tables above, the router's violation count pass
by pass, a map of where the violations are, timing) whether it finishes, fails
or runs out of time, and keeps the run's logs as an artifact named
`sweep-<variant>`.

| variant | question it answers |
|---|---|
| `base` | does the checked-in configuration route? |
| `old` | would the cancelled run have routed? |
| `adj0`, `adj30` | how much reserve should the global router keep? |
| `d52`, `d60` | spread the cells or pack them? |
| `td` | does timing-driven placement buy setup margin, and what does it cost in wire? |
| `grtfix` | does a second repair after global routing help the slow corner? |
| `halo` | do the memories' pin faces need more room? |
| `nt12` | what 12 threads buy |
| `fifo8`, `lean` | what 8-byte FIFOs buy, alone and with 12 threads |

`fifo8` and `lean` are layout questions only for now: at 8 bytes the Ethernet
transmit test underruns, because a host on SPI cannot refill faster than
10 Mbit/s drains. Taking either would mean sending frames from data memory
instead, which is the better design for a slow host anyway.

To read a result: zero overflow in global routing, then a violation count that
falls by a large factor in the first three or four passes, is a run that will
finish. A count that stalls in the thousands will not.

The same report runs at the end of the gds job (`flow-report` artifact and the
job summary), including when the job is cancelled.

By hand, on any LibreLane run directory:

    python3 flow/report.py runs/wokwi

## Checks after these changes

Run here, on RTL and on a locally synthesised netlist, not on a layout:

- Lockstep against the model: 100,000 random programs at 16 threads and 40,000
  at 12, all equal, once a false alarm in the comparison itself was removed
  (docs/VERIFICATION.md, section 1). With the leaf order left naive, the 12-thread build fails
  within the first dozen programs, so the test does see what the change fixes.
- Protocol suite on RTL: 17 of 17 at 16 threads; 17 of 17 at 12 threads. With
  8-byte FIFOs, 16 of 17: Ethernet transmit underruns.
- Protocol suite on gates (netlist from `syn/synth.sh`, zero delay, 16 threads): 17 of 17.
- Lint clean (Verilator `-Wall`, Yosys `check`) at 16/16, 12/8, 9 and 13 threads.
