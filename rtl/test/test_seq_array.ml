(* Designers unit tests for the sequencer array: the shared pin composition (SEQ-PIN-005,
   SEQ-PIN-006) and the shared IRQ flags (SEQ-IRQ-001, SEQ-IRQ-004) across N = 4 sequencers.
   Not exhaustive; see test_seq_core.ml's header for what that means here. *)

open! Core
open! Hardcaml
module Seq_array = Golem.Seq_array
module Sim = Cyclesim.With_interface (Seq_array.I) (Seq_array.O)
module Circuit_seq_array = Circuit.With_interface (Seq_array.I) (Seq_array.O)

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  Sim.create ~config:Cyclesim.Config.trace_all (Seq_array.create scope)
;;

let b n = Bits.of_int ~width:n

let default_inputs (i : _ Seq_array.I.t) =
  i.instr_s0 := b 16 0;
  i.instr_s1 := b 16 0;
  i.instr_s2 := b 16 0;
  i.instr_s3 := b 16 0;
  i.run_s0 := Bits.gnd;
  i.run_s1 := Bits.gnd;
  i.run_s2 := Bits.gnd;
  i.run_s3 := Bits.gnd;
  i.srst_s0 := Bits.gnd;
  i.srst_s1 := Bits.gnd;
  i.srst_s2 := Bits.gnd;
  i.srst_s3 := Bits.gnd;
  i.tick_en_s0 := Bits.vdd;
  i.tick_en_s1 := Bits.vdd;
  i.tick_en_s2 := Bits.vdd;
  i.tick_en_s3 := Bits.vdd;
  i.cfg_we_s0 := Bits.gnd;
  i.cfg_we_s1 := Bits.gnd;
  i.cfg_we_s2 := Bits.gnd;
  i.cfg_we_s3 := Bits.gnd;
  i.cfg_wdata_s0 := b 46 0;
  i.cfg_wdata_s1 := b 46 0;
  i.cfg_wdata_s2 := b 46 0;
  i.cfg_wdata_s3 := b 46 0;
  i.tx_data_s0 := b 32 0;
  i.tx_data_s1 := b 32 0;
  i.tx_data_s2 := b 32 0;
  i.tx_data_s3 := b 32 0;
  i.tx_empty_s0 := Bits.vdd;
  i.tx_empty_s1 := Bits.vdd;
  i.tx_empty_s2 := Bits.vdd;
  i.tx_empty_s3 := Bits.vdd;
  i.rx_full_s0 := Bits.gnd;
  i.rx_full_s1 := Bits.gnd;
  i.rx_full_s2 := Bits.gnd;
  i.rx_full_s3 := Bits.gnd;
  i.prot_in := b 13 0;
  i.irq_host_clr := b 8 0;
  i.mac_flags := b 8 0;
  i.mac_crc := b 32 0;
  (* SEQ-MAC-001: all zero is within its bounds, and is its bypass values except where an
     [OUT pins, 1] or [IN pins, 1] runs; a test that runs one drives the chain itself. *)
  i.claim_ref_s0 := Bits.gnd;
  i.claim_ref_s1 := Bits.gnd;
  i.claim_ref_s2 := Bits.gnd;
  i.claim_ref_s3 := Bits.gnd;
  i.chn_out_pins_s0 := b 2 0;
  i.chn_out_pins_s1 := b 2 0;
  i.chn_out_pins_s2 := b 2 0;
  i.chn_out_pins_s3 := b 2 0;
  i.stf_we_s0 := Bits.gnd;
  i.stf_we_s1 := Bits.gnd;
  i.stf_we_s2 := Bits.gnd;
  i.stf_we_s3 := Bits.gnd;
  i.chn_in_bit_s0 := Bits.gnd;
  i.chn_in_bit_s1 := Bits.gnd;
  i.chn_in_bit_s2 := Bits.gnd;
  i.chn_in_bit_s3 := Bits.gnd;
  i.trap_s0 := Bits.gnd;
  i.trap_s1 := Bits.gnd;
  i.trap_s2 := Bits.gnd;
  i.trap_s3 := Bits.gnd;
  i.trap_pc_s0 := b 5 0;
  i.trap_pc_s1 := b 5 0;
  i.trap_pc_s2 := b 5 0;
  i.trap_pc_s3 := b 5 0;
  i.irq_set := b 8 0;
  i.pin_cfg_we := Bits.gnd;
  i.pin_cfg_wdata := b 48 0
;;

let reset sim =
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd
;;

(* [SET dst, imm], SEQ-SET-001: opcode 3'd7. *)
let set_ ~dst ~imm = (7 lsl 13) lor (dst lsl 5) lor imm

(* [IRQ], SEQ-IRQ-001: opcode 3'd6. *)
let irq ~clear ~wait ~i = (6 lsl 13) lor (clear lsl 7) lor (wait lsl 6) lor (i lsl 3)

(* Seq_core.Cfg's packed layout: SET_BASE at bit 8 (4 bits), SET_WIDTH at bit 12 (4 bits). *)
let cfg_set_group ~base ~width = (base lsl 8) lor (width lsl 12)

(* [PULL], SEQ-FIO-001: opcode 3'd4, dir = 1, block = 1. [field58] is instr[12:8], split by
   SIDE_WIDTH (SEQ-ENC-003). *)
let pull ~field58 = (4 lsl 13) lor ((field58 land 0x1f) lsl 8) lor (1 lsl 7) lor (1 lsl 5)

(* [OUT dst, n], SEQ-OUT-001: opcode 3'd3. *)
let out ~field58 ~dst ~n = (3 lsl 13) lor ((field58 land 0x1f) lsl 8) lor (dst lsl 5) lor n

let%expect_test "SEQ-PIN-005: side-set beats the instruction's own OUT group on a shared pin" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  (* Sequencer 0: OUT group = pins 0..1 (OUT_BASE 0 at bit 0, OUT_WIDTH 2 at bit 4), side-set
     group = pin 0 alone (SIDE_BASE 0 at bit 24, SIDE_WIDTH 1 at bit 28, SIDE_PINDIRS 0) - so
     pin 0 is in both groups and pin 1 in the OUT group only. *)
  i.cfg_we_s0 := Bits.vdd;
  i.cfg_wdata_s0 := b 46 ((2 lsl 4) lor (1 lsl 28));
  Cyclesim.cycle sim;
  i.cfg_we_s0 := Bits.gnd;
  i.run_s0 := Bits.vdd;
  (* PULL loads OSR = 0b11 (AUTOPULL = 0, so nothing refills behind it). *)
  i.tx_empty_s0 := Bits.gnd;
  i.tx_data_s0 := b 32 0b11;
  i.instr_s0 := b 16 (pull ~field58:0);
  Cyclesim.cycle sim;
  (* out pins, 2 side 0: V = OSR[1:0] = 0b11, so the OUT group writes 1 to both pins, and the
     side-set writes 0 to pin 0 at the same edge. SEQ-PIN-005: pin 0 takes the side-set's 0
     "whatever the OSR bit was", pin 1 its own group's 1. *)
  i.instr_s0 := b 16 (out ~field58:0 ~dst:0 ~n:2);
  Cyclesim.cycle sim;
  let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  let side0 = Bits.to_string (Bits.select !(o.pin_out) 1 0) in
  (* And the other way round, so neither pin is merely holding: OSR is empty now, so a second
     out pins, 2 side 1 writes 0 to both pins with the side-set writing 1 to pin 0. *)
  i.instr_s0 := b 16 (out ~field58:(1 lsl 4) ~dst:0 ~n:2);
  Cyclesim.cycle sim;
  let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  let side1 = Bits.to_string (Bits.select !(o.pin_out) 1 0) in
  (* Printed MSB-first, so "10" is pin 1 = 1, pin 0 = 0. *)
  printf "pins10_after_side0=%s pins10_after_side1=%s\n" side0 side1;
  [%expect {| pins10_after_side0=10 pins10_after_side1=01 |}]
;;

let%expect_test "SEQ-PIN-006: two sequencers writing one pin, the lower-numbered wins" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  (* Both sequencers' SET group is pin 0, width 1. *)
  i.cfg_we_s0 := Bits.vdd;
  i.cfg_wdata_s0 := b 46 (cfg_set_group ~base:0 ~width:1);
  i.cfg_we_s1 := Bits.vdd;
  i.cfg_wdata_s1 := b 46 (cfg_set_group ~base:0 ~width:1);
  Cyclesim.cycle sim;
  i.cfg_we_s0 := Bits.gnd;
  i.cfg_we_s1 := Bits.gnd;
  (* Sequencer 0 drives pin 0 high, sequencer 1 drives it low, at the same edge. *)
  i.run_s0 := Bits.vdd;
  i.run_s1 := Bits.vdd;
  i.instr_s0 := b 16 (set_ ~dst:0 ~imm:1);
  i.instr_s1 := b 16 (set_ ~dst:0 ~imm:0);
  Cyclesim.cycle sim;
  (* TOP-LAT-001's register captures the composed write at this same edge (SEQ-PIN-013: no
     register of the sequencer's own before it), so it is visible immediately after. *)
  let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  printf "pin_out_bit0=%b\n" (Bits.to_bool (Bits.select !(o.pin_out) 0 0));
  [%expect {| pin_out_bit0=true |}]
;;

let%expect_test "input path end to end: MOV pins, pins (SEQ-PIN-003, SEQ-PIN-013)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  i.prot_in := b 13 1;
  (* Let the depth-2 synchroniser chain (reset default, SEQ-PIN-010) settle. *)
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.cfg_we_s0 := Bits.vdd;
  (* IN_WIDTH = 1 at bit 20, OUT_WIDTH = 1 at bit 4 (bases default to 0). *)
  i.cfg_wdata_s0 := b 46 ((1 lsl 20) lor (1 lsl 4));
  Cyclesim.cycle sim;
  i.cfg_we_s0 := Bits.gnd;
  i.run_s0 := Bits.vdd;
  (* MOV pins, pins: opcode 3'd5, dst = pins (0), op = none (0), src = pins (0). *)
  i.instr_s0 := b 16 (5 lsl 13);
  Cyclesim.cycle sim;
  let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  printf "pin_out_bit0=%b\n" (Bits.to_bool (Bits.select !(o.pin_out) 0 0));
  [%expect {| pin_out_bit0=true |}]
;;

let%expect_test "SEQ-IRQ-001/SEQ-IRQ-004: a flag one sequencer sets is visible to all, shared" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  i.run_s2 := Bits.vdd;
  i.instr_s2 := b 16 (irq ~clear:0 ~wait:0 ~i:4);
  Cyclesim.cycle sim;
  let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  printf "irq_flags=%s\n" (Bits.to_string !(o.irq_flags));
  [%expect {| irq_flags=00010000 |}]
;;

let%expect_test "SEQ-RST-001/SEQ-RST-006/SEQ-EXE-001/SEQ-EXE-005: pc_s0 applies the first \
                  instruction at the edge run_s0 rises alongside clear falling" =
  (* Issue #174's repro, at the array's own pc_s0 port rather than Seq_core.create's pc: [clear]
     = 1 at edges 1-3 (SEQ-RST-006's anchor), run_s0 = 0 throughout it, then clear = 0 and
     run_s0 = 1 steady from edge 4. [SET x, 5; SET y, 9; JMP 2] (JMP 2 filling the rest) is the
     issue's program. The trace below is edge-for-edge what SEQ-RST-001's Acceptance and
     SEQ-RST-006's Note license: the first instruction applies at edge 4 and the JMP 2 self-loop
     settles pc_s0 at edge 5, not edge 8 with a transient visit to pc_s0 = 3 as the issue's
     counterexample trace of golem_seq_array describes. *)
  let sim = create_sim () in
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.clear := Bits.vdd;
  let prog = function
    | 0 -> set_ ~dst:2 ~imm:5
    | 1 -> set_ ~dst:3 ~imm:9
    | _ -> (0 lsl 13) lor (0 lsl 5) lor 2 (* JMP 2: opcode 3'd0, cond = always (0), addr = 2. *)
  in
  let pc_s0 () = Bits.to_int !((Cyclesim.outputs ~clock_edge:After sim).pc_s0) in
  let hist = Buffer.create 8 in
  for e = 1 to 8 do
    if e <= 3 then i.clear := Bits.vdd else i.clear := Bits.gnd;
    if e >= 4 then i.run_s0 := Bits.vdd;
    i.instr_s0 := b 16 (prog (pc_s0 ()));
    Cyclesim.cycle sim;
    Buffer.add_string hist (Int.to_string (pc_s0 ()));
    if e < 8 then Buffer.add_char hist ','
  done;
  printf "pc_s0_by_edge=%s\n" (Buffer.contents hist);
  [%expect {| pc_s0_by_edge=0,0,0,1,2,2,2,2 |}]
;;

(* [PUSH] noblock, SEQ-FIO-001: opcode 3'd4, dir = 0, block = 0; rx_push is 1 exactly at an
   applied edge (SEQ-FIO-002). *)
let push_noblock ~delay = (4 lsl 13) lor (delay lsl 8)

(* One line per edge for sequencer 0: the pc the edge commits, and the rx_push and stall it
   decided. *)
let print_edge_s0 sim e =
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  let after : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  let before : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:Before sim in
  printf
    "edge %d: clear=%d run=%d tick_en=%d -> pc=%d rx_push=%d stall=%s\n"
    e
    (Bits.to_int !(i.clear))
    (Bits.to_int !(i.run_s0))
    (Bits.to_int !(i.tick_en_s0))
    (Bits.to_int !(after.pc_s0))
    (Bits.to_int !(before.rx_push_s0))
    (Bits.to_string !(before.stall_s0))
;;

let%expect_test "SEQ-RST-001/SEQ-EXE-005: sequencer 0 applies nothing at a clear edge with \
                  run_s0 = 1, nor at a run_s0 = 0 edge with clear = 0" =
  let sim = create_sim () in
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.instr_s0 := b 16 (push_noblock ~delay:0);
  for e = 1 to 8 do
    i.clear := if e <= 3 then Bits.vdd else Bits.gnd;
    i.run_s0 := if e >= 4 && e <= 6 then Bits.gnd else Bits.vdd;
    Cyclesim.cycle sim;
    print_edge_s0 sim e
  done;
  [%expect
    {|
    edge 1: clear=1 run=1 tick_en=1 -> pc=0 rx_push=0 stall=0000
    edge 2: clear=1 run=1 tick_en=1 -> pc=0 rx_push=0 stall=0000
    edge 3: clear=1 run=1 tick_en=1 -> pc=0 rx_push=0 stall=0000
    edge 4: clear=0 run=0 tick_en=1 -> pc=0 rx_push=0 stall=0000
    edge 5: clear=0 run=0 tick_en=1 -> pc=0 rx_push=0 stall=0000
    edge 6: clear=0 run=0 tick_en=1 -> pc=0 rx_push=0 stall=0000
    edge 7: clear=0 run=1 tick_en=1 -> pc=1 rx_push=1 stall=0000
    edge 8: clear=0 run=1 tick_en=1 -> pc=2 rx_push=1 stall=0000
    |}]
;;

let%expect_test "SEQ-EXE-001/SEQ-EXE-003: sequencer 0 counts instructions and delay ticks in \
                  tick_en_s0 edges and applies nothing while it is 0" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  i.run_s0 := Bits.vdd;
  let pc_s0 () = Bits.to_int !((Cyclesim.outputs ~clock_edge:After sim).pc_s0) in
  (* Address 0 is PUSH noblock [1], every other address PUSH noblock. *)
  let prog a = push_noblock ~delay:(if a = 0 then 1 else 0) in
  List.iteri [ 0; 1; 0; 0; 1; 0; 1; 0; 1 ] ~f:(fun n tick_en ->
    i.tick_en_s0 := b 1 tick_en;
    i.instr_s0 := b 16 (prog (pc_s0 ()));
    Cyclesim.cycle sim;
    print_edge_s0 sim (n + 1));
  [%expect
    {|
    edge 1: clear=0 run=1 tick_en=0 -> pc=0 rx_push=0 stall=0001
    edge 2: clear=0 run=1 tick_en=1 -> pc=1 rx_push=1 stall=0000
    edge 3: clear=0 run=1 tick_en=0 -> pc=1 rx_push=0 stall=0001
    edge 4: clear=0 run=1 tick_en=0 -> pc=1 rx_push=0 stall=0001
    edge 5: clear=0 run=1 tick_en=1 -> pc=1 rx_push=0 stall=0010
    edge 6: clear=0 run=1 tick_en=0 -> pc=1 rx_push=0 stall=0001
    edge 7: clear=0 run=1 tick_en=1 -> pc=2 rx_push=1 stall=0000
    edge 8: clear=0 run=1 tick_en=0 -> pc=2 rx_push=0 stall=0001
    edge 9: clear=0 run=1 tick_en=1 -> pc=3 rx_push=1 stall=0000
    |}]
;;

let%expect_test "SEQ-RST-007: sequencer 0's srst leaves pin_out and irq_flags alone while \
                  sequencer 2 drives them (the cross-sequencer \"nothing else\" case)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  (* Sequencer 0's SET group is pin 0, and it drives it high before its srst rises. *)
  i.cfg_we_s0 := Bits.vdd;
  i.cfg_wdata_s0 := b 46 (cfg_set_group ~base:0 ~width:1);
  Cyclesim.cycle sim;
  i.cfg_we_s0 := Bits.gnd;
  i.run_s0 := Bits.vdd;
  i.instr_s0 := b 16 (set_ ~dst:0 ~imm:1);
  Cyclesim.cycle sim;
  (* Sequencer 0's srst rises; sequencer 2 sets an irq flag at the same edge. Neither pin_out
     (SEQ-PIN-012: held until another write reaches it, and srst is a writer of no pin) nor
     irq_flags (SEQ-RST-005, SEQ-IRQ-004: srst is not one of the six writers) owes anything to
     sequencer 0's reset. *)
  i.srst_s0 := Bits.vdd;
  i.run_s2 := Bits.vdd;
  i.instr_s2 := b 16 (irq ~clear:0 ~wait:0 ~i:4);
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:After sim in
  printf
    "pin_out_bit0=%b irq_flags=%s pc_s0=%d\n"
    (Bits.to_bool (Bits.select !(o.pin_out) 0 0))
    (Bits.to_string !(o.irq_flags))
    (Bits.to_int !(o.pc_s0));
  [%expect {| pin_out_bit0=true irq_flags=00010000 pc_s0=0 |}]
;;

(* SEQ-IN-003's and SEQ-PIN-013's Acceptance clauses about the generated Verilog are statements
   about elaborated structure, not port behaviour (seq_pins.ml's header, issue #231), so no
   cocotb test against src/*.v's ports can check them (agents/verifier.md reads only module
   headers there - the wall PR #211/#213 hit for PMM-MEM-001/PMM-MEM-002). The two tests below
   check them directly on this module's own signal graph, built with [flatten_design:true] so
   that seq_core.ml's hierarchical instances (the decode in between) are inlined rather than
   left as opaque instantiation boundaries - without that, a walk from this circuit's ports
   could not see whether a register sits inside one.

   [registers_feeding signal] is test_pmm.ml's walk: every register on [signal]'s backward
   fan-in, not recursing past one once found, so a register on the returned list is separated
   from [signal] by combinational logic only. *)
let registers_feeding signal =
  let seen = Hash_set.create (module Int) in
  let found = ref [] in
  let rec walk signal =
    let uid = Signal.Uid.to_int (Signal.uid signal) in
    if not (Hash_set.mem seen uid)
    then (
      Hash_set.add seen uid;
      if Signal.Type.is_reg signal
      then found := signal :: !found
      else List.iter (Signal.Type.Deps.to_list signal) ~f:walk)
  in
  walk signal;
  !found
;;

let has_chain_register registers =
  List.exists registers ~f:(fun r ->
    List.exists (Signal.names r) ~f:(fun n ->
      String.is_prefix n ~prefix:"sync1_" || String.is_prefix n ~prefix:"sync2_"))
;;

let output_port circuit name =
  List.find_exn (Circuit.outputs circuit) ~f:(fun o ->
    String.equal (List.hd_exn (Signal.names o)) name)
;;

(* Internal (non-port) signals carry their Scope path once [flatten_design:true] inlines
   seq_core.ml's per-sequencer instances - [own_data] (not itself a circuit port) is named
   "seq0$own_data" for sequencer 0, say, rather than plain "own_data". *)
let signal_named circuit name =
  Signal_graph.filter (Circuit.signal_graph circuit) ~f:(fun s ->
    List.exists (try Signal.names s with _ -> []) ~f:(String.equal name))
  |> List.hd_exn
;;

(* Is there a path from [from] to [to_] that crosses no register? Walks [to_]'s backward
   fan-in, not recursing past a register (as [registers_feeding] does), and reports whether
   [from] itself turns up among the combinational nodes visited before any register does.
   Unlike [has_chain_register] above, this pins the check to one specific source signal rather
   than "some register with a recognisable name is in the whole fan-in" - needed here because
   [pin_out]/[pin_oe]'s fan-in also depends on [input_space] through SEQ-WAI-002's blocking
   condition (an unrelated, legitimately register-free path of its own), which would make a
   fan-in-wide check pass even if [own_data] itself picked up an extra register. *)
let reachable_without_register ~from ~to_ =
  let from_uid = Signal.Uid.to_int (Signal.uid from) in
  let seen = Hash_set.create (module Int) in
  let rec walk signal =
    let uid = Signal.Uid.to_int (Signal.uid signal) in
    if Hash_set.mem seen uid
    then false
    else (
      Hash_set.add seen uid;
      uid = from_uid
      || ((not (Signal.Type.is_reg signal))
          && List.exists (Signal.Type.Deps.to_list signal) ~f:walk))
  in
  walk to_
;;

(* Output ports are wires aliasing the signal that drives them (test_top.ml's "driver"); peel
   that off to reach the underlying register, then its data input (the [Reg]'s [d]). *)
let rec reg_data_input signal =
  if Signal.Type.is_wire signal
  then (
    match Signal.Type.Deps.to_list signal with
    | [ d ] -> reg_data_input d
    | _ -> raise_s [%message "expected a single wire driver" (signal : Signal.t)])
  else (
    match (signal : Signal.t) with
    | Signal.Type.Reg { d; _ } -> d
    | _ -> raise_s [%message "expected a register" (signal : Signal.t)])
;;

let%expect_test "SEQ-IN-003: no flip-flop of the sequencer's own sits between the \
                 synchroniser chain output and the decode that reads it" =
  let scope = Scope.create ~flatten_design:true () in
  let circuit =
    Circuit_seq_array.create_exn ~name:Seq_array.module_name (Seq_array.create scope)
  in
  (* [rx_data_s0] is combinational over [input_space] when sequencer 0 applies an IN
     (SEQ-IN-001/SEQ-IN-002): [registers_feeding] reaching the chain's own stage registers
     (seq_pins.ml's [sync1_%d]/[sync2_%d]) directly - not hidden behind some other register -
     is exactly "no flip-flop of the sequencer's own sits in between". *)
  let registers = registers_feeding (output_port circuit "rx_data_s0") in
  print_s [%sexp (has_chain_register registers : bool)];
  [%expect {| true |}]
;;

let%expect_test "SEQ-PIN-013: no flip-flop sits between the instruction decode and \
                 TOP-LAT-001's output register on any pin path" =
  let scope = Scope.create ~flatten_design:true () in
  let circuit =
    Circuit_seq_array.create_exn ~name:Seq_array.module_name (Seq_array.create scope)
  in
  (* [pin_out]/[pin_oe] (TOP-LAT-001) are themselves registers, so the check is on what feeds
     their own data input, not on the port signal itself. [seq0$own_data] is sequencer 0's
     OUT/SET/MOV destination-group write value (SEQ-OUT-003, SEQ-MOV-003, rtl/src/seq_core.ml);
     [MOV pins, pins] and [MOV pindirs, pins] (SEQ-PIN-013's named example) route it there
     combinationally from [input_space] (SEQ-IN-003's own test covers that half). A
     register-free path from it to [pin_out]'s/[pin_oe]'s own data input is exactly "no
     flip-flop sits between the decode and TOP-LAT-001's register" on that path. *)
  let own_data_s0 = signal_named circuit "seq0$own_data" in
  let pin_out_d = reg_data_input (output_port circuit "pin_out") in
  let pin_oe_d = reg_data_input (output_port circuit "pin_oe") in
  print_s
    [%message
      ""
        ~pin_out_reaches_own_data:(reachable_without_register ~from:own_data_s0 ~to_:pin_out_d
                                    : bool)
        ~pin_oe_reaches_own_data:(reachable_without_register ~from:own_data_s0 ~to_:pin_oe_d
                                   : bool)];
  [%expect {| ((pin_out_reaches_own_data true) (pin_oe_reaches_own_data true)) |}]
;;

(* -- The MAC connections ----------------------------------------------------------------- *)

let%expect_test "SEQ-IRQ-004/SEQ-IRQ-005: irq_set is a writer of irq_flags, and beats a clear \
                 of the same flag at the same edge" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  let flags () =
    Cyclesim.cycle sim;
    Bits.to_string !((Cyclesim.outputs ~clock_edge:After sim).irq_flags)
  in
  i.irq_set := b 8 0b0010_0100;
  printf "set 2 and 5:                 %s\n" (flags ());
  i.irq_set := b 8 0b0000_0100;
  i.irq_host_clr := b 8 0b0010_0100;
  printf "set 2, host clears 2 and 5:  %s\n" (flags ());
  i.irq_host_clr := b 8 0;
  i.run_s0 := Bits.vdd;
  i.instr_s0 := b 16 (irq ~clear:1 ~wait:0 ~i:2);
  printf "set 2, sequencer 0 clears 2: %s\n" (flags ());
  [%expect
    {|
    set 2 and 5:                 00100100
    set 2, host clears 2 and 5:  00000100
    set 2, sequencer 0 clears 2: 00000100
    |}]
;;

let%expect_test "SEQ-MAC-004: pin_in is the input pin space after the synchroniser" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  i.prot_in := b 13 0x1555;
  for edge = 1 to 3 do
    Cyclesim.cycle sim;
    let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:Before sim in
    printf "edge %d: pin_in=%04x\n" edge (Bits.to_int !(o.pin_in))
  done;
  [%expect
    {|
    edge 1: pin_in=0000
    edge 2: pin_in=0000
    edge 3: pin_in=1555
    |}]
;;

let%expect_test "SEQ-MAC-005/SEQ-PIN-006: the stuffer's write ranks by its sequencer's index" =
  let sim = create_sim () in
  let i : _ Seq_array.I.t = Cyclesim.inputs sim in
  let pin0 () = Bits.to_int (Bits.select !((Cyclesim.outputs ~clock_edge:After sim).pin_out) 0 0) in
  (* OUT group and SET group of sequencers 0 and 1: pin 0, one pin wide. *)
  let cfg = cfg_set_group ~base:0 ~width:1 lor (1 lsl 4) in
  let start () =
    reset sim;
    i.cfg_we_s0 := Bits.vdd;
    i.cfg_wdata_s0 := b 46 cfg;
    i.cfg_we_s1 := Bits.vdd;
    i.cfg_wdata_s1 := b 46 cfg;
    Cyclesim.cycle sim;
    i.cfg_we_s0 := Bits.gnd;
    i.cfg_we_s1 := Bits.gnd;
    i.run_s0 := Bits.vdd;
    i.run_s1 := Bits.vdd
  in
  start ();
  i.tick_en_s0 := Bits.gnd;
  i.stf_we_s0 := Bits.vdd;
  i.chn_out_pins_s0 := b 2 1;
  i.instr_s1 := b 16 (set_ ~dst:0 ~imm:0);
  Cyclesim.cycle sim;
  printf "stuffer of 0 writes 1, sequencer 1 sets 0: %d\n" (pin0 ());
  start ();
  i.instr_s0 := b 16 (set_ ~dst:0 ~imm:0);
  i.tick_en_s1 := Bits.gnd;
  i.stf_we_s1 := Bits.vdd;
  i.chn_out_pins_s1 := b 2 1;
  Cyclesim.cycle sim;
  printf "stuffer of 1 writes 1, sequencer 0 sets 0: %d\n" (pin0 ());
  [%expect
    {|
    stuffer of 0 writes 1, sequencer 1 sets 0: 1
    stuffer of 1 writes 1, sequencer 0 sets 0: 0
    |}]
;;
