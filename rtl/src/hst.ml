(* The host SPI link. Spec: spec/hst.md, the HST-* requirements. Issue #180.

   This module owns the framing (the HST-FRM group), the read turnaround (HST-RDL), the
   128-address register map (HST-MAP), the per-sequencer RUN/SRST controls (HST-CTL-001/002),
   the host's clear path into the IRQ flags and the sticky FIFO errors (HST-CTL-003,
   HST-STA-003), the program-load and FIFO data windows (HST-WIN-001, HST-PGM, HST-FIO), ATTN
   (HST-ATN) and its own reset (HST-RST).

   Ports match spec/hst.md's Interface table exactly, one signal per name there; a *per
   sequencer* signal is split into one port per sequencer, [_s0]..[_s3], the same convention
   seq_array.ml uses for the same reason (N = 4 is hard-coded, Hardcaml's generated Verilog is
   not itself parameterised). [cfg_addr]/[cfg_wdata]/[cfg_we] are the generic byte-write bus
   HST-MAP-004 states - the address and the raw byte, not a peer's own decoded field layout.
   HST-MAP-004's Note assigns decoding that bus into a peer's own register shape ("which
   block's Verilog decodes it") to the peer, not to this file: golem_seq_core's [cfg_*] and
   golem_seq_pins's [cfg_*] (seq_core.ml, seq_pins.ml) already have their own packed-word
   encoding, chosen before HST-* existed and pending this issue's own choice to leave in place
   rather than revisit (recorded in the PR). Wiring this bus into that shape is therefore future
   work for whichever issue first wires golem_hst and golem_seq_array into one chip (PMM-*/FIF-*
   have to exist first for that chip to do anything) - test_hst.ml's "wired to the real module"
   test exercises [run]/[srst]/[irq_flags]/[irq_host_clr] against the real golem_seq_array
   directly (no decode needed, HST-CTL-001/002 and SEQ-IRQ-004 agree on shape already) and
   leaves [cfg_*] checked against this module's own ports only. *)

open! Core
open! Hardcaml
open Signal

let n = 4 (* seq.md "Parameters and named constants"; hst.md's map is laid out for N <= 4. *)
let id_value = 0x47 (* HST-MAP-001. *)

module I = struct
  type 'a t =
    { clock : 'a
    ; clear : 'a
    ; csn : 'a
    ; sck : 'a
    ; mosi : 'a
    ; irq_flags : 'a [@bits 8]
    ; parked_s0 : 'a
    ; parked_s1 : 'a
    ; parked_s2 : 'a
    ; parked_s3 : 'a
    ; stalled_s0 : 'a
    ; stalled_s1 : 'a
    ; stalled_s2 : 'a
    ; stalled_s3 : 'a
    ; stall_cause_s0 : 'a [@bits 4]
    ; stall_cause_s1 : 'a [@bits 4]
    ; stall_cause_s2 : 'a [@bits 4]
    ; stall_cause_s3 : 'a [@bits 4]
    ; tx_level_s0 : 'a [@bits 4]
    ; tx_level_s1 : 'a [@bits 4]
    ; tx_level_s2 : 'a [@bits 4]
    ; tx_level_s3 : 'a [@bits 4]
    ; rx_level_s0 : 'a [@bits 4]
    ; rx_level_s1 : 'a [@bits 4]
    ; rx_level_s2 : 'a [@bits 4]
    ; rx_level_s3 : 'a [@bits 4]
    ; fifo_err_s0 : 'a [@bits 4]
    ; fifo_err_s1 : 'a [@bits 4]
    ; fifo_err_s2 : 'a [@bits 4]
    ; fifo_err_s3 : 'a [@bits 4]
    ; host_rx_data_s0 : 'a [@bits 32]
    ; host_rx_data_s1 : 'a [@bits 32]
    ; host_rx_data_s2 : 'a [@bits 32]
    ; host_rx_data_s3 : 'a [@bits 32]
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { miso : 'a
    ; attn : 'a
    ; run : 'a [@bits 4]
    ; srst : 'a [@bits 4]
    ; cfg_addr : 'a [@bits 7]
    ; cfg_wdata : 'a [@bits 8]
    ; cfg_we : 'a
    ; irq_host_clr : 'a [@bits 8]
    ; fifo_err_clr_s0 : 'a [@bits 4]
    ; fifo_err_clr_s1 : 'a [@bits 4]
    ; fifo_err_clr_s2 : 'a [@bits 4]
    ; fifo_err_clr_s3 : 'a [@bits 4]
    ; host_tx_data : 'a [@bits 32]
    ; host_tx_push_s0 : 'a
    ; host_tx_push_s1 : 'a
    ; host_tx_push_s2 : 'a
    ; host_tx_push_s3 : 'a
    ; host_rx_pop_s0 : 'a
    ; host_rx_pop_s1 : 'a
    ; host_rx_pop_s2 : 'a
    ; host_rx_pop_s3 : 'a
    ; pmem_waddr : 'a [@bits 8]
    ; pmem_wdata : 'a [@bits 16]
    ; pmem_we : 'a
    }
  [@@deriving hardcaml]
end

let module_name = "golem_hst"

(* [addr_in a lo hi] / the per-window predicates below all take the address signal as an
   argument rather than closing over a single register, since the same classification is
   needed both for the address a byte in progress currently holds (HST-FRM-005/006's "current
   address", used for this byte's own side effects) and for the address HST-FRM-004/006 is about
   to load for the *next* byte (used to decide HST-FIO-002's capture, which fires on the byte
   *after* the one just committing). *)
let addr_in a lo hi = (a >=:. lo) &: (a <=:. hi)
let is_pmem_data a = a ==:. 0x71 (* HST-PGM-002 *)
let is_txd a s = a ==:. (0x74 + s) (* HST-FIO-001 *)
let is_txd_any a = addr_in a 0x74 0x77
let is_rxd a s = a ==:. (0x78 + s) (* HST-FIO-002 *)
let is_rxd_any a = addr_in a 0x78 0x7b
let is_window a = is_pmem_data a |: is_txd_any a |: is_rxd_any a (* HST-WIN-001 *)
let is_seq_cfg a = addr_in a 0x20 0x3f &: (select a 2 0 <:. 6) (* HST-MAP-004 *)
let is_pin_cfg a = addr_in a 0x40 0x46 (* HST-MAP-004 *)
let is_mac_cfg a = addr_in a 0x50 0x6f (* HST-MAP-004 *)

(* [dyn_bit8 v idx] reads bit [idx] (a 3-bit runtime signal) of the 8-bit vector [v]. Mirrors
   seq_core.ml's [dyn_bit]. *)
let dyn_bit8 v idx = mux idx (List.init 8 ~f:(fun j -> bit v j))

let create (scope : Scope.t) (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  let spec = Reg_spec.create ~clock:i.clock ~clear:i.clear () in
  let open Always in
  let parked = [ i.parked_s0; i.parked_s1; i.parked_s2; i.parked_s3 ] in
  let stalled = [ i.stalled_s0; i.stalled_s1; i.stalled_s2; i.stalled_s3 ] in
  let stall_cause = [ i.stall_cause_s0; i.stall_cause_s1; i.stall_cause_s2; i.stall_cause_s3 ] in
  let tx_level = [ i.tx_level_s0; i.tx_level_s1; i.tx_level_s2; i.tx_level_s3 ] in
  let rx_level = [ i.rx_level_s0; i.rx_level_s1; i.rx_level_s2; i.rx_level_s3 ] in
  let fifo_err = [ i.fifo_err_s0; i.fifo_err_s1; i.fifo_err_s2; i.fifo_err_s3 ] in
  let host_rx_data =
    [ i.host_rx_data_s0; i.host_rx_data_s1; i.host_rx_data_s2; i.host_rx_data_s3 ]
  in
  (* -- HST-FRM-001: transfer/sample-cycle bookkeeping. -- *)
  (* [csn_prev] carries [csn]'s value during the previous cycle and takes no [clear]: HST-RST-001
     puts the begin condition on [CSn]'s own history - "no new transfer begins until the host
     raises CSn - whatever CSn and SCK were doing when clear arrived" - so a [clear] must not
     rewrite that history in either direction. A [clear] sampled at edge `e` with the link idle
     ([csn] = 1 during cycle `e-1`) and the host dropping CSn during cycle `e` leaves
     [csn_prev] = 1, so that genuine transfer start fires; the same [clear] with [CSn] held low
     ([csn] = 0 during `e-1`) leaves [csn_prev] = 0, so the abandoned transfer cannot resume as
     a fresh one. Clearing this register to either constant breaks one of those two traces. *)
  let csn_prev = reg (Reg_spec.create ~clock:i.clock ()) i.csn -- "csn_prev" in
  let sck_prev = reg spec i.sck -- "sck_prev" in
  let transfer_start = (csn_prev &: ~:(i.csn)) -- "transfer_start" in
  (* [link_live]: this module's own state, not a spec register. It is 1 only from a genuine
     [transfer_start] (csn_prev = 1, i.e. the host actually raised CSn first) until csn next
     carries 1, and gates [is_sample] below. Without it, [clear] arriving mid-transfer while
     csn stays low (HST-RST-001's own Acceptance trace) would leave csn = 0 with no further
     falling edge ever recorded, so an ordinary "csn = 0, sck rose" sample-cycle test would
     start sampling and committing bytes again with no new transfer having begun - exactly the
     resumption HST-RST-001's Note rules out ("no new transfer begins until the host raises
     CSn"). Reset to 0, so the same holds immediately after [clear] whatever csn already is. *)
  let link_live =
    reg_fb spec ~width:1 ~f:(fun cur -> mux2 transfer_start vdd (mux2 i.csn gnd cur))
    -- "link_live"
  in
  (* [is_sample] is already **Definitions**' *sample cycle* predicate: 1 during exactly the
     cycle `p` in which [sck] carries 1 and carried 0 during the cycle before (the registered
     [sck_prev] is that cycle-before value, read during cycle `p`). Every write below gated on
     [is_sample] therefore takes effect at edge `p+1`, the *byte-commit edge* for the 8th bit of
     a byte (**Definitions**) - exactly where HST-FRM-005 and friends put it. An extra register
     here would delay every one of those writes to edge `p+2`, one edge later than the spec. *)
  let is_sample = (~:(i.csn) &: link_live &: i.sck &: ~:sck_prev) -- "is_sample" in
  (* -- Link state (HST-RST-001/002): bit/byte counters, the shift register, current address,
     direction and window byte index. -- *)
  let bitcnt = Variable.reg spec ~width:3 in
  (* Number of bits of the in-progress byte already sampled, before this one. *)
  let shift = Variable.reg spec ~width:8 in
  let is_cmd_spec = Reg_spec.override spec ~clear_to:vdd in
  let is_cmd = Variable.reg is_cmd_spec ~width:1 in
  (* 1 while the command byte of this transfer has not yet committed (HST-FRM-001). *)
  let addr = Variable.reg spec ~width:7 in
  let dir = Variable.reg spec ~width:1 in
  (* 0 = write, 1 = read (HST-FRM-004's rw); the direction the link currently holds. *)
  let win_idx = Variable.reg spec ~width:2 in
  let read_byte = Variable.reg spec ~width:8 in
  (* HST-RDL-003: the byte a non-window read presents, captured one byte early. *)
  let run_reg = Variable.reg spec ~width:n in
  let srst_reg = Variable.reg spec ~width:n in
  let attn_mask_reg = Variable.reg spec ~width:8 in
  let pmem_ptr_reg = Variable.reg spec ~width:8 in
  let pmem_hi_byte = Variable.reg spec ~width:8 in
  let tx_byte0 = Variable.reg spec ~width:8 in
  let tx_byte1 = Variable.reg spec ~width:8 in
  let tx_byte2 = Variable.reg spec ~width:8 in
  let rxd_word = List.init 4 ~f:(fun _ -> Variable.reg spec ~width:32) in
  let attn_cause_bit = List.init 4 ~f:(fun _ -> Variable.reg spec ~width:1) in
  List.iter
    [ bitcnt, "bitcnt"; shift, "shift"; is_cmd, "is_cmd"; addr, "addr"; dir, "dir"
    ; win_idx, "win_idx"; read_byte, "read_byte"; run_reg, "run_reg"; srst_reg, "srst_reg"
    ; attn_mask_reg, "attn_mask_reg"; pmem_ptr_reg, "pmem_ptr_reg"; pmem_hi_byte, "pmem_hi_byte"
    ; tx_byte0, "tx_byte0"; tx_byte1, "tx_byte1"; tx_byte2, "tx_byte2"
    ]
    ~f:(fun (v, name) -> ignore (v.value -- name : Signal.t));
  (* -- HST-FRM-003: the byte forming on this sample, MSB first; the running shift register
     needs no reset or per-byte clear, since after 8 samples it always holds exactly the last 8
     bits regardless of where byte boundaries fell before that (HST-FRM-005's commit reads it
     only at the 8th sample of a byte). -- *)
  let new_shift = (select shift.value 6 0 @: i.mosi) -- "new_shift" in
  let commit_now = (is_sample &: (bitcnt.value ==:. 7)) -- "commit_now" in
  let addr_cur = addr.value in
  let win_cur = win_idx.value in
  (* -- HST-FRM-004/006: the address/direction/window-index the *next* byte will see, unified
     across the command-byte and data-byte cases so HST-FIO-002's capture condition (stated
     below) does not need to duplicate itself per case. -- *)
  let addr_next_cmd = select new_shift 6 0 in
  let dir_next_cmd = bit new_shift 7 in
  let window_now = is_window addr_cur in
  let addr_next_data = mux2 window_now addr_cur (addr_cur +:. 1) in
  let win_inc = win_cur +:. 1 in
  let win_next_data =
    mux2
      window_now
      (mux2 (is_pmem_data addr_cur) (uresize (lsb win_inc) 2) win_inc)
      (zero 2)
  in
  let addr_next = mux2 is_cmd.value addr_next_cmd addr_next_data in
  let win_next = mux2 is_cmd.value (zero 2) win_next_data in
  let dir_next = mux2 is_cmd.value dir_next_cmd dir.value in
  (* -- HST-STA-001/002: SSTAT<s>/SLVL<s>, and the rest of the 128-entry read map (HST-MAP-001),
     elaborated once as a literal 128-case list - the address is a run-time 7-bit signal, every
     case above is known at elaboration time (N = 4). -- *)
  let sstat_byte s =
    concat_msb
      [ zero 2
      ; bit (List.nth_exn stall_cause s) 3
      ; bit (List.nth_exn stall_cause s) 2
      ; bit (List.nth_exn stall_cause s) 1
      ; bit (List.nth_exn stall_cause s) 0
      ; List.nth_exn stalled s
      ; List.nth_exn parked s
      ]
  in
  let slvl_byte s = concat_msb [ List.nth_exn rx_level s; List.nth_exn tx_level s ] in
  let attn_cause_byte =
    uresize (concat_msb (List.rev_map attn_cause_bit ~f:(fun v -> v.value))) 8
  in
  let classify (a : int) : Signal.t =
    if a = 0x00
    then of_int ~width:8 id_value (* HST-MAP-001 *)
    else if a >= 0x01 && a <= 0x07
    then zero 8 (* HST-MAP-002 *)
    else if a >= 0x08 && a <= 0x0f
    then (
      let off = a - 0x08 in
      let s = off / 2 in
      if off % 2 = 0 then sstat_byte s else slvl_byte s)
    else if a = 0x10
    then uresize run_reg.value 8 (* HST-CTL-001 *)
    else if a = 0x11
    then uresize srst_reg.value 8 (* HST-CTL-002 *)
    else if a = 0x12
    then i.irq_flags (* HST-CTL-003 *)
    else if a = 0x13
    then attn_cause_byte (* HST-ATN-001 *)
    else if a = 0x14
    then attn_mask_reg.value (* HST-ATN-003 *)
    else if a >= 0x15 && a <= 0x17
    then zero 8
    else if a >= 0x18 && a <= 0x1b
    then uresize (List.nth_exn fifo_err (a - 0x18)) 8 (* HST-STA-003 *)
    else if a >= 0x1c && a <= 0x3f
    then zero 8 (* reserved, then the WO per-sequencer config block (HST-MAP-004) *)
    else if a >= 0x40 && a <= 0x6f
    then zero 8 (* WO pin config, reserved, WO MAC region (HST-MAP-004) *)
    else if a = 0x70
    then pmem_ptr_reg.value (* HST-PGM-001 *)
    else zero 8 (* PMEM_DATA, reserved, TXD<s>/RXD<s> (window-bypassed below), reserved *)
  in
  let read_cases = List.init 128 ~f:classify in
  let read_value a = mux a read_cases in
  (* The byte the currently addressed register holds *during this cycle*. Bound once: both the
     HST-RDL-003 capture below and [selected_byte]'s live bypass further down need it, and
     Hardcaml elaborates a second [read_value addr_cur] as a second 128-way mux tree rather than
     sharing this one. *)
  let live_byte = (read_value addr_cur) -- "live_byte" in
  (* -- HST-FIO-002: the RXD<s> capture condition, stated once over the unified next-state. -- *)
  let capture s = (dir_next &: is_rxd addr_next s &: (win_next ==:. 0)) -- sprintf "capture_%d" s in
  (* [commit_prev]/[capture_prev] land on the byte-commit edge itself: [commit_now] (and
     [capture]) are combinational predicates valid during the sample cycle [p] of a byte's 8th
     bit, one cycle *before* the edge they describe (edge `p+1`, HST-RDL-003's cycle `E`). A
     register write gated on [commit_now] therefore already carries its new value from cycle
     `p+1` = `E` onward (standard synchronous timing) - right for [addr]/[dir]/[win_idx]/
     [bitcnt]/[is_cmd] and the write-commit/strobe side effects below, all of which only need to
     be *correct from E onward*. [read_byte]/[rxd_word] are different: HST-RDL-003 requires the
     value **the live register held during cycle E itself**, which this module cannot know
     until addr/dir/win_idx have already taken on their new ([addr_cur]-visible) values - i.e.
     not until cycle `E`, one cycle after [commit_now]/[capture] fire. Hence the extra register
     here, and the live bypass at [selected_byte] below for the one cycle (`E` itself) before
     [read_byte]/[rxd_word] catch up. *)
  let commit_prev = reg spec commit_now -- "commit_prev" in
  (* [capture s] alone is not scoped to the commit: it reads [win_next] (and [addr_next]),
     which predict the state a commit *would* produce, so it is already 1 throughout a window
     byte at [win_cur] = 3 - [win_inc] (hence [win_next]) wraps to 0 for every cycle of that
     byte, not only its 8th. The original code never saw this, since its [capture s] lived
     inside the [when_ (capture s) [...]] nested in [if_ commit_now [...]], so the surrounding
     [commit_now] scoped it implicitly; registering [capture s] on its own here needs that
     same scoping spelled out. *)
  let capture_prev =
    List.init 4 ~f:(fun s ->
      reg spec (capture s &: commit_now) -- sprintf "capture_prev_%d" s)
  in
  (* -- Write-side classification of the byte committing *now* (HST-FRM-005/006/007): only a
     data byte (not the command byte, HST-FRM-004) in the write direction commits anything. -- *)
  let data_commit = (commit_now &: ~:(is_cmd.value)) -- "data_commit" in
  let write_commit = (data_commit &: ~:(dir.value)) -- "write_commit" in
  let read_commit = (data_commit &: dir.value) -- "read_commit" in
  (* -- HST-ATN-002: the four cause conditions, evaluated every edge regardless of any write
     (HST-ATN-001's "set at any edge the condition holds"). -- *)
  let cause_rxavail = reduce ~f:( |: ) (List.map rx_level ~f:(fun l -> l <>:. 0)) in
  let cause_txstarve =
    reduce
      ~f:( |: )
      (List.init n ~f:(fun s -> bit run_reg.value s &: (List.nth_exn tx_level s ==:. 0)))
  in
  let cause_ferr = reduce ~f:( |: ) (List.map fifo_err ~f:(fun e -> e <>:. 0)) in
  let cause_irqset = i.irq_flags <>:. 0 in
  let cause_cond = [ cause_rxavail; cause_txstarve; cause_ferr; cause_irqset ] in
  compile
    [ (* HST-FRM-001: bit numbering and the in-progress byte restart at every transfer_start,
         unconditionally - this overrides whatever [is_sample] would otherwise do this same
         cycle, which HST-FRM-002's clause 2 makes impossible for a conformant host. *)
      if_
        transfer_start
        [ bitcnt <-- zero 3; is_cmd <-- vdd; win_idx <-- zero 2 ]
        [ when_
            is_sample
            [ shift <-- new_shift
            ; if_
                commit_now
                [ bitcnt <-- zero 3
                ; addr <-- addr_next
                ; dir <-- dir_next
                ; win_idx <-- win_next
                ; when_ is_cmd.value [ is_cmd <-- gnd ]
                ; (* -- HST-FRM-005: write-triggered register and window updates, keyed on the
                       byte that is committing now ([addr_cur]/[win_cur]/[new_shift]). -- *)
                  when_
                    write_commit
                    [ when_ (addr_cur ==:. 0x10) [ run_reg <-- sel_bottom new_shift n ]
                    ; when_ (addr_cur ==:. 0x11) [ srst_reg <-- sel_bottom new_shift n ]
                    ; when_ (addr_cur ==:. 0x14) [ attn_mask_reg <-- new_shift ]
                    ; when_ (addr_cur ==:. 0x70) [ pmem_ptr_reg <-- new_shift ]
                    ; when_
                        (is_pmem_data addr_cur &: (win_cur ==:. 0))
                        [ pmem_hi_byte <-- new_shift ]
                    ; when_
                        (is_pmem_data addr_cur &: (win_cur ==:. 1))
                        [ pmem_ptr_reg <-- pmem_ptr_reg.value +:. 1 ]
                    ; when_ (is_txd_any addr_cur &: (win_cur ==:. 0)) [ tx_byte0 <-- new_shift ]
                    ; when_ (is_txd_any addr_cur &: (win_cur ==:. 1)) [ tx_byte1 <-- new_shift ]
                    ; when_ (is_txd_any addr_cur &: (win_cur ==:. 2)) [ tx_byte2 <-- new_shift ]
                    ]
                ]
                [ bitcnt <-- bitcnt.value +:. 1 ]
            ]
        ]
      (* -- HST-ATN-001: ATTN_CAUSE, continuously evaluated (the set half) with the host's W1C
         request (the clear half) folded in; set wins a coincident clear. -- *)
    ; proc
        (List.init 4 ~f:(fun idx ->
           let bit_reg = List.nth_exn attn_cause_bit idx in
           let host_clear =
             write_commit &: (addr_cur ==:. 0x13) &: bit new_shift idx
           in
           bit_reg <-- mux2 (List.nth_exn cause_cond idx) vdd (mux2 host_clear gnd bit_reg.value)))
      (* -- HST-RDL-003: capture the addressed register / RXD<s> word at cycle E itself, one
         edge after [commit_now]/[capture] - see [commit_prev]'s comment above. [addr_cur] has
         already advanced to the byte that is about to be read by the time this fires. -- *)
    ; when_ commit_prev [ read_byte <-- live_byte ]
    ; proc
        (List.init 4 ~f:(fun s ->
           when_
             (List.nth_exn capture_prev s)
             [ (List.nth_exn rxd_word s) <-- (List.nth_exn host_rx_data s) ]))
    ];
  (* -- Combinational strobes (the *Strobe* convention, Definitions): 1 during the sample cycle
     of the byte's 8th bit, i.e. during [commit_now]'s own cycle, so a consumer samples them at
     the byte-commit edge the next edge after (HST-FRM-005's Acceptance, "cfg_addr and
     cfg_wdata carry ... during cycle p"). -- *)
  let cfg_we =
    (write_commit &: (is_seq_cfg addr_cur |: is_pin_cfg addr_cur |: is_mac_cfg addr_cur))
    -- "cfg_we"
  in
  let pmem_we =
    (write_commit
     &: is_pmem_data addr_cur
     &: (win_cur ==:. 1)
     &: (select pmem_ptr_reg.value 7 5 <:. n))
    -- "pmem_we"
  in
  let host_tx_push =
    List.init 4 ~f:(fun s ->
      (write_commit &: is_txd addr_cur s &: (win_cur ==:. 3)) -- sprintf "host_tx_push_%d" s)
  in
  let host_rx_pop =
    List.init 4 ~f:(fun s ->
      (read_commit &: is_rxd addr_cur s &: (win_cur ==:. 0)) -- sprintf "host_rx_pop_%d" s)
  in
  let irq_host_clr = mux2 (write_commit &: (addr_cur ==:. 0x12)) new_shift (zero 8) in
  let fifo_err_clr =
    List.init 4 ~f:(fun s ->
      mux2 (write_commit &: (addr_cur ==:. 0x18 + s)) (sel_bottom new_shift 4) (zero 4))
  in
  (* -- HST-RDL-001/002/003: the output bit. [out_bitpos] tracks [bitcnt] exactly (both reset
     together and both advance once per sample), so it needs no register of its own: the bit
     position for the byte [read_byte]/the RXD window holds is always [7 - bitcnt]. -- *)
  let out_bitpos = (of_int ~width:3 7 -: bitcnt.value) -- "out_bitpos" in
  let rxd_selected_word =
    mux2
      (is_rxd addr_cur 0)
      (List.nth_exn rxd_word 0).value
      (mux2
         (is_rxd addr_cur 1)
         (List.nth_exn rxd_word 1).value
         (mux2 (is_rxd addr_cur 2) (List.nth_exn rxd_word 2).value (List.nth_exn rxd_word 3).value))
  in
  let rxd_selected_byte =
    mux
      win_cur
      [ select rxd_selected_word 31 24
      ; select rxd_selected_word 23 16
      ; select rxd_selected_word 15 8
      ; select rxd_selected_word 7 0
      ]
  in
  (* [read_byte]/[rxd_word] only carry the byte addr_cur now addresses from cycle `E + 1` (one
     cycle after [commit_prev]/[capture_prev], see their comment above), but [selected_bit] must
     already be right during cycle `E` itself (HST-RDL-001's Note: "the addressed register is
     read during cycle p8 + 1 [E]... the first data bit is on the pad during cycle p8 + 2
     [E+1]", and [miso] is one more register past [selected_bit]). During cycle `E`,
     [commit_prev]/[capture_prev] are exactly the one-cycle-early signal of this, so bit 7 of
     the byte is read live off [read_value addr_cur]/[host_rx_data] instead of the
     not-yet-updated register for that one cycle; every other bit of the byte is read after
     [read_byte]/[rxd_word] have caught up, so it always comes from the captured, held copy
     (HST-RDL-003's "one capture cycle per byte"). *)
  let host_rx_data_sel =
    mux2
      (is_rxd addr_cur 0)
      (List.nth_exn host_rx_data 0)
      (mux2
         (is_rxd addr_cur 1)
         (List.nth_exn host_rx_data 1)
         (mux2
            (is_rxd addr_cur 2)
            (List.nth_exn host_rx_data 2)
            (List.nth_exn host_rx_data 3)))
  in
  let rxd_live_byte = select host_rx_data_sel 31 24 in
  let capture_pending = reduce ~f:( |: ) capture_prev in
  let selected_byte =
    mux2
      (is_rxd_any addr_cur)
      (mux2 capture_pending rxd_live_byte rxd_selected_byte)
      (mux2 commit_prev live_byte read_byte.value)
  in
  let selected_bit = dyn_bit8 selected_byte out_bitpos in
  (* HST-RDL-002: [link_live] is still 0 in the first cycle with [csn] = 0, when [is_cmd] and
     [dir] still hold the previous transfer's values. *)
  let force_zero =
    (i.csn |: ~:link_live |: is_cmd.value |: ~:(dir.value)) -- "force_zero"
  in
  let out_bit_value = mux2 force_zero gnd selected_bit in
  let miso = reg spec out_bit_value -- "miso" in
  let attn_comb =
    reduce
      ~f:( |: )
      (List.init 4 ~f:(fun idx -> (List.nth_exn attn_cause_bit idx).value &: bit attn_mask_reg.value idx))
  in
  let attn = reg spec attn_comb -- "attn" in
  { O.miso
  ; attn
  ; run = run_reg.value
  ; srst = srst_reg.value
  ; cfg_addr = addr_cur
  ; cfg_wdata = new_shift
  ; cfg_we
  ; irq_host_clr
  ; fifo_err_clr_s0 = List.nth_exn fifo_err_clr 0
  ; fifo_err_clr_s1 = List.nth_exn fifo_err_clr 1
  ; fifo_err_clr_s2 = List.nth_exn fifo_err_clr 2
  ; fifo_err_clr_s3 = List.nth_exn fifo_err_clr 3
  ; host_tx_data = concat_msb [ tx_byte0.value; tx_byte1.value; tx_byte2.value; new_shift ]
  ; host_tx_push_s0 = List.nth_exn host_tx_push 0
  ; host_tx_push_s1 = List.nth_exn host_tx_push 1
  ; host_tx_push_s2 = List.nth_exn host_tx_push 2
  ; host_tx_push_s3 = List.nth_exn host_tx_push 3
  ; host_rx_pop_s0 = List.nth_exn host_rx_pop 0
  ; host_rx_pop_s1 = List.nth_exn host_rx_pop 1
  ; host_rx_pop_s2 = List.nth_exn host_rx_pop 2
  ; host_rx_pop_s3 = List.nth_exn host_rx_pop 3
  ; pmem_waddr = pmem_ptr_reg.value
  ; pmem_wdata = concat_msb [ pmem_hi_byte.value; new_shift ]
  ; pmem_we
  }
;;

let hierarchical ?instance scope i =
  let module H = Hierarchy.In_scope (I) (O) in
  H.hierarchical ?instance ~scope ~name:module_name create i
;;
