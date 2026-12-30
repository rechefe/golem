// Formal properties for golem_seq_array (spec/seq.md).
// Black-box harness: no internal signal is read, and every assertion is named after the
// requirement ID it checks. Every DUT port is connected except the outputs cfg_q_s0..s3 and
// pin_cfg_q, which only SEQ-RST-003 needs: seq_ref_props.v connects and checks them.
// Each sequencer also has a seq_stall_ref (below) for SEQ-EXE-004 and SEQ-REG-001.
// GOLEM_SEQ_MAC is defined by seq.sby where golem_seq_array has the MAC ports; without it the MAC
// ports, their properties (SEQ-MAC-*, SEQ-JMP-005, SEQ-IRQ-004's irq_set) and the trap are left
// out, until issue #301.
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
`ifdef GOLEM_SEQ_MAC
    ,

    // The MAC ports (spec/seq.md, "Interface"), free within SEQ-MAC-001's bounds.
    input wire [ 7:0] irq_set,
    input wire        claim_ref_s0,
    input wire        stf_we_s0,
    input wire        trap_s0,
    input wire [ 4:0] trap_pc_s0,
    input wire [ 1:0] chn_out_pins_s0,
    input wire        chn_in_bit_s0,

    input wire        claim_ref_s1,
    input wire        stf_we_s1,
    input wire        trap_s1,
    input wire [ 4:0] trap_pc_s1,
    input wire [ 1:0] chn_out_pins_s1,
    input wire        chn_in_bit_s1,

    input wire        claim_ref_s2,
    input wire        stf_we_s2,
    input wire        trap_s2,
    input wire [ 4:0] trap_pc_s2,
    input wire [ 1:0] chn_out_pins_s2,
    input wire        chn_in_bit_s2,

    input wire        claim_ref_s3,
    input wire        stf_we_s3,
    input wire        trap_s3,
    input wire [ 4:0] trap_pc_s3,
    input wire [ 1:0] chn_out_pins_s3,
    input wire        chn_in_bit_s3
`endif
);
  // SEQ-REG-001, first Acceptance clause ("pc is 5 bits wide in the generated Verilog"):
  // discharged by inspecting golem_seq_array's module header in src/golem.v (`output [4:0]
  // pc_s0`..`pc_s3`), which these wires mirror. No assertion checks it, and Yosys only warns on
  // a width mismatch. The third clause (who may write PC) is in seq_stall_ref; the second (each
  // pc addresses its own instruction memory) is a fact of the chip's wiring, checked by
  // test_seq_reg_001_each_pc_addresses_its_own_memory in test/test_top.py.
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

`ifdef GOLEM_SEQ_MAC
  wire [15:0] pin_in;
  wire chn_out_s0, chn_out_s1, chn_out_s2, chn_out_s3;
  wire chn_out_bit_s0, chn_out_bit_s1, chn_out_bit_s2, chn_out_bit_s3;
  wire chn_in_s0, chn_in_s1, chn_in_s2, chn_in_s3;
  wire chn_in_pin_s0, chn_in_pin_s1, chn_in_pin_s2, chn_in_pin_s3;
`endif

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
      .stf_we_s0(stf_we_s0),
      .trap_s0(trap_s0),
      .trap_pc_s0(trap_pc_s0),
      .chn_out_pins_s0(chn_out_pins_s0),
      .chn_in_bit_s0(chn_in_bit_s0),
      .chn_out_s0(chn_out_s0),
      .chn_out_bit_s0(chn_out_bit_s0),
      .chn_in_s0(chn_in_s0),
      .chn_in_pin_s0(chn_in_pin_s0),
      .claim_ref_s1(claim_ref_s1),
      .stf_we_s1(stf_we_s1),
      .trap_s1(trap_s1),
      .trap_pc_s1(trap_pc_s1),
      .chn_out_pins_s1(chn_out_pins_s1),
      .chn_in_bit_s1(chn_in_bit_s1),
      .chn_out_s1(chn_out_s1),
      .chn_out_bit_s1(chn_out_bit_s1),
      .chn_in_s1(chn_in_s1),
      .chn_in_pin_s1(chn_in_pin_s1),
      .claim_ref_s2(claim_ref_s2),
      .stf_we_s2(stf_we_s2),
      .trap_s2(trap_s2),
      .trap_pc_s2(trap_pc_s2),
      .chn_out_pins_s2(chn_out_pins_s2),
      .chn_in_bit_s2(chn_in_bit_s2),
      .chn_out_s2(chn_out_s2),
      .chn_out_bit_s2(chn_out_bit_s2),
      .chn_in_s2(chn_in_s2),
      .chn_in_pin_s2(chn_in_pin_s2),
      .claim_ref_s3(claim_ref_s3),
      .stf_we_s3(stf_we_s3),
      .trap_s3(trap_s3),
      .trap_pc_s3(trap_pc_s3),
      .chn_out_pins_s3(chn_out_pins_s3),
      .chn_in_bit_s3(chn_in_bit_s3),
      .chn_out_s3(chn_out_s3),
      .chn_out_bit_s3(chn_out_bit_s3),
      .chn_in_s3(chn_in_s3),
      .chn_in_pin_s3(chn_in_pin_s3),
      .irq_set(irq_set),
      .pin_in(pin_in),
`endif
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
  // Initialised to 0 so that no dirty cover is discharged by a free power-up value of a shadow.
  // The _dd copies of stall serve SEQ-RST-002: SEQ-EXE-004 has already zeroed stall at the
  // clear edge itself, so an outstanding delay tick is visible one edge before it.
  reg [4:0] pc_s0_d = 5'd0, pc_s1_d = 5'd0, pc_s2_d = 5'd0, pc_s3_d = 5'd0;
  reg [13:0] pin_out_d = 14'd0;
  reg [7:0] pin_oe_d = 8'd0;
  reg [7:0] irq_flags_d = 8'd0;
  reg [3:0] stall_s0_d = 4'd0, stall_s1_d = 4'd0, stall_s2_d = 4'd0, stall_s3_d = 4'd0;
  reg [3:0] stall_s0_dd = 4'd0, stall_s1_dd = 4'd0, stall_s2_dd = 4'd0, stall_s3_dd = 4'd0;
  reg tx_pop_s0_d = 1'b0, rx_push_s0_d = 1'b0, maccfg_we_s0_d = 1'b0;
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
  // SEQ-JMP-001: addr = instr[4:0] for a JMP word, captured the same cycle as past_opcode_sX
  // so the next edge's property can compare the branch target against it.
  reg [4:0] past_addr_s0, past_addr_s1, past_addr_s2, past_addr_s3;
  // SEQ-JMP-002: cond = instr[7:5], captured alongside past_addr_sX so the always (3'd0) row
  // can be checked without decoding the other seven, which do read internal state.
  reg [2:0] past_cond_s0, past_cond_s1, past_cond_s2, past_cond_s3;
  // SEQ-WAI-002: stall[2] one cycle back, so the pc-hold property reads "was the edge before
  // this one blocked" rather than "is this edge blocked" -- the edge an instruction first
  // becomes blocked can be the very edge PC just advanced onto it (stall[2] is evaluated
  // combinationally against the newly-arrived PC, same cycle the advance completes), so the
  // same-edge form false-fires there; reading stall[2] one cycle back, like past_applied_sX,
  // compares this edge's pc only against an edge that was already known to be held.
  reg past_stall2_s0, past_stall2_s1, past_stall2_s2, past_stall2_s3;
  always @(posedge clock) begin
    past_applied_s0 <= applied_s0;
    past_applied_s1 <= applied_s1;
    past_applied_s2 <= applied_s2;
    past_applied_s3 <= applied_s3;
    past_opcode_s0 <= instr_s0[15:13];
    past_opcode_s1 <= instr_s1[15:13];
    past_opcode_s2 <= instr_s2[15:13];
    past_opcode_s3 <= instr_s3[15:13];
    past_addr_s0 <= instr_s0[4:0];
    past_addr_s1 <= instr_s1[4:0];
    past_addr_s2 <= instr_s2[4:0];
    past_addr_s3 <= instr_s3[4:0];
    past_cond_s0 <= instr_s0[7:5];
    past_cond_s1 <= instr_s1[7:5];
    past_cond_s2 <= instr_s2[7:5];
    past_cond_s3 <= instr_s3[7:5];
    past_stall2_s0 <= stall_s0[2];
    past_stall2_s1 <= stall_s1[2];
    past_stall2_s2 <= stall_s2[2];
    past_stall2_s3 <= stall_s3[2];
  end

  // SEQ-JMP-002/SEQ-ENC-007: SIDE_WIDTH (cfg_wdata_sX[30:28], golem_seq_core's module header)
  // shadowed the way past_srst_sX shadows srst, so the always-taken check below can exclude the
  // reserved-SIDE_WIDTH route, the one case in which a JMP whose cond is "always" still falls
  // through. Like the real register (SEQ-RST-003), this resets only on clear, not on srst: the
  // configuration registers are this file's own reset clause, with no srst clause beside it.
  reg [2:0] side_width_s0 = 3'd0, side_width_s1 = 3'd0, side_width_s2 = 3'd0, side_width_s3 = 3'd0;
  always @(posedge clock) begin
    if (clear) begin
      side_width_s0 <= 3'd0;
      side_width_s1 <= 3'd0;
      side_width_s2 <= 3'd0;
      side_width_s3 <= 3'd0;
    end else begin
      if (cfg_we_s0) side_width_s0 <= cfg_wdata_s0[30:28];
      if (cfg_we_s1) side_width_s1 <= cfg_wdata_s1[30:28];
      if (cfg_we_s2) side_width_s2 <= cfg_wdata_s2[30:28];
      if (cfg_we_s3) side_width_s3 <= cfg_wdata_s3[30:28];
    end
  end
  wire side_width_reserved_s0 = (side_width_s0 == 3'd6) || (side_width_s0 == 3'd7);
  wire side_width_reserved_s1 = (side_width_s1 == 3'd6) || (side_width_s1 == 3'd7);
  wire side_width_reserved_s2 = (side_width_s2 == 3'd6) || (side_width_s2 == 3'd7);
  wire side_width_reserved_s3 = (side_width_s3 == 3'd6) || (side_width_s3 == 3'd7);
  reg past_side_width_reserved_s0, past_side_width_reserved_s1, past_side_width_reserved_s2,
      past_side_width_reserved_s3;
  always @(posedge clock) begin
    past_side_width_reserved_s0 <= side_width_reserved_s0;
    past_side_width_reserved_s1 <= side_width_reserved_s1;
    past_side_width_reserved_s2 <= side_width_reserved_s2;
    past_side_width_reserved_s3 <= side_width_reserved_s3;
  end

  // SEQ-PIN-009/010: the value a sequencer reads on each input pin. pin_settled excludes the
  // two edges after a clear, where TOP-RST-006 leaves the chain flip-flops unconstrained.
  reg [12:0] chain1 = 13'd0, chain2 = 13'd0, iinv = 13'd0, sdepth = 13'd0;
  reg past_clear2 = 1'b0;
  always @(posedge clock) begin
    chain1 <= prot_in;
    chain2 <= chain1;
    past_clear2 <= past_clear;
    if (clear) begin
      iinv   <= 13'd0;
      sdepth <= 13'd0;
    end else if (pin_cfg_we) begin
      iinv   <= pin_cfg_wdata[34:22];
      sdepth <= pin_cfg_wdata[47:35];
    end
  end
  wire [15:0] pin_value = {3'b000, ((sdepth & chain1) | (~sdepth & chain2)) ^ iinv};
  wire pin_settled = past_valid2 && !past_clear && !past_clear2;

  seq_stall_ref ref_s0 (
      .clock(clock), .clear(clear), .srst(srst_s0), .run(run_s0), .tick_en(tick_en_s0),
      .instr(instr_s0), .cfg_we(cfg_we_s0), .cfg_wdata(cfg_wdata_s0),
      .tx_empty(tx_empty_s0), .rx_full(rx_full_s0), .irq_flags(irq_flags),
      .mac_flags(mac_flags), .pin_value(pin_value), .pin_settled(pin_settled),
      .past_valid(past_valid), .past_valid3(past_valid3), .stall(stall_s0), .pc(pc_s0)
`ifdef GOLEM_SEQ_MAC
      , .claim_ref(claim_ref_s0), .trap(trap_s0), .trap_pc(trap_pc_s0)
`endif
  );
  seq_stall_ref ref_s1 (
      .clock(clock), .clear(clear), .srst(srst_s1), .run(run_s1), .tick_en(tick_en_s1),
      .instr(instr_s1), .cfg_we(cfg_we_s1), .cfg_wdata(cfg_wdata_s1),
      .tx_empty(tx_empty_s1), .rx_full(rx_full_s1), .irq_flags(irq_flags),
      .mac_flags(mac_flags), .pin_value(pin_value), .pin_settled(pin_settled),
      .past_valid(past_valid), .past_valid3(past_valid3), .stall(stall_s1), .pc(pc_s1)
`ifdef GOLEM_SEQ_MAC
      , .claim_ref(claim_ref_s1), .trap(trap_s1), .trap_pc(trap_pc_s1)
`endif
  );
  seq_stall_ref ref_s2 (
      .clock(clock), .clear(clear), .srst(srst_s2), .run(run_s2), .tick_en(tick_en_s2),
      .instr(instr_s2), .cfg_we(cfg_we_s2), .cfg_wdata(cfg_wdata_s2),
      .tx_empty(tx_empty_s2), .rx_full(rx_full_s2), .irq_flags(irq_flags),
      .mac_flags(mac_flags), .pin_value(pin_value), .pin_settled(pin_settled),
      .past_valid(past_valid), .past_valid3(past_valid3), .stall(stall_s2), .pc(pc_s2)
`ifdef GOLEM_SEQ_MAC
      , .claim_ref(claim_ref_s2), .trap(trap_s2), .trap_pc(trap_pc_s2)
`endif
  );
  seq_stall_ref ref_s3 (
      .clock(clock), .clear(clear), .srst(srst_s3), .run(run_s3), .tick_en(tick_en_s3),
      .instr(instr_s3), .cfg_we(cfg_we_s3), .cfg_wdata(cfg_wdata_s3),
      .tx_empty(tx_empty_s3), .rx_full(rx_full_s3), .irq_flags(irq_flags),
      .mac_flags(mac_flags), .pin_value(pin_value), .pin_settled(pin_settled),
      .past_valid(past_valid), .past_valid3(past_valid3), .stall(stall_s3), .pc(pc_s3)
`ifdef GOLEM_SEQ_MAC
      , .claim_ref(claim_ref_s3), .trap(trap_s3), .trap_pc(trap_pc_s3)
`endif
  );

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
    // SEQ-EXE-004, the run = 0 clause of the same sentence, also same-edge. Its srst = 1 clause
    // is SEQ_RST_007_stall_sX below.
    if (!run_s0) SEQ_EXE_004_run_s0: assert (stall_s0 == 4'b0000);
    if (!run_s1) SEQ_EXE_004_run_s1: assert (stall_s1 == 4'b0000);
    if (!run_s2) SEQ_EXE_004_run_s2: assert (stall_s2 == 4'b0000);
    if (!run_s3) SEQ_EXE_004_run_s3: assert (stall_s3 == 4'b0000);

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

    // SEQ-WAI-002: at every edge at which stall[2] (the wait cause) is sampled -- a blocked
    // WAIT (this requirement's own Statement) or a blocked IRQ wait (SEQ-IRQ-003), the two
    // causes stall[2] names -- no state effect of the instruction takes place: tx_pop, rx_push
    // and maccfg_we are all 0, a same-edge clause like SEQ-EXE-004's and SEQ-RST-007's above.
    // PC holds, a next-edge clause read against pc_sX_d the same way SEQ-EXE-002 reads it, so
    // it needs past_valid. This is decode-independent, like SEQ-ENC-001's domain check: it
    // holds whichever of the two causes set the bit, with no need to read src/idx/pol or which
    // flag. SEQ-WAI-001's blocking half -- which bit pol/src/idx select, and that the WAIT is
    // applied once it matches -- is SEQ_EXE_004_cause's (seq_stall_ref, below).
    if (stall_s0[2]) begin
      SEQ_WAI_002_tx_pop_s0:   assert (!tx_pop_s0);
      SEQ_WAI_002_rx_push_s0:  assert (!rx_push_s0);
      SEQ_WAI_002_maccfgwe_s0: assert (!maccfg_we_s0);
    end
    if (stall_s1[2]) begin
      SEQ_WAI_002_tx_pop_s1:   assert (!tx_pop_s1);
      SEQ_WAI_002_rx_push_s1:  assert (!rx_push_s1);
      SEQ_WAI_002_maccfgwe_s1: assert (!maccfg_we_s1);
    end
    if (stall_s2[2]) begin
      SEQ_WAI_002_tx_pop_s2:   assert (!tx_pop_s2);
      SEQ_WAI_002_rx_push_s2:  assert (!rx_push_s2);
      SEQ_WAI_002_maccfgwe_s2: assert (!maccfg_we_s2);
    end
    if (stall_s3[2]) begin
      SEQ_WAI_002_tx_pop_s3:   assert (!tx_pop_s3);
      SEQ_WAI_002_rx_push_s3:  assert (!rx_push_s3);
      SEQ_WAI_002_maccfgwe_s3: assert (!maccfg_we_s3);
    end
    // The pc-hold half reads stall[2] one cycle back (see past_stall2_sX's comment): if the
    // edge before this one was already blocked, this edge's pc has not moved from it.
    if (past_valid && past_stall2_s0) SEQ_WAI_002_pc_hold_s0: assert (pc_s0 == pc_s0_d);
    if (past_valid && past_stall2_s1) SEQ_WAI_002_pc_hold_s1: assert (pc_s1 == pc_s1_d);
    if (past_valid && past_stall2_s2) SEQ_WAI_002_pc_hold_s2: assert (pc_s2 == pc_s2_d);
    if (past_valid && past_stall2_s3) SEQ_WAI_002_pc_hold_s3: assert (pc_s3 == pc_s3_d);

    // SEQ-EXE-002: PC becomes (PC + 1) mod 32 at the applied edge, "except where SEQ-JMP-001
    // gives it a branch target instead" -- its own Statement's only exception, and PC is the
    // one state SEQ-MOV-003's destination table never names, so that exception is JMP
    // (instr[15:13] = 3'd0) alone. This is also the opcode map's only port-visible boundary
    // between JMP and the other seven mnemonics (SEQ-ENC-002). JMP's own branch-or-hold choice
    // (SEQ-JMP-001, below) stays with the cocotb comparison for six of SEQ-JMP-002's eight
    // conditions (!x, x--, !y, x!=y, !osre, pin), which read X, Y, osc or a synchronised pin.
    // The other two read only ports: always (3'd0) is checked below
    // (SEQ_JMP_002_always_taken_sX) and macflag (3'd7) in seq_mac_props.
    if (past_valid && past_applied_s0 && past_opcode_s0 != 3'd0)
      SEQ_EXE_002_pc_advance_s0: assert (pc_s0 == pc_s0_d + 5'd1);
    if (past_valid && past_applied_s1 && past_opcode_s1 != 3'd0)
      SEQ_EXE_002_pc_advance_s1: assert (pc_s1 == pc_s1_d + 5'd1);
    if (past_valid && past_applied_s2 && past_opcode_s2 != 3'd0)
      SEQ_EXE_002_pc_advance_s2: assert (pc_s2 == pc_s2_d + 5'd1);
    if (past_valid && past_applied_s3 && past_opcode_s3 != 3'd0)
      SEQ_EXE_002_pc_advance_s3: assert (pc_s3 == pc_s3_d + 5'd1);

    // SEQ-JMP-001: at the edge a JMP (opcode 3'd0) is applied, PC becomes addr where cond is
    // true and (PC + 1) mod 32 where it is false -- no third value. cond itself is SEQ-JMP-002's
    // domain and is not decoded here (see the note above); this is the domain check that holds
    // for whichever of the eight conditions fired, the same relationship SEQ-ENC-001's
    // stall-onehot0 check has to SEQ-EXE-004's four named causes.
    if (past_valid && past_applied_s0 && past_opcode_s0 == 3'd0)
      SEQ_JMP_001_pc_target_s0: assert (pc_s0 == past_addr_s0 || pc_s0 == pc_s0_d + 5'd1);
    if (past_valid && past_applied_s1 && past_opcode_s1 == 3'd0)
      SEQ_JMP_001_pc_target_s1: assert (pc_s1 == past_addr_s1 || pc_s1 == pc_s1_d + 5'd1);
    if (past_valid && past_applied_s2 && past_opcode_s2 == 3'd0)
      SEQ_JMP_001_pc_target_s2: assert (pc_s2 == past_addr_s2 || pc_s2 == pc_s2_d + 5'd1);
    if (past_valid && past_applied_s3 && past_opcode_s3 == 3'd0)
      SEQ_JMP_001_pc_target_s3: assert (pc_s3 == past_addr_s3 || pc_s3 == pc_s3_d + 5'd1);

    // SEQ-JMP-002: cond = always (3'd0) branches unconditionally -- the row reads instr[7:5]
    // alone, so the branch-taken half of SEQ-JMP-001's Statement is checkable for this one
    // condition without decoding X, Y, osre, prot_in or mac_flags. The reserved-SIDE_WIDTH
    // route is the one exception (SEQ-ENC-007): a JMP reached while SIDE_WIDTH is reserved
    // falls through "whether its condition holds or not", always included, so
    // past_side_width_reserved_sX must be excluded or this assertion would fire on a legitimate
    // fall-through.
    if (past_valid && past_applied_s0 && past_opcode_s0 == 3'd0 && past_cond_s0 == 3'd0 &&
        !past_side_width_reserved_s0)
      SEQ_JMP_002_always_taken_s0: assert (pc_s0 == past_addr_s0);
    if (past_valid && past_applied_s1 && past_opcode_s1 == 3'd0 && past_cond_s1 == 3'd0 &&
        !past_side_width_reserved_s1)
      SEQ_JMP_002_always_taken_s1: assert (pc_s1 == past_addr_s1);
    if (past_valid && past_applied_s2 && past_opcode_s2 == 3'd0 && past_cond_s2 == 3'd0 &&
        !past_side_width_reserved_s2)
      SEQ_JMP_002_always_taken_s2: assert (pc_s2 == past_addr_s2);
    if (past_valid && past_applied_s3 && past_opcode_s3 == 3'd0 && past_cond_s3 == 3'd0 &&
        !past_side_width_reserved_s3)
      SEQ_JMP_002_always_taken_s3: assert (pc_s3 == past_addr_s3);
  end

  // ---------------------------------------------------------------------------
  // Covers: every property's trigger is reachable (non-vacuity).
  // ---------------------------------------------------------------------------
  always @(posedge clock) begin
    COVER_SEQ_EXE_004_dirty: cover (clear && stall_s0_d != 4'b0000);

    // past_valid3: the SEQ-RST-006 anchor has been released, so each witness below is a state
    // the design reached by executing, not one it powered up in.
    if (past_valid3 && past_clear) begin
      COVER_SEQ_RST_001_dirty_s0: cover (pc_s0_d != 5'd0);
      COVER_SEQ_RST_001_dirty_s1: cover (pc_s1_d != 5'd0);
      COVER_SEQ_RST_001_dirty_s2: cover (pc_s2_d != 5'd0);
      COVER_SEQ_RST_001_dirty_s3: cover (pc_s3_d != 5'd0);

      // SEQ-RST-002: a delay tick was outstanding one edge before the clear edge.
      COVER_SEQ_RST_002_dirty_s0: cover (stall_s0_dd[1]);
      COVER_SEQ_RST_002_dirty_s1: cover (stall_s1_dd[1]);
      COVER_SEQ_RST_002_dirty_s2: cover (stall_s2_dd[1]);
      COVER_SEQ_RST_002_dirty_s3: cover (stall_s3_dd[1]);

      COVER_SEQ_RST_005_dirty:    cover (irq_flags_d != 8'h00);

      // SEQ-RST-004: one cover per assertion, since the disjunction witnesses only one of them.
      COVER_SEQ_RST_004_dirty:    cover (pin_out_d != 14'd0 || pin_oe_d != 8'd0);
      COVER_SEQ_RST_004_dirty_pin_out: cover (pin_out_d != 14'd0);
      COVER_SEQ_RST_004_dirty_pin_oe:  cover (pin_oe_d != 8'd0);
    end

    // SEQ-EXE-004, run = 0: a stall cause at the edge before, then tick_en = 0 (so stall[0]
    // would be owed) with clear and srst both 0, so that run alone is what zeroes it.
    COVER_SEQ_EXE_004_run_dirty_s0:
      cover (past_valid3 && !clear && !srst_s0 && !run_s0 && !tick_en_s0 && stall_s0_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s1:
      cover (past_valid3 && !clear && !srst_s1 && !run_s1 && !tick_en_s1 && stall_s1_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s2:
      cover (past_valid3 && !clear && !srst_s2 && !run_s2 && !tick_en_s2 && stall_s2_d != 4'b0000);
    COVER_SEQ_EXE_004_run_dirty_s3:
      cover (past_valid3 && !clear && !srst_s3 && !run_s3 && !tick_en_s3 && stall_s3_d != 4'b0000);

    // SEQ-RST-007: the run's first edge (srst_s0 this edge, not yet past_srst_s0) finds pc,
    // stall, tx_pop, rx_push and maccfg_we dirty from the edge before, so the window and the
    // same-edge clause both clamp a value that was not already at rest.
    if (past_valid3 && past_srst_s0) COVER_SEQ_RST_007_pc_dirty_s0: cover (pc_s0_d != 5'd0);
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

    // SEQ-WAI-001/SEQ-WAI-002: stall[2] is actually set somewhere in the trace, with tx_pop,
    // rx_push and maccfg_we dirty from the edge before, so the no-state-effect assertions
    // clamp values that were not already at rest.
    COVER_SEQ_WAI_002_dirty_s0: cover (stall_s0[2] && (tx_pop_s0_d || rx_push_s0_d ||
      maccfg_we_s0_d));

    // SEQ-WAI-002: the pc-hold half's own antecedent (the edge before this one already
    // blocked) is reached holding a pc that is not simply the reset value, distinct from the
    // no-state-effect cover above.
    COVER_SEQ_WAI_002_pc_hold_dirty_s0: cover (past_valid && past_stall2_s0 && pc_s0_d != 5'd0);

    // SEQ-JMP-001: both disjuncts of the pc-target property are reached, and distinctly from
    // each other (addr == pc + 1 would make either side indistinguishable from the other) --
    // a branch taken to addr = 0, a branch taken to addr = 31 (the Acceptance's "addr = 0 and
    // addr = 31 both reached"), and a branch not taken.
    COVER_SEQ_JMP_001_taken_addr0_s0: cover (past_valid && past_applied_s0 &&
      past_opcode_s0 == 3'd0 && past_addr_s0 == 5'd0 && pc_s0 == 5'd0 &&
      pc_s0_d + 5'd1 != 5'd0);
    COVER_SEQ_JMP_001_taken_addr31_s0: cover (past_valid && past_applied_s0 &&
      past_opcode_s0 == 3'd0 && past_addr_s0 == 5'd31 && pc_s0 == 5'd31 &&
      pc_s0_d + 5'd1 != 5'd31);
    COVER_SEQ_JMP_001_not_taken_s0: cover (past_valid && past_applied_s0 &&
      past_opcode_s0 == 3'd0 && pc_s0 == pc_s0_d + 5'd1 && past_addr_s0 != pc_s0_d + 5'd1);

    // SEQ-JMP-002: the always-taken assertion's antecedent is reached with SIDE_WIDTH legal,
    // and the branch is observably taken -- addr differs from the fall-through pc + 1, so a
    // design that ignored cond entirely (and thus never produced this disjunct distinctly from
    // SEQ-JMP-001's own covers) could not pass this cover vacuously.
    COVER_SEQ_JMP_002_always_taken_s0: cover (past_valid && past_applied_s0 &&
      past_opcode_s0 == 3'd0 && past_cond_s0 == 3'd0 && !past_side_width_reserved_s0 &&
      pc_s0 == past_addr_s0 && past_addr_s0 != pc_s0_d + 5'd1);
  end


`ifdef GOLEM_SEQ_MAC
  // ---------------------------------------------------------------------------
  // The MAC interface (SEQ-MAC-*)
  // ---------------------------------------------------------------------------
  reg past2_clear = 1'b0;
  reg past_pin_cfg_we = 1'b0, past2_pin_cfg_we = 1'b0;
  // Shadows of the per-pin configuration (SEQ-RST-003: reset on clear only).
  reg [7:0] od = 8'd0;
  reg [13:0] oinv = 14'd0;
  reg [12:0] iinv = 13'd0, sdepth = 13'd0;
  reg [12:0] prot_in_d1, prot_in_d2;
  reg [7:0] past_irq_set, past_irq_host_clr;
  always @(posedge clock) begin
    past2_clear <= past_clear;
    past_pin_cfg_we <= pin_cfg_we;
    past2_pin_cfg_we <= past_pin_cfg_we;
    if (clear) begin
      od <= 8'd0;
      oinv <= 14'd0;
      iinv <= 13'd0;
      sdepth <= 13'd0;
    end else if (pin_cfg_we) begin
      od <= pin_cfg_wdata[7:0];
      oinv <= pin_cfg_wdata[21:8];
      iinv <= pin_cfg_wdata[34:22];
      sdepth <= pin_cfg_wdata[47:35];
    end
    prot_in_d1 <= prot_in;
    prot_in_d2 <= prot_in_d1;
    past_irq_set <= irq_set;
    past_irq_host_clr <= irq_host_clr;
  end
  // SEQ-EXE-006's Acceptance leaves pin_in out for two edges after each clear = 1 edge.
  wire chain_settled = past_valid3 && !past_clear && !past2_clear;
  wire [12:0] synced = (sdepth & prot_in_d1) | (~sdepth & prot_in_d2);

  always @(posedge clock) begin
    // SEQ-MAC-004: each pin after its synchroniser and input invert; no pin above index 12.
    if (past_valid) SEQ_MAC_004_unmapped: assert (pin_in[15:13] == 3'd0);
    if (chain_settled) SEQ_MAC_004_pin_in: assert (pin_in[12:0] == (synced ^ iinv));
    COVER_SEQ_MAC_004_both_depths_inverted: cover (chain_settled && sdepth[0] && !sdepth[1] &&
      iinv[0] && iinv[1] && pin_in[0] && !pin_in[1] && prot_in_d1[0] != prot_in_d2[0]);

    // SEQ-IRQ-004/SEQ-IRQ-005: irq_set sets its flag whatever else writes it; only reset beats it.
    if (past_valid && !past_clear)
      SEQ_IRQ_004_irq_set: assert ((irq_flags & past_irq_set) == past_irq_set);
    COVER_SEQ_IRQ_004_set_beats_host_clear: cover (past_valid && !past_clear &&
      past_irq_set[3] && past_irq_host_clr[3] && irq_flags[3]);
  end

  seq_mac_props mac_s0 (
      .clock(clock), .clear(clear), .past_valid(past_valid), .past_clear(past_clear),
      .past2_clear(past2_clear), .chain_settled(chain_settled),
      .srst(srst_s0), .run(run_s0), .tick_en(tick_en_s0), .instr(instr_s0),
      .cfg_we(cfg_we_s0), .cfg_wdata(cfg_wdata_s0), .mac_flags(mac_flags),
      .claim_ref(claim_ref_s0), .stf_we(stf_we_s0), .trap(trap_s0), .trap_pc(trap_pc_s0),
      .chn_out_pins(chn_out_pins_s0), .pc(pc_s0), .stall(stall_s0), .tx_pop(tx_pop_s0),
      .rx_push(rx_push_s0), .maccfg_we(maccfg_we_s0), .chn_out(chn_out_s0), .chn_in(chn_in_s0),
      .chn_in_pin(chn_in_pin_s0), .pin_in(pin_in), .pin_out(pin_out), .od(od), .oinv(oinv),
      .past_pin_cfg_we(past_pin_cfg_we), .past2_pin_cfg_we(past2_pin_cfg_we),
      .lower_quiet(1'b1)
  );

  seq_mac_props mac_s1 (
      .clock(clock), .clear(clear), .past_valid(past_valid), .past_clear(past_clear),
      .past2_clear(past2_clear), .chain_settled(chain_settled),
      .srst(srst_s1), .run(run_s1), .tick_en(tick_en_s1), .instr(instr_s1),
      .cfg_we(cfg_we_s1), .cfg_wdata(cfg_wdata_s1), .mac_flags(mac_flags),
      .claim_ref(claim_ref_s1), .stf_we(stf_we_s1), .trap(trap_s1), .trap_pc(trap_pc_s1),
      .chn_out_pins(chn_out_pins_s1), .pc(pc_s1), .stall(stall_s1), .tx_pop(tx_pop_s1),
      .rx_push(rx_push_s1), .maccfg_we(maccfg_we_s1), .chn_out(chn_out_s1), .chn_in(chn_in_s1),
      .chn_in_pin(chn_in_pin_s1), .pin_in(pin_in), .pin_out(pin_out), .od(od), .oinv(oinv),
      .past_pin_cfg_we(past_pin_cfg_we), .past2_pin_cfg_we(past2_pin_cfg_we),
      .lower_quiet(!tick_en_s0 && !stf_we_s0)
  );

  seq_mac_props mac_s2 (
      .clock(clock), .clear(clear), .past_valid(past_valid), .past_clear(past_clear),
      .past2_clear(past2_clear), .chain_settled(chain_settled),
      .srst(srst_s2), .run(run_s2), .tick_en(tick_en_s2), .instr(instr_s2),
      .cfg_we(cfg_we_s2), .cfg_wdata(cfg_wdata_s2), .mac_flags(mac_flags),
      .claim_ref(claim_ref_s2), .stf_we(stf_we_s2), .trap(trap_s2), .trap_pc(trap_pc_s2),
      .chn_out_pins(chn_out_pins_s2), .pc(pc_s2), .stall(stall_s2), .tx_pop(tx_pop_s2),
      .rx_push(rx_push_s2), .maccfg_we(maccfg_we_s2), .chn_out(chn_out_s2), .chn_in(chn_in_s2),
      .chn_in_pin(chn_in_pin_s2), .pin_in(pin_in), .pin_out(pin_out), .od(od), .oinv(oinv),
      .past_pin_cfg_we(past_pin_cfg_we), .past2_pin_cfg_we(past2_pin_cfg_we),
      .lower_quiet(!tick_en_s0 && !stf_we_s0 && !tick_en_s1 && !stf_we_s1)
  );

  seq_mac_props mac_s3 (
      .clock(clock), .clear(clear), .past_valid(past_valid), .past_clear(past_clear),
      .past2_clear(past2_clear), .chain_settled(chain_settled),
      .srst(srst_s3), .run(run_s3), .tick_en(tick_en_s3), .instr(instr_s3),
      .cfg_we(cfg_we_s3), .cfg_wdata(cfg_wdata_s3), .mac_flags(mac_flags),
      .claim_ref(claim_ref_s3), .stf_we(stf_we_s3), .trap(trap_s3), .trap_pc(trap_pc_s3),
      .chn_out_pins(chn_out_pins_s3), .pc(pc_s3), .stall(stall_s3), .tx_pop(tx_pop_s3),
      .rx_push(rx_push_s3), .maccfg_we(maccfg_we_s3), .chn_out(chn_out_s3), .chn_in(chn_in_s3),
      .chn_in_pin(chn_in_pin_s3), .pin_in(pin_in), .pin_out(pin_out), .od(od), .oinv(oinv),
      .past_pin_cfg_we(past_pin_cfg_we), .past2_pin_cfg_we(past2_pin_cfg_we),
      .lower_quiet(!tick_en_s0 && !stf_we_s0 && !tick_en_s1 && !stf_we_s1 && !tick_en_s2 && !stf_we_s2)
  );
`endif

endmodule

// One sequencer's share of the MAC interface, instantiated per sequencer by `seq_formal`.
module seq_mac_props (
    input wire        clock,
    input wire        clear,
    input wire        past_valid,
    input wire        past_clear,
    input wire        past2_clear,
    input wire        chain_settled,
    input wire        srst,
    input wire        run,
    input wire        tick_en,
    input wire [15:0] instr,
    input wire        cfg_we,
    input wire [45:0] cfg_wdata,
    input wire [ 7:0] mac_flags,
    input wire        claim_ref,
    input wire        stf_we,
    input wire        trap,
    input wire [ 4:0] trap_pc,
    input wire [ 1:0] chn_out_pins,
    input wire [ 4:0] pc,
    input wire [ 3:0] stall,
    input wire        tx_pop,
    input wire        rx_push,
    input wire        maccfg_we,
    input wire        chn_out,
    input wire        chn_in,
    input wire        chn_in_pin,
    input wire [15:0] pin_in,
    input wire [13:0] pin_out,
    input wire [ 7:0] od,
    input wire [13:0] oinv,
    input wire        past_pin_cfg_we,
    input wire        past2_pin_cfg_we,
    // No lower-numbered sequencer can write a pin at this edge (SEQ-PIN-006).
    input wire        lower_quiet
);
  // SEQ-MAC-001: the two bounds the chain and stuffer keep to.
  always @(*) begin
    assume (!(trap || stf_we) || !tick_en);
    assume (!stf_we || (!clear && !srst && run));
  end

  // Shadows of this sequencer's configuration (SEQ-RST-003).
  reg [3:0] out_base = 4'd0, out_width = 4'd0, in_base = 4'd0, in_width = 4'd0;
  reg [2:0] side_width = 3'd0;
  always @(posedge clock) begin
    if (clear) begin
      out_base <= 4'd0;
      out_width <= 4'd0;
      in_base <= 4'd0;
      in_width <= 4'd0;
      side_width <= 3'd0;
    end else if (cfg_we) begin
      out_base <= cfg_wdata[3:0];
      out_width <= cfg_wdata[7:4];
      in_base <= cfg_wdata[19:16];
      in_width <= cfg_wdata[23:20];
      side_width <= cfg_wdata[30:28];
    end
  end
  wire reserved_width = side_width >= 3'd6;

  wire live = !clear && !srst && run;
  wire applied = live && stall == 4'b0000;
  wire trapping = live && trap;
  wire out_pins_1 = instr[15:13] == 3'd3 && instr[7:5] == 3'd0 && instr[4:0] == 5'd1;
  wire in_pins_1 = instr[15:13] == 3'd2 && instr[7:5] == 3'd0 && instr[4:0] == 5'd1;
  // SEQ-JMP-005: flag 7 is this sequencer's claim_ref; mac_flags[7] is never read.
  wire [7:0] flags = {claim_ref, mac_flags[6:0]};
  wire jmp_macflag = instr[15:13] == 3'd0 && instr[7:5] == 3'd7;
  wire jmp_taken = flags[instr[10:8]] == instr[12];
  wire wait_macflag = instr[15:13] == 3'd1 && instr[6:5] == 2'd2;
  wire irq_wait = instr[15:13] == 3'd6 && !instr[7] && instr[6];

  // The OUT group of the edge being sampled, as a mask and the value the chain gives each pin.
  reg [13:0] group, group_value;
  integer p;
  reg [3:0] offset;
  always @(*) begin
    for (p = 0; p < 14; p = p + 1) begin
      offset = p[3:0] - out_base;
      group[p] = offset < out_width;
      group_value[p] = offset == 4'd0 ? chn_out_pins[0] : offset == 4'd1 ? chn_out_pins[1] : 1'b0;
      if (p < 8 && od[p]) group_value[p] = 1'b0;  // SEQ-PIN-007
      group_value[p] = group_value[p] ^ oinv[p];  // SEQ-PIN-008
    end
  end

  reg past_stf_we = 1'b0, past_chn_write = 1'b0, past_trapping = 1'b0, past_halted_trap = 1'b0;
  reg past_jmp_macflag = 1'b0, past_jmp_taken, past_claim_ref, past_flag7, past_jmp_i7;
  reg [13:0] past_group, past_group_value, past_pin_out;
  reg [4:0] past_pc, past_addr, past_trap_pc;
  // Set by a trap, cleared at this sequencer's next tick edge (SEQ-MAC-006).
  reg fresh = 1'b0;
  always @(posedge clock) begin
    past_stf_we <= stf_we && lower_quiet;
    past_chn_write <= chn_out && side_width == 3'd0 && lower_quiet;
    past_trapping <= trapping;
    past_halted_trap <= !clear && !srst && !run && trap;
    past_jmp_macflag <= applied && jmp_macflag && !reserved_width;
    past_jmp_taken <= jmp_taken;
    past_jmp_i7 <= instr[10:8] == 3'd7;
    past_claim_ref <= claim_ref;
    past_flag7 <= mac_flags[7];
    past_group <= group;
    past_group_value <= group_value;
    past_pin_out <= pin_out;
    past_pc <= pc;
    past_addr <= instr[4:0];
    past_trap_pc <= trap_pc;
    if (clear || srst) fresh <= 1'b0;
    else if (trapping) fresh <= 1'b1;
    else if (run && tick_en) fresh <= 1'b0;
  end

  // A pin write is compared only where no pin configuration write moved the value under it.
  wire pins_comparable = past_valid && !past_clear && !past2_clear && !past_pin_cfg_we &&
    !past2_pin_cfg_we;

  always @(posedge clock) begin
    // SEQ-MAC-002/SEQ-MAC-003: the chain strobes mark exactly the applied OUT pins, 1 and IN
    // pins, 1 -- none while blocked, delayed, between ticks, reset or under a reserved SIDE_WIDTH.
    if (past_valid) begin
      SEQ_MAC_002_chn_out: assert (chn_out == (applied && out_pins_1 && !reserved_width));
      SEQ_MAC_003_chn_in: assert (chn_in == (applied && in_pins_1 && !reserved_width));
    end
    // SEQ-MAC-003: chn_in_pin is bit 0 of the IN-pins value at every edge.
    if (chain_settled)
      SEQ_MAC_003_chn_in_pin: assert (chn_in_pin == (in_width != 4'd0 && pin_in[in_base]));

    // SEQ-MAC-002/SEQ-MAC-005: the OUT group takes chn_out_pins, at pins 0 and 1, 0 above.
    if (pins_comparable && past_chn_write)
      SEQ_MAC_002_out_group: assert ((pin_out & past_group) == (past_group_value & past_group));
    if (pins_comparable && past_stf_we)
      SEQ_MAC_005_out_group: assert ((pin_out & past_group) == (past_group_value & past_group));
    // SEQ-MAC-005: the stuffer's write moves no PC.
    if (past_valid && past_stf_we && !past_clear && !past_trapping)
      SEQ_MAC_005_pc_hold: assert (pc == past_pc);

    // SEQ-MAC-006: the trap edge applies nothing; PC is trap_pc; the next tick is a first tick.
    if (trapping) begin
      SEQ_MAC_006_stall: assert (stall == 4'b0001);
      SEQ_MAC_006_no_effect: assert (!tx_pop && !rx_push && !maccfg_we && !chn_out && !chn_in);
    end
    if (past_valid && past_trapping) SEQ_MAC_006_pc: assert (pc == past_trap_pc);
    if (past_valid && past_halted_trap) SEQ_MAC_006_needs_run: assert (pc == past_pc);
    if (fresh && live && tick_en) begin
      SEQ_MAC_006_delay_dropped: assert (!stall[1]);
      if (irq_wait && !reserved_width) SEQ_MAC_006_first_tick: assert (stall == 4'b0100);
    end

    // SEQ-JMP-005: JMP macflag i branches on flag i, claim_ref at 7.
    if (past_valid && past_jmp_macflag)
      SEQ_JMP_005_macflag: assert (pc == (past_jmp_taken ? past_addr : past_pc + 5'd1));
    // SEQ-WAI-001: WAIT macflag blocks exactly while that flag differs from pol.
    if (past_valid && live && tick_en && !stall[1] && wait_macflag && !reserved_width)
      SEQ_WAI_001_macflag: assert (stall[2] == (flags[instr[2:0]] != instr[7]));
  end

  always @(posedge clock) begin
    COVER_SEQ_MAC_002_chn_out: cover (past_valid && chn_out);
    COVER_SEQ_MAC_002_blocked: cover (past_valid && live && out_pins_1 && stall[3]);
    COVER_SEQ_MAC_002_out_group: cover (pins_comparable && past_chn_write &&
      (pin_out & past_group) != (past_pin_out & past_group));
    COVER_SEQ_MAC_003_chn_in: cover (past_valid && chn_in);
    COVER_SEQ_MAC_003_chn_in_pin: cover (chain_settled && chn_in_pin && in_base != 4'd0);
    COVER_SEQ_MAC_005_out_group: cover (pins_comparable && past_stf_we &&
      (pin_out & past_group) != (past_pin_out & past_group) && out_width >= 4'd2);
    COVER_SEQ_MAC_005_reserved_width: cover (pins_comparable && past_stf_we && reserved_width &&
      (pin_out & past_group) != (past_pin_out & past_group));
    COVER_SEQ_MAC_006_needs_run: cover (past_valid && past_halted_trap && past_trap_pc != past_pc);
    COVER_SEQ_MAC_006_first_tick: cover (fresh && live && tick_en && irq_wait && !reserved_width);
    COVER_SEQ_JMP_005_taken_by_claim_ref: cover (past_valid && past_jmp_macflag && past_jmp_i7 &&
      past_claim_ref && !past_flag7 && past_jmp_taken && pc != past_pc + 5'd1);
    COVER_SEQ_JMP_005_flag7_ignored: cover (past_valid && past_jmp_macflag && past_jmp_i7 &&
      !past_claim_ref && past_flag7 && !past_jmp_taken && past_addr != past_pc + 5'd1 &&
      pc == past_pc + 5'd1);
    COVER_SEQ_WAI_001_claim_ref_releases: cover (past_valid && applied && wait_macflag &&
      instr[2:0] == 3'd7 && instr[7] && claim_ref && !mac_flags[7]);
    COVER_SEQ_WAI_001_flag7_blocks: cover (past_valid && live && wait_macflag && stall[2] &&
      instr[2:0] == 3'd7 && instr[7] && !claim_ref && mac_flags[7]);
  end

endmodule

// One sequencer's state as SEQ-EXE-004's table reads it, rebuilt from the port history by the
// spec's own rules. Updates follow the design's stall = 0 as "applied", which the cause
// assertion itself pins, so the two cannot drift apart unnoticed.
module seq_stall_ref (
    input wire        clock,
    input wire        clear,
    input wire        srst,
    input wire        run,
    input wire        tick_en,
    input wire [15:0] instr,
    input wire        cfg_we,
    input wire [45:0] cfg_wdata,
    input wire        tx_empty,
    input wire        rx_full,
    input wire [ 7:0] irq_flags,
    input wire [ 7:0] mac_flags,
    input wire [15:0] pin_value,
    input wire        pin_settled,
    input wire        past_valid,
    input wire        past_valid3,
    input wire [ 3:0] stall,
    input wire [ 4:0] pc
`ifdef GOLEM_SEQ_MAC
    ,
    input wire        claim_ref,
    input wire        trap,
    input wire [ 4:0] trap_pc
`endif
);
  // Configuration registers, reset on clear only (SEQ-RST-003). A threshold of 0 means 32.
  reg [2:0] side_width = 3'd0;
  reg [4:0] pull_field = 5'd0, push_field = 5'd0;
  reg autopull = 1'b0, autopush = 1'b0;
  always @(posedge clock) begin
    if (clear) begin
      side_width <= 3'd0;
      pull_field <= 5'd0;
      push_field <= 5'd0;
      autopull   <= 1'b0;
      autopush   <= 1'b0;
    end else if (cfg_we) begin
      side_width <= cfg_wdata[30:28];
      pull_field <= cfg_wdata[38:34];
      push_field <= cfg_wdata[43:39];
      autopull   <= cfg_wdata[44];
      autopush   <= cfg_wdata[45];
    end
  end
  wire [5:0] pull_thresh = {pull_field == 5'd0, pull_field};
  wire [5:0] push_thresh = {push_field == 5'd0, push_field};

  // Decode (SEQ-ENC-002, SEQ-ENC-007).
  wire [2:0] opcode = instr[15:13];
  wire reserved_width = side_width == 3'd6 || side_width == 3'd7;
  reg reserved_field;
  always @(*) begin
    case (opcode)
      3'd1: reserved_field = instr[6:5] == 2'd3;
      3'd2: reserved_field = instr[7];
      3'd3, 3'd7: reserved_field = instr[7:6] == 2'b11;
      3'd5: reserved_field = instr[7:6] == 2'b11 || instr[4:3] == 2'd3 || instr[2:0] == 3'd7;
      default: reserved_field = 1'b0;
    endcase
  end
  wire reserved = reserved_width || reserved_field;

  wire is_wait = !reserved && opcode == 3'd1;
  wire is_in   = !reserved && opcode == 3'd2;
  wire is_out  = !reserved && opcode == 3'd3;
  wire is_push = !reserved && opcode == 3'd4 && !instr[7];
  wire is_pull = !reserved && opcode == 3'd4 && instr[7];
  wire mov_isr = !reserved && opcode == 3'd5 && instr[7:5] == 3'd4;
  wire mov_osr = !reserved && opcode == 3'd5 && instr[7:5] == 3'd5;
  wire irq_wait = !reserved && opcode == 3'd6 && !instr[7] && instr[6];

  // SEQ-ENC-003/006: the delay field; none for JMP pin/macflag or a reserved SIDE_WIDTH.
  wire jmp_pin_mac = opcode == 3'd0 && (instr[7:5] == 3'd6 || instr[7:5] == 3'd7);
  wire [4:0] delay_field =
      (reserved_width || jmp_pin_mac) ? 5'd0 : instr[12:8] & (5'h1f >> side_width);

  // Sequencer state the table reads.
  reg [4:0] delay = 5'd0;      // SEQ-EXE-003: delay ticks outstanding
  // Its first tick edge has passed; positional, not tied to the word presented (SEQ-ENC-005).
  reg presented = 1'b0;
  reg [5:0] osc = 6'd32, isc = 6'd0;

  // SEQ-REG-003/004/005/006, SEQ-FIO-002/003/004.
  wire autopull_now =
      !reserved && autopull && osc >= pull_thresh && !tx_empty && !is_pull && !mov_osr;
  wire [5:0] osc_refilled = autopull_now ? 6'd0 : osc;
  wire [6:0] count = {instr[4:0] == 5'd0, 1'b0, instr[4:0]};
  wire [6:0] osc_sum = {1'b0, osc_refilled} + count;
  wire [6:0] isc_sum = {1'b0, isc} + count;
  wire pull_runs = is_pull && !(instr[6] && osc < pull_thresh);
  wire push_runs = is_push && !(instr[6] && isc < push_thresh);
  wire [5:0] osc_next =
      is_out ? (osc_sum > 7'd32 ? 6'd32 : osc_sum[5:0]) :
      ((pull_runs && !tx_empty) || mov_osr) ? 6'd0 : osc_refilled;
  wire [5:0] isc_own =
      is_in ? (isc_sum > 7'd32 ? 6'd32 : isc_sum[5:0]) :
      (push_runs || mov_isr) ? 6'd0 : isc;
  wire autopush_due = !reserved && autopush && isc_own >= push_thresh;
  wire [5:0] isc_next = (autopush_due && !rx_full) ? 6'd0 : isc_own;

  // SEQ-WAI-001/SEQ-JMP-005: flag 7 is claim_ref. SEQ-MAC-006: the trap edge. Without the ports,
  // WAIT on flag 7 is left to the cocotb comparison and there is no trap.
`ifdef GOLEM_SEQ_MAC
  wire [7:0] flags = {claim_ref, mac_flags[6:0]};
  wire flag7_unpinned = 1'b0;
  wire trapping = !clear && !srst && run && trap;
`else
  wire [7:0] flags = mac_flags;
  wire flag7_unpinned = 1'b1;
  wire trapping = 1'b0;
  wire [4:0] trap_pc = 5'd0;
`endif

  // The two blocking causes.
  reg wait_bit;
  always @(*) begin
    case (instr[6:5])
      2'd0: wait_bit = pin_value[instr[3:0]];
      2'd1: wait_bit = irq_flags[instr[2:0]];
      default: wait_bit = flags[instr[2:0]];
    endcase
  end
  wire wait_blocked = (is_wait && wait_bit != instr[7]) ||
      (irq_wait && (!presented || irq_flags[instr[5:3]]));
  wire fifo_blocked =
      (push_runs && instr[5] && rx_full) ||
      (pull_runs && instr[5] && tx_empty) ||
      (is_out && autopull && osc >= pull_thresh && tx_empty) ||
      (autopush_due && rx_full);

  // Where stall[2] cannot be decided from the ports: claim_ref where it has no port, and the
  // chain stages just after a clear, which carry no required value (TOP-RST-006).
  wire wait_unpinned =
      (flag7_unpinned && is_wait && instr[6:5] == 2'd2 && instr[2:0] == 3'd7) ||
      (is_wait && instr[6:5] == 2'd0 && !pin_settled);

  wire [3:0] unblocked = fifo_blocked ? 4'b1000 : 4'b0000;
  wire [3:0] expected =
      !tick_en ? 4'b0001 : delay != 5'd0 ? 4'b0010 : wait_blocked ? 4'b0100 : unblocked;

  wire running = !clear && !srst && run;

  always @(posedge clock) begin
    if (clear || srst) begin
      delay     <= 5'd0;
      presented <= 1'b0;
      osc       <= 6'd32;
      isc       <= 6'd0;
    end else if (trapping) begin
      // SEQ-MAC-006: the delay is dropped and the next tick edge is a first tick.
      delay     <= 5'd0;
      presented <= 1'b0;
    end else if (run && tick_en) begin
      if (delay != 5'd0) begin
        delay <= delay - 5'd1;
      end else if (stall == 4'b0000) begin
        delay     <= delay_field;
        presented <= 1'b0;
        osc       <= osc_next;
        isc       <= isc_next;
      end else begin
        presented <= 1'b1;
      end
    end
  end

  // SEQ-REG-001: what was sampled at the edge before, for the PC writer list.
  reg past_reset = 1'b0, past_applied = 1'b0, past_trapping = 1'b0;
  reg [4:0] past_trap_pc = 5'd0;
  reg [2:0] past_opcode = 3'd0;
  reg [4:0] past_addr = 5'd0, past_pc = 5'd0;
  always @(posedge clock) begin
    past_reset   <= clear || srst;
    past_applied <= running && stall == 4'b0000;
    past_trapping <= trapping;
    past_trap_pc <= trap_pc;
    past_opcode  <= opcode;
    past_addr    <= instr[4:0];
    past_pc      <= pc;
  end

  always @(posedge clock) begin
    // SEQ-EXE-004, first paragraph: the first cause in the table that holds, and no bit on an
    // applied edge.
    if (running) begin
      if (!tick_en || delay != 5'd0 || !wait_unpinned)
        SEQ_EXE_004_cause: assert (stall == expected);
      else
        SEQ_EXE_004_cause_unpinned: assert (stall == 4'b0100 || stall == unblocked);
    end

    // SEQ-REG-001, third Acceptance clause: reset, SEQ-EXE-002, SEQ-JMP-001 and the deadline
    // trap (SEQ-MAC-006, where it has a port) are PC's only writers.
    if (past_valid) begin
      if (past_reset) SEQ_REG_001_pc_reset: assert (pc == 5'd0);
      else if (past_trapping) SEQ_REG_001_pc_trap: assert (pc == past_trap_pc);
      else if (!past_applied) SEQ_REG_001_pc_hold: assert (pc == past_pc);
      else if (past_opcode != 3'd0) SEQ_REG_001_pc_increment: assert (pc == past_pc + 5'd1);
      else SEQ_REG_001_pc_jmp: assert (pc == past_addr || pc == past_pc + 5'd1);
    end
  end

  wire witness = past_valid3 && running;
  always @(posedge clock) begin
    // Each cause, and each priority with a lower row holding at the same edge.
    COVER_SEQ_EXE_004_applied: cover (witness && stall == 4'b0000);
    COVER_SEQ_EXE_004_tick_over_wait: cover (witness && !tick_en && wait_blocked && stall == 4'b0001);
    COVER_SEQ_EXE_004_delay_over_fifo:
      cover (witness && tick_en && delay != 5'd0 && fifo_blocked && stall == 4'b0010);
    COVER_SEQ_EXE_004_wait_over_fifo: cover (witness && fifo_blocked && stall == 4'b0100);
    COVER_SEQ_EXE_004_wait_pin:
      cover (witness && is_wait && instr[6:5] == 2'd0 && pin_settled && stall == 4'b0100);
    COVER_SEQ_EXE_004_wait_irq: cover (witness && is_wait && instr[6:5] == 2'd1 && stall == 4'b0100);
    COVER_SEQ_EXE_004_wait_macflag:
      cover (witness && is_wait && instr[6:5] == 2'd2 && instr[2:0] != 3'd7 && stall == 4'b0100);
    COVER_SEQ_EXE_004_wait_macflag7:
      cover (witness && is_wait && instr[6:5] == 2'd2 && instr[2:0] == 3'd7 && stall == 4'b0100);
    COVER_SEQ_EXE_004_irqwait_first:
      cover (witness && irq_wait && !presented && !irq_flags[instr[5:3]] && stall == 4'b0100);
    COVER_SEQ_EXE_004_irqwait_held:
      cover (witness && irq_wait && presented && irq_flags[instr[5:3]] && stall == 4'b0100);
    COVER_SEQ_EXE_004_irqwait_released:
      cover (witness && irq_wait && presented && stall == 4'b0000);
    COVER_SEQ_EXE_004_fifo_push: cover (witness && push_runs && stall == 4'b1000);
    COVER_SEQ_EXE_004_fifo_pull: cover (witness && pull_runs && stall == 4'b1000);
    COVER_SEQ_EXE_004_fifo_out_autopull: cover (witness && is_out && !autopush_due && stall == 4'b1000);
    COVER_SEQ_EXE_004_fifo_autopush: cover (witness && is_in && autopush_due && stall == 4'b1000);

`ifdef GOLEM_SEQ_MAC
    COVER_SEQ_REG_001_pc_trap:
      cover (past_valid3 && !past_reset && past_trapping && pc != 5'd0);
    // SEQ-MAC-006: a trap that drops an outstanding delay, or abandons an instruction already
    // blocked at a tick edge, on each blocking cause. seq_mac_props asserts what the trap does.
    COVER_SEQ_MAC_006_from_delay: cover (witness && trapping && delay != 5'd0);
    COVER_SEQ_MAC_006_from_wait: cover (witness && trapping && presented && wait_blocked);
    COVER_SEQ_MAC_006_from_fifo: cover (witness && trapping && presented && fifo_blocked);
`endif
    COVER_SEQ_REG_001_pc_reset: cover (past_valid3 && past_reset && past_pc != 5'd0);
    COVER_SEQ_REG_001_pc_hold: cover (past_valid3 && !past_reset && !past_applied && past_pc != 5'd0);
    COVER_SEQ_REG_001_pc_increment:
      cover (past_valid3 && !past_reset && past_applied && past_opcode != 3'd0 && past_pc != 5'd0);
    COVER_SEQ_REG_001_pc_jmp_taken:
      cover (past_valid3 && !past_reset && past_applied && past_opcode == 3'd0 &&
             pc == past_addr && past_addr != past_pc + 5'd1);
    COVER_SEQ_REG_001_pc_jmp_not_taken:
      cover (past_valid3 && !past_reset && past_applied && past_opcode == 3'd0 &&
             pc == past_pc + 5'd1 && past_addr != past_pc + 5'd1);
  end
endmodule
