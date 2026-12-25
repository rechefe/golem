// SPDX-License-Identifier: Apache-2.0
//
// Properties of `golem_hst` (spec/hst.md, `HST-*`), issue #181. The harness instantiates the
// block and runs a monitor beside it, written from spec/hst.md, over the ports only: every
// output is asserted equal to the monitor's in every cycle, each assertion labelled with the
// requirement it discharges.
//
// Assumptions:
//   - `clear` = 1 and `csn` = 1 in the first cycle. The second is the block's one cycle of `csn`
//     history (issue #181's comment): without it a proof can start mid-fall, which silicon
//     cannot.
//   - HST-FRM-002 clause 2: `sck` is low in the cycle `csn` falls.
//   The other three clauses are not assumed, so the properties hold at any `sck` speed.
//
// Strobes are not checked in a cycle in which `clear` is 1: HST-RST-001 and -002 speak of the
// edges after the one that samples it.
//
// Data wider than a byte is checked at one arbitrary, constant bit position (`bsel32`,
// `bsel16`), which covers every position.
//
// `HST_KNOWN_258`: `miso` is left unchecked in the cycle after `csn` falls, where the block
// carries a stale read bit (issue #258, against HST-RDL-002). #260 removes the define.

`default_nettype none

module hst_formal (
    input wire        clock,
    input wire        clear,
    input wire        csn,
    input wire        sck,
    input wire        mosi,
    input wire [ 7:0] irq_flags,
    input wire [ 3:0] parked,
    input wire [ 3:0] stalled,
    input wire [15:0] stall_cause,
    input wire [15:0] tx_level,
    input wire [15:0] rx_level,
    input wire [15:0] fifo_err,
    input wire [127:0] host_rx_data
);

  wire miso, attn, cfg_we, pmem_we;
  wire [3:0] run, srst;
  wire [6:0] cfg_addr;
  wire [7:0] cfg_wdata, irq_host_clr, pmem_waddr;
  wire [15:0] fifo_err_clr, pmem_wdata;
  wire [31:0] host_tx_data;
  wire [3:0] host_tx_push, host_rx_pop;

  golem_hst dut (
      .clock(clock),
      .clear(clear),
      .csn(csn),
      .sck(sck),
      .mosi(mosi),
      .irq_flags(irq_flags),
      .parked_s0(parked[0]),
      .parked_s1(parked[1]),
      .parked_s2(parked[2]),
      .parked_s3(parked[3]),
      .stalled_s0(stalled[0]),
      .stalled_s1(stalled[1]),
      .stalled_s2(stalled[2]),
      .stalled_s3(stalled[3]),
      .stall_cause_s0(stall_cause[3:0]),
      .stall_cause_s1(stall_cause[7:4]),
      .stall_cause_s2(stall_cause[11:8]),
      .stall_cause_s3(stall_cause[15:12]),
      .tx_level_s0(tx_level[3:0]),
      .tx_level_s1(tx_level[7:4]),
      .tx_level_s2(tx_level[11:8]),
      .tx_level_s3(tx_level[15:12]),
      .rx_level_s0(rx_level[3:0]),
      .rx_level_s1(rx_level[7:4]),
      .rx_level_s2(rx_level[11:8]),
      .rx_level_s3(rx_level[15:12]),
      .fifo_err_s0(fifo_err[3:0]),
      .fifo_err_s1(fifo_err[7:4]),
      .fifo_err_s2(fifo_err[11:8]),
      .fifo_err_s3(fifo_err[15:12]),
      .host_rx_data_s0(host_rx_data[31:0]),
      .host_rx_data_s1(host_rx_data[63:32]),
      .host_rx_data_s2(host_rx_data[95:64]),
      .host_rx_data_s3(host_rx_data[127:96]),
      .miso(miso),
      .attn(attn),
      .run(run),
      .srst(srst),
      .cfg_addr(cfg_addr),
      .cfg_wdata(cfg_wdata),
      .cfg_we(cfg_we),
      .irq_host_clr(irq_host_clr),
      .fifo_err_clr_s0(fifo_err_clr[3:0]),
      .fifo_err_clr_s1(fifo_err_clr[7:4]),
      .fifo_err_clr_s2(fifo_err_clr[11:8]),
      .fifo_err_clr_s3(fifo_err_clr[15:12]),
      .host_tx_data(host_tx_data),
      .host_tx_push_s0(host_tx_push[0]),
      .host_tx_push_s1(host_tx_push[1]),
      .host_tx_push_s2(host_tx_push[2]),
      .host_tx_push_s3(host_tx_push[3]),
      .host_rx_pop_s0(host_rx_pop[0]),
      .host_rx_pop_s1(host_rx_pop[1]),
      .host_rx_pop_s2(host_rx_pop[2]),
      .host_rx_pop_s3(host_rx_pop[3]),
      .pmem_waddr(pmem_waddr),
      .pmem_wdata(pmem_wdata),
      .pmem_we(pmem_we)
  );

  (* anyconst *) wire [4:0] bsel32;
  (* anyconst *) wire [3:0] bsel16;

  reg f_past_valid = 1'b0;
  always @(posedge clock) f_past_valid <= 1'b1;

  // ------------------------------------------------------------- the monitor

  reg csn_q, sck_q;
  reg live;              // a transfer is in progress that no `clear` has abandoned
  reg [2:0] bitn;        // bits sampled of the byte in progress
  reg cmd_done;          // the command byte has committed
  reg [6:0] shift;
  reg rd;                // the direction the link holds is read
  reg [6:0] addr;
  reg [1:0] widx;        // window byte index
  reg [3:0] run_m, srst_m, cause;
  reg [7:0] mask, ptr;
  reg miso_m, miso_known, attn_m;
  reg sampled_q;         // the previous cycle was a sample cycle
  reg [7:0] rdbyte;
  reg rxbit, txbit, pmbit;

  wire fall = csn_q && !csn;
  wire live_now = (fall || live) && !csn && !clear;
  wire sample = live_now && sck && !sck_q;
  wire [2:0] bitn_now = fall ? 3'd0 : bitn;
  wire cmd_now = fall ? 1'b0 : cmd_done;
  wire rd_now = fall ? 1'b0 : rd;
  wire [1:0] widx_now = fall ? 2'd0 : widx;
  wire [7:0] byte_in = {shift, mosi};
  wire byte_end = sample && bitn_now == 3'd7;
  wire cmd_commit = byte_end && !cmd_now;
  wire data_commit = byte_end && cmd_now;
  wire wr_commit = data_commit && !rd_now;

  wire is_txd = addr[6:2] == 5'b11101;   // 0x74..0x77
  wire is_rxd = addr[6:2] == 5'b11110;   // 0x78..0x7B
  wire is_serr = addr[6:2] == 5'b00110;  // 0x18..0x1B
  wire is_pdata = addr == 7'h71;
  wire is_window = is_txd || is_rxd || is_pdata;
  wire [1:0] seq = addr[1:0];
  wire is_cfg = (addr[6:5] == 2'b01 && addr[2:0] < 3'd6) ||
      (addr >= 7'h40 && addr <= 7'h46) || (addr >= 7'h50 && addr <= 7'h6f);

  // HST-WIN-001: the byte index runs modulo the window's word length.
  wire [1:0] widx_inc = is_pdata ? {1'b0, ~widx_now[0]} : widx_now + 2'd1;

  wire [1:0] sq = addr[2:1];  // the sequencer of an SSTAT/SLVL address
  reg [7:0] value;
  always @(*) begin
    value = 8'h00;
    if (addr == 7'h00) value = 8'h47;
    else if (addr[6:3] == 4'b0001 && !addr[0])
      value = {2'b00, stall_cause[4*sq+:4], stalled[sq], parked[sq]};
    else if (addr[6:3] == 4'b0001) value = {rx_level[4*sq+:4], tx_level[4*sq+:4]};
    else if (addr == 7'h10) value = {4'h0, run_m};
    else if (addr == 7'h11) value = {4'h0, srst_m};
    else if (addr == 7'h12) value = irq_flags;
    else if (addr == 7'h13) value = {4'h0, cause};
    else if (addr == 7'h14) value = mask;
    else if (is_serr) value = {4'h0, fifo_err[4*seq+:4]};
    else if (addr == 7'h70) value = ptr;
  end

  // HST-RDL-001/002/003 and HST-FIO-002: what `miso` carries from the next cycle.
  wire present = sampled_q && rd && cmd_done;
  wire capture = present && bitn == 3'd0;
  wire rx_capture = capture && is_rxd && widx == 2'd0;
  wire [7:0] byte_now = capture ? value : rdbyte;
  wire rxbit_now = rx_capture ? host_rx_data[{seq, bsel32}] : rxbit;
  wire [4:0] rx_pos = 5'd31 - {widx, bitn};

  // HST-ATN-001/002.
  wire starve = (run_m[0] && tx_level[3:0] == 0) || (run_m[1] && tx_level[7:4] == 0) ||
      (run_m[2] && tx_level[11:8] == 0) || (run_m[3] && tx_level[15:12] == 0);
  wire [3:0] cond = {|irq_flags, |fifo_err, starve, |rx_level};
  wire [3:0] cause_clr = (wr_commit && addr == 7'h13) ? byte_in[3:0] : 4'h0;

  always @(posedge clock) begin
    csn_q <= csn;
    sck_q <= sck;
    live <= live_now;
    sampled_q <= sample;
    if (fall) begin
      bitn <= 0;
      cmd_done <= 0;
      rd <= 0;
      widx <= 0;
    end
    if (sample) begin
      bitn <= bitn_now + 3'd1;
      shift <= byte_in[6:0];
    end
    if (cmd_commit) begin
      cmd_done <= 1;
      rd <= byte_in[7];
      addr <= byte_in[6:0];
      widx <= 0;
    end
    if (data_commit) begin
      if (is_window) widx <= widx_inc;                                    // HST-WIN-001
      else begin
        addr <= addr + 7'd1;                                              // HST-FRM-006
        widx <= 0;
      end
    end
    if (wr_commit) begin
      if (addr == 7'h10) run_m <= byte_in[3:0];
      if (addr == 7'h11) srst_m <= byte_in[3:0];
      if (addr == 7'h14) mask <= byte_in;
      if (addr == 7'h70) ptr <= byte_in;
      if (is_pdata && widx_now[0]) ptr <= ptr + 8'd1;                     // HST-PGM-001
      if (is_pdata && !widx_now[0] && bsel16[3]) pmbit <= byte_in[bsel16[2:0]];
      if (is_txd && widx_now == ~bsel32[4:3]) txbit <= byte_in[bsel32[2:0]];
    end

    cause <= (cause & ~cause_clr) | cond;
    attn_m <= |(cause & mask[3:0]);
    if (capture) rdbyte <= value;
    if (rx_capture) rxbit <= rxbit_now;
    if (sampled_q) begin
      miso_m <= 1'b0;
      miso_known <= 1'b1;
      if (present) begin
        if (is_rxd) begin
          miso_m <= rxbit_now;
          miso_known <= rx_pos == bsel32;
        end else miso_m <= byte_now[3'd7-bitn];
      end
    end
    if (csn || clear || !rd_now) begin
      miso_m <= 1'b0;
      miso_known <= 1'b1;
    end

    if (clear) begin
      run_m <= 0;
      srst_m <= 0;
      mask <= 0;
      ptr <= 0;
      cause <= 0;
      attn_m <= 0;
      rd <= 0;
      addr <= 0;
      widx <= 0;
      sampled_q <= 0;
    end
  end

  // ------------------------------------------------------------- assumptions

  always @(*) begin
    if (!f_past_valid) begin
      assume (clear);
      assume (csn);
    end
    if (f_past_valid && fall) assume (!sck);  // HST-FRM-002, clause 2
  end

  // ------------------------------------------------------------- assertions

  wire [3:0] tx_push_m = (wr_commit && is_txd && widx_now == 2'd3) ? 4'd1 << seq : 4'd0;
  wire [3:0] rx_pop_m =
      (data_commit && rd_now && is_rxd && widx_now == 2'd0) ? 4'd1 << seq : 4'd0;
  wire [15:0] ferr_m = (wr_commit && is_serr) ? {12'h0, byte_in[3:0]} << {seq, 2'b00} : 16'h0;
  wire [7:0] irq_m = (wr_commit && addr == 7'h12) ? byte_in : 8'h00;
  wire cfg_we_m = wr_commit && is_cfg;
  wire pmem_we_m = wr_commit && is_pdata && widx_now[0] && ptr[7:5] < 3'd4;

  wire strobes_checked = f_past_valid && !clear;
`ifdef HST_KNOWN_258
  reg fall_q;
  always @(posedge clock) fall_q <= fall;
  wire miso_checked = f_past_valid && miso_known && !fall_q;
`else
  wire miso_checked = f_past_valid && miso_known;
`endif

  always @(posedge clock) begin
    if (strobes_checked) begin
      // Each also carries HST-FRM-001 (no strobe without a sample cycle), HST-FRM-003 (the
      // byte's bit order), HST-FRM-004, -005, -006 and -007 (which byte, which address, when).
      HST_FRM_005_cfg_we: assert (cfg_we == cfg_we_m);                    // HST-MAP-004
      if (cfg_we_m) begin
        HST_MAP_004_cfg_addr: assert (cfg_addr == addr);
        HST_FRM_003_cfg_wdata: assert (cfg_wdata == byte_in);
      end
      HST_CTL_003_irq_host_clr: assert (irq_host_clr == irq_m);
      HST_STA_003_fifo_err_clr: assert (fifo_err_clr == ferr_m);
      HST_FIO_001_tx_push: assert (host_tx_push == tx_push_m);            // HST-WIN-001
      if (|tx_push_m) begin
        HST_FIO_001_tx_data:
        assert (host_tx_data[bsel32] == (bsel32[4:3] == 2'b00 ? byte_in[bsel32[2:0]] : txbit));
      end
      HST_FIO_002_rx_pop: assert (host_rx_pop == rx_pop_m);               // HST-FRM-008
      HST_PGM_002_pmem_we: assert (pmem_we == pmem_we_m);
      if (pmem_we_m) begin
        HST_PGM_001_pmem_waddr: assert (pmem_waddr == ptr);
        HST_PGM_002_pmem_wdata:
        assert (pmem_wdata[bsel16] == (bsel16[3] ? pmbit : byte_in[bsel16[2:0]]));
      end
    end
  end

  always @(posedge clock) begin
    if (f_past_valid) begin
      HST_CTL_001_run: assert (run == run_m);
      HST_CTL_002_srst: assert (srst == srst_m);
      HST_ATN_003_attn: assert (attn == attn_m);                          // HST-ATN-001, -002
    end
    // HST-RDL-001 (when it changes), -002 (silence, bit order), -003 (one capture), and every
    // read value: HST-MAP-001..004, HST-STA-001..003, HST-ATN-001, HST-PGM-001, HST-RST-002.
    if (miso_checked) HST_RDL_002_miso: assert (miso == miso_m);
  end

  // HST-RST-001 and -002, stated directly rather than through the monitor.
  reg clear_q = 1'b0;
  always @(posedge clock) clear_q <= clear;
  reg abandoned = 1'b0;  // from a `clear` until `csn` has risen
  always @(posedge clock)
    if (csn) abandoned <= 1'b0;
    else if (clear) abandoned <= 1'b1;

  always @(posedge clock) begin
    if (f_past_valid && clear_q) begin
      HST_RST_001_miso: assert (!miso);
      HST_RST_002_controls: assert (run == 0 && srst == 0 && !attn);
    end
    if (strobes_checked && abandoned) begin
      HST_RST_001_no_strobe:
      assert (!cfg_we && !pmem_we && host_tx_push == 0 && host_rx_pop == 0 &&
          irq_host_clr == 0 && fifo_err_clr == 0);
    end
    // HST-FRM-001: idle cycles carry nothing.
    if (strobes_checked && csn) begin
      HST_FRM_001_no_strobe:
      assert (!cfg_we && !pmem_we && host_tx_push == 0 && host_rx_pop == 0 &&
          irq_host_clr == 0 && fifo_err_clr == 0);
    end
  end

  // ------------------------------------------------------------- covers

  always @(posedge clock) begin
    if (strobes_checked) begin
      HST_FRM_005_cov_cfg: cover (cfg_we_m && byte_in == 8'hA5);
      HST_CTL_003_cov_irq: cover (irq_m != 0);
      HST_STA_003_cov_ferr: cover (ferr_m != 0);
      HST_FIO_001_cov_push: cover (|tx_push_m && txbit && bsel32 == 5'd31);
      HST_FIO_002_cov_pop: cover (|rx_pop_m);
      HST_PGM_002_cov_pmem: cover (pmem_we_m && pmbit && bsel16 == 4'd15);
      HST_FRM_006_cov_second_byte: cover (cfg_we_m && addr == 7'h21);
      HST_FRM_007_cov_cut_then_write: cover (cfg_we_m && f_cut);
      HST_RST_001_cov_abandoned_clocking: cover (abandoned && !csn && sck && !sck_q);
    end
    if (miso_checked && miso) begin
      HST_RDL_002_cov_miso: cover (1'b1);
      HST_RDL_003_cov_capture_changed: cover (rd && is_serr && fifo_err[4*seq+:4] == 0);
      HST_FIO_002_cov_miso: cover (rd && is_rxd);
    end
    HST_CTL_001_cov_run: cover (f_past_valid && run_m != 0);
    HST_CTL_002_cov_srst: cover (f_past_valid && srst_m != 0);
    HST_ATN_001_cov_set_beats_clear: cover (f_past_valid && !clear && |(cause_clr & cond));
    HST_ATN_003_cov_attn: cover (f_past_valid && attn_m);
    HST_RST_001_cov_mid_read: cover (f_past_valid && clear && miso);
  end

  reg [3:0] run_q;
  always @(posedge clock) run_q <= run_m;

  always @(posedge clock) begin
    if (miso_checked && miso && rd) begin
      HST_MAP_001_cov_id: cover (addr == 7'h00);
      HST_STA_001_cov_sstat: cover (addr == 7'h0a);
      HST_STA_002_cov_slvl: cover (addr == 7'h0d);
      HST_STA_003_cov_serr_read: cover (addr == 7'h1b);
      HST_CTL_003_cov_irq_read: cover (addr == 7'h12);
      HST_PGM_001_cov_ptr_read: cover (addr == 7'h70);
    end
    HST_ATN_002_cov_rxavail: cover (f_past_valid && cause == 4'b0001);
    HST_ATN_002_cov_txstarve: cover (f_past_valid && cause == 4'b0010);
    HST_ATN_002_cov_ferr: cover (f_past_valid && cause == 4'b0100);
    HST_ATN_002_cov_irqset: cover (f_past_valid && cause == 4'b1000);
    HST_FRM_001_cov_idle_clocking: cover (f_past_valid && csn && sck && !sck_q);
    HST_RST_002_cov_dirty: cover (f_past_valid && clear_q && run_q != 0);
  end

  reg f_cut = 1'b0;  // a transfer ended with a byte half sampled
  always @(posedge clock) if (csn && live && bitn != 0) f_cut <= 1'b1;

endmodule
