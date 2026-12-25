// Formal properties for golem_seq_array (spec/seq.md).
// Black-box harness: every port of the DUT is mirrored as a harness input or output, no
// internal signal is read, and every assertion is named after the requirement ID it checks.
`default_nettype none

module seq_formal (
    input  wire        clock,
    input  wire        clear,
    input  wire [12:0] prot_in,
    input  wire        pin_cfg_we,
    input  wire [47:0] pin_cfg_wdata,
    input  wire [ 7:0] irq_host_clr,
    input  wire [31:0] mac_crc,
    input  wire [ 7:0] mac_flags,

    input wire        run_s0,
    input wire        srst_s0,
    input wire        tick_en_s0,
    input wire [15:0] instr_s0,
    input wire        cfg_we_s0,
    input wire [45:0] cfg_wdata_s0,
    input wire [31:0] tx_data_s0,
    input wire        tx_empty_s0,
    input wire        rx_full_s0,

    input wire        run_s1,
    input wire        srst_s1,
    input wire        tick_en_s1,
    input wire [15:0] instr_s1,
    input wire        cfg_we_s1,
    input wire [45:0] cfg_wdata_s1,
    input wire [31:0] tx_data_s1,
    input wire        tx_empty_s1,
    input wire        rx_full_s1,

    input wire        run_s2,
    input wire        srst_s2,
    input wire        tick_en_s2,
    input wire [15:0] instr_s2,
    input wire        cfg_we_s2,
    input wire [45:0] cfg_wdata_s2,
    input wire [31:0] tx_data_s2,
    input wire        tx_empty_s2,
    input wire        rx_full_s2,

    input wire        run_s3,
    input wire        srst_s3,
    input wire        tick_en_s3,
    input wire [15:0] instr_s3,
    input wire        cfg_we_s3,
    input wire [45:0] cfg_wdata_s3,
    input wire [31:0] tx_data_s3,
    input wire        tx_empty_s3,
    input wire        rx_full_s3
);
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

  // SEQ-RST-006: every trace presented to a checker of this block samples clear = 1 at edges
  // 1, 2 and 3. past_valid/past_valid2/past_valid3 go high one, two and three edges in; the
  // assume below holds clear through all three and frees it from edge 4 on. past_clear gates
  // the SEQ-RST-001/002/004/005 checks below, which read edge e+1 against an edge-e clear.
  reg past_valid = 1'b0;
  reg past_valid2 = 1'b0;
  reg past_valid3 = 1'b0;
  reg past_clear = 1'b0;
  always @(posedge clock) begin
    past_valid  <= 1'b1;
    past_valid2 <= past_valid;
    past_valid3 <= past_valid2;
    past_clear  <= clear;
  end
  always @(*) if (!past_valid3) assume (clear);

  // One-cycle-delayed copies of the signals SEQ-RST-001/004/005 pin at edge e+1, so a cover
  // can show each was dirty at edge e -- i.e. that the assertion below is not vacuously true
  // of a design that simply never sets these in the first place.
  reg [4:0] pc_s0_d, pc_s1_d, pc_s2_d, pc_s3_d;
  reg [13:0] pin_out_d;
  reg [7:0] pin_oe_d;
  reg [7:0] irq_flags_d;
  reg [3:0] stall_s0_d;
  reg tx_pop_s0_d, rx_push_s0_d, maccfg_we_s0_d;
  always @(posedge clock) begin
    pc_s0_d <= pc_s0;
    pc_s1_d <= pc_s1;
    pc_s2_d <= pc_s2;
    pc_s3_d <= pc_s3;
    pin_out_d   <= pin_out;
    pin_oe_d    <= pin_oe;
    irq_flags_d <= irq_flags;
    stall_s0_d  <= stall_s0;
    tx_pop_s0_d    <= tx_pop_s0;
    rx_push_s0_d   <= rx_push_s0;
    maccfg_we_s0_d <= maccfg_we_s0;
  end

  // SEQ-RST-007: srst's value window is {t : srst sampled 1 at t-1} (every edge of a run but
  // its first, plus the edge after the run -- see the Statement's own derivation). past_srst_sX
  // gates the window assertion below the same way past_clear gates SEQ-RST-001/002/004/005.
  reg past_srst_s0 = 1'b0, past_srst_s1 = 1'b0, past_srst_s2 = 1'b0, past_srst_s3 = 1'b0;
  always @(posedge clock) begin
    past_srst_s0 <= srst_s0;
    past_srst_s1 <= srst_s1;
    past_srst_s2 <= srst_s2;
    past_srst_s3 <= srst_s3;
  end

  // SEQ-EXE-002/SEQ-ENC-002: an instruction is "applied" at an edge exactly when that edge's
  // sequencer is not held in global or per-sequencer reset, is running, and carries no stall
  // cause -- the contrapositive of SEQ-EXE-004's first paragraph (clear = 0, srst = 0, run = 1
  // and no stall forces an instruction to have been applied). past_applied_sX/past_opcode_sX
  // let the next edge's property read what was applied, and by what opcode, one cycle back.
  wire applied_s0 = !clear && !srst_s0 && run_s0 && (stall_s0 == 4'b0000);
  wire applied_s1 = !clear && !srst_s1 && run_s1 && (stall_s1 == 4'b0000);
  wire applied_s2 = !clear && !srst_s2 && run_s2 && (stall_s2 == 4'b0000);
  wire applied_s3 = !clear && !srst_s3 && run_s3 && (stall_s3 == 4'b0000);
  reg past_applied_s0 = 1'b0, past_applied_s1 = 1'b0, past_applied_s2 = 1'b0, past_applied_s3 = 1'b0;
  reg [2:0] past_opcode_s0, past_opcode_s1, past_opcode_s2, past_opcode_s3;
  always @(posedge clock) begin
    past_applied_s0 <= applied_s0;
    past_applied_s1 <= applied_s1;
    past_applied_s2 <= applied_s2;
    past_applied_s3 <= applied_s3;
    past_opcode_s0 <= instr_s0[15:13];
    past_opcode_s1 <= instr_s1[15:13];
    past_opcode_s2 <= instr_s2[15:13];
    past_opcode_s3 <= instr_s3[15:13];
  end

  // ---------------------------------------------------------------------------
  // Requirements
  // ---------------------------------------------------------------------------
  always @(posedge clock) begin
    if (past_valid && past_clear) begin
      // SEQ-RST-001: PC = 0 for every sequencer at the edge after clear = 1 was sampled.
      SEQ_RST_001_pc_s0: assert (pc_s0 == 5'd0);
      SEQ_RST_001_pc_s1: assert (pc_s1 == 5'd0);
      SEQ_RST_001_pc_s2: assert (pc_s2 == 5'd0);
      SEQ_RST_001_pc_s3: assert (pc_s3 == 5'd0);

      // SEQ-RST-002 (the port-visible clause only: X, Y, OSR, ISR, osc and isc are internal
      // state with no port and are out of this lane's reach -- the reference model comparison
      // of SEQ-EXE-006 is what checks those, over randomised traces with clear mid-instruction
      // among them). stall[1] (the delay bit) is 0 at edge e+1: no delay tick is outstanding
      // just after reset.
      SEQ_RST_002_stall1_s0: assert (!stall_s0[1]);
      SEQ_RST_002_stall1_s1: assert (!stall_s1[1]);
      SEQ_RST_002_stall1_s2: assert (!stall_s2[1]);
      SEQ_RST_002_stall1_s3: assert (!stall_s3[1]);

      // SEQ-RST-004: every pin of the output pin space carries 0 and every uio pin's
      // direction is 0, at the edge after clear = 1 was sampled. pin_out/pin_oe are
      // TOP-LAT-001's output register, which this module owns (spec/seq.md, Interface).
      SEQ_RST_004_pin_out: assert (pin_out == 14'd0);
      SEQ_RST_004_pin_oe:  assert (pin_oe == 8'd0);

      // SEQ-RST-005: irq_flags = 8'h00 at the edge after clear = 1 was sampled.
      SEQ_RST_005_irq_flags: assert (irq_flags == 8'h00);
    end

    // SEQ-EXE-004: at every edge at which clear = 1 is sampled, stall = 4'b0000 for every
    // sequencer. This is a same-edge clause (unlike the four above, which read edge e+1) and
    // needs no past_valid guard: it is a fact about this edge's output alone.
    if (clear) begin
      SEQ_EXE_004_clear_s0: assert (stall_s0 == 4'b0000);
      SEQ_EXE_004_clear_s1: assert (stall_s1 == 4'b0000);
      SEQ_EXE_004_clear_s2: assert (stall_s2 == 4'b0000);
      SEQ_EXE_004_clear_s3: assert (stall_s3 == 4'b0000);
    end

    // SEQ-RST-007: at every edge at which srst = 1 is sampled, each run's first edge included,
    // that sequencer applies nothing -- its stall = 4'b0000 and its tx_pop, rx_push and
    // maccfg_we are all 0 (Acceptance, second paragraph). A same-edge clause, like
    // SEQ-EXE-004's clear clause above, needing no past_valid guard.
    if (srst_s0) begin
      SEQ_RST_007_stall_s0:    assert (stall_s0 == 4'b0000);
      SEQ_RST_007_tx_pop_s0:   assert (!tx_pop_s0);
      SEQ_RST_007_rx_push_s0:  assert (!rx_push_s0);
      SEQ_RST_007_maccfgwe_s0: assert (!maccfg_we_s0);
    end
    if (srst_s1) begin
      SEQ_RST_007_stall_s1:    assert (stall_s1 == 4'b0000);
      SEQ_RST_007_tx_pop_s1:   assert (!tx_pop_s1);
      SEQ_RST_007_rx_push_s1:  assert (!rx_push_s1);
      SEQ_RST_007_maccfgwe_s1: assert (!maccfg_we_s1);
    end
    if (srst_s2) begin
      SEQ_RST_007_stall_s2:    assert (stall_s2 == 4'b0000);
      SEQ_RST_007_tx_pop_s2:   assert (!tx_pop_s2);
      SEQ_RST_007_rx_push_s2:  assert (!rx_push_s2);
      SEQ_RST_007_maccfgwe_s2: assert (!maccfg_we_s2);
    end
    if (srst_s3) begin
      SEQ_RST_007_stall_s3:    assert (stall_s3 == 4'b0000);
      SEQ_RST_007_tx_pop_s3:   assert (!tx_pop_s3);
      SEQ_RST_007_rx_push_s3:  assert (!rx_push_s3);
      SEQ_RST_007_maccfgwe_s3: assert (!maccfg_we_s3);
    end

    // SEQ-RST-007: at every edge of the value window a run opens -- every edge of the run but
    // its first, plus the edge after the run, i.e. every edge whose previous edge sampled
    // srst = 1 -- pc = 0 (X, Y, OSR, ISR, isc and osc are internal state with no port, out of
    // this lane's reach the same way SEQ-RST-002's non-port half is).
    if (past_valid && past_srst_s0) SEQ_RST_007_pc_s0: assert (pc_s0 == 5'd0);
    if (past_valid && past_srst_s1) SEQ_RST_007_pc_s1: assert (pc_s1 == 5'd0);
    if (past_valid && past_srst_s2) SEQ_RST_007_pc_s2: assert (pc_s2 == 5'd0);
    if (past_valid && past_srst_s3) SEQ_RST_007_pc_s3: assert (pc_s3 == 5'd0);

    // SEQ-ENC-001: no word decodes to a stall other than the four causes of SEQ-EXE-004, i.e.
    // stall is always 0 or one-hot, for every instr value -- decode-independent, so no
    // instr/applied qualifier is needed; this holds of the port's whole domain.
    SEQ_ENC_001_stall_onehot0_s0: assert (stall_s0 == 4'b0000 || stall_s0 == 4'b0001 ||
      stall_s0 == 4'b0010 || stall_s0 == 4'b0100 || stall_s0 == 4'b1000);
    SEQ_ENC_001_stall_onehot0_s1: assert (stall_s1 == 4'b0000 || stall_s1 == 4'b0001 ||
      stall_s1 == 4'b0010 || stall_s1 == 4'b0100 || stall_s1 == 4'b1000);
    SEQ_ENC_001_stall_onehot0_s2: assert (stall_s2 == 4'b0000 || stall_s2 == 4'b0001 ||
      stall_s2 == 4'b0010 || stall_s2 == 4'b0100 || stall_s2 == 4'b1000);
    SEQ_ENC_001_stall_onehot0_s3: assert (stall_s3 == 4'b0000 || stall_s3 == 4'b0001 ||
      stall_s3 == 4'b0010 || stall_s3 == 4'b0100 || stall_s3 == 4'b1000);

    // SEQ-EXE-002: PC becomes (PC + 1) mod 32 at the applied edge, "except where SEQ-JMP-001
    // gives it a branch target instead" -- its own Statement's only exception, and PC is the
    // one state SEQ-MOV-003's destination table never names, so that exception is JMP
    // (instr[15:13] = 3'd0) alone. This is also the opcode map's only port-visible boundary
    // between JMP and the other seven mnemonics (SEQ-ENC-002). JMP's own branch-or-hold choice
    // depends on cond, which this lane cannot read the decode for; left to the cocotb
    // comparison, along with SEQ-EXE-002's no-wrap-register and no-skip clauses.
    if (past_valid && past_applied_s0 && past_opcode_s0 != 3'd0)
      SEQ_EXE_002_pc_advance_s0: assert (pc_s0 == pc_s0_d + 5'd1);
    if (past_valid && past_applied_s1 && past_opcode_s1 != 3'd0)
      SEQ_EXE_002_pc_advance_s1: assert (pc_s1 == pc_s1_d + 5'd1);
    if (past_valid && past_applied_s2 && past_opcode_s2 != 3'd0)
      SEQ_EXE_002_pc_advance_s2: assert (pc_s2 == pc_s2_d + 5'd1);
    if (past_valid && past_applied_s3 && past_opcode_s3 != 3'd0)
      SEQ_EXE_002_pc_advance_s3: assert (pc_s3 == pc_s3_d + 5'd1);
  end

  // ---------------------------------------------------------------------------
  // Covers: every property's trigger is reachable (non-vacuity).
  // ---------------------------------------------------------------------------
  always @(posedge clock) begin
    if (past_valid && past_clear) begin
      COVER_SEQ_RST_001_dirty_s0: cover (pc_s0_d != 5'd0);
      COVER_SEQ_RST_004_dirty:    cover (pin_out_d != 14'd0 || pin_oe_d != 8'd0);
      COVER_SEQ_RST_005_dirty:    cover (irq_flags_d != 8'h00);
    end
    COVER_SEQ_EXE_004_dirty: cover (clear && stall_s0_d != 4'b0000);

    // SEQ-RST-007: the run's first edge (srst_s0 this edge, not yet past_srst_s0) finds pc,
    // stall, tx_pop, rx_push and maccfg_we dirty from the edge before, so the window and the
    // same-edge clause both clamp a value that was not already at rest.
    if (past_valid && past_srst_s0) COVER_SEQ_RST_007_pc_dirty_s0: cover (pc_s0_d != 5'd0);
    COVER_SEQ_RST_007_stall_dirty_s0: cover (srst_s0 && stall_s0_d != 4'b0000);
    COVER_SEQ_RST_007_fifo_dirty_s0:  cover (srst_s0 &&
      (tx_pop_s0_d || rx_push_s0_d || maccfg_we_s0_d));

    // SEQ-ENC-001: stall actually takes a nonzero (so a one-hot, by the assertion above) value
    // somewhere in the trace -- the domain check does not hold merely because stall is tied low.
    COVER_SEQ_ENC_001_stall_nonzero_s0: cover (stall_s0 != 4'b0000);

    // SEQ-EXE-002: a non-JMP opcode is actually applied somewhere in the trace, so the
    // advance-by-one assertion has a real antecedent and is not vacuous.
    COVER_SEQ_EXE_002_nonjmp_applied_s0: cover (past_valid && past_applied_s0 &&
      past_opcode_s0 != 3'd0);
  end

endmodule
