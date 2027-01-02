`default_nettype none
`timescale 1ns / 1ps

/* Combined testbench for `golem_pmm` wired to `golem_seq_array` (spec/pmm.md's PMM-PAR-*,
   issue #191): `golem_seq_array`'s `pc_sN` outputs feed `golem_pmm`'s `pc_sN` inputs, and
   `golem_pmm`'s `instr_sN` outputs feed `golem_seq_array`'s `instr_sN` inputs -- the wiring
   PMM-PAR-002/003/004's park-and-reload Acceptance needs a running/parkable sequencer for,
   which `golem_pmm` alone (test_pmm_rtl.py) has no ports to express (no `run`, no `srst`).
   Neither module is yet instantiated together by `tt_um_rechefe_golem`, so this wrapper
   instantiates both directly, by module name, the way `test/tb_seq_rst001.v` instantiates
   `golem_seq_array` alone. Only each module's own ports are driven or read (never internals),
   per this role's lane (agents/verifier.md: "In src/golem.v read only module headers"). The memory
   is not initialised here: test_pmm_par_rtl.py anchors it with write edges before a sequencer
   runs (PMM-RST-002). */
module tb_pmm_seq ();

  initial begin
    $dumpfile("tb_pmm_seq.fst");
    $dumpvars(0, tb_pmm_seq);
    #1;
  end

  reg clock;
  reg clear;

  reg [7:0] irq_host_clr;
  reg [31:0] mac_crc;
  reg [7:0] mac_flags;
  reg [12:0] prot_in;
  reg pin_cfg_we;
  reg [47:0] pin_cfg_wdata;

  reg run_s0, run_s1, run_s2, run_s3;
  reg srst_s0, srst_s1, srst_s2, srst_s3;
  reg tick_en_s0, tick_en_s1, tick_en_s2, tick_en_s3;
  reg cfg_we_s0, cfg_we_s1, cfg_we_s2, cfg_we_s3;
  reg [45:0] cfg_wdata_s0, cfg_wdata_s1, cfg_wdata_s2, cfg_wdata_s3;
  reg [31:0] tx_data_s0, tx_data_s1, tx_data_s2, tx_data_s3;
  reg tx_empty_s0, tx_empty_s1, tx_empty_s2, tx_empty_s3;
  reg rx_full_s0, rx_full_s1, rx_full_s2, rx_full_s3;

  reg [7:0] pmem_waddr;
  reg [15:0] pmem_wdata;
  reg pmem_we;

  wire [4:0] pc_s0, pc_s1, pc_s2, pc_s3;
  wire [15:0] instr_s0, instr_s1, instr_s2, instr_s3;
  wire [3:0] stall_s0, stall_s1, stall_s2, stall_s3;
  wire tx_pop_s0, tx_pop_s1, tx_pop_s2, tx_pop_s3;
  wire [31:0] rx_data_s0, rx_data_s1, rx_data_s2, rx_data_s3;
  wire rx_push_s0, rx_push_s1, rx_push_s2, rx_push_s3;
  wire [4:0] maccfg_data_s0, maccfg_data_s1, maccfg_data_s2, maccfg_data_s3;
  wire maccfg_we_s0, maccfg_we_s1, maccfg_we_s2, maccfg_we_s3;
  wire [13:0] pin_out;
  wire [7:0] pin_oe;
  wire [7:0] irq_flags;

  // No MAC units here: their inputs sit at the bypass values (SEQ-MAC-001).
  wire chn_out_bit_s0, chn_out_bit_s1, chn_out_bit_s2, chn_out_bit_s3;
  wire chn_in_pin_s0, chn_in_pin_s1, chn_in_pin_s2, chn_in_pin_s3;

  golem_seq_array seq (
      .irq_host_clr(irq_host_clr),
      .rx_full_s3(rx_full_s3),
      .tx_empty_s3(tx_empty_s3),
      .tx_data_s3(tx_data_s3),
      .cfg_wdata_s3(cfg_wdata_s3),
      .cfg_we_s3(cfg_we_s3),
      .instr_s3(instr_s3),
      .tick_en_s3(tick_en_s3),
      .srst_s3(srst_s3),
      .run_s3(run_s3),
      .rx_full_s2(rx_full_s2),
      .tx_empty_s2(tx_empty_s2),
      .tx_data_s2(tx_data_s2),
      .cfg_wdata_s2(cfg_wdata_s2),
      .cfg_we_s2(cfg_we_s2),
      .instr_s2(instr_s2),
      .tick_en_s2(tick_en_s2),
      .srst_s2(srst_s2),
      .run_s2(run_s2),
      .mac_crc(mac_crc),
      .mac_flags(mac_flags),
      .rx_full_s1(rx_full_s1),
      .tx_empty_s1(tx_empty_s1),
      .tx_data_s1(tx_data_s1),
      .cfg_wdata_s1(cfg_wdata_s1),
      .cfg_we_s1(cfg_we_s1),
      .instr_s1(instr_s1),
      .tick_en_s1(tick_en_s1),
      .srst_s1(srst_s1),
      .run_s1(run_s1),
      .rx_full_s0(rx_full_s0),
      .tx_empty_s0(tx_empty_s0),
      .tx_data_s0(tx_data_s0),
      .prot_in(prot_in),
      .pin_cfg_we(pin_cfg_we),
      .pin_cfg_wdata(pin_cfg_wdata),
      .cfg_wdata_s0(cfg_wdata_s0),
      .cfg_we_s0(cfg_we_s0),
      .instr_s0(instr_s0),
      .tick_en_s0(tick_en_s0),
      .srst_s0(srst_s0),
      .run_s0(run_s0),
      .clear(clear),
      .clock(clock),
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
