`default_nettype none
`timescale 1ns / 1ps

/* Standalone testbench for `golem_seq_array` (spec/seq.md, `SEQ-*`), shared by two cocotb
   runs that each drive it through their own `Makefile.<name>`/`COCOTB_TEST_MODULES`
   (cocotb's included rules bind those as plain variables a second run in one Makefile could
   not override): `test_seq_rtl.py`'s trace-by-trace comparison against `seq_model.py` that
   `SEQ-EXE-006`'s Acceptance names (issue #173), and `test_seq_rst001_rtl.py`'s minimal
   `SEQ-RST-001` regression (issue #178). `golem_seq_array` is not yet instantiated by
   `tt_um_rechefe_golem` (issue #9/#11/#12/#13 territory), so it has no chip-level pins to
   drive it through; this wrapper instantiates it directly, by module name, the way
   `test/tb.v` instantiates the chip top. */
module tb_seq ();

  initial begin
    $dumpfile("tb_seq.fst");
    $dumpvars(0, tb_seq);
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
  reg [15:0] instr_s0, instr_s1, instr_s2, instr_s3;
  reg cfg_we_s0, cfg_we_s1, cfg_we_s2, cfg_we_s3;
  reg [45:0] cfg_wdata_s0, cfg_wdata_s1, cfg_wdata_s2, cfg_wdata_s3;
  reg [31:0] tx_data_s0, tx_data_s1, tx_data_s2, tx_data_s3;
  reg tx_empty_s0, tx_empty_s1, tx_empty_s2, tx_empty_s3;
  reg rx_full_s0, rx_full_s1, rx_full_s2, rx_full_s3;

  wire [4:0] pc_s0, pc_s1, pc_s2, pc_s3;
  wire [3:0] stall_s0, stall_s1, stall_s2, stall_s3;
  wire tx_pop_s0, tx_pop_s1, tx_pop_s2, tx_pop_s3;
  wire [31:0] rx_data_s0, rx_data_s1, rx_data_s2, rx_data_s3;
  wire rx_push_s0, rx_push_s1, rx_push_s2, rx_push_s3;
  wire [4:0] maccfg_data_s0, maccfg_data_s1, maccfg_data_s2, maccfg_data_s3;
  wire maccfg_we_s0, maccfg_we_s1, maccfg_we_s2, maccfg_we_s3;
  wire [13:0] pin_out;
  wire [7:0] pin_oe;
  wire [7:0] irq_flags;

  // MAC inputs (SEQ-MAC-001). `chn_bypass_sN` = 1 puts `chn_out_pins`/`chn_in_bit` at their
  // bypass values, which follow this block's outputs within the cycle.
  reg claim_ref_s0, claim_ref_s1, claim_ref_s2, claim_ref_s3;
  reg stf_we_s0, stf_we_s1, stf_we_s2, stf_we_s3;
  reg trap_s0, trap_s1, trap_s2, trap_s3;
  reg [4:0] trap_pc_s0, trap_pc_s1, trap_pc_s2, trap_pc_s3;
  reg chn_bypass_s0, chn_bypass_s1, chn_bypass_s2, chn_bypass_s3;
  reg [1:0] chn_out_pins_drv_s0, chn_out_pins_drv_s1, chn_out_pins_drv_s2, chn_out_pins_drv_s3;
  reg chn_in_bit_drv_s0, chn_in_bit_drv_s1, chn_in_bit_drv_s2, chn_in_bit_drv_s3;
  reg [7:0] irq_set;

  wire [15:0] pin_in;
  wire chn_out_s0, chn_out_s1, chn_out_s2, chn_out_s3;
  wire chn_out_bit_s0, chn_out_bit_s1, chn_out_bit_s2, chn_out_bit_s3;
  wire chn_in_s0, chn_in_s1, chn_in_s2, chn_in_s3;
  wire chn_in_pin_s0, chn_in_pin_s1, chn_in_pin_s2, chn_in_pin_s3;
  wire [1:0] chn_out_pins_s0 = chn_bypass_s0 ? {1'b0, chn_out_bit_s0} : chn_out_pins_drv_s0;
  wire chn_in_bit_s0 = chn_bypass_s0 ? chn_in_pin_s0 : chn_in_bit_drv_s0;
  wire [1:0] chn_out_pins_s1 = chn_bypass_s1 ? {1'b0, chn_out_bit_s1} : chn_out_pins_drv_s1;
  wire chn_in_bit_s1 = chn_bypass_s1 ? chn_in_pin_s1 : chn_in_bit_drv_s1;
  wire [1:0] chn_out_pins_s2 = chn_bypass_s2 ? {1'b0, chn_out_bit_s2} : chn_out_pins_drv_s2;
  wire chn_in_bit_s2 = chn_bypass_s2 ? chn_in_pin_s2 : chn_in_bit_drv_s2;
  wire [1:0] chn_out_pins_s3 = chn_bypass_s3 ? {1'b0, chn_out_bit_s3} : chn_out_pins_drv_s3;
  wire chn_in_bit_s3 = chn_bypass_s3 ? chn_in_pin_s3 : chn_in_bit_drv_s3;

  golem_seq_array dut (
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
      .claim_ref_s0(claim_ref_s0),
      .claim_ref_s1(claim_ref_s1),
      .claim_ref_s2(claim_ref_s2),
      .claim_ref_s3(claim_ref_s3),
      .stf_we_s0(stf_we_s0),
      .stf_we_s1(stf_we_s1),
      .stf_we_s2(stf_we_s2),
      .stf_we_s3(stf_we_s3),
      .trap_s0(trap_s0),
      .trap_s1(trap_s1),
      .trap_s2(trap_s2),
      .trap_s3(trap_s3),
      .trap_pc_s0(trap_pc_s0),
      .trap_pc_s1(trap_pc_s1),
      .trap_pc_s2(trap_pc_s2),
      .trap_pc_s3(trap_pc_s3),
      .chn_out_pins_s0(chn_out_pins_s0),
      .chn_out_pins_s1(chn_out_pins_s1),
      .chn_out_pins_s2(chn_out_pins_s2),
      .chn_out_pins_s3(chn_out_pins_s3),
      .chn_in_bit_s0(chn_in_bit_s0),
      .chn_in_bit_s1(chn_in_bit_s1),
      .chn_in_bit_s2(chn_in_bit_s2),
      .chn_in_bit_s3(chn_in_bit_s3),
      .chn_out_s0(chn_out_s0),
      .chn_out_s1(chn_out_s1),
      .chn_out_s2(chn_out_s2),
      .chn_out_s3(chn_out_s3),
      .chn_out_bit_s0(chn_out_bit_s0),
      .chn_out_bit_s1(chn_out_bit_s1),
      .chn_out_bit_s2(chn_out_bit_s2),
      .chn_out_bit_s3(chn_out_bit_s3),
      .chn_in_s0(chn_in_s0),
      .chn_in_s1(chn_in_s1),
      .chn_in_s2(chn_in_s2),
      .chn_in_s3(chn_in_s3),
      .chn_in_pin_s0(chn_in_pin_s0),
      .chn_in_pin_s1(chn_in_pin_s1),
      .chn_in_pin_s2(chn_in_pin_s2),
      .chn_in_pin_s3(chn_in_pin_s3),
      .irq_set(irq_set),
      .pin_in(pin_in),
`endif
      .irq_flags(irq_flags)
  );

endmodule
