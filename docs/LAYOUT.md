# Layout: what the flow has told us so far

Nothing here is a result on silicon, and no run has produced a GDS yet. This
page records what each layout run measured, what was changed because of it, and
how to run the next experiment. The newest run is first.

## The run of 25 December (out of time, 9 violations from done)

With the settings chosen after the first run (below), the gds job routed the
chip down to nine violations and then repeated that number for thirty passes,
until GitHub's six-hour limit stopped it.

| | first run | this run |
|---|---|---|
| hold buffers | 4,582 | 2,469 |
| cells after buffering, um2 | 589,286 | 555,399 |
| of the area outside the memories | 57 % | 54 % |
| global-routing overflow | 13,690 | 26 |
| Metal3 tracks in use | 56 % | 56 % |
| wire | 4.20 m | 3.33 m |
| setup slack, typical corner, after global routing | not reported | +5.4 ns |
| hold slack, typical corner | | +0.17 ns |

The detailed router's violation count, pass by pass:

    57,711  40,622  38,522  4,872  1,532  621  376  250  216  134  90  45  28  28
    10  10  10  10  10  9  9  9  ... (9 until the end, pass 49)

The nine were all on Metal2: seven spacing violations and two shorts. The log
does not say where; the `flow-report` artifact of that run does (the router's
own report files are in it), and from now on the job's summary and log list
every remaining violation with its coordinates and nets.

Three things were learned.

1. **The design routes.** Half an hour per pass at the start, ten left after
   two and a half hours and nine after three. What is left is local, not
   congestion.
2. **Metal2 is open across the memories.** The SRAM abstract blocks Metal1 and
   Metal3 over the whole macro but, apart from the pin row, leaves Metal2 free
   over the array: at mid-height 0.1 % of its width is blocked. So both routers
   may send a signal straight across a memory on Metal2, most naturally between
   the pin pocket above the upper memory and the gap below it. Such a wire
   cannot change track on the way, because Metal3 is blocked there, and it has
   to leave through the macro's own pin row: 188 pins 0.26 um square, some
   0.51 um apart on a 0.48 um track grid, with their stubs running 8.7 um into
   the macro. Nine stubborn Metal2 violations is what that would look like.
   This is the most likely place, not a confirmed one.
3. **The flow repairs timing at all three corners, and fails a build for a
   setup miss at any of them.** Both are settings of LibreLane 3.1 for this
   PDK; the previous version checked the typical corner only. The first matters
   for reading the numbers: the repair step's "worst slack" is the slow
   corner's, and the hold buffers are set by the fast corner. With an ideal
   clock, 120 endpoints are short of the 0.2 ns hold target at the typical
   corner (the memories' inputs) but 1,615 at the fast corner, where a flop
   and a mux take a third less time. With real clock skew that became 2,341.
   So the earlier prediction of "about 120" was for the wrong corner.

What changed because of it, all in `src/config.json`:

| setting | is | why |
|---|---|---|
| `ROUTING_OBSTRUCTIONS` | Metal2 over both memories, to 2.6 um short of the pin edge | point 2. Metal4 stays open for crossing |
| `DRT_OPT_ITERS` | 24 (was 64) | a run stuck on a few violations now finishes the flow and writes its reports instead of timing out |
| `SETUP_VIOLATION_CORNERS` | typical only, for now | point 3; see below |
| `HOLD_VIOLATION_CORNERS` | all | a hold failure cannot be cured after tape-out |

**On the corner setting.** After the clock tree, the repair step had the worst
corner (slow: 1.08 V, 125 C) at +0.12 ns of setup slack at 60 MHz, by its own
estimate; the typical corner had +5.4 ns after global routing. So the slow
corner may well meet 60 MHz, but with a tenth of a nanosecond in hand before
routing, and a miss of any size would fail a four-hour build. Until a routed
run gives the real figure, setup is enforced at the typical corner, where the
demo board runs the chip, and reported at all three; hold is enforced at all
three. If the slow corner does meet, the setting goes back to all corners. The
write-up must give the measured slack per corner either way.

The report also had a blind spot, now fixed: OpenROAD's own log for the routing
step stays empty while it runs, so the summary of this run had no routing
section. It now reads the flow's console log and the router's report files.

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
   was expected to remove nearly all of the delay cells. It removed half: the
   table is for the typical corner, and the repair also runs at the fast one
   (see the run of 25 December).
3. **Setup was met with nothing to spare, at the slow corner.** After the
   clock tree 286 endpoints failed by up to 3.3 ns and repair brought the worst
   to +0.02 ns. Those figures are for the worst of the three corners the repair
   step loads, which is the slow one; this page first read them as the typical
   corner's. The logic is not deep (the same netlist with light loads has
   5.2 ns of gate delay on its longest path); the time goes into loads and
   wire.

Also seen: all 43 pins enter on the top edge between x = 30 and 191 um, above
the upper memory, so that corner has to stay free of macros.

## What changed after the first run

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
| `m2open` | control: was it the Metal2 over the memories? |
| `halo` | do the memories' pin faces need more room? |
| `adj0` | should the global router plan with every track? |
| `d52`, `d60` | spread the cells or pack them? |
| `td` | does timing-driven placement buy setup margin, and what does it cost in wire? |
| `grtfix` | does a second repair after global routing help? |
| `hold05` | what a 0.05 ns hold margin saves in buffers (at the fast corner most paths sit between 0.15 and 0.2 ns) |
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

## Checks after the changes of 25 December

Run here, on RTL and on a locally synthesised netlist, not on a layout:

- Lockstep against the model: 150,000 random programs at 16 threads and 25,000
  at 12, all equal, with the rebuilt generator (docs/VERIFICATION.md).
- Aimed planted bugs in the family logic: 17 of 17 caught.
- Protocol suite on RTL: 17 of 17. On gates (netlist from `syn/synth.sh`, zero
  delay): 17 of 17.
- Lint clean (Verilator `-Wall`, Yosys `check`) at 16 threads and at 12 with
  8-byte FIFOs.
- `flow/report.py` on the log of the 25 December run, rebuilt into a run
  directory with an empty routing log as on the runner. The violation list and
  map were tested on made-up report files, because the real ones are in the
  artifact and not in the log; their exact format is an assumption until a run
  confirms it.
