// golem_seq_array against the reference model of seq_ref.v (spec/seq.md). Black box: only
// ports are read. Each requirement's assertion is port equality at the edges where the model
// says that requirement acts: its comb ports at that edge, its registered ports at the next.
// State with no port (X, Y, OSR, ISR, osc, isc) is checked through what it later drives.
`default_nettype none

module seq_ref_formal (
    input wire         clock,
    input wire         clear,
    input wire [ 12:0] prot_in,
    input wire         pin_cfg_we,
    input wire [ 47:0] pin_cfg_wdata,
    input wire [  7:0] irq_host_clr,
    input wire [ 31:0] mac_crc,
    input wire [  7:0] mac_flags,
    // Per sequencer, s0 in the low bits.
    input wire [  3:0] run,
    input wire [  3:0] srst,
    input wire [  3:0] tick_en,
    input wire [ 63:0] instr,
    input wire [  3:0] cfg_we,
    input wire [183:0] cfg_wdata,
    input wire [127:0] tx_data,
    input wire [  3:0] tx_empty,
    input wire [  3:0] rx_full
`ifdef GOLEM_SEQ_MAC
    ,
    input wire [  3:0] claim_ref
`endif
);
  wire [ 19:0] pc;
  wire [ 15:0] stall;
  wire [  3:0] tx_pop, rx_push, maccfg_we;
  wire [127:0] rx_data;
  wire [ 19:0] maccfg_data;
  wire [183:0] cfg_q;
  wire [ 13:0] pin_out;
  wire [  7:0] pin_oe, irq_flags;
  wire [ 47:0] pin_cfg_q;

`ifdef GOLEM_SEQ_MAC
  // The chain at its bypass values (SEQ-MAC-001), as the model has it.
  wire [3:0] chn_out_bit, chn_in_pin;
`endif

  golem_seq_array dut (
`ifdef GOLEM_SEQ_MAC
      .claim_ref_s0(claim_ref[0]), .stf_we_s0(1'b0), .trap_s0(1'b0), .trap_pc_s0(5'd0),
      .chn_out_pins_s0({1'b0, chn_out_bit[0]}), .chn_out_bit_s0(chn_out_bit[0]),
      .chn_in_bit_s0(chn_in_pin[0]), .chn_in_pin_s0(chn_in_pin[0]),
      .chn_out_s0(), .chn_in_s0(),
      .claim_ref_s1(claim_ref[1]), .stf_we_s1(1'b0), .trap_s1(1'b0), .trap_pc_s1(5'd0),
      .chn_out_pins_s1({1'b0, chn_out_bit[1]}), .chn_out_bit_s1(chn_out_bit[1]),
      .chn_in_bit_s1(chn_in_pin[1]), .chn_in_pin_s1(chn_in_pin[1]),
      .chn_out_s1(), .chn_in_s1(),
      .claim_ref_s2(claim_ref[2]), .stf_we_s2(1'b0), .trap_s2(1'b0), .trap_pc_s2(5'd0),
      .chn_out_pins_s2({1'b0, chn_out_bit[2]}), .chn_out_bit_s2(chn_out_bit[2]),
      .chn_in_bit_s2(chn_in_pin[2]), .chn_in_pin_s2(chn_in_pin[2]),
      .chn_out_s2(), .chn_in_s2(),
      .claim_ref_s3(claim_ref[3]), .stf_we_s3(1'b0), .trap_s3(1'b0), .trap_pc_s3(5'd0),
      .chn_out_pins_s3({1'b0, chn_out_bit[3]}), .chn_out_bit_s3(chn_out_bit[3]),
      .chn_in_bit_s3(chn_in_pin[3]), .chn_in_pin_s3(chn_in_pin[3]),
      .chn_out_s3(), .chn_in_s3(),
      .irq_set(8'd0), .pin_in(),
`endif
      .clock(clock), .clear(clear), .prot_in(prot_in),
      .pin_cfg_we(pin_cfg_we), .pin_cfg_wdata(pin_cfg_wdata), .pin_cfg_q(pin_cfg_q),
      .irq_host_clr(irq_host_clr), .irq_flags(irq_flags), .mac_crc(mac_crc), .mac_flags(mac_flags),
      .pin_out(pin_out), .pin_oe(pin_oe),
      .run_s0(run[0]), .run_s1(run[1]), .run_s2(run[2]), .run_s3(run[3]),
      .srst_s0(srst[0]), .srst_s1(srst[1]), .srst_s2(srst[2]), .srst_s3(srst[3]),
      .tick_en_s0(tick_en[0]), .tick_en_s1(tick_en[1]), .tick_en_s2(tick_en[2]),
      .tick_en_s3(tick_en[3]),
      .instr_s0(instr[15:0]), .instr_s1(instr[31:16]), .instr_s2(instr[47:32]),
      .instr_s3(instr[63:48]),
      .cfg_we_s0(cfg_we[0]), .cfg_we_s1(cfg_we[1]), .cfg_we_s2(cfg_we[2]), .cfg_we_s3(cfg_we[3]),
      .cfg_wdata_s0(cfg_wdata[45:0]), .cfg_wdata_s1(cfg_wdata[91:46]),
      .cfg_wdata_s2(cfg_wdata[137:92]), .cfg_wdata_s3(cfg_wdata[183:138]),
      .tx_data_s0(tx_data[31:0]), .tx_data_s1(tx_data[63:32]), .tx_data_s2(tx_data[95:64]),
      .tx_data_s3(tx_data[127:96]),
      .tx_empty_s0(tx_empty[0]), .tx_empty_s1(tx_empty[1]), .tx_empty_s2(tx_empty[2]),
      .tx_empty_s3(tx_empty[3]),
      .rx_full_s0(rx_full[0]), .rx_full_s1(rx_full[1]), .rx_full_s2(rx_full[2]),
      .rx_full_s3(rx_full[3]),
      .pc_s0(pc[4:0]), .pc_s1(pc[9:5]), .pc_s2(pc[14:10]), .pc_s3(pc[19:15]),
      .stall_s0(stall[3:0]), .stall_s1(stall[7:4]), .stall_s2(stall[11:8]),
      .stall_s3(stall[15:12]),
      .tx_pop_s0(tx_pop[0]), .tx_pop_s1(tx_pop[1]), .tx_pop_s2(tx_pop[2]), .tx_pop_s3(tx_pop[3]),
      .rx_push_s0(rx_push[0]), .rx_push_s1(rx_push[1]), .rx_push_s2(rx_push[2]),
      .rx_push_s3(rx_push[3]),
      .rx_data_s0(rx_data[31:0]), .rx_data_s1(rx_data[63:32]), .rx_data_s2(rx_data[95:64]),
      .rx_data_s3(rx_data[127:96]),
      .maccfg_we_s0(maccfg_we[0]), .maccfg_we_s1(maccfg_we[1]), .maccfg_we_s2(maccfg_we[2]),
      .maccfg_we_s3(maccfg_we[3]),
      .maccfg_data_s0(maccfg_data[4:0]), .maccfg_data_s1(maccfg_data[9:5]),
      .maccfg_data_s2(maccfg_data[14:10]), .maccfg_data_s3(maccfg_data[19:15]),
      .cfg_q_s0(cfg_q[45:0]), .cfg_q_s1(cfg_q[91:46]), .cfg_q_s2(cfg_q[137:92]),
      .cfg_q_s3(cfg_q[183:138])
  );

  // The reference.
  wire [ 63:0] m_val_we, m_val, m_dir_we, m_dir;
  wire [ 31:0] m_irq_set, m_irq_clr;
  wire [ 47:0] m_pin_cfg_q;
  wire [ 15:0] pin_value;
  wire [ 13:0] m_pin_out, written_val;
  wire [  7:0] m_pin_oe, m_irq_flags, written_dir;

  seq_ref_shared shared (
      .clock(clock), .clear(clear), .prot_in(prot_in),
      .pin_cfg_we(pin_cfg_we), .pin_cfg_wdata(pin_cfg_wdata), .irq_host_clr(irq_host_clr),
      .val_we(m_val_we), .val(m_val), .dir_we(m_dir_we), .dir(m_dir),
      .irq_set(m_irq_set), .irq_clr(m_irq_clr),
      .pin_cfg_q(m_pin_cfg_q), .pin_value(pin_value), .pin_out(m_pin_out), .pin_oe(m_pin_oe),
      .irq_flags(m_irq_flags), .written_val(written_val), .written_dir(written_dir)
  );

  // Edge history. SEQ-RST-006: clear at edges 1, 2 and 3.
  reg [1:0] edges = 2'd0;
  reg past_valid = 1'b0, past_clear = 1'b0, past_clear2 = 1'b0;
  always @(posedge clock) begin
    if (edges != 2'd3) edges <= edges + 2'd1;
    past_valid <= 1'b1;
    past_clear <= clear;
    past_clear2 <= past_clear;
  end
  always @(*) if (edges != 2'd3) assume (clear);

  wire shared_ok = pin_out == m_pin_out && pin_oe == m_pin_oe && irq_flags == m_irq_flags;

  always @(posedge clock) begin
    if (past_valid) begin
      SEQ_EXE_006_pin_out: assert (pin_out == m_pin_out);
      SEQ_EXE_006_pin_oe: assert (pin_oe == m_pin_oe);
      SEQ_EXE_006_irq_flags: assert (irq_flags == m_irq_flags);
      SEQ_RST_003_pin_cfg_q: assert (pin_cfg_q == m_pin_cfg_q);
    end
  end

  // SEQ-PIN-012/013: with no tick edge at an edge and the pin configuration unchanged, the
  // output register repeats. Read from the ports alone.
  wire any_tick = |(run & tick_en & ~srst) && !clear;
  reg p_tick = 1'b0, p_clear_pins = 1'b0;
  reg [47:0] p_pin_cfg;
  reg [13:0] p_pin_out;
  reg [7:0] p_pin_oe;
  reg p_stable = 1'b0;
  always @(posedge clock) begin
    p_tick <= any_tick;
    p_pin_cfg <= pin_cfg_q;
    p_stable <= past_valid && pin_cfg_q == p_pin_cfg && !clear;
    p_pin_out <= pin_out;
    p_pin_oe <= pin_oe;
    if (p_stable && !p_tick) begin
      SEQ_PIN_012_pin_out: assert (pin_out == p_pin_out);
      SEQ_PIN_012_pin_oe: assert (pin_oe == p_pin_oe);
    end
    COVER_SEQ_PIN_012: cover (p_stable && !p_tick && pin_out != 14'd0 && pin_oe != 8'd0);
  end

  // SEQ-PIN-007/008: an open-drain pin's output is its invert bit alone. Ports alone.
  always @(posedge clock)
    if (past_valid && !past_clear)
      SEQ_PIN_007: assert ((pin_out[7:0] & p_pin_cfg[7:0]) == (p_pin_cfg[15:8] & p_pin_cfg[7:0]));

  // SEQ-RST-004: a pin stays 0 until a sequencer writes it or the host sets its OINV.
  // SEQ-RST-005: a flag stays 0 until a sequencer sets it.
  reg [13:0] pin_touched = 14'd0;
  reg [7:0] dir_touched = 8'd0, irq_touched = 8'd0;
  wire [7:0] m_any_set =
      m_irq_set[7:0] | m_irq_set[15:8] | m_irq_set[23:16] | m_irq_set[31:24];
  always @(posedge clock) begin
    if (clear) begin
      pin_touched <= 14'd0;
      dir_touched <= 8'd0;
      irq_touched <= 8'd0;
    end else begin
      pin_touched <= pin_touched | written_val | (pin_cfg_we ? pin_cfg_wdata[21:8] : 14'd0);
      dir_touched <= dir_touched | written_dir;
      irq_touched <= irq_touched | m_any_set;
    end
    if (past_valid) begin
      SEQ_RST_004_hold_out: assert ((pin_out & ~pin_touched) == 14'd0);
      SEQ_RST_004_hold_oe: assert ((pin_oe & ~dir_touched) == 8'd0);
      SEQ_RST_005_hold: assert ((irq_flags & ~irq_touched) == 8'd0);
    end
  end

  // Pin-level covers over the four writers.
  wire [15:0] w0 = m_val_we[15:0], w1 = m_val_we[31:16], w2 = m_val_we[47:32], w3 = m_val_we[63:48];
  wire [15:0] wd = m_dir_we[15:0] | m_dir_we[31:16] | m_dir_we[47:32] | m_dir_we[63:48];
  wire [15:0] wv = w0 | w1 | w2 | w3;
  always @(posedge clock) begin
    COVER_SEQ_PIN_001_no_pin: cover (past_valid && wv[14] && wv[15]);
    COVER_SEQ_PIN_006_s0_over_s1: cover (|(w0 & w1 & (m_val[15:0] ^ m_val[31:16]) & 16'h3fff));
    COVER_SEQ_PIN_006_s2_over_s3: cover (|(w2 & w3 & (m_val[47:32] ^ m_val[63:48]) & 16'h3fff));
    COVER_SEQ_PIN_007: cover (past_valid && |(wv[7:0] & m_pin_cfg_q[7:0] & (m_val[7:0])));
    COVER_SEQ_PIN_008: cover (past_valid && |(pin_out & p_pin_cfg[21:8]) && !past_clear);
    COVER_SEQ_PIN_014: cover (past_valid && |wd[13:8]);
    COVER_SEQ_IRQ_004_host_clr: cover (past_valid && |(irq_flags & irq_host_clr & ~m_any_set));
    COVER_SEQ_IRQ_004_set_wins: cover (past_valid && |(irq_host_clr & m_any_set) && !clear);
    COVER_SEQ_IRQ_005: cover (past_valid && !clear && |(m_any_set &
        (m_irq_clr[7:0] | m_irq_clr[15:8] | m_irq_clr[23:16] | m_irq_clr[31:24])));
  end

  // Named checks on the shared state: what was written at an edge, read at the next.
  wire [ 7:0] m_any_clr =
      m_irq_clr[7:0] | m_irq_clr[15:8] | m_irq_clr[23:16] | m_irq_clr[31:24];
  reg [7:0] p_set = 8'd0, p_clr = 8'd0, p_host = 8'd0;
  reg p_conflict = 1'b0, p_nopin = 1'b0, p_oinv = 1'b0, p_outonly = 1'b0;
  // Two writers of one existing pin that disagree (SEQ-PIN-006).
  reg conflict;
  integer a, b;
  always @(*) begin
    conflict = 1'b0;
    for (a = 0; a < 4; a = a + 1)
      for (b = a + 1; b < 4; b = b + 1)
        conflict = conflict ||
            |(m_val_we[16*a+:14] & m_val_we[16*b+:14] & (m_val[16*a+:14] ^ m_val[16*b+:14])) ||
            |(m_dir_we[16*a+:8] & m_dir_we[16*b+:8] & (m_dir[16*a+:8] ^ m_dir[16*b+:8]));
  end
  always @(posedge clock) begin
    p_set <= clear ? 8'd0 : m_any_set;
    p_clr <= clear ? 8'd0 : m_any_clr;
    p_host <= clear ? 8'd0 : irq_host_clr;
    p_conflict <= conflict && !clear;
    p_nopin <= |(wv[15:14] | wd[15:14]) && !clear;
    p_oinv <= |m_pin_cfg_q[21:8] && !clear;
    p_outonly <= |wd[13:8] && !clear;
    if (past_valid) begin
      // Set beats every clear; a clear with no set leaves 0.
      SEQ_IRQ_002_bits: assert ((irq_flags & p_clr & ~p_set) == 8'd0);
      SEQ_IRQ_004_host_clear: assert ((irq_flags & p_host & ~p_set) == 8'd0);
      SEQ_IRQ_004_set_wins: assert ((~irq_flags & p_set & p_host) == 8'd0);
      SEQ_IRQ_005_set_wins: assert ((~irq_flags & p_set & p_clr) == 8'd0);
      if (p_conflict) SEQ_PIN_006: assert (pin_out == m_pin_out && pin_oe == m_pin_oe);
      if (p_nopin) SEQ_PIN_001: assert (pin_out == m_pin_out && pin_oe == m_pin_oe);
      if (p_oinv) SEQ_PIN_008: assert (pin_out == m_pin_out);
      if (p_outonly) SEQ_PIN_014: assert (pin_out == m_pin_out && pin_oe == m_pin_oe);
      // No other driver of the pins exists, a trace output included.
      SEQ_PIN_015: assert (pin_out == m_pin_out && pin_oe == m_pin_oe);
    end
    COVER_SEQ_IRQ_002_bits: cover (past_valid && |(p_clr & ~p_set));
    COVER_SEQ_PIN_006: cover (p_conflict);
    COVER_SEQ_PIN_015: cover (past_valid && pin_out != 14'd0);
  end

  genvar s;
  generate
    for (s = 0; s < 4; s = s + 1) begin : seq
      wire [15:0] ins = instr[16*s+:16];
      wire [2:0] opcode = ins[15:13], f75 = ins[7:5];

      wire [45:0] m_cfg_q;
      wire [4:0] m_pc, m_maccfg_data;
      wire [3:0] m_stall;
      wire [31:0] m_rx_data, x, y;
      wire [5:0] osc, isc;
      wire m_tx_pop, m_rx_push, m_maccfg_we;
      wire tick_edge, applied, first_tick, delay_tick, reserved, autopull_now, autopush_due,
          autopush_now, wait_blocked, fifo_blocked, side_write, dst_write, osre, taken,
          pull_runs, push_runs, skipped, side_over_dst;

      // SEQ-JMP-005: flag 7 is this sequencer's claim_ref.
`ifdef GOLEM_SEQ_MAC
      wire [7:0] flags = {claim_ref[s], mac_flags[6:0]};
`else
      wire [7:0] flags = mac_flags;
`endif

      seq_ref_core core (
          .clock(clock), .clear(clear), .srst(srst[s]), .run(run[s]), .tick_en(tick_en[s]),
          .instr(ins), .cfg_we(cfg_we[s]), .cfg_wdata(cfg_wdata[46*s+:46]),
          .tx_data(tx_data[32*s+:32]), .tx_empty(tx_empty[s]), .rx_full(rx_full[s]),
          .pin_value(pin_value), .irq_flags(m_irq_flags), .mac_flags(flags), .mac_crc(mac_crc),
          .cfg_q(m_cfg_q), .pc(m_pc), .stall(m_stall), .tx_pop(m_tx_pop), .rx_push(m_rx_push),
          .rx_data(m_rx_data), .maccfg_we(m_maccfg_we), .maccfg_data(m_maccfg_data),
          .val_we(m_val_we[16*s+:16]), .val(m_val[16*s+:16]), .dir_we(m_dir_we[16*s+:16]),
          .dir(m_dir[16*s+:16]), .irq_set(m_irq_set[8*s+:8]), .irq_clr(m_irq_clr[8*s+:8]),
          .tick_edge(tick_edge), .applied(applied), .first_tick(first_tick),
          .delay_tick(delay_tick), .reserved(reserved), .autopull_now(autopull_now),
          .autopush_due(autopush_due), .autopush_now(autopush_now), .wait_blocked(wait_blocked),
          .fifo_blocked(fifo_blocked), .side_write(side_write), .dst_write(dst_write), .osre(osre),
          .side_over_dst(side_over_dst),
          .taken(taken), .pull_runs(pull_runs), .push_runs(push_runs), .skipped(skipped),
          .x_q(x), .y_q(y), .osc_q(osc), .isc_q(isc)
      );

      // Limits (see seq_ref.sby): a pin read in the two edges after clear sees an unconstrained
      // chain (TOP-RST-006), and flag 7 is not read where claim_ref has no port (issue #301).
      wire reads_mac7 = (opcode == 3'd1 && ins[6:5] == 2'd2 && ins[2:0] == 3'd7) ||
          (opcode == 3'd0 && f75 == 3'd7 && ins[10:8] == 3'd7);
      wire reads_pin = (opcode == 3'd1 && ins[6:5] == 2'd0) || (opcode == 3'd0 && f75 == 3'd6) ||
          (opcode == 3'd2 && f75 == 3'd0) || (opcode == 3'd5 && ins[2:0] == 3'd0);
      always @(*)
        if (!clear && !srst[s] && run[s] && tick_en[s]) begin
`ifndef GOLEM_SEQ_MAC
          assume (!reads_mac7);
`endif
          if (past_clear || past_clear2) assume (!reads_pin);
        end

      // The one pin JMP pin and WAIT pin read; indices 13 to 15 are no pin.
      wire jmp_pin = opcode == 3'd0 && f75 == 3'd6;
      wire wait_pin = opcode == 3'd1 && ins[6:5] == 2'd0 && ins[3:0] < 4'd13;
      wire [3:0] one_pin = jmp_pin ? {1'b0, ins[10:8]} : ins[3:0];
      wire one_inverted = (jmp_pin || wait_pin) && ((m_pin_cfg_q[34:22] >> one_pin) & 13'd1) != 13'd0;
      wire one_shallow = (jmp_pin || wait_pin) && ((m_pin_cfg_q[47:35] >> one_pin) & 13'd1) != 13'd0;

      wire comb_ok = stall[4*s+:4] == m_stall && tx_pop[s] == m_tx_pop &&
          rx_push[s] == m_rx_push && (!m_rx_push || rx_data[32*s+:32] == m_rx_data) &&
          maccfg_we[s] == m_maccfg_we && (!m_maccfg_we || maccfg_data[5*s+:5] == m_maccfg_data);
      wire reg_ok = pc[5*s+:5] == m_pc && shared_ok;

      always @(posedge clock) begin
        SEQ_EXE_006_stall: assert (stall[4*s+:4] == m_stall);
        SEQ_EXE_006_tx_pop: assert (tx_pop[s] == m_tx_pop);
        SEQ_EXE_006_rx_push: assert (rx_push[s] == m_rx_push);
        if (m_rx_push) SEQ_EXE_006_rx_data: assert (rx_data[32*s+:32] == m_rx_data);
        SEQ_EXE_006_maccfg_we: assert (maccfg_we[s] == m_maccfg_we);
        if (m_maccfg_we)
          SEQ_EXE_006_maccfg_data: assert (maccfg_data[5*s+:5] == m_maccfg_data);
        if (past_valid) begin
          SEQ_EXE_006_pc: assert (pc[5*s+:5] == m_pc);
          SEQ_RST_003_cfg_q: assert (cfg_q[46*s+:46] == m_cfg_q);
        end
      end

// NOW: comb ports at the edge. NEXT: registered ports at the edge after it.
`define REQ(NAME, GATE) \
      reg q_``NAME = 1'b0; \
      always @(posedge clock) begin \
        q_``NAME <= (GATE); \
        if (GATE) NAME``_now: assert (comb_ok); \
        if (q_``NAME) NAME``_next: assert (reg_ok); \
        COVER_``NAME: cover (past_valid && q_``NAME); \
      end

      // SEQ-EXE-*
      `REQ(SEQ_EXE_001, applied)
      `REQ(SEQ_EXE_003, delay_tick)
      `REQ(SEQ_EXE_005, past_valid && (clear || !run[s]) && pc[5*s+:5] != 5'd0)
      // SEQ-ENC-*
      `REQ(SEQ_ENC_001, applied && opcode == 3'd0)
      `REQ(SEQ_ENC_002, applied && opcode == 3'd7)
      `REQ(SEQ_ENC_003,
          applied && ins[12:8] != 5'd0 && m_cfg_q[30:28] != 3'd0 && m_cfg_q[30:28] < 3'd5)
      `REQ(SEQ_ENC_004, side_write && opcode == 3'd6)
      `REQ(SEQ_ENC_005, side_write && !applied)
      `REQ(SEQ_ENC_006, applied && opcode == 3'd0 && f75[2:1] == 2'b11 && m_cfg_q[30:28] != 3'd0)
      `REQ(SEQ_ENC_007_field, applied && reserved && m_cfg_q[30:29] != 2'b11)
      `REQ(SEQ_ENC_007_width, applied && m_cfg_q[30:29] == 2'b11 && opcode == 3'd3)
      `REQ(SEQ_ENC_008, applied && opcode == 3'd4 && ins[4:0] != 5'd0)
      `REQ(SEQ_ENC_008_irq, applied && opcode == 3'd6 && ins[2:0] != 3'd0)
      `REQ(SEQ_ENC_008_jmp, applied && opcode == 3'd0 && f75[2:1] == 2'b11 && ins[11])
      `REQ(SEQ_ENC_008_waitpin, applied && opcode == 3'd1 && ins[6:5] == 2'd0 && ins[4])
      `REQ(SEQ_ENC_008_waitflag,
          applied && opcode == 3'd1 && ^ins[6:5] && ins[4:3] != 2'd0)
      `REQ(SEQ_EXE_002_wrap, applied && opcode != 3'd0 && pc[5*s+:5] == 5'd31)
      `REQ(SEQ_ENC_007_jmp, applied && m_cfg_q[30:29] == 2'b11 && opcode == 3'd0)
      `REQ(SEQ_ENC_007_unblocked, applied && m_cfg_q[30:29] == 2'b11 &&
          (opcode == 3'd1 || opcode == 3'd6 || (opcode == 3'd4 && rx_full[s] && tx_empty[s])))
      // SEQ-REG-*
      `REQ(SEQ_REG_002,
          dst_write && opcode == 3'd5 && (ins[2:0] == 3'd1 || ins[2:0] == 3'd2))
      `REQ(SEQ_REG_003, applied && !reserved && opcode == 3'd3 && osc != 6'd32 && osc != 6'd0)
      `REQ(SEQ_REG_004, applied && !reserved && opcode == 3'd2 && isc != 6'd0)
      `REQ(SEQ_REG_005, autopull_now)
      `REQ(SEQ_REG_006_push, autopush_now)
      `REQ(SEQ_REG_006_block, tick_edge && autopush_due && rx_full[s])
      `REQ(SEQ_REG_007, applied && !reserved && opcode == 3'd0 && f75 == 3'd5 && osre)
      // SEQ-JMP-*
      `REQ(SEQ_JMP_001_taken, taken && ins[4:0] != pc[5*s+:5] + 5'd1)
      `REQ(SEQ_JMP_001_not_taken, applied && !reserved && opcode == 3'd0 && !taken)
      `REQ(SEQ_JMP_002_not_x, taken && f75 == 3'd1)
      `REQ(SEQ_JMP_002_x_dec, taken && f75 == 3'd2)
      `REQ(SEQ_JMP_002_not_y, taken && f75 == 3'd3)
      `REQ(SEQ_JMP_002_x_ne_y, taken && f75 == 3'd4)
      `REQ(SEQ_JMP_002_not_osre, taken && f75 == 3'd5)
      `REQ(SEQ_JMP_003, applied && !reserved && opcode == 3'd0 && f75 == 3'd2 && x == 32'd0)
      `REQ(SEQ_JMP_004, taken && f75 == 3'd6 && ins[10:8] != 3'd0)
      `REQ(SEQ_JMP_005_taken, taken && f75 == 3'd7)
      `REQ(SEQ_JMP_005_not_taken, applied && !reserved && opcode == 3'd0 && f75 == 3'd7 && !taken)
      // SEQ-WAI-*
      `REQ(SEQ_WAI_001_pin, applied && !reserved && opcode == 3'd1 && ins[6:5] == 2'd0)
      `REQ(SEQ_WAI_001_irq, applied && !reserved && opcode == 3'd1 && ins[6:5] == 2'd1 && ins[7])
      `REQ(SEQ_WAI_001_mac, applied && !reserved && opcode == 3'd1 && ins[6:5] == 2'd2)
      `REQ(SEQ_WAI_002, tick_edge && !delay_tick && opcode == 3'd1 && wait_blocked)
      // SEQ-IN-*
      `REQ(SEQ_IN_001, applied && !reserved && opcode == 3'd2 && m_cfg_q[33])
      `REQ(SEQ_IN_002_pins, applied && !reserved && opcode == 3'd2 && f75 == 3'd0)
      `REQ(SEQ_IN_002_x, applied && !reserved && opcode == 3'd2 && f75 == 3'd1)
      `REQ(SEQ_IN_002_y, applied && !reserved && opcode == 3'd2 && f75 == 3'd2)
      `REQ(SEQ_IN_002_null, applied && !reserved && opcode == 3'd2 && f75 == 3'd3)
      `REQ(SEQ_IN_003, applied && !reserved && reads_pin)
      // SEQ-OUT-*, SEQ-SET-001
      `REQ(SEQ_OUT_001, applied && !reserved && opcode == 3'd3 && m_cfg_q[32])
      `REQ(SEQ_OUT_002, applied && !reserved && opcode == 3'd3 && !m_cfg_q[44] && osre)
      `REQ(SEQ_OUT_003_pins, dst_write && opcode == 3'd3 && f75 == 3'd0)
      `REQ(SEQ_OUT_003_pindirs, dst_write && opcode == 3'd3 && f75 == 3'd1)
      `REQ(SEQ_OUT_003_maccfg, m_maccfg_we && opcode == 3'd3)
      `REQ(SEQ_OUT_004,
          tick_edge && !delay_tick && !reserved && opcode == 3'd3 && fifo_blocked && tx_empty[s])
      `REQ(SEQ_SET_001, dst_write && opcode == 3'd7)
      // SEQ-FIO-*
      `REQ(SEQ_FIO_001, applied && (pull_runs || push_runs))
      `REQ(SEQ_FIO_002_push, applied && push_runs && !rx_full[s])
      `REQ(SEQ_FIO_002_noblock, applied && push_runs && rx_full[s])
      `REQ(SEQ_FIO_002_block, tick_edge && !delay_tick && push_runs && fifo_blocked)
      `REQ(SEQ_FIO_003_pull, applied && pull_runs && !tx_empty[s])
      `REQ(SEQ_FIO_003_noblock, applied && pull_runs && tx_empty[s])
      `REQ(SEQ_FIO_003_block, tick_edge && !delay_tick && pull_runs && fifo_blocked)
      `REQ(SEQ_FIO_004, applied && skipped)
      // SEQ-MOV-*
      `REQ(SEQ_MOV_001, applied && !reserved && opcode == 3'd5)
      `REQ(SEQ_MOV_002_isr, dst_write && opcode == 3'd5 && ins[2:0] == 3'd3)
      `REQ(SEQ_MOV_002_osr, dst_write && opcode == 3'd5 && ins[2:0] == 3'd4)
      `REQ(SEQ_MOV_002_crc, dst_write && opcode == 3'd5 && ins[2:0] == 3'd5)
      `REQ(SEQ_MOV_003_pins, dst_write && opcode == 3'd5 && f75 == 3'd0)
      `REQ(SEQ_MOV_003_pindirs, dst_write && opcode == 3'd5 && f75 == 3'd1)
      `REQ(SEQ_MOV_003_isr, applied && !reserved && opcode == 3'd5 && f75 == 3'd4)
      `REQ(SEQ_MOV_003_osr, applied && !reserved && opcode == 3'd5 && f75 == 3'd5)
      `REQ(SEQ_MOV_004_invert, dst_write && opcode == 3'd5 && ins[4:3] == 2'd1)
      `REQ(SEQ_MOV_004_reverse, dst_write && opcode == 3'd5 && ins[4:3] == 2'd2)
      // SEQ-IRQ-*
      `REQ(SEQ_IRQ_001, applied && !reserved && opcode == 3'd6)
      `REQ(SEQ_IRQ_002, applied && !reserved && opcode == 3'd6 && ins[7])
      `REQ(SEQ_IRQ_003_first, first_tick && !reserved && opcode == 3'd6 && !ins[7] && ins[6])
      `REQ(SEQ_IRQ_003_release, applied && !reserved && opcode == 3'd6 && !ins[7] && ins[6])
      // SEQ-PIN-*
      `REQ(SEQ_PIN_002_out_wrap, dst_write && opcode != 3'd7 &&
          {1'b0, m_cfg_q[3:0]} + {1'b0, m_cfg_q[7:4]} > 5'd16)
      `REQ(SEQ_PIN_002_set_wrap, dst_write && opcode == 3'd7 &&
          {1'b0, m_cfg_q[11:8]} + {1'b0, m_cfg_q[15:12]} > 5'd16)
      `REQ(SEQ_PIN_002_width0,
          applied && opcode == 3'd7 && f75[2:1] == 2'd0 && m_cfg_q[15:12] == 4'd0)
      `REQ(SEQ_PIN_003, applied && !reserved && opcode == 3'd2 && f75 == 3'd0 &&
          m_cfg_q[19:16] != 4'd0 && m_cfg_q[23:20] != 4'd0)
      `REQ(SEQ_PIN_004, side_write)
      `REQ(SEQ_PIN_005, side_over_dst)
      `REQ(SEQ_PIN_009_one, applied && one_inverted)
      `REQ(SEQ_PIN_009_group, applied && opcode == 3'd2 && f75 == 3'd0 && |m_pin_cfg_q[34:22])
      `REQ(SEQ_PIN_010_one, applied && one_shallow)
      `REQ(SEQ_PIN_010_group, applied && opcode == 3'd2 && f75 == 3'd0 && |m_pin_cfg_q[47:35])
      `REQ(SEQ_PIN_011, applied && reads_pin && m_pin_cfg_q[47:35] != p_pin_cfg[47:35])
      `REQ(SEQ_PIN_013, dst_write && opcode == 3'd5 && f75 == 3'd0 && ins[2:0] == 3'd0)
`undef REQ

      // SEQ-RST-007: at an srst edge no strobe and no stall; no write to this sequencer's
      // configuration. Ports alone.
      reg p_srst = 1'b0, p_cfg_we = 1'b0;
      reg [45:0] p_cfg_q;
      always @(posedge clock) begin
        p_srst <= srst[s] && !clear;
        p_cfg_we <= cfg_we[s];
        p_cfg_q <= cfg_q[46*s+:46];
        if (srst[s])
          SEQ_RST_007_strobes: assert (
              stall[4*s+:4] == 4'd0 && !tx_pop[s] && !rx_push[s] && !maccfg_we[s]);
        if (p_srst && !p_cfg_we) SEQ_RST_007_cfg: assert (cfg_q[46*s+:46] == p_cfg_q);
        // The window's last edge: no delay tick is outstanding there.
        if (p_srst && !srst[s] && !clear) SEQ_RST_007_no_delay: assert (!stall[4*s+1]);
        COVER_SEQ_RST_007_cfg: cover (p_srst && !p_cfg_we && cfg_q[46*s+:46] != 46'd0);
        COVER_SEQ_RST_007_no_delay: cover (p_srst && !srst[s] && !clear && run[s] && tick_en[s]);
      end

      // SEQ-RST-001/002/003 hold clauses: since the last clear edge. Ports alone.
      reg no_apply = 1'b0, no_delay = 1'b0, no_write = 1'b0;
      wire port_applied = !clear && !srst[s] && run[s] && tick_en[s] && stall[4*s+:4] == 4'd0;
      always @(posedge clock) begin
        if (clear) begin
          no_apply <= 1'b1;
          no_delay <= 1'b1;
          no_write <= 1'b1;
        end else begin
          if (port_applied) no_apply <= 1'b0;
          if (port_applied && ins[12:8] != 5'd0) no_delay <= 1'b0;
          if (cfg_we[s]) no_write <= 1'b0;
        end
        if (no_apply) SEQ_RST_001_hold: assert (pc[5*s+:5] == 5'd0);
        if (no_delay && !clear) SEQ_RST_002_hold: assert (!stall[4*s+1]);
        if (no_write) SEQ_RST_003_hold: assert (cfg_q[46*s+:46] == 46'd0);
        COVER_SEQ_RST_001_hold: cover (no_apply && past_valid && !clear && run[s] && tick_en[s]);
        COVER_SEQ_RST_002_hold: cover (no_delay && !no_apply && !clear && run[s]);
        COVER_SEQ_RST_003_hold: cover (no_write && !no_apply);
      end
    end
  endgenerate
endmodule
