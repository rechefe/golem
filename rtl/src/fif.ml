(* The data path: spec/fif.md, the FIF-* requirements. Issue #202.

   A TX and an RX FIFO per sequencer (FIF-MEM-001), DEPTH words of 32 bits each, the four sticky
   error bits (FIF-ERR-001..005) and the status the host link reads (FIF-STA-001..005). ATTN is
   golem_hst's (hst.ml, HST-ATN-001..003), which reads this block's levels and error bits.

   Ports follow spec/fif.md's Interface table, with each *per sequencer* signal split into one
   port per sequencer, [_s0]..[_s3], as seq_array.ml and hst.ml do (N = 4 is hard-coded). [DEPTH]
   is a build parameter, the [?depth] argument of [create]. The backpressure of FIF-BLK-001/002 has
   no logic of its own here: golem_seq_core blocks on [tx_empty]/[rx_full] (SEQ-EXE-001), so it is
   those two flags following the contents one edge later that releases a stalled access.

   Generated to src/golem.v (rtl/bin/generate.ml) as its own top-level circuit, like golem_hst and
   golem_pmm; the chip-top wiring is issue #247. *)

open! Core
open! Hardcaml
open Signal

let default_depth = 4 (* spec/fif.md "Parameters and named constants". *)

module I = struct
  type 'a t =
    { clock : 'a
    ; clear : 'a
    ; run_s0 : 'a
    ; run_s1 : 'a
    ; run_s2 : 'a
    ; run_s3 : 'a
    ; stall_s0 : 'a [@bits 4]
    ; stall_s1 : 'a [@bits 4]
    ; stall_s2 : 'a [@bits 4]
    ; stall_s3 : 'a [@bits 4]
    ; tx_pop_s0 : 'a
    ; tx_pop_s1 : 'a
    ; tx_pop_s2 : 'a
    ; tx_pop_s3 : 'a
    ; rx_data_s0 : 'a [@bits 32]
    ; rx_data_s1 : 'a [@bits 32]
    ; rx_data_s2 : 'a [@bits 32]
    ; rx_data_s3 : 'a [@bits 32]
    ; rx_push_s0 : 'a
    ; rx_push_s1 : 'a
    ; rx_push_s2 : 'a
    ; rx_push_s3 : 'a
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
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { tx_data_s0 : 'a [@bits 32]
    ; tx_data_s1 : 'a [@bits 32]
    ; tx_data_s2 : 'a [@bits 32]
    ; tx_data_s3 : 'a [@bits 32]
    ; tx_empty_s0 : 'a
    ; tx_empty_s1 : 'a
    ; tx_empty_s2 : 'a
    ; tx_empty_s3 : 'a
    ; rx_full_s0 : 'a
    ; rx_full_s1 : 'a
    ; rx_full_s2 : 'a
    ; rx_full_s3 : 'a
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

let module_name = "golem_fif"

module Fifo = struct
  type t =
    { head : Signal.t (* oldest word, zero while empty (FIF-TXQ-003, FIF-RXQ-003) *)
    ; empty : Signal.t
    ; full : Signal.t
    ; level4 : Signal.t (* level saturating at 15 (FIF-STA-004, FIF-STA-005) *)
    ; overflow : Signal.t (* a write edge at a full FIFO *)
    ; underflow : Signal.t (* a read edge at an empty FIFO *)
    }
end

(* One queue as a shift register: word 0 is always the oldest, so the head needs no read mux and
   the level is the only control state. Both conditions read the contents at this edge, so a pop
   makes no room for a coincident push at a full FIFO, and a push supplies no word to a coincident
   pop at an empty one (FIF-TXQ-001, FIF-RXQ-001). The data words take no reset: [clear] empties
   the FIFO through [level] alone (FIF-RST-001), and no word at or above [level] is ever read. *)
let fifo ~clock ~spec ~depth ~push ~pop ~wdata ~name : Fifo.t =
  let data_spec = Reg_spec.create ~clock () in
  let width = num_bits_to_represent depth in
  let level = wire width in
  let empty = level ==:. 0 in
  let full = level ==:. depth in
  let do_push = push &: ~:full in
  let do_pop = pop &: ~:empty in
  level
  <== reg
        spec
        (mux2
           (do_push ^: do_pop)
           (mux2 do_push (level +:. 1) (level -:. 1))
           level);
  ignore (level -- (name ^ "_level") : Signal.t);
  let write_at = mux2 do_pop (level -:. 1) level in
  let words = List.init depth ~f:(fun _ -> wire 32) in
  List.iteri words ~f:(fun k word ->
    let shifted =
      match List.nth words (k + 1) with
      | Some newer -> mux2 do_pop newer word
      | None -> word
    in
    word <== reg data_spec (mux2 (do_push &: (write_at ==:. k)) wdata shifted);
    ignore (word -- sprintf "%s_word%d" name k : Signal.t));
  let level4 =
    if width <= 4
    then uresize level 4
    else mux2 (level >:. 15) (ones 4) (sel_bottom level 4)
  in
  { head = mux2 empty (zero 32) (List.hd_exn words) (* FIF-TXQ-003, FIF-RXQ-003 *)
  ; empty (* FIF-TXQ-002 *)
  ; full (* FIF-RXQ-002 *)
  ; level4
  ; overflow = push &: full
  ; underflow = pop &: empty
  }
;;

type sequencer =
  { tx : Fifo.t
  ; rx : Fifo.t
  ; parked : Signal.t
  ; stalled : Signal.t
  ; stall_cause : Signal.t
  ; err : Signal.t
  }

let create ?(depth = default_depth) (scope : Scope.t) (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  let spec = Reg_spec.create ~clock:i.clock ~clear:i.clear () in
  let sequencer s ~run ~stall ~tx_pop ~rx_data ~rx_push ~err_clr ~host_push ~host_pop =
    let fifo = fifo ~clock:i.clock ~spec ~depth in
    let tx =
      fifo ~push:host_push ~pop:tx_pop ~wdata:i.host_tx_data ~name:(sprintf "tx%d" s)
    in
    let rx = fifo ~push:rx_push ~pop:host_pop ~wdata:rx_data ~name:(sprintf "rx%d" s) in
    (* FIF-ERR-001..004, by bit: TX overflow, TX underflow, RX overflow, RX underflow. *)
    let set = concat_msb [ rx.underflow; rx.overflow; tx.underflow; tx.overflow ] in
    (* FIF-ERR-005: set beats clear; [clear] beats both (FIF-RST-002). *)
    let err =
      reg_fb spec ~width:4 ~f:(fun cur -> set |: (cur &: ~:err_clr))
      -- sprintf "fifo_err%d" s
    in
    { tx
    ; rx
    ; parked = ~:run (* FIF-STA-001 *)
    ; stalled = reduce ~f:( |: ) (bits_msb stall) (* FIF-STA-002 *)
    ; stall_cause = stall (* FIF-STA-003 *)
    ; err
    }
  in
  let s0 =
    sequencer 0 ~run:i.run_s0 ~stall:i.stall_s0 ~tx_pop:i.tx_pop_s0 ~rx_data:i.rx_data_s0
      ~rx_push:i.rx_push_s0 ~err_clr:i.fifo_err_clr_s0 ~host_push:i.host_tx_push_s0
      ~host_pop:i.host_rx_pop_s0
  in
  let s1 =
    sequencer 1 ~run:i.run_s1 ~stall:i.stall_s1 ~tx_pop:i.tx_pop_s1 ~rx_data:i.rx_data_s1
      ~rx_push:i.rx_push_s1 ~err_clr:i.fifo_err_clr_s1 ~host_push:i.host_tx_push_s1
      ~host_pop:i.host_rx_pop_s1
  in
  let s2 =
    sequencer 2 ~run:i.run_s2 ~stall:i.stall_s2 ~tx_pop:i.tx_pop_s2 ~rx_data:i.rx_data_s2
      ~rx_push:i.rx_push_s2 ~err_clr:i.fifo_err_clr_s2 ~host_push:i.host_tx_push_s2
      ~host_pop:i.host_rx_pop_s2
  in
  let s3 =
    sequencer 3 ~run:i.run_s3 ~stall:i.stall_s3 ~tx_pop:i.tx_pop_s3 ~rx_data:i.rx_data_s3
      ~rx_push:i.rx_push_s3 ~err_clr:i.fifo_err_clr_s3 ~host_push:i.host_tx_push_s3
      ~host_pop:i.host_rx_pop_s3
  in
  { O.tx_data_s0 = s0.tx.head
  ; tx_data_s1 = s1.tx.head
  ; tx_data_s2 = s2.tx.head
  ; tx_data_s3 = s3.tx.head
  ; tx_empty_s0 = s0.tx.empty
  ; tx_empty_s1 = s1.tx.empty
  ; tx_empty_s2 = s2.tx.empty
  ; tx_empty_s3 = s3.tx.empty
  ; rx_full_s0 = s0.rx.full
  ; rx_full_s1 = s1.rx.full
  ; rx_full_s2 = s2.rx.full
  ; rx_full_s3 = s3.rx.full
  ; parked_s0 = s0.parked
  ; parked_s1 = s1.parked
  ; parked_s2 = s2.parked
  ; parked_s3 = s3.parked
  ; stalled_s0 = s0.stalled
  ; stalled_s1 = s1.stalled
  ; stalled_s2 = s2.stalled
  ; stalled_s3 = s3.stalled
  ; stall_cause_s0 = s0.stall_cause
  ; stall_cause_s1 = s1.stall_cause
  ; stall_cause_s2 = s2.stall_cause
  ; stall_cause_s3 = s3.stall_cause
  ; tx_level_s0 = s0.tx.level4
  ; tx_level_s1 = s1.tx.level4
  ; tx_level_s2 = s2.tx.level4
  ; tx_level_s3 = s3.tx.level4
  ; rx_level_s0 = s0.rx.level4
  ; rx_level_s1 = s1.rx.level4
  ; rx_level_s2 = s2.rx.level4
  ; rx_level_s3 = s3.rx.level4
  ; fifo_err_s0 = s0.err
  ; fifo_err_s1 = s1.err
  ; fifo_err_s2 = s2.err
  ; fifo_err_s3 = s3.err
  ; host_rx_data_s0 = s0.rx.head
  ; host_rx_data_s1 = s1.rx.head
  ; host_rx_data_s2 = s2.rx.head
  ; host_rx_data_s3 = s3.rx.head
  }
;;

let hierarchical ?instance ?depth scope i =
  let module H = Hierarchy.In_scope (I) (O) in
  H.hierarchical ?instance ~scope ~name:module_name (create ?depth) i
;;
