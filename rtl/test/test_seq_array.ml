(* Designers unit tests for the sequencer array: the shared pin composition (SEQ-PIN-005,
   SEQ-PIN-006) and the shared IRQ flags (SEQ-IRQ-001, SEQ-IRQ-004) across N = 4 sequencers.
   Not exhaustive; see test_seq_core.ml's header for what that means here. *)

open! Core
open! Hardcaml
module Seq_array = Golem.Seq_array
module Sim = Cyclesim.With_interface (Seq_array.I) (Seq_array.O)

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

(* [FIO], SEQ-FIO-001: opcode 3'd4, non-blocking, unconditional. *)
let fio_nb ~dir = (4 lsl 13) lor (dir lsl 7)

(* Issue #214 (SEQ-FIO-002, SEQ-FIO-003), array-level companion to test_seq_core.ml's fuzz:
   the reported counterexample came from golem_seq_array with three other sequencers also
   running, so this repeats the same long-run-interrupted-delay/tick-countdown probe on
   sequencer 2 alone while 0, 1 and 3 run unrelated random traffic (instructions, [run],
   occasional [srst]) that reaches sequencer 2 only through the shared [irq_flags]/
   [input_space] wires - neither of which this module's FIO strobes read. No counterexample
   over 100 trials x 150 edges. *)
let%expect_test "SEQ-FIO-002/SEQ-FIO-003: sequencer 2's non-blocking FIO strobe holds under \
                  concurrent s0/s1/s3 activity" =
  let violations = ref [] in
  for trial = 0 to 99 do
    let rng = Random.State.make [| trial |] in
    let sim = create_sim () in
    reset sim;
    let i : _ Seq_array.I.t = Cyclesim.inputs sim in
    i.run_s0 := Bits.vdd;
    i.run_s1 := Bits.vdd;
    i.run_s2 := Bits.vdd;
    i.run_s3 := Bits.vdd;
    i.tx_data_s2 := b 32 0xABCD;
    let words =
      Array.init 32 ~f:(fun idx ->
        if idx = 0
        then (
          let delay = Random.State.int rng 28 in
          let imm = Random.State.int rng 32 in
          set_ ~dst:2 ~imm lor (delay lsl 8))
        else fio_nb ~dir:(idx % 2))
    in
    let prog2 pc = words.(pc) in
    let pc_s2 () = Bits.to_int !((Cyclesim.outputs ~clock_edge:After sim).pc_s2) in
    for edge = 1 to 150 do
      i.tick_en_s2 := (if Random.State.int rng 4 = 0 then Bits.gnd else Bits.vdd);
      i.run_s2 := (if Random.State.int rng 6 = 0 then Bits.gnd else Bits.vdd);
      i.tx_empty_s2 := (if Random.State.int rng 3 = 0 then Bits.vdd else Bits.gnd);
      i.rx_full_s2 := (if Random.State.int rng 3 = 0 then Bits.vdd else Bits.gnd);
      let tx_empty_now = Bits.to_bool !(i.tx_empty_s2) in
      let rx_full_now = Bits.to_bool !(i.rx_full_s2) in
      (* Other three sequencers: unrelated random traffic, including occasional srst/cfg
         writes and IRQ sets, so irq_flags/input_space churn alongside s2's own trace. *)
      i.instr_s0 := b 16 (Random.State.int rng 0x10000);
      i.instr_s1 := b 16 (Random.State.int rng 0x10000);
      i.instr_s3 := b 16 (Random.State.int rng 0x10000);
      i.run_s0 := (if Random.State.int rng 5 = 0 then Bits.gnd else Bits.vdd);
      i.run_s1 := (if Random.State.int rng 5 = 0 then Bits.gnd else Bits.vdd);
      i.run_s3 := (if Random.State.int rng 5 = 0 then Bits.gnd else Bits.vdd);
      i.srst_s0 := (if Random.State.int rng 20 = 0 then Bits.vdd else Bits.gnd);
      let cur_pc = pc_s2 () in
      i.instr_s2 := b 16 (prog2 cur_pc);
      Cyclesim.cycle sim;
      let o : _ Seq_array.O.t = Cyclesim.outputs ~clock_edge:Before sim in
      let applied = pc_s2 () <> cur_pc in
      let is_pull = cur_pc <> 0 && cur_pc % 2 = 1 in
      let is_push = cur_pc <> 0 && cur_pc % 2 = 0 in
      if applied && is_pull && (not tx_empty_now) && not (Bits.to_bool !(o.tx_pop_s2))
      then violations := (trial, edge, `Pull, cur_pc) :: !violations;
      if applied && is_push && (not rx_full_now) && not (Bits.to_bool !(o.rx_push_s2))
      then violations := (trial, edge, `Push, cur_pc) :: !violations
    done
  done;
  printf "violations=%d\n" (List.length !violations);
  List.iteri (List.rev !violations) ~f:(fun idx (trial, edge, kind, pc) ->
    if idx < 5
    then
      printf
        "  trial=%d edge=%d kind=%s pc=%d\n"
        trial
        edge
        (match kind with `Pull -> "pull" | `Push -> "push")
        pc);
  [%expect {| violations=0 |}]
;;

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
     irq_flags (SEQ-RST-005, SEQ-IRQ-004: srst is not one of the five writers) owes anything to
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
