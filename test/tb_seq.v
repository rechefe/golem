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
      .irq_flags(irq_flags)
  );

endmodule
