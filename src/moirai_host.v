/* SPDX-License-Identifier: Apache-2.0
 *
 * Host port: SPI target, mode 0, SCK at most clk/8.
 * First byte {write, addr[6:0]}, then data bytes.
 *   write 00 control: bit0 kill all threads and empty FIFOs, bit1 clear flags
 *         01 latency   02 open-drain mask for uio
 *         04 start a thread: {5'b0, frame[1:0], pc[8]}, pc[7:0]
 *         08 program memory: address high, address low, then 32-bit words, MSB first
 *         10+c  TX FIFO c
 *   read  00 ID (4D)   01 flags {late, spin, overflow, any thread, sig[3:0]}
 *         02/03 thread active mask   10+c RX FIFO c
 *         18+c RX bytes waiting   1C+c TX bytes free
 */
`default_nettype none
module moirai_host (
    input  wire        clk, rst_n,
    input  wire        sck, csn, mosi,          // already synchronised
    output wire        miso,
    output reg         kill_all, clr_flags,
    output reg  [4:0]  cfg_lat,
    output reg  [7:0]  cfg_od,
    output reg         spawn_req,
    output reg  [8:0]  spawn_pc,
    output reg  [1:0]  spawn_frame,
    input  wire        spawn_ack,
    output reg         mw_req,
    output reg  [8:0]  mw_addr,
    output reg  [31:0] mw_data,
    input  wire        mw_ack,
    output reg  [3:0]  tx_push,
    output reg  [7:0]  tx_din,
    output reg  [3:0]  rx_pop,
    input  wire [31:0] rx_dout,
    input  wire [19:0] rx_level,
    input  wire [19:0] tx_level,
    input  wire [7:0]  flags,
    input  wire [15:0] active
);
  reg        sck_q;
  wire       rise = sck & ~sck_q, fall = ~sck & sck_q;
  reg  [2:0] bitn;
  reg  [6:0] sh;
  reg        have_cmd;
  reg  [7:0] cmd;
  reg  [2:0] idx;                 // bytes since command, saturating pattern 0,1,2..5
  reg  [7:0] so;
  wire [7:0] din  = {sh, mosi};
  wire       byte_done = ~csn & rise & (bitn == 3'd7);
  wire [6:0] a    = have_cmd ? cmd[6:0] : din[6:0];
  reg  [7:0] rd;
  reg  [31:0] rx_view;
  reg  [3:0]  popping;
  assign miso = so[7];

  always @* begin
    rx_view = rx_dout;
    case (a)
      7'h00: rd = 8'h4D;
      7'h01: rd = flags;
      7'h02: rd = active[7:0];
      7'h03: rd = active[15:8];
      7'h10, 7'h11, 7'h12, 7'h13: rd = rx_view[8*a[1:0] +: 8];
      7'h18, 7'h19, 7'h1A, 7'h1B: rd = {3'd0, rx_level[5*a[1:0] +: 5]};
      7'h1C, 7'h1D, 7'h1E, 7'h1F: rd = 8'd16 - {3'd0, tx_level[5*a[1:0] +: 5]};
      default: rd = 8'h00;
    endcase
  end

  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      sck_q <= 1'b0; bitn <= 3'd0; sh <= 7'd0; have_cmd <= 1'b0; cmd <= 8'd0; idx <= 3'd0; so <= 8'd0;
      kill_all <= 1'b0; clr_flags <= 1'b0; cfg_lat <= 5'd10; cfg_od <= 8'd0;
      spawn_req <= 1'b0; spawn_pc <= 9'd0; spawn_frame <= 2'd0;
      mw_req <= 1'b0; mw_addr <= 9'd0; mw_data <= 32'd0;
      tx_push <= 4'd0; tx_din <= 8'd0; rx_pop <= 4'd0; popping <= 4'd0;
    end else begin
      sck_q <= sck;
      kill_all <= 1'b0; clr_flags <= 1'b0; tx_push <= 4'd0; rx_pop <= 4'd0;
      if (spawn_ack) spawn_req <= 1'b0;
      if (mw_ack) begin mw_req <= 1'b0; mw_addr <= mw_addr + 9'd1; end
      if (csn) begin
        bitn <= 3'd0; have_cmd <= 1'b0; idx <= 3'd0; popping <= 4'd0;
      end else begin
        if (rise) begin sh <= din[6:0]; bitn <= bitn + 3'd1; end
        // The next byte to send is chosen on the falling edge that starts it.
        if (fall) so <= (bitn == 3'd0 & have_cmd & ~cmd[7]) ? rd : {so[6:0], 1'b0};
        if (byte_done) begin
          if (!have_cmd) begin
            have_cmd <= 1'b1; cmd <= din;
          end else begin
            idx <= (idx == 3'd5) ? 3'd2 : idx + 3'd1;
            if (!cmd[7]) begin
              if (cmd[6:2] == 5'h04) rx_pop <= 4'd1 << cmd[1:0];     // sent in full
            end else case (cmd[6:0])
              7'h00: begin kill_all <= din[0]; clr_flags <= din[1]; end
              7'h01: cfg_lat <= din[4:0];
              7'h02: cfg_od  <= din;
              7'h04: if (idx == 3'd0) begin spawn_frame <= din[2:1]; spawn_pc[8] <= din[0]; end
                     else begin spawn_pc[7:0] <= din; spawn_req <= 1'b1; idx <= 3'd0; end
              7'h08: case (idx)
                3'd0: mw_addr[8] <= din[0];
                3'd1: mw_addr[7:0] <= din;
                default: begin
                  mw_data <= {mw_data[23:0], din};
                  if (idx == 3'd5) mw_req <= 1'b1;
                end
              endcase
              7'h10, 7'h11, 7'h12, 7'h13: begin tx_push <= 4'd1 << cmd[1:0]; tx_din <= din; end
              default: ;
            endcase
          end
        end
      end
    end
  wire _unused = &{1'b0, popping};
endmodule
