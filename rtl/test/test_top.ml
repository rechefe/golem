(* Designer's unit tests for the transitional top level (spec/top.md TOP-xxx). Confirms
   L_out = 1 cycle (TOP-LAT-001) and L_in = 2 cycles (TOP-LAT-002/TOP-SYN-001/002) against the
   RTL (#52), and the post-reset idle pin state (TOP-CLK-001/UTX-RST-001) that TOP-LAT-001's
   output register must preserve. *)

open! Core
open! Hardcaml
module Top = Golem.Top
module Sim = Cyclesim.With_interface (Top.I) (Top.O)

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  Sim.create ~config:Cyclesim.Config.trace_all (Top.create scope)
;;

let node sim name =
  match Cyclesim.lookup_node_or_reg_by_name sim name with
  | Some n -> n
  | None -> failwith ("no such traced node: " ^ name)
;;

(* Drive [rst_n] low then high long enough for the depth-2 synchroniser (TOP-SYN-002) to
   settle, so [clear] is deasserted by the time this returns. *)
let reset sim =
  let i : _ Top.I.t = Cyclesim.inputs sim in
  i.ena := Bits.vdd;
  i.ui_in := Bits.zero 8;
  i.uio_in := Bits.zero 8;
  i.rst_n := Bits.gnd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.rst_n := Bits.vdd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim
;;

let%expect_test "after reset, uo_out idles high immediately (TOP-CLK-001/UTX-RST-001)" =
  let sim = create_sim () in
  reset sim;
  let o : _ Top.O.t = Cyclesim.outputs sim in
  (* bit0 = tx idle high, bit1 = ready idle high (UTX-RST-001); the output register
     (TOP-LAT-001) must clear to this, not to 0. *)
  print_s [%sexp (Bits.to_int !(o.uo_out) : int)];
  [%expect {| 3 |}]
;;

(* Pulses [valid] at the pin for one cycle and watches [uo_out] bit 0 (tx) go from idle (1)
   to the start bit (0). At the gate's real divisor (434 cycles/bit, TOP-PIN-001) the start
   bit itself lasts far longer than this window, so the frame shape is uart_tx's own job to
   confirm (rtl/test/test_uart_tx.ml); this only measures when the pin first reacts. That
   delay must be exactly the depth-2 input synchroniser (TOP-SYN-001/002, 2 cycles - the
   L_in test below) plus the output register (TOP-LAT-001, 1 cycle): 3 cycles total. *)
let%expect_test "L_out = 1 cycle: uo_out first reacts 3 cycles after the valid pulse - sync \
                  depth (2) + L_out (1) (TOP-LAT-001)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Top.I.t = Cyclesim.inputs sim in
  let o : _ Top.O.t = Cyclesim.outputs ~clock_edge:Before sim in
  i.ui_in := Bits.of_int ~width:8 0xA5;
  i.uio_in := Bits.of_int ~width:8 0b1 (* valid, one-cycle pulse at the pin *);
  Cyclesim.cycle sim;
  i.uio_in := Bits.zero 8;
  let line = Buffer.create 8 in
  for _ = 1 to 6 do
    Cyclesim.cycle sim;
    let tx = Bits.to_int !(o.uo_out) land 1 in
    Buffer.add_char line (if tx = 1 then '1' else '0')
  done;
  print_endline (Buffer.contents line);
  [%expect {| 111000 |}]
;;

let%expect_test "L_in = 2 cycles: data_sync at c+2 carries the pad value held through c \
                  (TOP-LAT-002)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Top.I.t = Cyclesim.inputs sim in
  let data_sync = node sim "data_sync" in
  print_s [%sexp (Cyclesim.Node.to_int data_sync : int)];
  [%expect {| 0 |}];
  (* The pad carries 0xA5 from this point on. *)
  i.ui_in := Bits.of_int ~width:8 0xA5;
  Cyclesim.cycle sim;
  print_s [%sexp (Cyclesim.Node.to_int data_sync : int)];
  [%expect {| 0 |}];
  (* Second edge: [data_sync] now reads 0xA5, 2 cycles after the pad started carrying it. *)
  Cyclesim.cycle sim;
  print_s [%sexp (Cyclesim.Node.to_int data_sync : int)];
  [%expect {| 165 |}]
;;
