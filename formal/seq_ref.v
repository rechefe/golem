// Reference model of golem_seq_array, written from spec/seq.md alone (SEQ-EXE-006).
// seq_ref_core is one sequencer; seq_ref_shared is the synchronisers, the per-pin
// configuration, the pin composition and the IRQ flags. seq_ref_props.v compares the two.
//
// Not modelled: the deadline trap, irq_set, the stuffer and the chain of SEQ-MAC-002/003 (OUT/IN
// pins, 1 use W and S, their bypass values). seq_props.v checks those, where the ports exist.
`default_nettype none

module seq_ref_core (
    input wire        clock,
    input wire        clear,
    input wire        srst,
    input wire        run,
    input wire        tick_en,
    input wire [15:0] instr,
    input wire        cfg_we,
    input wire [45:0] cfg_wdata,
    input wire [31:0] tx_data,
    input wire        tx_empty,
    input wire        rx_full,
    input wire [15:0] pin_value,
    input wire [ 7:0] irq_flags,
    input wire [ 7:0] mac_flags,
    input wire [31:0] mac_crc,

    output reg  [45:0] cfg_q,
    output reg  [ 4:0] pc,
    output wire [ 3:0] stall,
    output wire        tx_pop,
    output wire        rx_push,
    output wire [31:0] rx_data,
    output wire        maccfg_we,
    output wire [ 4:0] maccfg_data,

    // This sequencer's pin and IRQ writes at this edge.
    output wire [15:0] val_we,
    output wire [15:0] val,
    output wire [15:0] dir_we,
    output wire [15:0] dir,
    output wire [ 7:0] irq_set,
    output wire [ 7:0] irq_clr,

    // What happens at this edge, for the property gates and covers.
    output wire        tick_edge,
    output wire        applied,
    output wire        first_tick,
    output wire        delay_tick,
    output wire        reserved,
    output wire        autopull_now,
    output wire        autopush_due,
    output wire        autopush_now,
    output wire        wait_blocked,
    output wire        fifo_blocked,
    output wire        side_write,
    output wire        dst_write,
    output wire        side_over_dst,
    output wire        osre,
    output wire        taken,
    output wire        pull_runs,
    output wire        push_runs,
    output wire        skipped,
    output wire [31:0] x_q,
    output wire [31:0] y_q,
    output wire [ 5:0] osc_q,
    output wire [ 5:0] isc_q
);
  // SEQ-RST-003, HST-written fields; layout from golem_seq_core's module header.
  initial cfg_q = 46'd0;
  always @(posedge clock)
    if (clear) cfg_q <= 46'd0;
    else if (cfg_we) cfg_q <= cfg_wdata;

  wire [3:0] out_base = cfg_q[3:0], out_width = cfg_q[7:4];
  wire [3:0] set_base = cfg_q[11:8], set_width = cfg_q[15:12];
  wire [3:0] in_base = cfg_q[19:16], in_width = cfg_q[23:20];
  wire [3:0] side_base = cfg_q[27:24];
  wire [2:0] side_width = cfg_q[30:28];
  wire side_pindirs = cfg_q[31], osr_dir = cfg_q[32], isr_dir = cfg_q[33];
  wire [5:0] pull_thresh = {cfg_q[38:34] == 5'd0, cfg_q[38:34]};
  wire [5:0] push_thresh = {cfg_q[43:39] == 5'd0, cfg_q[43:39]};
  wire autopull = cfg_q[44], autopush = cfg_q[45];

  // Architectural state (SEQ-REG-001..004), the delay count, and whether the instruction at
  // this PC has had its first tick edge (SEQ-ENC-005).
  reg [31:0] x, y, osr, isr;
  reg [5:0] osc, isc;
  reg [4:0] delay;
  reg had_tick;
  initial begin
    pc = 5'd0;
    x = 32'd0;
    y = 32'd0;
    osr = 32'd0;
    isr = 32'd0;
    osc = 6'd32;
    isc = 6'd0;
    delay = 5'd0;
    had_tick = 1'b0;
  end

  // Decode (SEQ-ENC-002).
  wire [2:0] opcode = instr[15:13];
  wire [2:0] f75 = instr[7:5];
  wire [5:0] n = {instr[4:0] == 5'd0, instr[4:0]};  // 1 to 32 (SEQ-IN-001, SEQ-OUT-001)

  // SEQ-ENC-007's reserved-value table.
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
  assign reserved = reserved_width || reserved_field;

  wire is_jmp  = !reserved && opcode == 3'd0;
  wire is_wait = !reserved && opcode == 3'd1;
  wire is_in   = !reserved && opcode == 3'd2;
  wire is_out  = !reserved && opcode == 3'd3;
  wire is_push = !reserved && opcode == 3'd4 && !instr[7];
  wire is_pull = !reserved && opcode == 3'd4 && instr[7];
  wire is_mov  = !reserved && opcode == 3'd5;
  wire is_irq  = !reserved && opcode == 3'd6;
  wire is_set  = !reserved && opcode == 3'd7;
  wire irq_wait = is_irq && !instr[7] && instr[6];

  // SEQ-ENC-003/004/006: delay and side-set.
  wire jmp_pin_mac = opcode == 3'd0 && (f75 == 3'd6 || f75 == 3'd7);
  wire [4:0] delay_field =
      (reserved_width || jmp_pin_mac) ? 5'd0 : instr[12:8] & (5'h1f >> side_width);
  wire [4:0] side_value = instr[12:8] >> (3'd5 - side_width);

  // SEQ-PIN-003, SEQ-IN-002.
  wire [31:0] pin_double = {pin_value, pin_value};
  wire [15:0] pins_read = (pin_double >> in_base) & ~(16'hffff << in_width);

  // SEQ-FIO-002/003/004.
  assign pull_runs = is_pull && !(instr[6] && osc < pull_thresh);
  assign push_runs = is_push && !(instr[6] && isc < push_thresh);
  assign skipped = (is_pull || is_push) && !pull_runs && !push_runs;

  // SEQ-REG-005: the refill that happens before the applied instruction.
  wire mov_osr = is_mov && f75 == 3'd5;
  wire autopull_would =
      !reserved && autopull && osc >= pull_thresh && !tx_empty && !is_pull && !mov_osr;
  wire [31:0] osr_cur = autopull_would ? tx_data : osr;
  wire [5:0] osc_cur = autopull_would ? 6'd0 : osc;
  assign osre = osc_cur >= pull_thresh;  // SEQ-REG-007

  // SEQ-OUT-001.
  wire [31:0] low_mask = 32'hffffffff >> (6'd32 - n);
  wire [31:0] out_v = osr_dir ? osr_cur >> (6'd32 - n) : osr_cur & low_mask;
  wire [31:0] out_osr = osr_dir ? osr_cur << n : osr_cur >> n;
  wire [6:0] osc_sum = {1'b0, osc_cur} + {1'b0, n};

  // SEQ-IN-001.
  reg [31:0] in_src;
  always @(*) begin
    case (f75)
      3'd0: in_src = {16'd0, pins_read};
      3'd1: in_src = x;
      3'd2: in_src = y;
      default: in_src = 32'd0;
    endcase
  end
  wire [31:0] in_f = in_src & low_mask;
  wire [31:0] in_isr = isr_dir ? (isr << n) | in_f : (isr >> n) | (in_f << (6'd32 - n));
  wire [6:0] isc_sum = {1'b0, isc} + {1'b0, n};

  // SEQ-MOV-002/004.
  reg [31:0] mov_s;
  always @(*) begin
    case (instr[2:0])
      3'd0: mov_s = {16'd0, pins_read};
      3'd1: mov_s = x;
      3'd2: mov_s = y;
      3'd3: mov_s = isr;
      3'd4: mov_s = osr_cur;
      3'd5: mov_s = mac_crc;
      default: mov_s = 32'd0;
    endcase
  end
  wire [31:0] mov_rev;
  genvar i;
  generate
    for (i = 0; i < 32; i = i + 1) begin : bitrev
      assign mov_rev[i] = mov_s[31-i];
    end
  endgenerate
  wire [31:0] mov_r = instr[4:3] == 2'd1 ? ~mov_s : instr[4:3] == 2'd2 ? mov_rev : mov_s;

  // What the instruction's own effect would leave in ISR (SEQ-REG-006).
  wire mov_isr = is_mov && f75 == 3'd4;
  wire [31:0] isr_own = is_in ? in_isr : mov_isr ? mov_r : push_runs ? 32'd0 : isr;
  wire [5:0] isc_own =
      is_in ? (isc_sum > 7'd32 ? 6'd32 : isc_sum[5:0]) : (push_runs || mov_isr) ? 6'd0 : isc;
  assign autopush_due = !reserved && autopush && isc_own >= push_thresh;

  // SEQ-WAI-001/002, SEQ-IRQ-003.
  reg wait_bit;
  always @(*) begin
    case (instr[6:5])
      2'd0: wait_bit = pin_value[instr[3:0]];
      2'd1: wait_bit = irq_flags[instr[2:0]];
      default: wait_bit = mac_flags[instr[2:0]];
    endcase
  end
  assign wait_blocked = (is_wait && wait_bit != instr[7]) ||
      (irq_wait && (!had_tick || irq_flags[instr[5:3]]));
  // SEQ-FIO-002/003, SEQ-OUT-004, SEQ-REG-006.
  assign fifo_blocked =
      (push_runs && instr[5] && rx_full) ||
      (pull_runs && instr[5] && tx_empty) ||
      (is_out && autopull && osc >= pull_thresh && tx_empty) ||
      (autopush_due && rx_full);

  // SEQ-EXE-001/003/004/005.
  wire running = !clear && !srst && run;
  assign tick_edge = running && tick_en;
  assign delay_tick = tick_edge && delay != 5'd0;
  wire presented = tick_edge && delay == 5'd0;
  assign first_tick = presented && !had_tick;
  assign applied = presented && !wait_blocked && !fifo_blocked;
  assign stall = (!running || applied) ? 4'b0000 :
      !tick_en ? 4'b0001 :
      delay != 5'd0 ? 4'b0010 :
      wait_blocked ? 4'b0100 : 4'b1000;

  assign autopull_now = applied && autopull_would;
  assign autopush_now = applied && autopush_due;
  assign tx_pop = autopull_now || (applied && pull_runs);
  assign rx_push = autopush_now || (applied && push_runs);
  assign rx_data = autopush_due ? isr_own : isr;

  // SEQ-JMP-002/003/004.
  reg cond;
  always @(*) begin
    case (f75)
      3'd0: cond = 1'b1;
      3'd1: cond = x == 32'd0;
      3'd2: cond = x != 32'd0;
      3'd3: cond = y == 32'd0;
      3'd4: cond = x != y;
      3'd5: cond = !osre;
      3'd6: cond = pin_value[{1'b0, instr[10:8]}] == instr[12];
      default: cond = mac_flags[instr[10:8]] == instr[12];
    endcase
  end
  assign taken = applied && is_jmp && cond;

  // SEQ-OUT-003, SEQ-SET-001, SEQ-MOV-003: the destination write of OUT, SET or MOV.
  wire has_dst = is_out || is_set || is_mov;
  wire [31:0] dst_w = is_out ? out_v : is_set ? {27'd0, instr[4:0]} : mov_r;
  assign maccfg_we = applied && (is_out || is_set) && f75 == 3'd5;
  assign maccfg_data = dst_w[4:0];

  // SEQ-PIN-001/002: group masks and data rotated into pin-index order.
  function [15:0] rotl(input [15:0] v, input [3:0] by);
    reg [31:0] d;
    begin
      d = {v, v} << by;
      rotl = d[31:16];
    end
  endfunction

  wire group_set = is_set;
  wire [3:0] dst_base = group_set ? set_base : out_base;
  wire [3:0] dst_width = group_set ? set_width : out_width;
  wire [15:0] dst_ones = ~(16'hffff << dst_width);
  wire dst_pins = applied && has_dst && f75 == 3'd0;
  wire dst_pindirs = applied && has_dst && f75 == 3'd1;
  wire [15:0] dst_mask = rotl(dst_ones, dst_base);
  wire [15:0] dst_data = rotl(dst_w[15:0] & dst_ones, dst_base);
  assign dst_write = (dst_pins || dst_pindirs) && dst_width != 4'd0;

  // SEQ-ENC-005, SEQ-PIN-004.
  assign side_write = first_tick && !jmp_pin_mac && !reserved_width && side_width != 3'd0;
  wire [15:0] side_ones = ~(16'hffff << side_width);
  wire [15:0] side_mask = rotl(side_ones, side_base);
  wire [15:0] side_data = rotl({11'd0, side_value} & side_ones, side_base);

  // SEQ-PIN-005: the side-set wins over this instruction's own destination.
  wire [15:0] sv = (side_write && !side_pindirs) ? side_mask : 16'd0;
  wire [15:0] sd = (side_write && side_pindirs) ? side_mask : 16'd0;
  assign val_we = sv | (dst_pins ? dst_mask : 16'd0);
  assign dir_we = sd | (dst_pindirs ? dst_mask : 16'd0);
  assign val = (side_data & sv) | (dst_data & ~sv);
  assign dir = (side_data & sd) | (dst_data & ~sd);
  // A side-set bit that displaces a different destination bit on the same pin.
  assign side_over_dst = |(sv & (dst_pins ? dst_mask : 16'd0) & (side_data ^ dst_data)) ||
      |(sd & (dst_pindirs ? dst_mask : 16'd0) & (side_data ^ dst_data));

  // SEQ-IRQ-002/003.
  wire [7:0] irq_bit = 8'd1 << instr[5:3];
  wire irq_wait_write = first_tick && irq_wait;
  wire irq_apply = applied && is_irq && !irq_wait;
  assign irq_set = (irq_wait_write || (irq_apply && !instr[7])) ? irq_bit : 8'd0;
  assign irq_clr = (irq_apply && instr[7]) ? irq_bit : 8'd0;

  assign x_q = x;
  assign y_q = y;
  assign osc_q = osc;
  assign isc_q = isc;

  // State update (SEQ-RST-002, SEQ-RST-007, SEQ-EXE-002/003).
  always @(posedge clock) begin
    if (clear || srst) begin
      pc <= 5'd0;
      x <= 32'd0;
      y <= 32'd0;
      osr <= 32'd0;
      isr <= 32'd0;
      osc <= 6'd32;
      isc <= 6'd0;
      delay <= 5'd0;
      had_tick <= 1'b0;
    end else if (delay_tick) begin
      delay <= delay - 5'd1;
    end else if (presented && !applied) begin
      had_tick <= 1'b1;
    end else if (applied) begin
      had_tick <= 1'b0;
      delay <= delay_field;
      pc <= (is_jmp && cond) ? instr[4:0] : pc + 5'd1;
      osr <= osr_cur;
      osc <= osc_cur;
      if (is_out) begin
        osr <= out_osr;
        osc <= osc_sum > 7'd32 ? 6'd32 : osc_sum[5:0];
      end
      if (pull_runs && !tx_empty) begin
        osr <= tx_data;
        osc <= 6'd0;
      end
      if (mov_osr) begin
        osr <= mov_r;
        osc <= 6'd0;
      end
      isr <= autopush_due ? 32'd0 : isr_own;
      isc <= autopush_due ? 6'd0 : isc_own;
      if (is_jmp && f75 == 3'd2) x <= x - 32'd1;
      if (has_dst && f75 == 3'd2) x <= dst_w;
      if (has_dst && f75 == 3'd3) y <= dst_w;
    end
  end
endmodule

// Everything the four sequencers share.
module seq_ref_shared (
    input wire        clock,
    input wire        clear,
    input wire [12:0] prot_in,
    input wire        pin_cfg_we,
    input wire [47:0] pin_cfg_wdata,
    input wire [ 7:0] irq_host_clr,
    // Sequencer s's writes, s0 in the low bits.
    input wire [63:0] val_we,
    input wire [63:0] val,
    input wire [63:0] dir_we,
    input wire [63:0] dir,
    input wire [31:0] irq_set,
    input wire [31:0] irq_clr,

    output reg  [47:0] pin_cfg_q,
    output wire [15:0] pin_value,
    output reg  [13:0] pin_out,
    output reg  [ 7:0] pin_oe,
    output reg  [ 7:0] irq_flags,
    output wire [13:0] written_val,
    output wire [ 7:0] written_dir
);
  // Layout from golem_seq_array's module header.
  wire [7:0] od = pin_cfg_q[7:0];
  wire [13:0] oinv = pin_cfg_q[21:8];
  wire [12:0] iinv = pin_cfg_q[34:22];
  wire [12:0] sdepth = pin_cfg_q[47:35];

  // TOP-SYN-001, SEQ-PIN-010/011: two stages, both clocked at every edge and never reset.
  reg [12:0] sync1, sync2;
  always @(posedge clock) begin
    sync1 <= prot_in;
    sync2 <= sync1;
  end
  // SEQ-PIN-001/009.
  assign pin_value = {3'd0, ((sdepth & sync1) | (~sdepth & sync2)) ^ iinv};

  // SEQ-PIN-006: the lowest-numbered writer wins, value and direction independently.
  wire [15:0] v0 = val_we[15:0], v1 = val_we[31:16], v2 = val_we[47:32], v3 = val_we[63:48];
  wire [15:0] d0 = dir_we[15:0], d1 = dir_we[31:16], d2 = dir_we[47:32], d3 = dir_we[63:48];
  wire [15:0] any_v = v0 | v1 | v2 | v3, any_d = d0 | d1 | d2 | d3;
  wire [15:0] new_v = (v0 & val[15:0]) | (~v0 & v1 & val[31:16]) |
      (~v0 & ~v1 & v2 & val[47:32]) | (~v0 & ~v1 & ~v2 & v3 & val[63:48]);
  wire [15:0] new_d = (d0 & dir[15:0]) | (~d0 & d1 & dir[31:16]) |
      (~d0 & ~d1 & d2 & dir[47:32]) | (~d0 & ~d1 & ~d2 & d3 & dir[63:48]);

  // SEQ-PIN-012: the last value written is held. SEQ-PIN-014: no direction above uio.
  reg [13:0] held_val;
  reg [7:0] held_dir;
  assign written_val = any_v[13:0];
  assign written_dir = any_d[7:0];
  wire [13:0] next_val = (held_val & ~any_v[13:0]) | new_v[13:0];
  wire [7:0] next_dir = (held_dir & ~any_d[7:0]) | new_d[7:0];

  initial begin
    pin_cfg_q = 48'd0;
    held_val = 14'd0;
    held_dir = 8'd0;
    pin_out = 14'd0;
    pin_oe = 8'd0;
    irq_flags = 8'd0;
  end

  wire [7:0] any_set = irq_set[7:0] | irq_set[15:8] | irq_set[23:16] | irq_set[31:24];
  wire [7:0] any_clr = irq_clr[7:0] | irq_clr[15:8] | irq_clr[23:16] | irq_clr[31:24];

  always @(posedge clock) begin
    if (clear) begin
      pin_cfg_q <= 48'd0;  // SEQ-RST-003
      held_val <= 14'd0;  // SEQ-RST-004
      held_dir <= 8'd0;
      pin_out <= 14'd0;
      pin_oe <= 8'd0;
      irq_flags <= 8'd0;  // SEQ-RST-005
    end else begin
      if (pin_cfg_we) pin_cfg_q <= pin_cfg_wdata;
      held_val <= next_val;
      held_dir <= next_dir;
      // SEQ-PIN-007, then SEQ-PIN-008, then TOP-LAT-001's register (SEQ-PIN-013).
      pin_out <= (next_val & ~{6'd0, od}) ^ oinv;
      pin_oe <= next_dir;
      // SEQ-IRQ-004/005: set beats every clear.
      irq_flags <= (irq_flags & ~(irq_host_clr | any_clr)) | any_set;
    end
  end
endmodule
