(* Designer's unit tests for the transitional top level (spec/top.md TOP-xxx), for #52:
   L_out (TOP-LAT-001) and L_in (TOP-LAT-002) confirmed separately, and the post-reset idle pin
   state (TOP-RST-001 / UTX-RST-001) that TOP-LAT-001's output register must preserve.

   How the two constants are separated here, following TOP-LAT-002's own Acceptance:

   - L_out = 1 comes from TOP-LAT-001's netlist clause - every output port is driven directly
     by a flip-flop holding the final pin value - which the structural test below checks on the
     circuit the generator emits. It is not inferred from a cycle count.
   - L_in = 2 comes from the N-free difference TOP-LAT-002 prescribes: the *same* fixed core
     path (golem_uart_tx's valid -> tx) measured at the core's own ports and again pad to pad.
     The difference cancels that path's own cost N, whatever it is, and leaves L_in + L_out.

   What must not be done, and was done in the first version of this file: assert a pad-to-pad
   count of L_in + L_out and call it a confirmation. TOP-LAT-002's Note says why - "a test
   written against a d + 1 count would measure d + 2 and report this requirement violated when
   L_in was exactly right" - and the first version's own expect string (4 cycles) contradicted
   the 3 its name claimed, because the gate's N = 1 was assumed to be 0. *)

open! Core
open! Hardcaml
module Top = Golem.Top
module Uart_tx = Golem.Uart_tx
module Sim = Cyclesim.With_interface (Top.I) (Top.O)
module Uart_sim = Cyclesim.With_interface (Uart_tx.I) (Uart_tx.O)
module Circuit_top = Circuit.With_interface (Top.I) (Top.O)

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  Sim.create ~config:Cyclesim.Config.trace_all (Top.create scope)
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

let%expect_test "after reset, uo_out idles high immediately (TOP-RST-001/UTX-RST-001)" =
  let sim = create_sim () in
  reset sim;
  let o : _ Top.O.t = Cyclesim.outputs sim in
  (* bit0 = tx idle high, bit1 = ready idle high (UTX-RST-001); the output register
     (TOP-LAT-001) must clear to this, not to 0. *)
  print_s [%sexp (Bits.to_int !(o.uo_out) : int)];
  [%expect {| 3 |}]
;;

(* TOP-LAT-001, netlist clause: "every bit of uo_out, uio_out and uio_oe is the output of a
   flip-flop clocked by clk", with no invert, open-drain or multiplexer cell between that
   flip-flop and the port. That clause, not a cycle count, is what pins L_out = 1: a port whose
   driver is a register carries, during cycle c+1, what the core computed during cycle c.

   This checks it on the circuit `make rtl` writes out. It holds for all 24 output bits in the
   generated Verilog. In the synthesised netlist it holds for uo_out[1:0] only, because the
   other 22 bits are tied to a constant equal to their reset value and synthesis folds such a
   flip-flop away - see the note in rtl/src/top.ml; those bits have no cycle in which the core
   computes them, so there is no L_out on them to measure yet. *)
let%expect_test "L_out = 1: every output port is driven directly by a flip-flop (TOP-LAT-001)" =
  let scope = Scope.create ~flatten_design:false () in
  let circuit = Circuit_top.create_exn ~name:Top.module_name (Top.create scope) in
  (* Follow wires (name/port aliases, no cells) to the signal that drives the port. *)
  let rec driver signal =
    if Signal.Type.is_reg signal
    then Some signal
    else if Signal.Type.is_wire signal
    then (
      match Signal.Type.Deps.to_list signal with
      | [ d ] -> driver d
      | _ -> None)
    else None
  in
  Circuit.outputs circuit
  |> List.map ~f:(fun port ->
    ( List.hd_exn (Signal.names port)
    , Signal.width port
    , if Option.is_some (driver port) then "flip-flop" else "combinational" ))
  |> List.sort ~compare:[%compare: string * int * string]
  |> List.iter ~f:(fun (name, width, driven_by) ->
    print_s [%message name ~bits:(width : int) driven_by]);
  [%expect
    {|
    (uio_oe (bits 8) flip-flop)
    (uio_out (bits 8) flip-flop)
    (uo_out (bits 8) flip-flop)
    |}]
;;

(* The fixed core path both measurements below use: golem_uart_tx's own valid -> tx. With
   busy = 0 it accepts [data] in the cycle [valid] is high and drives the start bit from the
   next one (UTX-FRM-001, UTX-HSK-001), so the path costs N = 1 cycle. N is measured here
   rather than assumed, at the core's own ports, where no pin register or synchroniser is in
   the way - which is also exactly what the pre-change gate wiring exposed at the pads, since
   it wired ui_in/uio_in[0] and uo_out straight through. [divisor] is the gate's own
   (TOP-PIN-001), so the start bit lasts far longer than either window; the frame shape is
   uart_tx's own job (rtl/test/test_uart_tx.ml).

   Cycle convention: setting the inputs and calling [Cyclesim.cycle] simulates one cycle, and
   the outputs read with [~clock_edge:Before] after that call are what the design carried
   during it. Cycle 0 is the cycle in which [valid] is high; the result is the first cycle in
   which [tx] carries the start bit. *)
let cycles_to_start_bit ~set_valid ~tx ~cycle =
  set_valid true;
  cycle ();
  let line = Buffer.create 8 in
  Buffer.add_char line (if tx () then '1' else '0');
  set_valid false;
  for _ = 1 to 7 do
    cycle ();
    Buffer.add_char line (if tx () then '1' else '0')
  done;
  let line = Buffer.contents line in
  match String.index line '0' with
  | Some k -> k, line
  | None -> failwith ("no start bit within 8 cycles: " ^ line)
;;

let core_path_cost () =
  let scope = Scope.create ~flatten_design:true () in
  let sim = Uart_sim.create (Uart_tx.create scope) in
  let i : _ Uart_tx.I.t = Cyclesim.inputs sim in
  let o : _ Uart_tx.O.t = Cyclesim.outputs ~clock_edge:Before sim in
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd;
  i.data := Bits.of_int ~width:8 0xA5;
  i.divisor := Bits.of_int ~width:16 Top.gate_divisor;
  cycles_to_start_bit
    ~set_valid:(fun v -> i.valid := if v then Bits.vdd else Bits.gnd)
    ~tx:(fun () -> Bits.to_bool !(o.tx))
    ~cycle:(fun () -> Cyclesim.cycle sim)
;;

let pad_to_pad_cost () =
  let sim = create_sim () in
  reset sim;
  let i : _ Top.I.t = Cyclesim.inputs sim in
  let o : _ Top.O.t = Cyclesim.outputs ~clock_edge:Before sim in
  i.ui_in := Bits.of_int ~width:8 0xA5;
  cycles_to_start_bit
    ~set_valid:(fun v -> i.uio_in := Bits.of_int ~width:8 (if v then 0b1 else 0))
    ~tx:(fun () -> Bits.to_int !(o.uo_out) land 1 = 1)
    ~cycle:(fun () -> Cyclesim.cycle sim)
;;

(* TOP-LAT-002's N-free Acceptance: the pad-to-pad timing of this fixed core path "moves later
   by exactly L_in + L_out = 3 cycles and by nothing else once the registers and chains land".
   L_out = 1 is fixed by the structural test above, so the measured shift of 3 gives L_in = 2 -
   the depth-2 reset default of TOP-SYN-002 / TOP-SYN-003. The d = 1 leg waits on the SEQ-*
   depth configuration, as the spec says. *)
let%expect_test "L_in = 2: pad-to-pad costs N + L_in + L_out, core costs N, shift = 3 \
                 (TOP-LAT-002)" =
  let core, core_line = core_path_cost () in
  let pad, pad_line = pad_to_pad_cost () in
  print_s
    [%message
      "golem_uart_tx valid -> tx"
        ~core_path_N:(core : int)
        ~pad_to_pad:(pad : int)
        ~shift:(pad - core : int)
        ~l_in:(pad - core - 1 : int)];
  (* tx per cycle from the valid cycle on, idle 1 until the start bit. *)
  print_endline ("core: " ^ core_line);
  print_endline ("pads: " ^ pad_line);
  [%expect
    {|
    ("golem_uart_tx valid -> tx" (core_path_N 1) (pad_to_pad 4) (shift 3)
     (l_in 2))
    core: 10000000
    pads: 11110000
    |}]
;;
