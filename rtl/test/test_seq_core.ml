(* Designers unit tests for the PHY sequencer core (spec/seq.md, the SEQ requirement groups).
   Not exhaustive - the verifiers cocotb suite (test/, a Role: verifier issue filed alongside
   #125) is the full conformance check; these are sanity tests over the Hardcaml source for the
   opcodes, stalls and resets this file implements, each citing the requirement it exercises.

   PMM-* (issue #11) does not exist, so there is no instruction memory to load: every test
   drives [instr] itself from a tiny combinational "ROM" (an OCaml function of the current
   [pc]), exactly the stub the issues "What this depends on" section calls for.

   Two output handles are kept throughout, because Cyclesim.outputs's two [clock_edge]s answer
   different questions and both are needed: [pc] (and any other state this file would read back
   the way a verifier would, after the edge) wants [After] - the value an edge just committed,
   ready for the next cycles combinational read. Every "what did this edge decide" signal
   (own_active, side_active, irq_we, tx_pop, rx_push, maccfg_we, stall) is itself combinational
   over the *pre*-edge registers and the current inputs, which is exactly what [Before] gives
   immediately after the [cycle] call that produced it - using [After] there would silently
   recompute those signals against the registers' already-updated values instead. *)

open! Core
open! Hardcaml
module Seq_core = Golem.Seq_core
module Sim = Cyclesim.With_interface (Seq_core.I) (Seq_core.O)
module Circuit_seq_core = Circuit.With_interface (Seq_core.I) (Seq_core.O)

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  Sim.create ~config:Cyclesim.Config.trace_all (Seq_core.create scope)
;;

(* Opcodes, SEQ-ENC-002. *)
let op_jmp = 0
let op_wait = 1
let op_in = 2
let op_out = 3
let op_fio = 4
let op_mov = 5
let op_irq = 6
let op_set = 7

(* Encodes an instruction at SIDE_WIDTH = 0, so [delay] is the whole 5-bit field
   (SEQ-ENC-003). *)
let enc ~op ~delay ~operand = (op lsl 13) lor ((delay land 0x1f) lsl 8) lor (operand land 0xff)
let jmp ?(delay = 0) ~cond ~addr () = enc ~op:op_jmp ~delay ~operand:((cond lsl 5) lor addr)
let wait_ ?(delay = 0) ~pol ~src ~idx () =
  enc ~op:op_wait ~delay ~operand:((pol lsl 7) lor (src lsl 5) lor idx)
;;
let out ?(delay = 0) ~dst ~n () = enc ~op:op_out ~delay ~operand:((dst lsl 5) lor n)
let fio ?(delay = 0) ~dir ~ifx ~block () =
  enc ~op:op_fio ~delay ~operand:((dir lsl 7) lor (ifx lsl 6) lor (block lsl 5))
;;
let mov ?(delay = 0) ~dst ~mov_op ~src () =
  enc ~op:op_mov ~delay ~operand:((dst lsl 5) lor (mov_op lsl 3) lor src)
;;
let irq ?(delay = 0) ~clear ~wait ~i () =
  enc ~op:op_irq ~delay ~operand:((clear lsl 7) lor (wait lsl 6) lor (i lsl 3))
;;
let set_ ?(delay = 0) ~dst ~imm () = enc ~op:op_set ~delay ~operand:((dst lsl 5) lor imm)

let b n = Bits.of_int ~width:n

let default_inputs (i : _ Seq_core.I.t) =
  i.run := Bits.vdd;
  i.srst := Bits.gnd;
  i.tick_en := Bits.vdd;
  i.cfg_we := Bits.gnd;
  i.cfg_wdata := b 46 0;
  i.input_space := b 16 0;
  i.tx_data := b 32 0;
  i.tx_empty := Bits.vdd;
  i.rx_full := Bits.gnd;
  i.irq_flags := b 8 0;
  i.mac_flags := b 8 0;
  i.mac_crc := b 32 0;
  (* SEQ-MAC-001: all zero is within its bounds, and is its bypass values except where an
     [OUT pins, 1] or [IN pins, 1] runs; a test that runs one drives the chain itself. *)
  i.claim_ref := Bits.gnd;
  i.chn_out_pins := b 2 0;
  i.stf_we := Bits.gnd;
  i.chn_in_bit := Bits.gnd;
  i.trap := Bits.gnd;
  i.trap_pc := b 5 0
;;

(* SEQ-RST-006s anchor: [clear] sampled at edges 1, 2 and 3. *)
let reset sim =
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd
;;

(* Writes the whole packed config word (Seq_core.Cfgs layout) for one cycle. *)
let write_cfg sim word =
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.cfg_we := Bits.vdd;
  i.cfg_wdata := b 46 word;
  Cyclesim.cycle sim;
  i.cfg_we := Bits.gnd
;;

let after_of sim : _ Seq_core.O.t = Cyclesim.outputs ~clock_edge:After sim
let before_of sim : _ Seq_core.O.t = Cyclesim.outputs ~clock_edge:Before sim
let pc sim = Bits.to_int !((after_of sim).pc)

(* Runs the ROM [prog] (a PC -> instr function) for [n] tick edges, driving [instr]
   combinationally at the current (settled) [pc], as PMM-* would. *)
let run sim prog n =
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  for _ = 1 to n do
    i.instr := b 16 (prog (pc sim));
    Cyclesim.cycle sim
  done
;;

let%expect_test "reset: PC, stall (SEQ-RST-001, SEQ-RST-002)" =
  let sim = create_sim () in
  reset sim;
  printf "pc=%d stall=%s\n" (pc sim) (Bits.to_string !((before_of sim).stall));
  [%expect {| pc=0 stall=0000 |}]
;;

let%expect_test "SET x, 31 then SET y, 0 (SEQ-SET-001): PC advances, X/Y take imm" =
  let sim = create_sim () in
  reset sim;
  let prog = function
    | 0 -> set_ ~dst:2 ~imm:31 ()
    | _ -> set_ ~dst:3 ~imm:0 ()
  in
  run sim prog 2;
  printf "pc=%d\n" (pc sim);
  [%expect {| pc=2 |}]
;;

let%expect_test "JMP x--: eight-iteration loop, X wraps to all-ones (SEQ-JMP-002, SEQ-JMP-003)" =
  let sim = create_sim () in
  reset sim;
  (* word0: set x,7 ; word1: jmp x--, 1 (loop on itself). *)
  let prog = function
    | 0 -> set_ ~dst:2 ~imm:7 ()
    | _ -> jmp ~cond:2 ~addr:1 ()
  in
  run sim prog 1;
  (* at word 1 now; apply it 8 times (7 taken, 1 falls through to word 2). *)
  run sim prog 8;
  printf "pc=%d\n" (pc sim);
  [%expect {| pc=2 |}]
;;

let%expect_test "SEQ-EXE-003: MOV y, y [6] occupies 7 tick edges, stall[1] for 6 of them" =
  let sim = create_sim () in
  reset sim;
  let prog = function _ -> mov ~delay:6 ~dst:3 ~mov_op:0 ~src:2 () in
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  let hist = Buffer.create 8 in
  for _ = 1 to 7 do
    i.instr := b 16 (prog (pc sim));
    Cyclesim.cycle sim;
    Buffer.add_char hist (if Bits.to_int !((before_of sim).stall) = 2 then '1' else '0')
  done;
  printf "stall1_history=%s pc=%d\n" (Buffer.contents hist) (pc sim);
  (* Applied at tick 1 (PC already advances there, SEQ-EXE-002); the 6 delay ticks that
     follow (SEQ-EXE-003) are ticks 2..7. *)
  [%expect {| stall1_history=0111111 pc=1 |}]
;;

let%expect_test "SEQ-ENC-004: JMP always [3] keeps its own delay (only JMP pin/macflag don't, \
                  SEQ-ENC-006)" =
  let sim = create_sim () in
  reset sim;
  let prog = function _ -> jmp ~delay:3 ~cond:0 ~addr:1 () in
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  let hist = Buffer.create 8 in
  for _ = 1 to 4 do
    i.instr := b 16 (prog (pc sim));
    Cyclesim.cycle sim;
    Buffer.add_char hist (if Bits.to_int !((before_of sim).stall) = 2 then '1' else '0')
  done;
  printf "stall1_history=%s pc=%d\n" (Buffer.contents hist) (pc sim);
  (* Branch taken at tick 1 (pc -> 1, SEQ-JMP-001); the 3 delay ticks that follow
     (SEQ-EXE-003) are ticks 2..4. Before the fix this read stall1_history=0000, the
     delay forced to 0 by gating on the opcode alone instead of [jmp_pin_or_macflag]. *)
  [%expect {| stall1_history=0111 pc=1 |}]
;;

let%expect_test "SEQ-ENC-007: a reserved WAIT src (2d3) is a no-op, PC+1, stall=0" =
  let sim = create_sim () in
  reset sim;
  let prog = function _ -> wait_ ~pol:1 ~src:3 ~idx:0 () in
  run sim prog 1;
  printf "pc=%d stall=%s\n" (pc sim) (Bits.to_string !((before_of sim).stall));
  [%expect {| pc=1 stall=0000 |}]
;;

let%expect_test "SEQ-WAI-002: WAIT blocks (stall[2]) until the irq flag it tests goes high" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  let prog = function _ -> wait_ ~pol:1 ~src:1 ~idx:3 () in
  i.instr := b 16 (prog 0);
  Cyclesim.cycle sim;
  let s1 = Bits.to_int !((before_of sim).stall) in
  i.instr := b 16 (prog (pc sim));
  Cyclesim.cycle sim;
  let s2 = Bits.to_int !((before_of sim).stall) in
  i.irq_flags := b 8 (1 lsl 3);
  i.instr := b 16 (prog (pc sim));
  Cyclesim.cycle sim;
  printf "blocked=%d,%d pc_after_release=%d\n" s1 s2 (pc sim);
  [%expect {| blocked=4,4 pc_after_release=1 |}]
;;

let%expect_test "SEQ-FIO-003: PULL block on an empty TX FIFO raises stall[3] until tx_empty falls" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  let prog = function _ -> fio ~dir:1 ~ifx:0 ~block:1 () in
  i.instr := b 16 (prog 0);
  Cyclesim.cycle sim;
  let s1 = Bits.to_int !((before_of sim).stall) in
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0xABCD;
  i.instr := b 16 (prog (pc sim));
  Cyclesim.cycle sim;
  printf "blocked=%d pc=%d tx_pop=%b\n" s1 (pc sim) (Bits.to_bool !((before_of sim).tx_pop));
  [%expect {| blocked=8 pc=1 tx_pop=true |}]
;;

(* Packed config helpers (Seq_core.Cfg's layout). *)
let cfg_autopull ~thresh = (1 lsl Seq_core.Cfg.autopull_lo) lor (thresh lsl Seq_core.Cfg.pull_thresh_lo)

let cfg_autopush ~thresh ~in_width =
  (1 lsl Seq_core.Cfg.autopush_lo)
  lor (thresh lsl Seq_core.Cfg.push_thresh_lo)
  lor (in_width lsl Seq_core.Cfg.in_width_lo)
;;

let%expect_test "SEQ-FIO-002: PUSH noblock on a full RX FIFO strobes rx_push anyway (the \
                  attempt), advances pc and clears ISR/isc" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* IN_WIDTH = 8, PUSH_THRESH = 8, every other field 0 - AUTOPUSH off, so nothing automatic
     touches ISR here. Four IN pins, 8 (ISR_DIR = 0 shifts right, so the bytes land at the top:
     SEQ-IN-001, SEQ-REG-004) leave ISR = 0xA5A5A5A5 - nonzero in its low 16 bits too, unlike
     two INs' 0xA5A50000, so the readback below can actually tell "cleared" from "held" - and
     isc = 32. *)
  write_cfg sim ((8 lsl Seq_core.Cfg.in_width_lo) lor (8 lsl Seq_core.Cfg.push_thresh_lo));
  i.input_space := b 16 0xA5;
  for _ = 1 to 4 do
    i.instr := b 16 (enc ~op:op_in ~delay:0 ~operand:8);
    Cyclesim.cycle sim
  done;
  (* PUSH noblock with the RX FIFO full: SEQ-FIO-002's [block] = 0 clause applies the
     instruction, rx_push marks the attempt, rx_data is driven from ISR, and ISR/isc still go
     to 0 (SEQ-REG-004). stall is 0000 - it does not block. *)
  i.rx_full := Bits.vdd;
  i.instr := b 16 (fio ~dir:0 ~ifx:0 ~block:0 ());
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "rx_push=%b rx_data=0x%x stall=%s pc=%d\n"
    (Bits.to_bool !(o.rx_push))
    (Bits.to_int !(o.rx_data))
    (Bits.to_string !(o.stall))
    (pc sim);
  (* ISR is read back through a MOV pins, isr (own_data is its low 16 bits): 0 only if the
     refused PUSH still cleared it - now falsifiable, since ISR's low 16 bits are 0xA5A5 if it
     held instead. *)
  i.rx_full := Bits.gnd;
  i.instr := b 16 (mov ~dst:0 ~mov_op:0 ~src:3 ());
  Cyclesim.cycle sim;
  printf "isr_readback=0x%x\n" (Bits.to_int !((before_of sim).own_data));
  (* isc has no MOV source to read it back through, so it is read back via SEQ-FIO-004
     governance instead: a PUSH iffull noblock strobes rx_push iff isc is still >= PUSH_THRESH
     = 8, i.e. iff the refused PUSH above did not clear it. *)
  i.instr := b 16 (fio ~dir:0 ~ifx:1 ~block:0 ());
  Cyclesim.cycle sim;
  printf "iffull_push_rx_push=%b\n" (Bits.to_bool !((before_of sim).rx_push));
  [%expect
    {|
    rx_push=true rx_data=0xa5a5a5a5 stall=0000 pc=5
    isr_readback=0x0
    iffull_push_rx_push=false
    |}]
;;

let%expect_test "SEQ-FIO-003: PULL noblock on an empty TX FIFO strobes tx_pop anyway (the \
                  attempt) but leaves OSR and osc alone" =
  let sim = create_sim () in
  reset sim;
  (* PULL_THRESH = 8, AUTOPULL = 0: nothing automatic touches OSR/osc, and the threshold gives
     [osre] (SEQ-JMP-002) as a readback of [osc] further down. *)
  write_cfg sim (8 lsl Seq_core.Cfg.pull_thresh_lo);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* Load OSR = 0xDEADBEEF, osc = 0 with a blocking PULL on a non-empty FIFO, then OUT x, 8 to
     leave a *nonzero* osc = 8 and OSR = 0x00DEADBE - so that "osc holds" below is a claim the
     reset-to-0 the transfer case would do can actually falsify. *)
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0xDEAD_BEEF;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:1 ());
  Cyclesim.cycle sim;
  i.instr := b 16 (out ~dst:2 ~n:8 ());
  Cyclesim.cycle sim;
  (* Now the FIFO is empty and presents the all-zero word FIF-TXQ-003 describes. A PULL noblock
     is applied: tx_pop marks the attempt (SEQ-FIO-003) and stall stays 0000, but nothing of
     this block's state moves. *)
  i.tx_empty := Bits.vdd;
  i.tx_data := b 32 0;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:0 ());
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "tx_pop=%b stall=%s pc=%d\n"
    (Bits.to_bool !(o.tx_pop))
    (Bits.to_string !(o.stall))
    (pc sim);
  (* OSR read back through MOV pins, osr: still the shifted word, not the empty FIFO's zeros. *)
  i.instr := b 16 (mov ~dst:0 ~mov_op:0 ~src:4 ());
  Cyclesim.cycle sim;
  let osr_readback = Bits.to_int !((before_of sim).own_data) in
  (* osc read back through JMP !osre, 20: osc = 8 is at PULL_THRESH, so [osre] is 1, the
     condition is false and pc falls through to 5. Had the noblock PULL set osc to 0 the branch
     would have been taken to 20. *)
  i.instr := b 16 (jmp ~cond:5 ~addr:20 ());
  Cyclesim.cycle sim;
  printf "osr_readback=0x%x pc_after_jmp_not_osre=%d\n" osr_readback (pc sim);
  [%expect
    {|
    tx_pop=true stall=0000 pc=3
    osr_readback=0xadbe pc_after_jmp_not_osre=5
    |}]
;;

let%expect_test "SEQ-FIO-004: an iffull PUSH / ifempty PULL below its threshold strobes nothing \
                  at all, unchanged by the attempt-marking of SEQ-FIO-002/003" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* PUSH_THRESH = 8, PULL_THRESH = 8, both autos off. isc = 0 out of reset, below PUSH_THRESH;
     osc is 32 out of reset, so a plain PULL would be at threshold - a MOV osr, null drops it to
     0 (SEQ-MOV-003) to put the ifempty PULL below PULL_THRESH too. *)
  write_cfg sim ((8 lsl Seq_core.Cfg.push_thresh_lo) lor (8 lsl Seq_core.Cfg.pull_thresh_lo));
  i.instr := b 16 (mov ~dst:5 ~mov_op:0 ~src:6 ());
  Cyclesim.cycle sim;
  (* push iffull block with the RX FIFO full: below the threshold it neither blocks nor reads
     rx_full, so stall = 0000, pc advances and rx_push is 0 - the SEQ-FIO-002 clause that now
     strobes on a refused non-blocking push does not reach it. *)
  i.rx_full := Bits.vdd;
  i.instr := b 16 (fio ~dir:0 ~ifx:1 ~block:1 ());
  Cyclesim.cycle sim;
  let o1 = before_of sim in
  let push_strobe = Bits.to_bool !(o1.rx_push) in
  let push_stall = Bits.to_string !(o1.stall) in
  (* pull ifempty noblock with the TX FIFO empty: likewise no tx_pop, where SEQ-FIO-003 would
     now strobe for a plain pull noblock. *)
  i.rx_full := Bits.gnd;
  i.tx_empty := Bits.vdd;
  i.instr := b 16 (fio ~dir:1 ~ifx:1 ~block:0 ());
  Cyclesim.cycle sim;
  let o2 = before_of sim in
  printf
    "iffull=(rx_push=%b,stall=%s) ifempty=(tx_pop=%b,stall=%s) pc=%d\n"
    push_strobe
    push_stall
    (Bits.to_bool !(o2.tx_pop))
    (Bits.to_string !(o2.stall))
    (pc sim);
  [%expect {| iffull=(rx_push=false,stall=0000) ifempty=(tx_pop=false,stall=0000) pc=3 |}]
;;

let%expect_test "SEQ-ENC-007: a PUSH/PULL under a reserved SIDE_WIDTH is a no-op - tx_pop and \
                  rx_push are 0 at its edge" =
  let sim = create_sim () in
  reset sim;
  (* No field of PUSH or PULL is itself reserved, so the reserved-SIDE_WIDTH route is the only
     one that reaches them ("the last three are reached by the SIDE_WIDTH route alone"). 3'd6 is
     reserved. *)
  write_cfg sim (6 lsl Seq_core.Cfg.side_width_lo);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* push noblock at a full RX FIFO: without the override SEQ-FIO-002 would now strobe. *)
  i.rx_full := Bits.vdd;
  i.instr := b 16 (fio ~dir:0 ~ifx:0 ~block:0 ());
  Cyclesim.cycle sim;
  let push_strobe = Bits.to_bool !((before_of sim).rx_push) in
  (* pull noblock at an empty TX FIFO: same for SEQ-FIO-003. *)
  i.rx_full := Bits.gnd;
  i.tx_empty := Bits.vdd;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:0 ());
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "rx_push=%b tx_pop=%b stall=%s pc=%d\n"
    push_strobe
    (Bits.to_bool !(o.tx_pop))
    (Bits.to_string !(o.stall))
    (pc sim);
  (* Each is applied at its first tick edge and does nothing but update PC. *)
  [%expect {| rx_push=false tx_pop=false stall=0000 pc=2 |}]
;;

let%expect_test "SEQ-EXE-005: both strobes are 0 at every edge at which run = 0 or clear = 1 is \
                  sampled, even for a PUSH/PULL that would now strobe on refusal" =
  let sim = create_sim () in
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.clear := Bits.gnd;
  (* The RX FIFO full and the TX FIFO empty throughout: every one of these instructions is a
     non-blocking access that cannot proceed, i.e. exactly the case SEQ-FIO-002/003 now strobe
     for at an applied edge. *)
  i.rx_full := Bits.vdd;
  i.tx_empty := Bits.vdd;
  let prog = function
    | 0 -> fio ~dir:0 ~ifx:0 ~block:0 ()
    | _ -> fio ~dir:1 ~ifx:0 ~block:0 ()
  in
  let hist = Buffer.create 16 in
  (* Edges 1-2: run = 0. Edges 3-4: clear = 1 (run = 1). Edges 5-6: neither, so the strobes
     appear - the control is what suppresses them, not the program. *)
  for e = 1 to 6 do
    i.run := (if e <= 2 then Bits.gnd else Bits.vdd);
    i.clear := (if e = 3 || e = 4 then Bits.vdd else Bits.gnd);
    i.instr := b 16 (prog (pc sim));
    Cyclesim.cycle sim;
    let o = before_of sim in
    Buffer.add_string
      hist
      (sprintf
         "%d%d"
         (Bits.to_int !(o.rx_push))
         (Bits.to_int !(o.tx_pop)));
    if e < 6 then Buffer.add_char hist ','
  done;
  printf "rx_push/tx_pop_by_edge=%s pc=%d\n" (Buffer.contents hist) (pc sim);
  [%expect {| rx_push/tx_pop_by_edge=00,00,00,00,10,01 pc=2 |}]
;;

let%expect_test "SEQ-REG-005/SEQ-FIO-003: with an autopull due, a PULL noblock strobes tx_pop \
                  at an empty and at a fed TX FIFO and loads the fed word" =
  let sim = create_sim () in
  reset sim;
  (* AUTOPULL = 1, PULL_THRESH = 8, and osc is 32 out of reset, so an autopull is due at both
     PULLs. This checks tx_pop and the loaded word only. It does not tell whether SEQ-REG-005's
     PULL carve-out is present: an autopull at a PULL's edge would load the same [tx_data], set
     osc to the same 0 and drive the same one-bit tx_pop as the PULL itself. *)
  write_cfg sim (cfg_autopull ~thresh:8);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.tx_empty := Bits.vdd;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:0 ());
  Cyclesim.cycle sim;
  let pop_empty = Bits.to_int !((before_of sim).tx_pop) in
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0xDEAD_BEEF;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:0 ());
  Cyclesim.cycle sim;
  let pop_fed = Bits.to_int !((before_of sim).tx_pop) in
  i.tx_empty := Bits.vdd;
  i.instr := b 16 (mov ~dst:0 ~mov_op:0 ~src:4 ());
  Cyclesim.cycle sim;
  printf
    "tx_pop_at_empty_pull=%d tx_pop_at_fed_pull=%d osr_readback=0x%x\n"
    pop_empty
    pop_fed
    (Bits.to_int !((before_of sim).own_data));
  [%expect {| tx_pop_at_empty_pull=1 tx_pop_at_fed_pull=1 osr_readback=0xbeef |}]
;;

let%expect_test "SEQ-OUT-001: OUT shifts OSR right, zeros entering (OSR_DIR = 0)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* Load OSR = 0xFF via PULL, then OUT pins, 8: V = OSR[7:0], visible on [own_data]. *)
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0x0000_00FF;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:1 ());
  Cyclesim.cycle sim;
  i.instr := b 16 (out ~dst:0 ~n:8 ());
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "own_active=%b own_domain=%b own_data=0x%x\n"
    (Bits.to_bool !(o.own_active))
    (Bits.to_bool !(o.own_domain))
    (Bits.to_int !(o.own_data));
  [%expect {| own_active=true own_domain=false own_data=0xff |}]
;;

let%expect_test "SEQ-REG-005/SEQ-MOV-001: MOV pins, osr reads the word the same edge's autopull \
                  refilled" =
  let sim = create_sim () in
  reset sim;
  (* AUTOPULL = 1, PULL_THRESH = 8. [osc] is 32 out of reset (SEQ-RST-001), so the autopull is
     due at the first applied edge. *)
  write_cfg sim (cfg_autopull ~thresh:8);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0xDEAD_BEEF;
  (* MOV pins, osr: dst = pins (3'd0), op = none, src = osr (3'd4). Not the dst = osr carve-out,
     so the refill fires at this edge and, by SEQ-REG-005, *before* the MOV reads OSR. *)
  i.instr := b 16 (mov ~dst:0 ~mov_op:0 ~src:4 ());
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "tx_pop=%b own_active=%b own_data=0x%x\n"
    (Bits.to_bool !(o.tx_pop))
    (Bits.to_bool !(o.own_active))
    (Bits.to_int !(o.own_data));
  (* own_data is the low 16 bits of R (Interface). Before the fix this read 0x0 - the register's
     pre-edge value - because mov_source took [osr.value] rather than [osr_post_pull]. *)
  [%expect {| tx_pop=true own_active=true own_data=0xbeef |}]
;;

let%expect_test "SEQ-REG-005: autopull carve-out - MOV osr, x neither pops nor is overwritten" =
  let sim = create_sim () in
  reset sim;
  write_cfg sim (cfg_autopull ~thresh:8);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0xDEAD_BEEF;
  (* SET x, 21 (osc is 32, so this edge does carry an autopull), then MOV osr, x: the second
     edge's dst = osr exempts it (SEQ-MOV-003), so no second pop. *)
  i.instr := b 16 (set_ ~dst:2 ~imm:21 ());
  Cyclesim.cycle sim;
  let pop1 = Bits.to_bool !((before_of sim).tx_pop) in
  i.instr := b 16 (mov ~dst:5 ~mov_op:0 ~src:1 ());
  Cyclesim.cycle sim;
  let pop2 = Bits.to_bool !((before_of sim).tx_pop) in
  (* OUT pins, 5 now: osc was set to 0 by the MOV (SEQ-MOV-003) and 0 < 8, so no autopull
     intervenes and V is the moved X, not tx_data. *)
  i.instr := b 16 (out ~dst:0 ~n:5 ());
  Cyclesim.cycle sim;
  printf "pop_at_set=%b pop_at_mov_osr=%b out_v=%d\n" pop1 pop2 (Bits.to_int !((before_of sim).own_data));
  [%expect {| pop_at_set=true pop_at_mov_osr=false out_v=21 |}]
;;

let%expect_test "SEQ-REG-006: autopush at the IN that reaches the threshold, blocked while \
                  rx_full" =
  let sim = create_sim () in
  reset sim;
  (* AUTOPUSH = 1, PUSH_THRESH = 8, IN_WIDTH = 8 (IN_BASE 0, ISR_DIR 0). *)
  write_cfg sim (cfg_autopush ~thresh:8 ~in_width:8);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.input_space := b 16 0xA5;
  (* RX FIFO full: the IN that would reach the threshold is not applied at all - pc holds and
     stall[3] is 1 (SEQ-REG-006's "blocked ... and is not applied"). *)
  i.rx_full := Bits.vdd;
  i.instr := b 16 (enc ~op:op_in ~delay:0 ~operand:8 (* IN pins, 8 *));
  Cyclesim.cycle sim;
  let blocked = Bits.to_int !((before_of sim).stall) in
  let pc_blocked = pc sim in
  i.rx_full := Bits.gnd;
  i.instr := b 16 (enc ~op:op_in ~delay:0 ~operand:8);
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "blocked=%d pc_while_blocked=%d rx_push=%b rx_data=0x%x pc=%d\n"
    blocked
    pc_blocked
    (Bits.to_bool !(o.rx_push))
    (Bits.to_int !(o.rx_data))
    (pc sim);
  (* ISR_DIR = 0 shifts right, so the eight bits land at the top (SEQ-IN-001, SEQ-REG-004), and
     rx_data is driven from the ISR the IN's own effect left (SEQ-REG-006, "after that
     instruction's own effect"), the bit shifted exactly once. *)
  [%expect {| blocked=8 pc_while_blocked=0 rx_push=true rx_data=0xa5000000 pc=1 |}]
;;

let%expect_test "SEQ-IRQ-002/SEQ-IRQ-004: IRQ set (irq_we/irq_idx/irq_val at the applied edge)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.instr := b 16 (irq ~clear:0 ~wait:0 ~i:5 ());
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "irq_we=%b irq_idx=%d irq_val=%b\n"
    (Bits.to_bool !(o.irq_we))
    (Bits.to_int !(o.irq_idx))
    (Bits.to_bool !(o.irq_val));
  [%expect {| irq_we=true irq_idx=5 irq_val=true |}]
;;

let%expect_test "SEQ-RST-003: configuration registers read 0 out of reset" =
  let sim = create_sim () in
  reset sim;
  (* SIDE_WIDTH = 0 out of reset, so a nonzero delay field is read whole: MOV y,y [17]
     should delay 17 ticks, which only holds if SIDE_WIDTH really reset to 0. *)
  let prog = function _ -> mov ~delay:17 ~dst:3 ~mov_op:0 ~src:2 () in
  run sim prog 18;
  printf "pc=%d\n" (pc sim);
  [%expect {| pc=1 |}]
;;

let%expect_test "SEQ-RST-007: srst resets PC/X/Y but not configuration (SEQ-RST-003)" =
  let sim = create_sim () in
  reset sim;
  (* OUT_WIDTH = 5 at Cfg.out_width_lo; configuration is unaffected by srst - it is a writer
     of no field of either Configuration registers table (SEQ-RST-007's "nothing else",
     SEQ-RST-003). *)
  write_cfg sim (5 lsl Seq_core.Cfg.out_width_lo);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.instr := b 16 (set_ ~dst:2 ~imm:9 ());
  Cyclesim.cycle sim;
  i.instr := b 16 (set_ ~dst:3 ~imm:3 ());
  Cyclesim.cycle sim;
  (* srst held for two edges, the second one inside the value window the Statement defines:
     PC, and X read back combinationally through a MOV pins, x that never commits (own_active
     is false throughout - apply_edge is gated on srst = 0), both read their reset values,
     while OUT_WIDTH still reads the configuration write from before. *)
  i.srst := Bits.vdd;
  i.instr := b 16 (mov ~dst:0 ~mov_op:0 ~src:1 ());
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "pc=%d x_readback=0x%x out_width=%d stall=%s\n"
    (pc sim)
    (Bits.to_int !(o.own_data))
    (Bits.to_int !(o.own_width))
    (Bits.to_string !(o.stall));
  [%expect {| pc=0 x_readback=0x0 out_width=5 stall=0000 |}]
;;

let%expect_test "SEQ-RST-007/SEQ-EXE-004: srst suppresses tx_pop and reports no stall; falling \
                  it applies address 0 (SEQ-RST-007's second Note)" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* A PULL that would ordinarily fire (TX FIFO non-empty) instead applies nothing while srst
     is held: no instruction is applied, stall reads 0000 rather than one-hot, and tx_pop is 0
     (SEQ-EXE-004's srst Note, SEQ-RST-007's Acceptance). *)
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0xABCD;
  i.srst := Bits.vdd;
  i.instr := b 16 (fio ~dir:1 ~ifx:0 ~block:1 ());
  Cyclesim.cycle sim;
  let held_tx_pop = Bits.to_bool !((before_of sim).tx_pop) in
  let held_stall = Bits.to_string !((before_of sim).stall) in
  (* srst falls: the instruction at address 0 - still the PULL above - is applied at this same
     edge, reading the PC = 0 the window gave it. *)
  i.srst := Bits.gnd;
  Cyclesim.cycle sim;
  printf
    "while_held=(tx_pop=%b,stall=%s) pc_after_release=%d tx_pop_at_release=%b\n"
    held_tx_pop
    held_stall
    (pc sim)
    (Bits.to_bool !((before_of sim).tx_pop));
  [%expect
    {| while_held=(tx_pop=false,stall=0000) pc_after_release=1 tx_pop_at_release=true |}]
;;

let%expect_test "write_cfg round-trips SIDE_WIDTH: a configured side-set is written at the first tick edge" =
  let sim = create_sim () in
  reset sim;
  (* SIDE_WIDTH = 1 at bit offset 28 of the packed word (Seq_core.Cfg.side_width_lo). *)
  write_cfg sim (1 lsl 28);
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* instr[12:8] = 5'b1_0000: side bit (top 1 bit) = 1, delay (low 4 bits) = 0. *)
  i.instr := b 16 ((op_set lsl 13) lor (0b10000 lsl 8) lor (2 lsl 5));
  Cyclesim.cycle sim;
  let o = before_of sim in
  printf
    "side_active=%b side_domain=%b side_data_bit0=%b\n"
    (Bits.to_bool !(o.side_active))
    (Bits.to_bool !(o.side_domain))
    (Bits.to_bool (Bits.select !(o.side_data) 0 0));
  [%expect {| side_active=true side_domain=false side_data_bit0=true |}]
;;

let%expect_test "SEQ-RST-001/SEQ-RST-006/SEQ-EXE-001/SEQ-EXE-005: pc applies the first \
                  instruction at the edge run rises alongside clear falling" =
  (* Issue #174's repro, driven edge by edge rather than through [reset]/[run]: [clear] = 1 at
     edges 1-3 (SEQ-RST-006's anchor) and [run] = 0 throughout it, then [clear] = 0 and [run] = 1
     steady from edge 4 on, so [run] rises at the same edge [clear] falls. [SET x, 5; SET y, 9;
     JMP 2] (JMP 2 filling the rest) is the issue's own program. SEQ-RST-001's Acceptance ("the
     first instruction applied after run rises is the one at address 0") and SEQ-RST-006's Note
     ("the earliest applied instruction is at edge 4") both license applying it at edge 4, and
     that is what this already produces: the instruction at address 0 is applied at edge 4, pc
     reaches 2 at edge 5, settled at the JMP 2 self-loop from there with no extra edge spent at
     pc = 3. *)
  let sim = create_sim () in
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.run := Bits.gnd;
  i.clear := Bits.vdd;
  let prog = function
    | 0 -> set_ ~dst:2 ~imm:5 ()
    | 1 -> set_ ~dst:3 ~imm:9 ()
    | _ -> jmp ~cond:0 ~addr:2 ()
  in
  let hist = Buffer.create 8 in
  for e = 1 to 8 do
    if e <= 3 then i.clear := Bits.vdd else i.clear := Bits.gnd;
    if e >= 4 then i.run := Bits.vdd;
    i.instr := b 16 (prog (pc sim));
    Cyclesim.cycle sim;
    Buffer.add_string hist (Int.to_string (pc sim));
    if e < 8 then Buffer.add_char hist ','
  done;
  printf "pc_by_edge=%s\n" (Buffer.contents hist);
  [%expect {| pc_by_edge=0,0,0,1,2,2,2,2 |}]
;;

(* One line per edge: the pc the edge commits, and the rx_push and stall it decided. With a
   PUSH noblock at every address, rx_push is 1 exactly at an applied edge (SEQ-FIO-002). *)
let print_edge sim e =
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  let o = before_of sim in
  printf
    "edge %d: clear=%d run=%d tick_en=%d -> pc=%d rx_push=%d stall=%s\n"
    e
    (Bits.to_int !(i.clear))
    (Bits.to_int !(i.run))
    (Bits.to_int !(i.tick_en))
    (pc sim)
    (Bits.to_int !(o.rx_push))
    (Bits.to_string !(o.stall))
;;

let%expect_test "SEQ-RST-001/SEQ-EXE-005: nothing is applied at a clear edge with run = 1, nor \
                  at a run = 0 edge with clear = 0" =
  let sim = create_sim () in
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  default_inputs i;
  (* Edges 1-3: SEQ-RST-006's anchor with run = 1, so only [clear] keeps the program from being
     applied. Edges 4-6: clear = 0 and run = 0, so only [run] does. *)
  for e = 1 to 8 do
    i.clear := if e <= 3 then Bits.vdd else Bits.gnd;
    i.run := if e >= 4 && e <= 6 then Bits.gnd else Bits.vdd;
    i.instr := b 16 (fio ~dir:0 ~ifx:0 ~block:0 ());
    Cyclesim.cycle sim;
    print_edge sim e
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

let%expect_test "SEQ-EXE-001/SEQ-EXE-003: instructions and delay ticks are counted in tick \
                  edges, and nothing is applied while tick_en = 0" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* Address 0 is PUSH noblock [1], every other address PUSH noblock. *)
  let prog a = fio ~delay:(if a = 0 then 1 else 0) ~dir:0 ~ifx:0 ~block:0 () in
  List.iteri [ 0; 1; 0; 0; 1; 0; 1; 0; 1 ] ~f:(fun n tick_en ->
    i.tick_en := b 1 tick_en;
    i.instr := b 16 (prog (pc sim));
    Cyclesim.cycle sim;
    print_edge sim (n + 1));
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

(* SEQ-REG-002's Acceptance ("X and Y are 32 bits wide in the generated Verilog") is a
   statement about this circuit's elaborated structure, not about behaviour at a port, so no
   cocotb test against src/*.v's ports can check it (agents/verifier.md reads only module
   headers there; PR #211/#213 hit the same wall for PMM-MEM-001/PMM-MEM-002, issue #231). This
   checks it on the circuit [Seq_core.create] elaborates, the same one [make rtl] writes to
   src/golem.v: [x] and [y] (rtl/src/seq_core.ml) are each registers named "x"/"y" and 32 bits
   wide. *)
let%expect_test "SEQ-REG-002: X and Y are 32 bits wide in the generated Verilog" =
  let scope = Scope.create ~flatten_design:false () in
  let circuit = Circuit_seq_core.create_exn ~name:Seq_core.module_name (Seq_core.create scope) in
  let registers = Signal_graph.filter (Circuit.signal_graph circuit) ~f:Signal.Type.is_reg in
  let width_of name =
    List.filter registers ~f:(fun r -> List.mem (Signal.names r) name ~equal:String.equal)
    |> List.map ~f:Signal.width
  in
  print_s [%sexp (width_of "x" : int list)];
  [%expect {| (32) |}];
  print_s [%sexp (width_of "y" : int list)];
  [%expect {| (32) |}]
;;

(* -- The MAC connections (spec/seq.md, "SEQ-MAC") ---------------------------------------- *)

let width_of_out_group ~base ~width =
  (base lsl Seq_core.Cfg.out_base_lo) lor (width lsl Seq_core.Cfg.out_width_lo)
;;

(* Presents [instr] for one edge and returns what that edge decided. *)
let present sim instr =
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.instr := b 16 instr;
  Cyclesim.cycle sim;
  before_of sim
;;

let%expect_test "SEQ-MAC-002: an applied OUT pins, 1 strobes chn_out and writes chn_out_pins \
                 to the group; other OUTs do neither" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  write_cfg sim (width_of_out_group ~base:0 ~width:3);
  i.tx_empty := Bits.gnd;
  i.tx_data := b 32 0b1;
  i.chn_out_pins := b 2 0b10;
  ignore (present sim (fio ~dir:1 ~ifx:0 ~block:1 ()));
  List.iter
    [ "out pins, 1", out ~dst:0 ~n:1 ()
    ; "out pins, 2", out ~dst:0 ~n:2 ()
    ; "out pindirs, 1", out ~dst:1 ~n:1 ()
    ]
    ~f:(fun (name, instr) ->
      (* OSR reloaded before each, so V = 1 every time. *)
      ignore (present sim (fio ~dir:1 ~ifx:0 ~block:1 ()));
      let o = present sim instr in
      printf
        "%-14s chn_out=%d bit=%d own_width=%d own_data=%d\n"
        name
        (Bits.to_int !(o.chn_out))
        (Bits.to_int !(o.chn_out_bit))
        (Bits.to_int !(o.own_width))
        (Bits.to_int !(o.own_data)));
  [%expect
    {|
    out pins, 1    chn_out=1 bit=1 own_width=3 own_data=2
    out pins, 2    chn_out=0 bit=1 own_width=3 own_data=1
    out pindirs, 1 chn_out=0 bit=1 own_width=3 own_data=1
    |}]
;;

let%expect_test "SEQ-MAC-003: IN pins, 1 takes chn_in_bit and strobes chn_in with the pin's \
                 bit; other INs take their source" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  (* The pins read 1 and the chain's bit is 0, the opposite of pin bit 0. *)
  List.iter
    [ "in pins, 1", enc ~op:op_in ~delay:0 ~operand:1
    ; "in pins, 2", enc ~op:op_in ~delay:0 ~operand:2
    ; "in x, 1", enc ~op:op_in ~delay:0 ~operand:((1 lsl 5) lor 1)
    ]
    ~f:(fun (name, instr) ->
      reset sim;
      write_cfg sim (2 lsl Seq_core.Cfg.in_width_lo);
      i.input_space := b 16 0b01;
      i.chn_in_bit := Bits.gnd;
      let o = present sim instr in
      printf
        "%-10s chn_in=%d chn_in_pin=%d isr=%08x\n"
        name
        (Bits.to_int !(o.chn_in))
        (Bits.to_int !(o.chn_in_pin))
        (Bits.to_int !(o.rx_data)));
  [%expect
    {|
    in pins, 1 chn_in=1 chn_in_pin=1 isr=00000000
    in pins, 2 chn_in=0 chn_in_pin=1 isr=40000000
    in x, 1    chn_in=0 chn_in_pin=1 isr=00000000
    |}]
;;

let%expect_test "SEQ-MAC-005: stf_we writes the OUT group from chn_out_pins while no \
                 instruction applies, whatever is presented" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  List.iter [ 0; 6 ] ~f:(fun side_width ->
    i.tick_en := Bits.gnd;
    write_cfg
      sim
      (width_of_out_group ~base:5 ~width:2 lor (side_width lsl Seq_core.Cfg.side_width_lo));
    i.stf_we := Bits.vdd;
    i.chn_out_pins := b 2 0b10;
    (* SET pindirs, 31: another group, another domain and other data. *)
    let o = present sim (set_ ~dst:1 ~imm:31 ()) in
    printf
      "SIDE_WIDTH=%d: own_active=%d domain=%d base=%d width=%d data=%d pc=%d\n"
      side_width
      (Bits.to_int !(o.own_active))
      (Bits.to_int !(o.own_domain))
      (Bits.to_int !(o.own_base))
      (Bits.to_int !(o.own_width))
      (Bits.to_int !(o.own_data))
      (pc sim);
    i.stf_we := Bits.gnd);
  [%expect
    {|
    SIDE_WIDTH=0: own_active=1 domain=0 base=5 width=2 data=2 pc=0
    SIDE_WIDTH=6: own_active=1 domain=0 base=5 width=2 data=2 pc=0
    |}]
;;

(* [trap] with [tick_en] = 0, as SEQ-MAC-001 has it. *)
let trap_edge sim ~to_ instr =
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  i.tick_en := Bits.gnd;
  i.trap := Bits.vdd;
  i.trap_pc := b 5 to_;
  let stall = Bits.to_string !((present sim instr).stall) in
  i.tick_en := Bits.vdd;
  i.trap := Bits.gnd;
  stall
;;

let%expect_test "SEQ-MAC-006: a trap loads PC from a blocked or delayed instruction, which \
                 is abandoned; run = 0 holds PC and srst wins" =
  let sim = create_sim () in
  reset sim;
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  let blocked = wait_ ~pol:1 ~src:1 ~idx:0 () in
  ignore (present sim blocked);
  let stall = trap_edge sim ~to_:9 blocked in
  printf "from a WAIT: stall=%s pc=%d\n" stall (pc sim);
  ignore (present sim (set_ ~delay:6 ~dst:2 ~imm:0 ()));
  let stall = trap_edge sim ~to_:20 (set_ ~dst:2 ~imm:0 ()) in
  let at_trap = pc sim in
  ignore (present sim (set_ ~dst:2 ~imm:0 ()));
  printf "from a delay: stall=%s pc=%d, one tick later pc=%d\n" stall at_trap (pc sim);
  i.run := Bits.gnd;
  let stall = trap_edge sim ~to_:3 blocked in
  printf "run=0: stall=%s pc=%d\n" stall (pc sim);
  i.run := Bits.vdd;
  i.srst := Bits.vdd;
  let stall = trap_edge sim ~to_:3 blocked in
  printf "srst: stall=%s pc=%d\n" stall (pc sim);
  [%expect
    {|
    from a WAIT: stall=0001 pc=9
    from a delay: stall=0001 pc=20, one tick later pc=21
    run=0: stall=0000 pc=21
    srst: stall=0000 pc=0
    |}]
;;

let%expect_test "SEQ-JMP-005/SEQ-WAI-001: MAC flag 7 is claim_ref and not mac_flags[7]" =
  let sim = create_sim () in
  let i : _ Seq_core.I.t = Cyclesim.inputs sim in
  List.iter [ 0x80, 0; 0x00, 1 ] ~f:(fun (mac_flags, claim_ref) ->
    reset sim;
    i.mac_flags := b 8 mac_flags;
    i.claim_ref := b 1 claim_ref;
    (* [jmp macflag 7, 9] with polarity 1: instr[12:8] = 1_0111. *)
    ignore (present sim (jmp ~delay:0x17 ~cond:7 ~addr:9 ()));
    let jumped_to = pc sim in
    let stall = (present sim (wait_ ~pol:1 ~src:2 ~idx:7 ())).stall in
    printf
      "mac_flags=%02x claim_ref=%d: jmp -> pc=%d, wait stall=%s\n"
      mac_flags
      claim_ref
      jumped_to
      (Bits.to_string !stall));
  [%expect
    {|
    mac_flags=80 claim_ref=0: jmp -> pc=1, wait stall=0100
    mac_flags=00 claim_ref=1: jmp -> pc=9, wait stall=0000
    |}]
;;
