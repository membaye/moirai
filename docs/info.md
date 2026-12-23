## How it works

Moirai runs up to 16 threads that wait on edges and delays, like the event kernel of a Verilog simulator. Each thread keeps its own logical time. Inputs are read from a 16-cycle history and outputs are written to a 16-slot schedule, so pin timing does not depend on when a thread was given the processor. Threads can fork (`spin`), wait (`@pos`, `#n`) and kill (`cut`, `usurp`), which makes timeouts, START/STOP detection and clock recovery one or two instructions each.

See `docs/ISA.md`.

## How to test

The host port is an SPI target (mode 0, SCK at most clk/8; write-only streams work at clk/4). First byte `{write, address[6:0]}`.

| Address | Write | Read |
|---|---|---|
| 00 | bit 0 kill all, bit 1 clear flags | ID, 4D |
| 01 | latency, up to 16 | flags: late, no free thread, overflow, any thread, sig[3:0] |
| 02 | open-drain mask for uio | threads 7-0 active (03: 15-8) |
| 04 | start thread: `{frame, pc[8]}`, `pc[7:0]` | |
| 08 | program memory: address (2 bytes), then words | |
| 10-13 | TX FIFO | RX FIFO |
| 18-1B, 1C-1F | | RX bytes waiting, TX bytes free |

Assemble `fw/uart.s`, load it at address 0, start pc 0, and write bytes to address 10. They appear on uo[0] at 115200 baud with a 60 MHz clock.

## External hardware

Pull-ups for I2C. A line driver and comparator for 10BASE-T. A 1.5k pull-up on D- for low-speed USB.
