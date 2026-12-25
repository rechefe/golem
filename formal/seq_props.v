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
  // SEQ-REG-001, first Acceptance clause ("pc is 5 bits wide in the generated Verilog"): this
  // declaration is that inspection. The widths below are golem_seq_array's module header read
  // verbatim (src/golem.v), the only part of the generated Verilog this lane reads
  // (agents/verifier.md), and a harness declaring pc any other width would not match it. The
  // requirement's other two Acceptance clauses -- each sequencer's pc addressing its own
  // instruction memory, and the closed writer list for PC -- are not discharged here and are
  // carried by issue #232.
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
  // SEQ-RST-007 takes no part of this anchor: its window is opened by srst, at an interior edge
  // of the trace (SEQ-RST-006's last Note).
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

  // Delayed copies of the signals the assertions below pin, so a cover can show each was dirty
  // beforehand -- i.e. that the assertion is not vacuously true of a design that simply never
  // sets these in the first place. Read at posedge e, a _d register carries the signal's value
  // at edge e-1 and a _dd register its value at edge e-2.
  //
  // The _dd copies of stall exist for SEQ-RST-002's stall[1] clause alone: that assertion fires
  // at edge e+1 of a clear edge e, and at e itself SEQ-EXE-004 already forces stall to zero, so
  // the dirty state it has to exclude -- an outstanding delay tick -- is only visible one edge
  // further back.
  // Every shadow register below has an init value of 0, which is what makes the covers witness
  // something: left uninitialised they are free at step 0, and the solver discharges a dirty
  // cover with a power-up value of the shadow itself rather than with a value the DUT drove.
  // At 0 the witness has to come from a real trace -- the clear anchor (above) holds the DUT's
  // own outputs at their reset values over edges 1-3, so a non-zero shadow means the program
  // ran after the anchor was released and produced that value.
  reg [4:0] pc_s0_d = 5'd0, pc_s1_d = 5'd0, pc_s2_d = 5'd0, pc_s3_d = 5'd0;
  reg [13:0] pin_out_d = 14'd0;
  reg [7:0] pin_oe_d = 8'd0;
  reg [7:0] irq_flags_d = 8'd0;
  reg [3:0] stall_s0_d = 4'd0, stall_s1_d = 4'd0, stall_s2_d = 4'd0, stall_s3_d = 4'd0;
  reg [3:0] stall_s0_dd = 4'd0, stall_s1_dd = 4'd0, stall_s2_dd = 4'd0, stall_s3_dd = 4'd0;
  // SEQ-RST-007's value window: edge e is in one exactly when that sequencer's srst = 1 was
  // sampled at edge e-1 (every edge of a run but its first, plus the first edge after the run
  // at which srst = 0 is sampled -- the window the Statement defines, run by run).
  reg past_srst_s0 = 1'b0;
  reg past_srst_s1 = 1'b0;
  reg past_srst_s2 = 1'b0;
  reg past_srst_s3 = 1'b0;
  always @(posedge clock) begin
    pc_s0_d <= pc_s0;
    pc_s1_d <= pc_s1;
    pc_s2_d <= pc_s2;
    pc_s3_d <= pc_s3;
    pin_out_d   <= pin_out;
    pin_oe_d    <= pin_oe;
    irq_flags_d <= irq_flags;
    stall_s0_d  <= stall_s0;
    stall_s1_d  <= stall_s1;
    stall_s2_d  <= stall_s2;
    stall_s3_d  <= stall_s3;
    stall_s0_dd <= stall_s0_d;
    stall_s1_dd <= stall_s1_d;
    stall_s2_dd <= stall_s2_d;
    stall_s3_dd <= stall_s3_d;
    past_srst_s0 <= srst_s0;
    past_srst_s1 <= srst_s1;
    past_srst_s2 <= srst_s2;
    past_srst_s3 <= srst_s3;
  end

  // ---------------------------------------------------------------------------
  // Requirements
  // ---------------------------------------------------------------------------
  always @(posedge clock) begin
    // past_clear has init 0, so it cannot read 1 before edge 1 and needs no past_valid gate.
    if (past_clear) begin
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

    // SEQ-EXE-004, second paragraph: at every edge at which clear = 1, srst = 1 or run = 0 is
    // sampled, stall = 4'b0000. These are same-edge clauses (unlike the five above, which read
    // edge e+1) and need no past_valid guard: each is a fact about this edge's output alone.
    // clear is shared; srst and run are per sequencer, so their clauses are gated per sequencer.
    if (clear) begin
      SEQ_EXE_004_clear_s0: assert (stall_s0 == 4'b0000);
      SEQ_EXE_004_clear_s1: assert (stall_s1 == 4'b0000);
      SEQ_EXE_004_clear_s2: assert (stall_s2 == 4'b0000);
      SEQ_EXE_004_clear_s3: assert (stall_s3 == 4'b0000);
    end
    if (srst_s0) SEQ_EXE_004_srst_s0: assert (stall_s0 == 4'b0000);
    if (srst_s1) SEQ_EXE_004_srst_s1: assert (stall_s1 == 4'b0000);
    if (srst_s2) SEQ_EXE_004_srst_s2: assert (stall_s2 == 4'b0000);
    if (srst_s3) SEQ_EXE_004_srst_s3: assert (stall_s3 == 4'b0000);
    if (!run_s0) SEQ_EXE_004_run_s0: assert (stall_s0 == 4'b0000);
    if (!run_s1) SEQ_EXE_004_run_s1: assert (stall_s1 == 4'b0000);
    if (!run_s2) SEQ_EXE_004_run_s2: assert (stall_s2 == 4'b0000);
    if (!run_s3) SEQ_EXE_004_run_s3: assert (stall_s3 == 4'b0000);

    // SEQ-RST-007, the pc clause of its Acceptance: at every edge of a value window -- each
    // run's first edge excluded, the first edge after each run at which srst = 0 is sampled
    // included -- that sequencer's pc = 0. past_srst_sN is exactly that window (see its
    // declaration above) and has init 0, so it too needs no past_valid gate. The other six
    // values the window pins (X, Y, OSR, ISR, isc, osc) have no port and stay with the cocotb
    // SEQ-EXE-006 comparison, as they do for SEQ-RST-002.
    if (past_srst_s0) SEQ_RST_007_pc_s0: assert (pc_s0 == 5'd0);
    if (past_srst_s1) SEQ_RST_007_pc_s1: assert (pc_s1 == 5'd0);
    if (past_srst_s2) SEQ_RST_007_pc_s2: assert (pc_s2 == 5'd0);
    if (past_srst_s3) SEQ_RST_007_pc_s3: assert (pc_s3 == 5'd0);

    // SEQ-RST-007, the quiet-output clause of its Acceptance: at every edge at which that
    // sequencer's srst = 1 is sampled, each run's first edge included, its tx_pop, rx_push and
    // maccfg_we are all 0 -- such an edge is no tick edge of it, so it applies no instruction
    // there whatever its run carries. (Its stall = 4'b0000 at those same edges is
    // SEQ_EXE_004_srst_sN above, which SEQ-RST-007 states by citing SEQ-EXE-004.)
    if (srst_s0) SEQ_RST_007_quiet_s0: assert (!tx_pop_s0 && !rx_push_s0 && !maccfg_we_s0);
    if (srst_s1) SEQ_RST_007_quiet_s1: assert (!tx_pop_s1 && !rx_push_s1 && !maccfg_we_s1);
    if (srst_s2) SEQ_RST_007_quiet_s2: assert (!tx_pop_s2 && !rx_push_s2 && !maccfg_we_s2);
    if (srst_s3) SEQ_RST_007_quiet_s3: assert (!tx_pop_s3 && !rx_push_s3 && !maccfg_we_s3);
  end

  // ---------------------------------------------------------------------------
  // Covers: one per assertion above, each showing the signal that assertion pins held a
  // non-zero ("dirty") value beforehand, so no assertion holds vacuously of a design that
  // never sets it. Every assertion of every sequencer has its own cover: nothing here rests on
  // an argument from instance symmetry.
  //
  // The past_valid3 gate makes each witness a trace the design executed rather than a state it
  // powered up in: with the SEQ-RST-006 anchor forcing clear over edges 1-3, every signal below
  // reads its reset value at every edge the gate excludes, so a witness has to run a program
  // after the anchor is released and reach the dirty value from there. The requirements' own
  // "from any state" would admit the weaker power-up witness; this is the stronger reading.
  // ---------------------------------------------------------------------------
  always @(posedge clock) begin
    if (past_valid3 && past_clear) begin
      // SEQ-RST-001: pc was non-zero at the clear edge itself.
      COVER_SEQ_RST_001_dirty_s0: cover (pc_s0_d != 5'd0);
      COVER_SEQ_RST_001_dirty_s1: cover (pc_s1_d != 5'd0);
      COVER_SEQ_RST_001_dirty_s2: cover (pc_s2_d != 5'd0);
      COVER_SEQ_RST_001_dirty_s3: cover (pc_s3_d != 5'd0);

      // SEQ-RST-002: a delay tick was outstanding one edge before the clear edge. At the clear
      // edge itself SEQ-EXE-004 has already zeroed stall, hence the _dd copy.
      COVER_SEQ_RST_002_dirty_s0: cover (stall_s0_dd[1]);
      COVER_SEQ_RST_002_dirty_s1: cover (stall_s1_dd[1]);
      COVER_SEQ_RST_002_dirty_s2: cover (stall_s2_dd[1]);
      COVER_SEQ_RST_002_dirty_s3: cover (stall_s3_dd[1]);

      // SEQ-RST-004: one cover per assertion, so each of pin_out and pin_oe is shown non-zero
      // on its own rather than one witness discharging a disjunction over both.
      COVER_SEQ_RST_004_dirty_pin_out: cover (pin_out_d != 14'd0);
      COVER_SEQ_RST_004_dirty_pin_oe:  cover (pin_oe_d != 8'd0);

      // SEQ-RST-005
      COVER_SEQ_RST_005_dirty: cover (irq_flags_d != 8'h00);
    end

    // SEQ-EXE-004's three same-edge clauses: that sequencer carried a stall cause at the edge
    // before the clear / srst / run = 0 edge that zeroes it.
    COVER_SEQ_EXE_004_clear_dirty_s0: cover (clear && stall_s0_d != 4'b0000);
    COVER_SEQ_EXE_004_clear_dirty_s1: cover (clear && stall_s1_d != 4'b0000);
    COVER_SEQ_EXE_004_clear_dirty_s2: cover (clear && stall_s2_d != 4'b0000);
    COVER_SEQ_EXE_004_clear_dirty_s3: cover (clear && stall_s3_d != 4'b0000);
    COVER_SEQ_EXE_004_srst_dirty_s0: cover (srst_s0 && stall_s0_d != 4'b0000);
    COVER_SEQ_EXE_004_srst_dirty_s1: cover (srst_s1 && stall_s1_d != 4'b0000);
    COVER_SEQ_EXE_004_srst_dirty_s2: cover (srst_s2 && stall_s2_d != 4'b0000);
    COVER_SEQ_EXE_004_srst_dirty_s3: cover (srst_s3 && stall_s3_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s0: cover (!run_s0 && stall_s0_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s1: cover (!run_s1 && stall_s1_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s2: cover (!run_s2 && stall_s2_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s3: cover (!run_s3 && stall_s3_d != 4'b0000);

    // SEQ-RST-007's pc clause: pc was non-zero at the srst edge that opens the window.
    COVER_SEQ_RST_007_dirty_s0: cover (past_valid3 && past_srst_s0 && pc_s0_d != 5'd0);
    COVER_SEQ_RST_007_dirty_s1: cover (past_valid3 && past_srst_s1 && pc_s1_d != 5'd0);
    COVER_SEQ_RST_007_dirty_s2: cover (past_valid3 && past_srst_s2 && pc_s2_d != 5'd0);
    COVER_SEQ_RST_007_dirty_s3: cover (past_valid3 && past_srst_s3 && pc_s3_d != 5'd0);

    // SEQ-RST-007's quiet-output clause: the same sequencer did raise tx_pop, rx_push and
    // maccfg_we at edges its srst = 0 was sampled, so holding them at 0 under srst is a real
    // constraint. Three covers per sequencer, one per output the assertion conjoins.
    COVER_SEQ_RST_007_quiet_tx_pop_s0: cover (!srst_s0 && tx_pop_s0);
    COVER_SEQ_RST_007_quiet_tx_pop_s1: cover (!srst_s1 && tx_pop_s1);
    COVER_SEQ_RST_007_quiet_tx_pop_s2: cover (!srst_s2 && tx_pop_s2);
    COVER_SEQ_RST_007_quiet_tx_pop_s3: cover (!srst_s3 && tx_pop_s3);
    COVER_SEQ_RST_007_quiet_rx_push_s0: cover (!srst_s0 && rx_push_s0);
    COVER_SEQ_RST_007_quiet_rx_push_s1: cover (!srst_s1 && rx_push_s1);
    COVER_SEQ_RST_007_quiet_rx_push_s2: cover (!srst_s2 && rx_push_s2);
    COVER_SEQ_RST_007_quiet_rx_push_s3: cover (!srst_s3 && rx_push_s3);
    COVER_SEQ_RST_007_quiet_maccfg_we_s0: cover (!srst_s0 && maccfg_we_s0);
    COVER_SEQ_RST_007_quiet_maccfg_we_s1: cover (!srst_s1 && maccfg_we_s1);
    COVER_SEQ_RST_007_quiet_maccfg_we_s2: cover (!srst_s2 && maccfg_we_s2);
    COVER_SEQ_RST_007_quiet_maccfg_we_s3: cover (!srst_s3 && maccfg_we_s3);
  end

endmodule
