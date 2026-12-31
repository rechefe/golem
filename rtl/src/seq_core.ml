(* PHY sequencer core: one sequencers datapath and control. Spec: spec/seq.md, the SEQ-*
   requirements. This module owns the architectural state (SEQ-REG-001..007), the eight-opcode
   decode and semantics (SEQ-ENC, SEQ-JMP, SEQ-WAI, SEQ-IN, SEQ-OUT, SEQ-SET-001, SEQ-FIO,
   SEQ-MOV, SEQ-IRQ groups), the MAC connections (SEQ-MAC), the stall logic (SEQ-EXE-004) and this sequencers own reset, both
   the shared [clear] (SEQ-RST-001, SEQ-RST-002) and its own per-sequencer [srst]
   (SEQ-RST-007). The pin array (seq_pins.ml) owns the synchroniser chains,
   per-pin configuration and the composition across sequencers (SEQ-PIN group); this module
   reads the already-synchronised, already-inverted 16-bit input pin space it is handed and
   emits its own write requests rather than touching a pin register directly.

   The host register map (HST-*, issue #9) does not exist yet. Per "Configuration registers",
   this file owns each fields name, width, encoding and reset value but not its address; the
   Interface table leaves the shape of the [cfg_*] write port open ("—"). This modules choice,
   recorded in the PR: one write-enable/data pair per sequencer, data a single packed word in
   the tables field order (LSB first), so the hosts eventual register map can write every
   field as one or as several writes without constraining this files own encoding.

   SEQ-REG-002's "X and Y are 32 bits wide in the generated Verilog" is a statement about this
   module's elaborated structure rather than about port behaviour, so no cocotb test against
   src/*.v's ports can check it (agents/verifier.md reads only module headers there) - the same
   wall PR #211/#213 hit for PMM-MEM-001/PMM-MEM-002, resolved there with a structural expect
   test walking the Hardcaml signal graph directly. test_seq_core.ml's "SEQ-REG-002" test does
   the same here, on [x] and [y] below (issue #231).

   SEQ-IN-003's and SEQ-PIN-013's generated-Verilog clauses - no flip-flop of this module's own
   between [input_space] and the decode that reads it (SEQ-IN-003), and none between that
   decode's own/side write and seq_pins.ml's TOP-LAT-001 register (SEQ-PIN-013) - are the same
   kind of structural statement, checked across this module and seq_pins.ml's by
   test_seq_array.ml's "SEQ-IN-003" and "SEQ-PIN-013" tests (issue #231); see seq_pins.ml's
   header for the latter's other half. *)

open! Core
open! Hardcaml
open Signal

module Cfg = struct
  (* Packed per-sequencer configuration word, LSB-first in the order of the "Configuration
     registers" (per sequencer) table. 46 bits total. Every field resets to 0 (SEQ-RST-003). *)
  let out_base_lo = 0
  let out_width_lo = 4
  let set_base_lo = 8
  let set_width_lo = 12
  let in_base_lo = 16
  let in_width_lo = 20
  let side_base_lo = 24
  let side_width_lo = 28
  let side_pindirs_lo = 31
  let osr_dir_lo = 32
  let isr_dir_lo = 33
  let pull_thresh_lo = 34
  let push_thresh_lo = 39
  let autopull_lo = 44
  let autopush_lo = 45
  let width = 46
end

module I = struct
  type 'a t =
    { clock : 'a
    ; clear : 'a (* TOP-RST-001, via SEQ-RST-002/003 *)
    ; run : 'a (* HST-*s register; this block only reads it (SEQ-RST-001, SEQ-EXE-005). *)
    ; srst : 'a
      (* HST-*s register (HST-CTL-002, issue #9); this block only reads it and applies the
         architectural-reset effect SEQ-RST-007 states (SEQ-RST-007, SEQ-EXE-004,
         SEQ-EXE-005). *)
    ; tick_en : 'a (* MAC-*s tick generator (SEQ-EXE-001s "tick edge"). *)
    ; instr : 'a [@bits 16] (* PMM-*, read combinationally at [pc] (SEQ-ENC-001). *)
    ; cfg_we : 'a
    ; cfg_wdata : 'a [@bits 46] (* Cfgs packed layout. *)
    ; input_space : 'a [@bits 16]
      (* The 16-entry input pin space after synchroniser + input invert (SEQ-PIN-003s
         source), from seq_pins.ml. Bits 13..15 are the "no pin" entries, already 0. Used
         combinationally below (pins_value_32, wait_selected_bit) with no register of this
         module's own in between (SEQ-IN-003's generated-Verilog clause, issue #231). *)
    ; tx_data : 'a [@bits 32]
    ; tx_empty : 'a
    ; rx_full : 'a
    ; irq_flags : 'a [@bits 8] (* Current shared value (SEQ-IRQ-001..004). *)
    ; mac_flags : 'a [@bits 8] (* Bit 7 is not read: [claim_ref] stands for it (SEQ-JMP-005). *)
    ; mac_crc : 'a [@bits 32]
    ; claim_ref : 'a (* MAC flag 7 as this sequencer reads it (SEQ-JMP-005, SEQ-WAI-001). *)
      (* The MAC inputs below and [claim_ref] are bounded and given bypass values by
         SEQ-MAC-001, which MAC-* keeps; this block does not check the bounds. *)
    ; chn_out_pins : 'a [@bits 2] (* SEQ-MAC-002, SEQ-MAC-005 *)
    ; stf_we : 'a (* SEQ-MAC-005 *)
    ; chn_in_bit : 'a (* SEQ-MAC-003 *)
    ; trap : 'a (* SEQ-MAC-006 *)
    ; trap_pc : 'a [@bits 5]
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { pc : 'a [@bits 5] (* SEQ-REG-001 *)
    ; stall : 'a [@bits 4] (* SEQ-EXE-004: bit0 tick, bit1 delay, bit2 wait, bit3 fifo. *)
    ; tx_pop : 'a
    ; rx_data : 'a [@bits 32]
    ; rx_push : 'a
    ; irq_we : 'a
    ; irq_idx : 'a [@bits 3]
    ; irq_val : 'a
    ; maccfg_data : 'a [@bits 5]
    ; maccfg_we : 'a
    ; chn_out : 'a (* SEQ-MAC-002 *)
    ; chn_out_bit : 'a
    ; chn_in : 'a (* SEQ-MAC-003 *)
    ; chn_in_pin : 'a
    ; own_active : 'a
      (* This edges destination-group write: OUT/SET/MOV to pins/pindirs, or the stuffer's
         (SEQ-MAC-005). *)
    ; own_domain : 'a (* 0 = pin value, 1 = pin direction. *)
    ; own_base : 'a [@bits 4]
    ; own_width : 'a [@bits 4]
    ; own_data : 'a [@bits 16]
    ; side_active : 'a (* SEQ-PIN-004s write, at the edge SEQ-ENC-005 names. *)
    ; side_domain : 'a
    ; side_base : 'a [@bits 4]
    ; side_width : 'a [@bits 3]
    ; side_data : 'a [@bits 16]
    ; cfg_q : 'a [@bits 46]
      (* The configuration register's current value, so the chip top can merge a host byte
         write into it (HST-MAP-004, cfg_decode.ml). *)
    }
  [@@deriving hardcaml]
end

(* Opcodes, SEQ-ENC-002. *)
let op_jmp = 0
let op_wait = 1
let op_in = 2
let op_out = 3
let op_fio = 4
let op_mov = 5
let op_irq = 6
let op_set = 7

(* [reserved_dst d] is true for [d] = 3d6 or 3d7: the shared OUT/SET/MOV destination tables
   two reserved codes (SEQ-ENC-007s table). *)
let reserved_dst d = bit d 2 &: bit d 1

(* True for [d] = 3d0 or 3d1: [pins] or [pindirs], the two group destinations. *)
let pins_or_pindirs d = ~:(bit d 2) &: ~:(bit d 1)

(* [dyn_bit v idx n] reads bit [idx] of the [n]-wide vector [v], [idx] a runtime signal. *)
let dyn_bit v idx n = mux idx (List.init n ~f:(fun j -> bit v j))

(* Saturating add to a 6-bit (0..32) counter: [min (base + amt) 32]. *)
let sat_add32 base6 amt6 =
  let sum = uresize base6 7 +: uresize amt6 7 in
  mux2 (sum >=:. 32) (of_int ~width:6 32) (uresize sum 6)

(* An [n] field (5 bits, 1..31 literal, 0 meaning 32), as a 6-bit amount 1..32. *)
let n_field_to_amount field5 =
  mux2 (field5 ==:. 0) (of_int ~width:6 32) (uresize field5 6)

(* A 32-bit mask with the low [amt6] bits set (amt6 in 0..32), rest 0. *)
let low_bits_mask32 amt6 = ~:(log_shift sll (ones 32) amt6)

let module_name = "golem_seq_core"

let create (scope : Scope.t) (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  let spec = Reg_spec.create ~clock:i.clock ~clear:i.clear () in
  (* SEQ-RST-007: srst is this sequencer's own synchronous reset of its architectural state
     and of that state alone - no field of either Configuration registers table (SEQ-RST-003),
     no pin value or direction (SEQ-RST-004, SEQ-PIN-012) and no irq_flags bit (SEQ-RST-005) is
     a writer this requirement adds, so [cfg] below stays on [spec] ([clear] alone) and only the
     architectural registers move to [arch_spec]. Since [srst] is this one sequencer's own
     input, [arch_spec]'s window is scoped to this instance the way the requirement's per-run
     window is - no extra bookkeeping is needed to keep one sequencer's srst from reaching
     another's state. *)
  let arch_spec = Reg_spec.create ~clock:i.clock ~clear:(i.clear |: i.srst) () in
  let open Always in
  (* -- Configuration registers (SEQ-RST-003: every field resets to 0). -- *)
  let cfg = reg spec ~enable:i.cfg_we i.cfg_wdata -- "cfg" in
  let field lo w = select cfg (lo + w - 1) lo in
  let out_base = field Cfg.out_base_lo 4 in
  let out_width = field Cfg.out_width_lo 4 in
  let set_base = field Cfg.set_base_lo 4 in
  let set_width = field Cfg.set_width_lo 4 in
  let in_base = field Cfg.in_base_lo 4 in
  let in_width = field Cfg.in_width_lo 4 in
  let side_base = field Cfg.side_base_lo 4 in
  let side_width_reg = field Cfg.side_width_lo 3 in
  let side_pindirs = field Cfg.side_pindirs_lo 1 in
  let osr_dir = field Cfg.osr_dir_lo 1 in
  let isr_dir = field Cfg.isr_dir_lo 1 in
  let pull_thresh = field Cfg.pull_thresh_lo 5 in
  let push_thresh = field Cfg.push_thresh_lo 5 in
  let autopull_en = field Cfg.autopull_lo 1 in
  let autopush_en = field Cfg.autopush_lo 1 in
  let pull_thresh6 = n_field_to_amount pull_thresh in
  let push_thresh6 = n_field_to_amount push_thresh in
  (* -- Architectural state (SEQ-REG-001..004), reset by SEQ-RST-001/002 and, per sequencer, by
     SEQ-RST-007's srst - both via [arch_spec]'s combined clear. -- *)
  let pc = Variable.reg arch_spec ~width:5 in
  (* SEQ-REG-002: X and Y, written by SET/OUT/MOV/JMP x-- below and by reset, each declared
     32 bits wide here - test_seq_core.ml's "SEQ-REG-002" test checks that width survives into
     the generated Verilog (issue #231). *)
  let x = Variable.reg arch_spec ~width:32 in
  let y = Variable.reg arch_spec ~width:32 in
  let osr = Variable.reg arch_spec ~width:32 in
  let isr = Variable.reg arch_spec ~width:32 in
  let osc_spec = Reg_spec.override arch_spec ~clear_to:(of_int ~width:6 32) in
  let osc = Variable.reg osc_spec ~width:6 in
  let isc = Variable.reg arch_spec ~width:6 in
  (* The outstanding delay and the instruction boundary (SEQ-RST-002's Note, SEQ-RST-007's
     Statement): not one of the six named registers but reset with them all the same, so a
     sequencer coming out of either window has no delay tick outstanding and its next applied
     instruction is its first tick edge. *)
  let delay_ctr = Variable.reg arch_spec ~width:5 in
  let fresh_spec = Reg_spec.override arch_spec ~clear_to:vdd in
  let fresh = Variable.reg fresh_spec ~width:1 in
  List.iter
    [ pc, "pc"; x, "x"; y, "y"; osr, "osr"; isr, "isr"; osc, "osc"; isc, "isc"
    ; delay_ctr, "delay_ctr"; fresh, "fresh"
    ]
    ~f:(fun (v, name) -> ignore (v.value -- name : Signal.t));
  (* -- Decode (SEQ-ENC-001, SEQ-ENC-002). -- *)
  let opcode = select i.instr 15 13 in
  let field58 = select i.instr 12 8 in
  (* instr[12:8] *)
  let operand = select i.instr 7 0 in
  let top3 = select operand 7 5 in
  (* cond (JMP) / dst (OUT, SET, MOV) / src (IN): all instr[7:5]. *)
  let low5 = select operand 4 0 in
  (* addr (JMP) / idx (WAIT) / n (IN, OUT) / imm (SET): all instr[4:0]. *)
  let pol = bit operand 7 in
  (* WAIT.pol, IRQ.clear share instr[7]; read per opcode below. *)
  let wait_src = select operand 6 5 in
  let wait_idx = low5 in
  let in_src = top3 in
  let n_in = low5 in
  let dst_field = top3 in
  let n_out = low5 in
  let imm_set = low5 in
  (* SEQ-FIO-001: dir selects PUSH/PULL, ifx is iffull/ifempty, block selects blocking.
     instr[4:0] (low5) is don't-care for this opcode (SEQ-ENC-008) and is read nowhere below. *)
  let fio_dir = bit operand 7 in
  let fio_ifx = bit operand 6 in
  let fio_block = bit operand 5 in
  let mov_op = select operand 4 3 in
  let mov_src = select operand 2 0 in
  let irq_clear = bit operand 7 in
  let irq_wait = bit operand 6 in
  let irq_i = select operand 5 3 in
  (* JMP pin / JMP macflags own reading of instr[12:8] (SEQ-ENC-006): {pol, -, i[2:0]}. *)
  let jmp_pol2 = bit field58 4 in
  let jmp_i2 = select field58 2 0 in
  let jmp_pin_or_macflag =
    ((opcode ==:. op_jmp) &: (top3 ==:. 6 |: (top3 ==:. 7))) -- "jmp_pin_or_macflag"
  in
  (* -- SEQ-ENC-003: the delay/side-set split by SIDE_WIDTH, computed for every legal [w]. -- *)
  (* SEQ-ENC-004: every opcode except JMP pin/macflag (overridden below by
     [jmp_pin_or_macflag]) reads instr[12:8] as this split. SEQ-ENC-008: idx[4] (WAIT, pin)
     and idx[4:3] (WAIT, irq/macflag) are don't-care, by never being read off [wait_idx]. *)
  let delay_for_w w =
    if w = 5 then zero 5 else uresize (select field58 (5 - w - 1) 0) 5
  in
  let side_for_w w = if w = 0 then zero 5 else uresize (select field58 4 (5 - w)) 5 in
  let delay_cases = List.init 6 ~f:delay_for_w @ [ zero 5; zero 5 ] in
  let side_cases = List.init 6 ~f:side_for_w @ [ zero 5; zero 5 ] in
  let side_width_reserved = (side_width_reg >=:. 6) -- "side_width_reserved" in
  let split_delay5 = mux side_width_reg delay_cases in
  let split_side5 = mux side_width_reg side_cases in
  (* -- SEQ-ENC-007: reserved instruction fields and the reserved SIDE_WIDTH override. -- *)
  let reserved_field =
    (opcode ==:. op_wait &: (wait_src ==:. 3))
    |: (opcode ==:. op_in &: bit in_src 2)
    |: ((opcode ==:. op_out |: (opcode ==:. op_set) |: (opcode ==:. op_mov))
        &: reserved_dst dst_field)
    |: (opcode ==:. op_mov &: (mov_src ==:. 7 |: (mov_op ==:. 3)))
  in
  let reserved_total = (reserved_field |: side_width_reserved) -- "reserved_total" in
  (* -- Stalls and tick-edge bookkeeping (SEQ-EXE-004, Definitions: tick edge). [srst] = 0 is
     a fourth conjunct of *Tick edge* alongside [clear] = 0 (SEQ-RST-007's fourth Note), so no
     instruction is applied, no delay tick advances and no side-set/IRQ-wait first-tick-edge
     write fires at an edge this sequencer's [srst] = 1 is sampled: every downstream signal
     gated on [is_tick_edge] below (apply_edge, first_edge_eval, ...) is gated on this too. -- *)
  let is_tick_edge = (i.tick_en &: i.run &: ~:(i.clear) &: ~:(i.srst)) -- "is_tick_edge" in
  let delay_outstanding = delay_ctr.value <>:. 0 in
  let is_eval_edge = is_tick_edge &: ~:delay_outstanding in
  let first_edge_eval = (is_eval_edge &: fresh.value) -- "first_edge_eval" in
  (* MAC flag [i] as this sequencer reads it (SEQ-JMP-005). *)
  let mac_flags = i.claim_ref @: select i.mac_flags 6 0 in
  (* WAITs selected bit (SEQ-WAI-001). *)
  let wait_selected_bit =
    mux
      wait_src
      [ dyn_bit i.input_space (select wait_idx 3 0) 16
      ; dyn_bit i.irq_flags (select wait_idx 2 0) 8
      ; dyn_bit mac_flags (select wait_idx 2 0) 8
      ; gnd
      ]
  in
  (* SEQ-WAI-002: blocked (stall[2]) until the selected bit equals [pol]; re-evaluated at
     every tick edge via this same combinational signal, never advancing [delay_ctr] or PC. *)
  let is_wait_blocked =
    ~:reserved_total &: (opcode ==:. op_wait) &: (wait_selected_bit <>: pol)
  in
  (* Autopull (SEQ-REG-005): evaluated before the instructions own effect, for any opcode
     except PULL and MOV-to-osr (carve-outs on the instructions fields), and never for a
     reserved-field (or reserved-SIDE_WIDTH) instruction (SEQ-ENC-007). *)
  let autopull_due_raw =
    ((autopull_en ==:. 1)
     &: (osc.value >=: pull_thresh6)
     &: ~:(opcode ==:. op_fio &: fio_dir)
     &: ~:(opcode ==:. op_mov &: (dst_field ==:. 5))
     &: ~:reserved_total)
    -- "autopull_due_raw"
  in
  let out_autopull_blocks = (opcode ==:. op_out) &: autopull_due_raw &: i.tx_empty in
  (* PUSH/PULLs iffull/ifempty carve-out (SEQ-FIO-004): below threshold, neither blocks nor
     reads rx_full/tx_empty; at or above, SEQ-FIO-002/003 govern as usual. *)
  let push_governed = ~:(fio_ifx &: (isc.value <: push_thresh6)) in
  let pull_governed = ~:(fio_ifx &: (osc.value <: pull_thresh6)) in
  let push_block_cond =
    (opcode ==:. op_fio) &: ~:fio_dir &: fio_block &: push_governed &: i.rx_full
  in
  let pull_block_cond =
    (opcode ==:. op_fio) &: fio_dir &: fio_block &: pull_governed &: i.tx_empty
  in
  (* Autopush (SEQ-REG-006): evaluated after the instructions own effect on ISR/isc. Only IN
     changes isc via its own semantics; PUSH and MOV-to-isr reset it to 0 as part of their own
     effect, which is why the "after effect" value is computed per opcode here. *)
  let isc_after_in_shift = sat_add32 isc.value (n_field_to_amount n_in) in
  let isc_after_own_effect =
    mux2
      (opcode ==:. op_in &: ~:reserved_total)
      isc_after_in_shift
      (mux2
         (opcode ==:. op_fio &: ~:fio_dir &: ~:reserved_total &: push_governed)
         (zero 6)
         (mux2 (opcode ==:. op_mov &: (dst_field ==:. 4) &: ~:reserved_total) (zero 6) isc.value))
  in
  let autopush_due_tentative =
    ((autopush_en ==:. 1) &: (isc_after_own_effect >=: push_thresh6) &: ~:reserved_total)
    -- "autopush_due_tentative"
  in
  let autopush_blocks = autopush_due_tentative &: i.rx_full in
  let is_fifo_blocked =
    (~:reserved_total
     &: (push_block_cond |: pull_block_cond |: out_autopull_blocks |: autopush_blocks))
    -- "is_fifo_blocked"
  in
  (* IRQ ... wait (SEQ-IRQ-003): blocked at its own first tick edge whatever the flag held, and
     at later ticks while the flag still reads 1. *)
  let is_irqwait_blocked =
    (~:reserved_total
     &: (opcode ==:. op_irq)
     &: ~:irq_clear
     &: irq_wait
     &: (fresh.value |: dyn_bit i.irq_flags irq_i 8))
    -- "is_irqwait_blocked"
  in
  let blocked = (is_wait_blocked |: is_fifo_blocked |: is_irqwait_blocked) -- "blocked" in
  let apply_edge = (is_eval_edge &: ~:blocked) -- "apply_edge" in
  (* -- Autopull/autopush actually firing this edge (gated by application happening at all). -- *)
  let autopull_fires = (autopull_due_raw &: ~:(i.tx_empty) &: apply_edge) -- "autopull_fires" in
  let autopush_fires = (autopush_due_tentative &: ~:(i.rx_full) &: apply_edge) -- "autopush_fires" in
  (* -- stall (SEQ-EXE-004): combinational, priority-ordered, one-hot or 0000. [srst] sits in
     this clause exactly where [clear] does (SEQ-EXE-004's second Note): a sequencer held in
     reset is reset, not stalled. -- *)
  let stall =
    mux2
      (~:(i.run) |: i.clear |: i.srst)
      (zero 4)
      (mux2
         ~:(i.tick_en)
         (of_int ~width:4 0b0001)
         (mux2
            delay_outstanding
            (of_int ~width:4 0b0010)
            (mux2
               (is_wait_blocked |: is_irqwait_blocked)
               (of_int ~width:4 0b0100)
               (mux2 is_fifo_blocked (of_int ~width:4 0b1000) (zero 4)))))
    -- "stall"
  in
  (* -- JMP condition evaluation (SEQ-JMP-002). osre reads osc as autopull this edge leaves it
     (SEQ-REG-007). -- *)
  let osc_post_pull = mux2 autopull_fires (zero 6) osc.value in
  let osre = osc_post_pull >=: pull_thresh6 in
  (* SEQ-JMP-004: an absolute index into input pins 0..7 only. *)
  let jmp_pin_bit = dyn_bit i.input_space jmp_i2 8 in
  (* SEQ-JMP-005: read-only to every sequencer, indexed 0..7. *)
  let jmp_macflag_bit = dyn_bit mac_flags jmp_i2 8 in
  let cond_eval =
    mux
      top3
      [ vdd (* always *)
      ; x.value ==:. 0 (* !x *)
      ; x.value <>:. 0 (* x-- : read before post-decrement *)
      ; y.value ==:. 0 (* !y *)
      ; x.value <>: y.value (* x!=y *)
      ; ~:osre (* !osre *)
      ; jmp_pin_bit ==: jmp_pol2 (* pin *)
      ; jmp_macflag_bit ==: jmp_pol2 (* macflag *)
      ]
  in
  (* SEQ-JMP-001: addr is the absolute target; the condition is cond_eval above. *)
  let branch_taken = (opcode ==:. op_jmp) &: cond_eval &: ~:reserved_total in
  (* SEQ-EXE-002: PC advances by one, wrapping at WORDS = 32. *)
  let pc_increment = mod_counter ~max:31 pc.value in
  let pc_next = mux2 branch_taken (uresize low5 5) pc_increment in
  (* -- OUTs shift (SEQ-OUT-001, SEQ-REG-003), fed from the autopull-refilled OSR where one
     fired this edge (SEQ-OUT-004). -- *)
  let n_out_amt6 = n_field_to_amount n_out in
  (* SEQ-REG-005: the OSR as the autopull of this edge, if one fires, leaves it - "before that
     instruction's own effect". Every reader of OSR at an applied edge takes this and not
     [osr.value]: OUT's V and shift below (SEQ-OUT-001, SEQ-OUT-004) and MOV's [osr] source
     (SEQ-MOV-001/002). [osc]'s matching post-refill value is [osc_post_pull] above. *)
  let osr_post_pull = (mux2 autopull_fires i.tx_data osr.value) -- "osr_post_pull" in
  let mask_n_out = low_bits_mask32 n_out_amt6 in
  let out_v_right = osr_post_pull &: mask_n_out in
  let out_osr_right = log_shift srl osr_post_pull n_out_amt6 in
  let shift_amt_32_minus_n = of_int ~width:6 32 -: n_out_amt6 in
  let out_v_left = log_shift srl osr_post_pull shift_amt_32_minus_n in
  let out_osr_left = log_shift sll osr_post_pull n_out_amt6 in
  let out_v = mux2 osr_dir out_v_left out_v_right in
  (* SEQ-OUT-002: with AUTOPULL = 0, shifting past the end drives the zeros SEQ-REG-003
     already shifted in - no extra case needed, the shift register does this on its own. *)
  let out_new_osr = mux2 osr_dir out_osr_left out_osr_right in
  let out_osc_base = mux2 autopull_fires (zero 6) osc.value in
  let out_new_osc = sat_add32 out_osc_base n_out_amt6 in
  (* -- INs shift (SEQ-IN-001, SEQ-IN-002, SEQ-REG-004). -- *)
  (* SEQ-IN-003: no flip-flop of this sequencer's own sits between the synchroniser chain
     (seq_pins.ml) and this read - [input_space] is already that combinational value. *)
  let pins_value_32 =
    let rotr16 v k4 =
      let k5 = uresize k4 5 in
      let sixteen_minus_k = of_int ~width:5 16 -: k5 in
      log_shift srl v k5 |: log_shift sll v sixteen_minus_k
    in
    let rotated = rotr16 i.input_space in_base in
    let mask16 = ~:(log_shift sll (ones 16) in_width) in
    uresize (rotated &: mask16) 32
  in
  (* SEQ-MAC-003: an [IN pins, 1] takes its bit from the MAC chain, which is handed bit 0 of the
     pin value at every edge. *)
  let chn_in_pin = lsb pins_value_32 in
  let in_pins = mux2 (n_in ==:. 1) (uresize i.chn_in_bit 32) pins_value_32 in
  let in_source =
    mux in_src [ in_pins; x.value; y.value; zero 32; zero 32; zero 32; zero 32; zero 32 ]
  in
  let n_in_amt6 = n_field_to_amount n_in in
  let mask_n_in = low_bits_mask32 n_in_amt6 in
  let in_source_masked = in_source &: mask_n_in in
  let in_new_isr_right =
    log_shift srl isr.value n_in_amt6
    |: log_shift sll in_source_masked (of_int ~width:6 32 -: n_in_amt6)
  in
  let in_new_isr_left = log_shift sll isr.value n_in_amt6 |: in_source_masked in
  let in_new_isr = mux2 isr_dir in_new_isr_left in_new_isr_right in
  (* -- MOV (SEQ-MOV-001..004). -- *)
  (* SEQ-MOV-002: the MOV source table. The [osr] entry reads [osr_post_pull], not the register:
     an autopull due at a MOV's edge is SEQ-REG-005's and fires before the instruction's own
     effect (SEQ-MOV-001), so a MOV whose dst is anything but [osr] - the one carve-out - sees
     the refilled word. [isr] is the register, autopush being evaluated *after* the instruction
     (SEQ-REG-006). *)
  let mov_source =
    mux
      mov_src
      [ pins_value_32; x.value; y.value; isr.value; osr_post_pull; i.mac_crc; zero 32; zero 32 ]
  in
  (* SEQ-MOV-004: none, invert, bit-reverse (over all 32 bits) or reserved. *)
  let mov_result = mux mov_op [ mov_source; ~:mov_source; reverse mov_source; zero 32 ] in
  (* -- The produced value for OUT/SET/MOVs shared destination table (SEQ-OUT-003,
     SEQ-MOV-003): [V] for OUT, [imm] for SET, [R] for MOV. -- *)
  let imm_zext32 = uresize imm_set 32 in
  let produced_value =
    mux2 (opcode ==:. op_mov) mov_result (mux2 (opcode ==:. op_set) imm_zext32 out_v)
  in
  (* -- Destination routing, gated by application and by [reserved_total] (SEQ-ENC-007). -- *)
  let dest_is_outsetmov = opcode ==:. op_out |: (opcode ==:. op_set) |: (opcode ==:. op_mov) in
  (* -- The MAC chain's strobes (SEQ-MAC-002, SEQ-MAC-003). -- *)
  let out_pins_1 = (opcode ==:. op_out) &: (dst_field ==:. 0) &: (n_out ==:. 1) in
  let chn_out = (apply_edge &: ~:reserved_total &: out_pins_1) -- "chn_out" in
  let chn_in =
    (apply_edge &: ~:reserved_total &: (opcode ==:. op_in) &: (in_src ==:. 0) &: (n_in ==:. 1))
    -- "chn_in"
  in
  (* SEQ-MAC-005: the stuffer's write is the [OUT] group write of an [OUT pins, 1], whatever
     instruction is presented. No instruction writes at its edge: [tick_en] is 0 (SEQ-MAC-001). *)
  let own_active =
    i.stf_we
    |: (apply_edge &: ~:reserved_total &: dest_is_outsetmov &: pins_or_pindirs dst_field)
  in
  let own_group_is_set = (opcode ==:. op_set) &: ~:(i.stf_we) in
  let x_active =
    apply_edge
    &: ~:reserved_total
    &: ((opcode ==:. op_jmp &: (top3 ==:. 2)) |: (dest_is_outsetmov &: (dst_field ==:. 2)))
  in
  (* SEQ-JMP-003: X post-decrements whether or not the branch is taken. *)
  let x_next = mux2 (opcode ==:. op_jmp) (x.value -:. 1) produced_value in
  let y_active = apply_edge &: ~:reserved_total &: dest_is_outsetmov &: (dst_field ==:. 3) in
  let isr_mov_active = apply_edge &: ~:reserved_total &: (opcode ==:. op_mov) &: (dst_field ==:. 4) in
  let osr_mov_active = apply_edge &: ~:reserved_total &: (opcode ==:. op_mov) &: (dst_field ==:. 5) in
  let maccfg_we =
    (apply_edge &: ~:reserved_total &: (opcode ==:. op_out |: (opcode ==:. op_set))
     &: (dst_field ==:. 5))
    -- "maccfg_we"
  in
  let maccfg_data = select produced_value 4 0 in
  (* -- FIFO transfers (SEQ-FIO-002, SEQ-FIO-003), plus autopull/autopush. -- *)
  (* SEQ-FIO-002: every applied, governed PUSH asserts [rx_push] - the strobe marks the
     *attempt*, not the acceptance, so it fires on a non-blocking PUSH the full RX FIFO refuses
     too (that word is discarded by FIF-* and not here, FIF-RXQ-001/FIF-ERR-003). No [rx_full]
     term is needed to keep the blocking case out: a PUSH with [block] = 1 at a full FIFO is
     [push_block_cond], hence [is_fifo_blocked], hence not an [apply_edge] at all. An [iffull]
     PUSH below PUSH_THRESH (SEQ-FIO-004) and any reserved field (SEQ-ENC-007) still assert
     nothing, via [push_governed] and [reserved_total]. *)
  let explicit_push_fires =
    apply_edge &: (opcode ==:. op_fio) &: ~:fio_dir &: ~:reserved_total &: push_governed
  in
  (* SEQ-FIO-003: the same reading for PULL - [tx_pop] marks the attempt, so it fires on a
     non-blocking PULL of an empty TX FIFO (the event FIF-ERR-002's sticky underflow bit
     records). The strobe and the transfer part company here, unlike PUSH: the Statement's
     non-blocking-empty case does *nothing* to this block's state, so [OSR] and [osc] hold and
     the all-zero word an empty FIFO presents (FIF-TXQ-003) is never loaded. *)
  let explicit_pull_fires =
    apply_edge &: (opcode ==:. op_fio) &: fio_dir &: ~:reserved_total &: pull_governed
  in
  let explicit_pull_loads = (explicit_pull_fires &: ~:(i.tx_empty)) -- "explicit_pull_loads" in
  let rx_push = (explicit_push_fires |: autopush_fires) -- "rx_push" in
  let tx_pop = (explicit_pull_fires |: autopull_fires) -- "tx_pop" in
  let rx_data =
    (mux2 (opcode ==:. op_in &: ~:reserved_total) in_new_isr isr.value) -- "rx_data"
  in
  (* -- IRQ (SEQ-IRQ-001..004). The "wait, set" form writes at its first tick edge regardless of
     blocking; the plain set/clear form writes at the applied edge. Both are decoded semantics
     and so are suppressed under [reserved_total] (SEQ-ENC-007, including the SIDE_WIDTH
     route). -- *)
  let irq_we_plain = apply_edge &: ~:reserved_total &: (opcode ==:. op_irq) &: (irq_clear |: ~:irq_wait) in
  let irq_we_wait = first_edge_eval &: ~:reserved_total &: (opcode ==:. op_irq) &: ~:irq_clear &: irq_wait in
  (* Both disjuncts already carry [opcode ==:. op_irq]. *)
  let irq_we = (irq_we_plain |: irq_we_wait) -- "irq_we" in
  let irq_val = ~:irq_clear in
  (* -- Side-set (SEQ-PIN-004, SEQ-ENC-005, SEQ-ENC-006). -- *)
  let side_active =
    (first_edge_eval &: ~:side_width_reserved &: ~:jmp_pin_or_macflag &: (side_width_reg <>:. 0))
    -- "side_active"
  in
  (* SEQ-MAC-006: the deadline timer's trap loads PC and starts the instruction there afresh. *)
  let trap_edge = (i.trap &: i.run &: ~:(i.clear) &: ~:(i.srst)) -- "trap_edge" in
  compile
    [ if_
        is_tick_edge
        [ (* SEQ-EXE-003: the [d] delay ticks after an application, counted down here; no
             state changes during them. *)
          if_
            delay_outstanding
            [ delay_ctr <-- delay_ctr.value -:. 1 ]
            [ when_ fresh.value [ fresh <-- gnd ]
            ; when_
                apply_edge
                [ pc <-- pc_next
                ; (* SEQ-EXE-003: loads this instructions own delay for the ticks after it
                     (0 for JMP pin/macflag, SEQ-ENC-006; every other JMP condition reads
                     the split delay same as any other opcode, SEQ-ENC-004). *)
                  delay_ctr <-- mux2 jmp_pin_or_macflag (zero 5) split_delay5
                ; fresh <-- vdd
                ; when_ x_active [ x <-- x_next ]
                ; when_ y_active [ y <-- produced_value ]
                ; when_ isr_mov_active [ isr <-- produced_value; isc <--. 0 ]
                ; when_ osr_mov_active [ osr <-- produced_value; osc <--. 0 ]
                ; (* OSR/osc: MOV-to-osr and PULL are handled above/below; OUT shifts (with any
                     autopull refill folded in); a bare autopull refill (any other opcode)
                     loads without a shift; PULLs non-blocking-empty "does nothing" case is
                     excluded by [explicit_pull_loads]'s [tx_empty] term, so OSR/osc hold even
                     though [tx_pop] went out (SEQ-FIO-003). *)
                  when_
                    explicit_pull_loads
                    [ osr <-- i.tx_data; osc <--. 0 ]
                ; (when_ (opcode ==:. op_out &: ~:reserved_total)) [ osr <-- out_new_osr; osc <-- out_new_osc ]
                ; when_
                    (autopull_fires &: ~:(opcode ==:. op_out))
                    [ osr <-- i.tx_data; osc <--. 0 ]
                ; (* ISR/isc: INs own shift (folding any same-edge autopush), an explicit PUSHs
                     reset (even when discarding), MOV-to-isr above, or a bare autopush on an
                     unrelated opcode. *)
                  when_
                    (opcode ==:. op_in &: ~:reserved_total)
                    [ isr <-- in_new_isr; isc <-- isc_after_in_shift
                    ; when_ autopush_fires [ isr <--. 0; isc <--. 0 ]
                    ]
                ; (* SEQ-FIO-002: ISR and isc go to 0 at every applied, governed PUSH, the
                     non-blocking one the FIFO refused included (SEQ-REG-004). *)
                  when_ explicit_push_fires [ isr <--. 0; isc <--. 0 ]
                ; when_
                    (autopush_fires &: ~:(opcode ==:. op_in)
                     &: ~:(opcode ==:. op_fio &: ~:fio_dir))
                    [ isr <--. 0; isc <--. 0 ]
                ]
            ]
        ]
        []
    ; (* Last, so it overrides; SEQ-MAC-001 has [tick_en] = 0 here, so nothing else moves. *)
      when_ trap_edge [ pc <-- i.trap_pc; delay_ctr <--. 0; fresh <-- vdd ]
    ];
  { O.pc = pc.value
  ; stall
  ; tx_pop
  ; rx_data
  ; rx_push
  ; irq_we
  ; irq_idx = irq_i
  ; irq_val
  ; maccfg_data
  ; maccfg_we
  ; chn_out
  ; chn_out_bit = lsb out_v
  ; chn_in
  ; chn_in_pin
  ; own_active
  ; own_domain = bit dst_field 0 &: ~:(i.stf_we)
  ; own_base = mux2 own_group_is_set set_base out_base
  ; own_width = mux2 own_group_is_set set_width out_width
  ; own_data =
      (* SEQ-MAC-002, SEQ-MAC-005: group pins 0 and 1 take [chn_out_pins], the rest 0. *)
      mux2 (i.stf_we |: out_pins_1) (uresize i.chn_out_pins 16) (select produced_value 15 0)
      -- "own_data"
  ; side_active
  ; side_domain = side_pindirs
  ; side_base
  ; side_width = side_width_reg
  ; side_data = uresize split_side5 16
  ; cfg_q = cfg
  }
;;

let hierarchical ?instance scope i =
  let module H = Hierarchy.In_scope (I) (O) in
  H.hierarchical ?instance ~scope ~name:module_name create i
;;
