(* Tiny Tapeout top level. Spec: spec/top.md requirements TOP-xxx. *)

open! Core
open! Hardcaml
open Signal

let module_name = "tt_um_rechefe_golem"

module I = struct
  type 'a t =
    { ui_in : 'a [@bits 8]
    ; uio_in : 'a [@bits 8]
    ; ena : 'a
    ; clk : 'a
    ; rst_n : 'a
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { uo_out : 'a [@bits 8]
    ; uio_out : 'a [@bits 8]
    ; uio_oe : 'a [@bits 8]
    }
  [@@deriving hardcaml]
end

(* 115200 baud at 50 MHz: 434 cycles per bit (TOP-PIN-001). *)
let gate_divisor = 433

(* Synchroniser depth fixed at 2, as the reset-default/host-link depth of TOP-SYN-002 /
   TOP-SYN-003; the per-pin selectable depth of TOP-SYN-003 is SEQ-* configuration state that
   does not exist on the transitional (gate-wiring) top level. *)
let sync_depth = 2

let create scope (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  (* TOP-SYN-002: [rst_n] synchronises at depth 2. The chain itself carries no clear - an
     external input may not be an asynchronous reset (TOP-CLK-003), and this chain is what
     [clear] is derived from, so it cannot be cleared by it. *)
  let rst_spec = Reg_spec.create ~clock:i.clk () in
  let rst_n_sync =
    Fn.apply_n_times ~n:sync_depth (fun d -> reg rst_spec d) i.rst_n -- "rst_n_sync"
  in
  let clear = (~:rst_n_sync -- "clear") in
  (* TOP-RST-001: [clear] is the synchronised [rst_n], inverted. *)
  let spec = Reg_spec.create ~clock:i.clk ~clear () in
  (* TOP-SYN-001, TOP-SYN-002: every external input the gate reads is synchronised at depth 2,
     first stage on the port directly, before the core (the gate) uses it. *)
  let synchronise x = Fn.apply_n_times ~n:sync_depth (fun d -> reg spec d) x in
  let data = synchronise i.ui_in -- "data_sync" in
  let valid = synchronise i.uio_in.:(0) -- "valid_sync" in
  let uart =
    Uart_tx.hierarchical
      scope
      { Uart_tx.I.clock = i.clk (* TOP-CLK-001 *)
      ; clear
      ; data
      ; valid
      ; divisor = of_int ~width:16 gate_divisor
      }
  in
  (* TOP-LAT-001: every [uo_out]/[uio_out]/[uio_oe] bit is a flip-flop output, L_out = 1
     cycle - the value the core computes during cycle [c] is captured at edge [c+1] and
     carried on the pad during cycle [c+1]. *)
  (* [uo_out]'s register must clear to the gate's own idle value (ready = 1, tx = 1 -
     UTX-RST-001), not to 0: otherwise the extra register this requirement adds would hold
     the pad low for one cycle after reset even though the core it latches from is already
     idle, regressing TOP-CLK-001 / UTX-RST-001's "idles high immediately" behaviour. *)
  let uo_out_spec = Reg_spec.override spec ~clear_to:(of_int ~width:8 0b11) in
  let uo_out_d = (zero 6 @: uart.ready @: uart.tx) -- "uo_out_d" in
  (* [ena] (always 1 while powered) and uio_in[7:1] are unused in the gate wiring. *)
  { O.uo_out = reg uo_out_spec uo_out_d -- "uo_out"
  ; uio_out = reg spec (zero 8)
  ; uio_oe = reg spec (zero 8)
  }
;;
