`default_nettype none
`timescale 1ns / 1ps

/* `golem_hst`, `golem_fif`, `golem_seq_array` and `golem_pmm` wired together, for the
   spec/fif.md (FIF-*) Acceptance lines that need the host link and a running program, issue
   #203. `tt_um_rechefe_golem` does not instantiate them yet (issue #247), so the tick
   generator and the configuration write path are driven by the test. Only each module's own
   ports are connected (agents/verifier.md). */
module tb_fif_chip ();

  reg clock, clear, csn, sck, mosi;
  reg tick_en_s0, tick_en_s1, tick_en_s2, tick_en_s3;
  reg cfg_we_s0, cfg_we_s1, cfg_we_s2, cfg_we_s3;
  reg [45:0] cfg_wdata_s0, cfg_wdata_s1, cfg_wdata_s2, cfg_wdata_s3;

  wire miso, attn, hst_cfg_we, pmem_we;
  wire [3:0] run, srst;
  wire [6:0] hst_cfg_addr;
  wire [7:0] hst_cfg_wdata, irq_flags, irq_host_clr, pmem_waddr, pin_oe;
  wire [13:0] pin_out;
  wire [15:0] pmem_wdata;
  wire [15:0] instr_s0, instr_s1, instr_s2, instr_s3;
  wire [31:0] host_tx_data;
  wire [31:0] host_rx_data_s0, host_rx_data_s1, host_rx_data_s2, host_rx_data_s3;
  wire [31:0] tx_data_s0, tx_data_s1, tx_data_s2, tx_data_s3;
  wire [31:0] rx_data_s0, rx_data_s1, rx_data_s2, rx_data_s3;
  wire [4:0] pc_s0, pc_s1, pc_s2, pc_s3;
  wire [4:0] maccfg_data_s0, maccfg_data_s1, maccfg_data_s2, maccfg_data_s3;
  wire host_tx_push_s0, host_tx_push_s1, host_tx_push_s2, host_tx_push_s3;
  wire host_rx_pop_s0, host_rx_pop_s1, host_rx_pop_s2, host_rx_pop_s3;
  wire tx_pop_s0, tx_pop_s1, tx_pop_s2, tx_pop_s3;
  wire rx_push_s0, rx_push_s1, rx_push_s2, rx_push_s3;
  wire tx_empty_s0, tx_empty_s1, tx_empty_s2, tx_empty_s3;
  wire rx_full_s0, rx_full_s1, rx_full_s2, rx_full_s3;
  wire parked_s0, parked_s1, parked_s2, parked_s3;
  wire stalled_s0, stalled_s1, stalled_s2, stalled_s3;
  wire maccfg_we_s0, maccfg_we_s1, maccfg_we_s2, maccfg_we_s3;
  wire [3:0] stall_s0, stall_s1, stall_s2, stall_s3;
  wire [3:0] stall_cause_s0, stall_cause_s1, stall_cause_s2, stall_cause_s3;
  wire [3:0] tx_level_s0, tx_level_s1, tx_level_s2, tx_level_s3;
  wire [3:0] rx_level_s0, rx_level_s1, rx_level_s2, rx_level_s3;
  wire [3:0] fifo_err_s0, fifo_err_s1, fifo_err_s2, fifo_err_s3;
  wire [3:0] fifo_err_clr_s0, fifo_err_clr_s1, fifo_err_clr_s2, fifo_err_clr_s3;

  golem_hst hst (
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
      .cfg_addr(hst_cfg_addr),
      .cfg_wdata(hst_cfg_wdata),
      .cfg_we(hst_cfg_we),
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

  golem_fif fif (
      .clock(clock),
      .clear(clear),
      .host_tx_data(host_tx_data),
      .run_s0(run[0]),
      .run_s1(run[1]),
      .run_s2(run[2]),
      .run_s3(run[3]),
      .rx_data_s0(rx_data_s0),
      .rx_data_s1(rx_data_s1),
      .rx_data_s2(rx_data_s2),
      .rx_data_s3(rx_data_s3),
      .fifo_err_clr_s0(fifo_err_clr_s0),
      .fifo_err_clr_s1(fifo_err_clr_s1),
      .fifo_err_clr_s2(fifo_err_clr_s2),
      .fifo_err_clr_s3(fifo_err_clr_s3),
      .stall_s0(stall_s0),
      .stall_s1(stall_s1),
      .stall_s2(stall_s2),
      .stall_s3(stall_s3),
      .host_rx_pop_s0(host_rx_pop_s0),
      .host_rx_pop_s1(host_rx_pop_s1),
      .host_rx_pop_s2(host_rx_pop_s2),
      .host_rx_pop_s3(host_rx_pop_s3),
      .rx_push_s0(rx_push_s0),
      .rx_push_s1(rx_push_s1),
      .rx_push_s2(rx_push_s2),
      .rx_push_s3(rx_push_s3),
      .tx_pop_s0(tx_pop_s0),
      .tx_pop_s1(tx_pop_s1),
      .tx_pop_s2(tx_pop_s2),
      .tx_pop_s3(tx_pop_s3),
      .host_tx_push_s0(host_tx_push_s0),
      .host_tx_push_s1(host_tx_push_s1),
      .host_tx_push_s2(host_tx_push_s2),
      .host_tx_push_s3(host_tx_push_s3),
      .tx_data_s0(tx_data_s0),
      .tx_data_s1(tx_data_s1),
      .tx_data_s2(tx_data_s2),
      .tx_data_s3(tx_data_s3),
      .tx_empty_s0(tx_empty_s0),
      .tx_empty_s1(tx_empty_s1),
      .tx_empty_s2(tx_empty_s2),
      .tx_empty_s3(tx_empty_s3),
      .rx_full_s0(rx_full_s0),
      .rx_full_s1(rx_full_s1),
      .rx_full_s2(rx_full_s2),
      .rx_full_s3(rx_full_s3),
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
      .host_rx_data_s3(host_rx_data_s3)
  );

  // No MAC units here: their inputs sit at the bypass values (SEQ-MAC-001).
  wire chn_out_bit_s0, chn_out_bit_s1, chn_out_bit_s2, chn_out_bit_s3;
  wire chn_in_pin_s0, chn_in_pin_s1, chn_in_pin_s2, chn_in_pin_s3;

  golem_seq_array seq (
      .clock(clock),
      .clear(clear),
      .irq_host_clr(irq_host_clr),
      .mac_crc(32'd0),
      .mac_flags(8'd0),
      .prot_in(13'd0),
      .pin_cfg_we(1'b0),
      .pin_cfg_wdata(48'd0),
      .run_s0(run[0]),
      .run_s1(run[1]),
      .run_s2(run[2]),
      .run_s3(run[3]),
      .srst_s0(srst[0]),
      .srst_s1(srst[1]),
      .srst_s2(srst[2]),
      .srst_s3(srst[3]),
      .rx_full_s0(rx_full_s0),
      .rx_full_s1(rx_full_s1),
      .rx_full_s2(rx_full_s2),
      .rx_full_s3(rx_full_s3),
      .tx_empty_s0(tx_empty_s0),
      .tx_empty_s1(tx_empty_s1),
      .tx_empty_s2(tx_empty_s2),
      .tx_empty_s3(tx_empty_s3),
      .tx_data_s0(tx_data_s0),
      .tx_data_s1(tx_data_s1),
      .tx_data_s2(tx_data_s2),
      .tx_data_s3(tx_data_s3),
      .cfg_wdata_s0(cfg_wdata_s0),
      .cfg_wdata_s1(cfg_wdata_s1),
      .cfg_wdata_s2(cfg_wdata_s2),
      .cfg_wdata_s3(cfg_wdata_s3),
      .cfg_we_s0(cfg_we_s0),
      .cfg_we_s1(cfg_we_s1),
      .cfg_we_s2(cfg_we_s2),
      .cfg_we_s3(cfg_we_s3),
      .instr_s0(instr_s0),
      .instr_s1(instr_s1),
      .instr_s2(instr_s2),
      .instr_s3(instr_s3),
      .tick_en_s0(tick_en_s0),
      .tick_en_s1(tick_en_s1),
      .tick_en_s2(tick_en_s2),
      .tick_en_s3(tick_en_s3),
      .pc_s0(pc_s0),
      .pc_s1(pc_s1),
      .pc_s2(pc_s2),
      .pc_s3(pc_s3),
      .stall_s0(stall_s0),
      .stall_s1(stall_s1),
      .stall_s2(stall_s2),
      .stall_s3(stall_s3),
      .tx_pop_s0(tx_pop_s0),
      .tx_pop_s1(tx_pop_s1),
      .tx_pop_s2(tx_pop_s2),
      .tx_pop_s3(tx_pop_s3),
      .rx_data_s0(rx_data_s0),
      .rx_data_s1(rx_data_s1),
      .rx_data_s2(rx_data_s2),
      .rx_data_s3(rx_data_s3),
      .rx_push_s0(rx_push_s0),
      .rx_push_s1(rx_push_s1),
      .rx_push_s2(rx_push_s2),
      .rx_push_s3(rx_push_s3),
      .maccfg_data_s0(maccfg_data_s0),
      .maccfg_data_s1(maccfg_data_s1),
      .maccfg_data_s2(maccfg_data_s2),
      .maccfg_data_s3(maccfg_data_s3),
      .maccfg_we_s0(maccfg_we_s0),
      .maccfg_we_s1(maccfg_we_s1),
      .maccfg_we_s2(maccfg_we_s2),
      .maccfg_we_s3(maccfg_we_s3),
      .pin_out(pin_out),
      .pin_oe(pin_oe),
`ifdef GOLEM_SEQ_MAC
      .claim_ref_s0(1'b0),
      .stf_we_s0(1'b0),
      .trap_s0(1'b0),
      .trap_pc_s0(5'd0),
      .chn_out_pins_s0({1'b0, chn_out_bit_s0}),
      .chn_in_bit_s0(chn_in_pin_s0),
      .chn_out_s0(),
      .chn_out_bit_s0(chn_out_bit_s0),
      .chn_in_s0(),
      .chn_in_pin_s0(chn_in_pin_s0),
      .claim_ref_s1(1'b0),
      .stf_we_s1(1'b0),
      .trap_s1(1'b0),
      .trap_pc_s1(5'd0),
      .chn_out_pins_s1({1'b0, chn_out_bit_s1}),
      .chn_in_bit_s1(chn_in_pin_s1),
      .chn_out_s1(),
      .chn_out_bit_s1(chn_out_bit_s1),
      .chn_in_s1(),
      .chn_in_pin_s1(chn_in_pin_s1),
      .claim_ref_s2(1'b0),
      .stf_we_s2(1'b0),
      .trap_s2(1'b0),
      .trap_pc_s2(5'd0),
      .chn_out_pins_s2({1'b0, chn_out_bit_s2}),
      .chn_in_bit_s2(chn_in_pin_s2),
      .chn_out_s2(),
      .chn_out_bit_s2(chn_out_bit_s2),
      .chn_in_s2(),
      .chn_in_pin_s2(chn_in_pin_s2),
      .claim_ref_s3(1'b0),
      .stf_we_s3(1'b0),
      .trap_s3(1'b0),
      .trap_pc_s3(5'd0),
      .chn_out_pins_s3({1'b0, chn_out_bit_s3}),
      .chn_in_bit_s3(chn_in_pin_s3),
      .chn_out_s3(),
      .chn_out_bit_s3(chn_out_bit_s3),
      .chn_in_s3(),
      .chn_in_pin_s3(chn_in_pin_s3),
      .irq_set(8'd0),
      .pin_in(),
`endif
      .irq_flags(irq_flags)
  );

  golem_pmm pmm (
      .clock(clock),
      .clear(clear),
      .pc_s0(pc_s0),
      .pc_s1(pc_s1),
      .pc_s2(pc_s2),
      .pc_s3(pc_s3),
      .pmem_wdata(pmem_wdata),
      .pmem_waddr(pmem_waddr),
      .pmem_we(pmem_we),
      .instr_s0(instr_s0),
      .instr_s1(instr_s1),
      .instr_s2(instr_s2),
      .instr_s3(instr_s3)
  );

endmodule
