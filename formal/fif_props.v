// SPDX-License-Identifier: Apache-2.0
//
// Properties of `golem_fif` (spec/fif.md, `FIF-*`), issue #203. The harness instantiates the
// block and runs a monitor beside it, written from spec/fif.md over the ports only, for the two
// FIFOs and four sticky bits of sequencer `S` (one sby task per sequencer). The other three
// sequencers' inputs are free, so every assertion also holds whatever they do (FIF-MEM-001).
//
// Assumption: FIF-RST-003, `clear` = 1 at edge 1 of every trace. Nothing else is assumed, so
// FIF-RXQ-004's host rule is not assumed either.
//
// Edge numbering: formal step 0 is edge 1. Checks are read from edge 2 (`anchored`).
// DEPTH = 4 (v1).

`default_nettype none

module fif_formal (
    input wire         clock,
    input wire         clear,
    input wire [  3:0] run,
    input wire [ 15:0] stall,
    input wire [  3:0] tx_pop,
    input wire [  3:0] rx_push,
    input wire [127:0] rx_data,
    input wire [ 31:0] host_tx_data,
    input wire [  3:0] host_tx_push,
    input wire [  3:0] host_rx_pop,
    input wire [ 15:0] fifo_err_clr
);

  parameter S = 0;

  wire [127:0] tx_data, host_rx_data;
  wire [3:0] tx_empty, rx_full, parked, stalled;
  wire [15:0] stall_cause, tx_level, rx_level, fifo_err;

  golem_fif dut (
      .clock(clock),
      .clear(clear),
      .host_tx_data(host_tx_data),
      .run_s0(run[0]), .run_s1(run[1]), .run_s2(run[2]), .run_s3(run[3]),
      .stall_s0(stall[3:0]), .stall_s1(stall[7:4]), .stall_s2(stall[11:8]), .stall_s3(stall[15:12]),
      .tx_pop_s0(tx_pop[0]), .tx_pop_s1(tx_pop[1]), .tx_pop_s2(tx_pop[2]), .tx_pop_s3(tx_pop[3]),
      .rx_push_s0(rx_push[0]), .rx_push_s1(rx_push[1]), .rx_push_s2(rx_push[2]),
      .rx_push_s3(rx_push[3]),
      .rx_data_s0(rx_data[31:0]), .rx_data_s1(rx_data[63:32]), .rx_data_s2(rx_data[95:64]),
      .rx_data_s3(rx_data[127:96]),
      .host_tx_push_s0(host_tx_push[0]), .host_tx_push_s1(host_tx_push[1]),
      .host_tx_push_s2(host_tx_push[2]), .host_tx_push_s3(host_tx_push[3]),
      .host_rx_pop_s0(host_rx_pop[0]), .host_rx_pop_s1(host_rx_pop[1]),
      .host_rx_pop_s2(host_rx_pop[2]), .host_rx_pop_s3(host_rx_pop[3]),
      .fifo_err_clr_s0(fifo_err_clr[3:0]), .fifo_err_clr_s1(fifo_err_clr[7:4]),
      .fifo_err_clr_s2(fifo_err_clr[11:8]), .fifo_err_clr_s3(fifo_err_clr[15:12]),
      .tx_data_s0(tx_data[31:0]), .tx_data_s1(tx_data[63:32]), .tx_data_s2(tx_data[95:64]),
      .tx_data_s3(tx_data[127:96]),
      .tx_empty_s0(tx_empty[0]), .tx_empty_s1(tx_empty[1]), .tx_empty_s2(tx_empty[2]),
      .tx_empty_s3(tx_empty[3]),
      .rx_full_s0(rx_full[0]), .rx_full_s1(rx_full[1]), .rx_full_s2(rx_full[2]),
      .rx_full_s3(rx_full[3]),
      .parked_s0(parked[0]), .parked_s1(parked[1]), .parked_s2(parked[2]), .parked_s3(parked[3]),
      .stalled_s0(stalled[0]), .stalled_s1(stalled[1]), .stalled_s2(stalled[2]),
      .stalled_s3(stalled[3]),
      .stall_cause_s0(stall_cause[3:0]), .stall_cause_s1(stall_cause[7:4]),
      .stall_cause_s2(stall_cause[11:8]), .stall_cause_s3(stall_cause[15:12]),
      .tx_level_s0(tx_level[3:0]), .tx_level_s1(tx_level[7:4]), .tx_level_s2(tx_level[11:8]),
      .tx_level_s3(tx_level[15:12]),
      .rx_level_s0(rx_level[3:0]), .rx_level_s1(rx_level[7:4]), .rx_level_s2(rx_level[11:8]),
      .rx_level_s3(rx_level[15:12]),
      .fifo_err_s0(fifo_err[3:0]), .fifo_err_s1(fifo_err[7:4]), .fifo_err_s2(fifo_err[11:8]),
      .fifo_err_s3(fifo_err[15:12]),
      .host_rx_data_s0(host_rx_data[31:0]), .host_rx_data_s1(host_rx_data[63:32]),
      .host_rx_data_s2(host_rx_data[95:64]), .host_rx_data_s3(host_rx_data[127:96])
  );

  // Sequencer S's slice of every port.
  wire        s_push = host_tx_push[S], s_pull = tx_pop[S];
  wire        s_rxpush = rx_push[S], s_rxpop = host_rx_pop[S];
  wire [31:0] s_txin = host_tx_data;
  wire [31:0] s_rxin = rx_data[32*S +: 32];
  wire [ 3:0] s_clr = fifo_err_clr[4*S +: 4];
  wire [ 3:0] s_stall = stall[4*S +: 4];
  wire [31:0] s_txd = tx_data[32*S +: 32];
  wire [31:0] s_rxd = host_rx_data[32*S +: 32];
  wire [ 3:0] s_txl = tx_level[4*S +: 4];
  wire [ 3:0] s_rxl = rx_level[4*S +: 4];
  wire [ 3:0] s_err = fifo_err[4*S +: 4];

  // ---------------------------------------------------------------- monitor

  // FIF-RST-003: the trace anchor.
  reg anchored = 1'b0;
  always @(posedge clock) anchored <= 1'b1;
  always @* if (!anchored) FIF_RST_003_anchor: assume (clear);

  // TX FIFO: word 0 is the oldest. FIF-TXQ-001: both conditions read on the contents at edge e.
  reg [2:0] tn;
  reg [31:0] t0, t1, t2, t3;
  wire t_wr = s_push && tn != 3'd4;
  wire t_rd = s_pull && tn != 3'd0;
  wire [2:0] t_at = tn - {2'b0, t_rd};
  always @(posedge clock) begin
    tn <= clear ? 3'd0 : tn - {2'b0, t_rd} + {2'b0, t_wr};  // FIF-RST-001
    t0 <= (t_wr && t_at == 3'd0) ? s_txin : t_rd ? t1 : t0;
    t1 <= (t_wr && t_at == 3'd1) ? s_txin : t_rd ? t2 : t1;
    t2 <= (t_wr && t_at == 3'd2) ? s_txin : t_rd ? t3 : t2;
    t3 <= (t_wr && t_at == 3'd3) ? s_txin : t3;
  end

  // RX FIFO, FIF-RXQ-001.
  reg [2:0] rn;
  reg [31:0] r0, r1, r2, r3;
  wire r_wr = s_rxpush && rn != 3'd4;
  wire r_rd = s_rxpop && rn != 3'd0;
  wire [2:0] r_at = rn - {2'b0, r_rd};
  always @(posedge clock) begin
    rn <= clear ? 3'd0 : rn - {2'b0, r_rd} + {2'b0, r_wr};  // FIF-RST-001
    r0 <= (r_wr && r_at == 3'd0) ? s_rxin : r_rd ? r1 : r0;
    r1 <= (r_wr && r_at == 3'd1) ? s_rxin : r_rd ? r2 : r1;
    r2 <= (r_wr && r_at == 3'd2) ? s_rxin : r_rd ? r3 : r2;
    r3 <= (r_wr && r_at == 3'd3) ? s_rxin : r3;
  end

  // Sticky bits, FIF-ERR-001 .. -005: clear outranks set, set outranks the host's clear.
  wire [3:0] e_set = {
    s_rxpop && rn == 3'd0,   // FIF-ERR-004
    s_rxpush && rn == 3'd4,  // FIF-ERR-003
    s_pull && tn == 3'd0,    // FIF-ERR-002
    s_push && tn == 3'd4     // FIF-ERR-001
  };
  reg [3:0] em;
  always @(posedge clock) em <= clear ? 4'b0000 : e_set | (em & ~s_clr);

  // ------------------------------------------------------------- assertions

  always @(posedge clock) begin
    if (anchored) begin
      // FIF-TXQ-002, FIF-TXQ-003, FIF-STA-004: functions of the contents (FIF-TXQ-001).
      FIF_TXQ_002_tx_empty: assert (tx_empty[S] == (tn == 3'd0));
      FIF_TXQ_003_tx_data: assert (s_txd == (tn == 3'd0 ? 32'd0 : t0));  // FIF-MEM-002
      FIF_STA_004_tx_level: assert (s_txl == {1'b0, tn});
      // FIF-RXQ-002, FIF-RXQ-003, FIF-STA-005 (FIF-RXQ-001).
      FIF_RXQ_002_rx_full: assert (rx_full[S] == (rn == 3'd4));
      FIF_RXQ_003_host_rx_data: assert (s_rxd == (rn == 3'd0 ? 32'd0 : r0));  // FIF-MEM-002
      FIF_STA_005_rx_level: assert (s_rxl == {1'b0, rn});
      // FIF-STA-001 .. -003: copies of this edge's inputs.
      FIF_STA_001_parked: assert (parked[S] == !run[S]);
      FIF_STA_002_stalled: assert (stalled[S] == (s_stall != 4'b0000));
      FIF_STA_003_stall_cause: assert (stall_cause[4*S +: 4] == s_stall);
      // FIF-ERR-005 and, through `e_set`, FIF-ERR-001 .. -004.
      FIF_ERR_001_tx_overflow: assert (s_err[0] == em[0]);
      FIF_ERR_002_tx_underflow: assert (s_err[1] == em[1]);
      FIF_ERR_003_rx_overflow: assert (s_err[2] == em[2]);
      FIF_ERR_004_rx_underflow: assert (s_err[3] == em[3]);
    end
  end

  // Statements about one edge and the next, read straight off the ports.
  reg p_checked = 1'b0;
  reg p_clear, p_push, p_pull, p_rxpush, p_rxpop, p_txempty, p_rxfull, p_rxempty;
  reg [31:0] p_txin, p_rxin;
  reg [3:0] p_clr, p_err;
  always @(posedge clock) begin
    p_checked <= anchored;
    p_clear <= clear;
    p_push <= s_push;
    p_pull <= s_pull;
    p_rxpush <= s_rxpush;
    p_rxpop <= s_rxpop;
    p_txempty <= tx_empty[S];
    p_rxfull <= rx_full[S];
    p_rxempty <= s_rxl == 4'd0;
    p_txin <= s_txin;
    p_rxin <= s_rxin;
    p_clr <= s_clr;
    p_err <= s_err;
    if (anchored && p_clear) begin
      FIF_RST_001_empty: assert (tx_empty[S] && !rx_full[S] && s_txl == 4'd0 && s_rxl == 4'd0
                                 && s_txd == 32'd0 && s_rxd == 32'd0);
      FIF_RST_002_err_zero: assert (s_err == 4'b0000);
    end
    if (p_checked && !p_clear) begin
      // FIF-BLK-001: the write edge that releases a PULL: word visible at e+1, not at e.
      if (p_txempty && p_push)
        FIF_BLK_001_release: assert (!tx_empty[S] && s_txd == p_txin);
      if (p_txempty && !p_push)
        FIF_BLK_001_no_early_release: assert (tx_empty[S]);
      // FIF-BLK-002: the read edge that releases a PUSH.
      if (p_rxfull && p_rxpop)
        FIF_BLK_002_release: assert (!rx_full[S]);
      if (p_rxfull && !p_rxpop)
        FIF_BLK_002_no_early_release: assert (rx_full[S]);
      // FIF-RXQ-003: a pushed word is the host's at e+1.
      if (p_rxempty && p_rxpush)
        FIF_RXQ_003_visible: assert (s_rxd == p_rxin);
      // FIF-ERR-005: a standing bit holds until cleared.
      FIF_ERR_005_hold: assert ((p_err & ~p_clr & ~s_err) == 4'b0000);
    end
  end

  // ----------------------------------------------------------------- covers

  // Non-vacuity, one group per requirement.
  reg was_tx_full = 1'b0, was_rx_full = 1'b0;
  always @(posedge clock) begin
    if (anchored && tn == 3'd4) was_tx_full <= 1'b1;
    if (anchored && rn == 3'd4) was_rx_full <= 1'b1;
    if (anchored && !clear) begin
      // FIF-TXQ-001 / FIF-RXQ-001 Acceptance: both strobes at 0, 1, DEPTH-1 and DEPTH words.
      COVER_FIF_TXQ_001_both_at_0: cover (s_push && s_pull && tn == 3'd0);
      COVER_FIF_TXQ_001_both_at_1: cover (s_push && s_pull && tn == 3'd1);
      COVER_FIF_TXQ_001_both_at_3: cover (s_push && s_pull && tn == 3'd3);
      COVER_FIF_TXQ_001_both_at_4: cover (s_push && s_pull && tn == 3'd4);
      COVER_FIF_RXQ_001_both_at_0: cover (s_rxpush && s_rxpop && rn == 3'd0);
      COVER_FIF_RXQ_001_both_at_1: cover (s_rxpush && s_rxpop && rn == 3'd1);
      COVER_FIF_RXQ_001_both_at_3: cover (s_rxpush && s_rxpop && rn == 3'd3);
      COVER_FIF_RXQ_001_both_at_4: cover (s_rxpush && s_rxpop && rn == 3'd4);
      // FIF-ERR-001 .. -004: each condition.
      COVER_FIF_ERR_001_set: cover (e_set[0]);
      COVER_FIF_ERR_002_set: cover (e_set[1]);
      COVER_FIF_ERR_003_set: cover (e_set[2]);
      COVER_FIF_ERR_004_set: cover (e_set[3]);
      // FIF-ERR-005: set and clear at one edge, and a clear of a standing bit.
      COVER_FIF_ERR_005_set_wins: cover (e_set[2] && s_clr[2] && em[2]);
      COVER_FIF_ERR_005_clear: cover (p_checked && p_err[2] && p_clr[2] && !s_err[2]);
      // FIF-RXQ-004's worked case: empty at the capture, a push, then the pop; no sticky bit.
      COVER_FIF_RXQ_004_lost_word: cover (p_checked && !p_clear && p_rxempty && p_rxpush
                                          && s_rxpop && s_err == 4'b0000);
    end
    if (anchored) begin
      // FIF-RST-001, -002: `clear` at a write edge of a non-empty and of a full FIFO.
      COVER_FIF_RST_001_clear_at_write: cover (clear && s_push && tn == 3'd2 && s_rxpush);
      COVER_FIF_RST_002_clear_at_set: cover (clear && e_set[2] && em[2]);
      COVER_FIF_RST_002_after: cover (p_clear && was_rx_full && s_err == 4'b0000);
      // FIF-MEM-002, FIF-TXQ-003, FIF-RXQ-003: filled, drained, order observable.
      COVER_FIF_TXQ_003_full_ordered: cover (tn == 3'd4 && t0 == 32'h11111111
          && t1 == 32'h22222222 && t2 == 32'h33333333 && t3 == 32'h44444444);
      COVER_FIF_MEM_002_tx_drained: cover (was_tx_full && tn == 3'd0);
      COVER_FIF_MEM_002_rx_drained: cover (was_rx_full && rn == 3'd0);
      // FIF-TXQ-002, FIF-RXQ-002, FIF-BLK-001, -002: the flag edges.
      COVER_FIF_BLK_001_release: cover (p_checked && !p_clear && p_txempty && p_push);
      COVER_FIF_BLK_002_release: cover (p_checked && !p_clear && p_rxfull && p_rxpop);
      // FIF-STA-001 .. -003.
      COVER_FIF_STA_001_parked: cover (parked[S]);
      COVER_FIF_STA_001_running: cover (!parked[S]);
      COVER_FIF_STA_002_stalled: cover (stalled[S] && stall_cause[4*S+3]);
      COVER_FIF_STA_002_not_stalled: cover (!stalled[S]);
    end
  end

endmodule
