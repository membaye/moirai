## How it works

Moirai runs up to 16 threads (12 in the layout currently in the flow; the count is a build option) that wait on edges and delays, like the event kernel of a Verilog simulator. Each thread keeps its own logical time. Inputs are read from a 16-cycle history and outputs are written to a 16-slot schedule, so pin timing does not depend on when a thread was given the processor. Threads can fork (`spin`), wait (`@pos`, `#n`) and kill (`cut`, `usurp`), which makes timeouts, START/STOP detection and clock recovery one or two instructions each.

A second memory records what happens, stamped with logical time: pin edges, what the chip drove, and what the threads decoded. It is the path for received data, a logic analyser that a thread can trigger, and data memory for the threads.

See `docs/ISA.md` and `docs/TRACE.md`.

## How to test

The host port is an SPI target (mode 0, SCK at most clk/8; write-only streams work at clk/4). First byte `{write, address[6:0]}`. Multi-byte values are sent most significant byte first.

| Address | Write | Read |
|---|---|---|
| 00 | bit 0 kill all threads, bit 1 clear flags, bit 2 arm trace, bit 3 freeze trace, bit 4 empty trace | ID, 4E |
| 01 | latency, up to 16 | flags: late, no free thread, trace full, any thread, sig[3:0] |
| 02 | open-drain mask for uio | threads 7-0 active (03: 15-8) |
| 04 | start thread: `{frame, pc[8]}`, `pc[7:0]` | |
| 05 | trace setup: pin mask (2), drive mask (2), mode {marks, FIFO, wrap}, ring start (2), records after freeze (2) | |
| 06 | trace read pointer (2) | write pointer (2), read pointer (2), {frozen, triggered, edge lost, full} |
| 07 | | largest lag seen |
| 08 | program memory: address (2), then 32-bit words | |
| 09 | memory words at the memory address | memory words at the memory address |
| 0A | memory address (2) | |
| 10-13 | host-to-thread FIFO | |
| 1C-1F | | FIFO bytes free |

Assemble `fw/uart.s`, load it at address 0, start pc 0, and write bytes to address 10. They appear on uo[0] at 115200 baud with a 60 MHz clock. Bytes received on ui[0] arrive as records: read the pointers at 06, read that many words at 09, then write the new read pointer to 06.

`uo[6]` is high when the trace memory has records to read or a flag is set.

## External hardware

Pull-ups for I2C. A line driver and comparator for 10BASE-T. A 1.5k pull-up on D- for low-speed USB.
