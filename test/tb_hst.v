`default_nettype none
`timescale 1ns / 1ps

/* Standalone testbench for `golem_hst` (spec/hst.md, `HST-*`), issue #181. `golem_hst` is not
   yet instantiated by `tt_um_rechefe_golem` (issue #247 wires the chip), so this wrapper
   instantiates it by module name. Its inputs are the *synchronised* `csn`/`sck`/`mosi`
   (hst.md, Interface, first Note), so every cycle count here is at the block's ports. */
module tb_hst ();

  reg clock;
  reg clear;
  reg csn, sck, mosi;
  reg [7:0] irq_flags;
  reg parked_s0, parked_s1, parked_s2, parked_s3;
  reg stalled_s0, stalled_s1, stalled_s2, stalled_s3;
  reg [3:0] stall_cause_s0, stall_cause_s1, stall_cause_s2, stall_cause_s3;
  reg [3:0] tx_level_s0, tx_level_s1, tx_level_s2, tx_level_s3;
  reg [3:0] rx_level_s0, rx_level_s1, rx_level_s2, rx_level_s3;
  reg [3:0] fifo_err_s0, fifo_err_s1, fifo_err_s2, fifo_err_s3;
  reg [31:0] host_rx_data_s0, host_rx_data_s1, host_rx_data_s2, host_rx_data_s3;

  wire miso, attn;
  wire [3:0] run, srst;
  wire [6:0] cfg_addr;
  wire [7:0] cfg_wdata;
  wire cfg_we;
  wire [7:0] irq_host_clr;
  wire [3:0] fifo_err_clr_s0, fifo_err_clr_s1, fifo_err_clr_s2, fifo_err_clr_s3;
  wire [31:0] host_tx_data;
  wire host_tx_push_s0, host_tx_push_s1, host_tx_push_s2, host_tx_push_s3;
  wire host_rx_pop_s0, host_rx_pop_s1, host_rx_pop_s2, host_rx_pop_s3;
  wire [7:0] pmem_waddr;
  wire [15:0] pmem_wdata;
  wire pmem_we;

  golem_hst dut (
      .clock(clock),
      .clear(clear),
      .csn(csn),
      .sck(sck),
      .mosi(mosi),
      .irq_flags(irq_flags),
      .parked_s0(parked_s0),
      .parked_s1(parked_s1),
      .parked_s2(parked_s2),
      .parked_s3(parked_s3),
      .stalled_s0(stalled_s0),
      .stalled_s1(stalled_s1),
      .stalled_s2(stalled_s2),
      .stalled_s3(stalled_s3),
      .stall_cause_s0(stall_cause_s0),
      .stall_cause_s1(stall_cause_s1),
      .stall_cause_s2(stall_cause_s2),
      .stall_cause_s3(stall_cause_s3),
      .tx_level_s0(tx_level_s0),
      .tx_level_s1(tx_level_s1),
      .tx_level_s2(tx_level_s2),
      .tx_level_s3(tx_level_s3),
      .rx_level_s0(rx_level_s0),
      .rx_level_s1(rx_level_s1),
      .rx_level_s2(rx_level_s2),
      .rx_level_s3(rx_level_s3),
      .fifo_err_s0(fifo_err_s0),
      .fifo_err_s1(fifo_err_s1),
      .fifo_err_s2(fifo_err_s2),
      .fifo_err_s3(fifo_err_s3),
      .host_rx_data_s0(host_rx_data_s0),
      .host_rx_data_s1(host_rx_data_s1),
      .host_rx_data_s2(host_rx_data_s2),
      .host_rx_data_s3(host_rx_data_s3),
      .miso(miso),
      .attn(attn),
      .run(run),
      .srst(srst),
      .cfg_addr(cfg_addr),
      .cfg_wdata(cfg_wdata),
      .cfg_we(cfg_we),
      .irq_host_clr(irq_host_clr),
      .fifo_err_clr_s0(fifo_err_clr_s0),
      .fifo_err_clr_s1(fifo_err_clr_s1),
      .fifo_err_clr_s2(fifo_err_clr_s2),
      .fifo_err_clr_s3(fifo_err_clr_s3),
      .host_tx_data(host_tx_data),
      .host_tx_push_s0(host_tx_push_s0),
      .host_tx_push_s1(host_tx_push_s1),
      .host_tx_push_s2(host_tx_push_s2),
      .host_tx_push_s3(host_tx_push_s3),
      .host_rx_pop_s0(host_rx_pop_s0),
      .host_rx_pop_s1(host_rx_pop_s1),
      .host_rx_pop_s2(host_rx_pop_s2),
      .host_rx_pop_s3(host_rx_pop_s3),
      .pmem_waddr(pmem_waddr),
      .pmem_wdata(pmem_wdata),
      .pmem_we(pmem_we)
  );

endmodule
