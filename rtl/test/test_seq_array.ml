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
