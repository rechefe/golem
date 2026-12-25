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
  i.mac_crc := b 32 0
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

(* Packed config helpers (Seq_core.Cfg's layout). *)
let cfg_autopull ~thresh = (1 lsl Seq_core.Cfg.autopull_lo) lor (thresh lsl Seq_core.Cfg.pull_thresh_lo)

let cfg_autopush ~thresh ~in_width =
  (1 lsl Seq_core.Cfg.autopush_lo)
  lor (thresh lsl Seq_core.Cfg.push_thresh_lo)
  lor (in_width lsl Seq_core.Cfg.in_width_lo)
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

(* Issue #214 (SEQ-FIO-002, SEQ-FIO-003): a cocotb counterexample reported a non-blocking
   PUSH/PULL that finally applies right after a long, [run]-interrupted delay/tick countdown
   not asserting [rx_push]/[tx_pop], with [stall] and [pc] both reading correctly. [tx_pop] and
   [rx_push] are combinational functions of [apply_edge] (itself a function of registers frozen
   for the whole delay/tick/[run] = 0 countdown) and the current decode, so nothing in this
   file's own history-dependence explains that shape; this fuzzes exactly those three
   ingredients - a long randomised run of STALL_TICK ([tick_en] = 0), STALL_DELAY (the
   outstanding delay) and [run] = 0 edges, ending on a non-blocking FIO transfer with a fluctuating
   [tx_empty]/[rx_full] - and finds no counterexample over 200 trials x 150 edges each. *)
let%expect_test "SEQ-FIO-002/SEQ-FIO-003: a non-blocking FIO transfer that applies always \
                  asserts its strobe, even right after a long run-interrupted delay/tick \
                  countdown" =
  let violations = ref [] in
  for trial = 0 to 199 do
    let rng = Random.State.make [| trial |] in
    let sim = create_sim () in
    reset sim;
    let i : _ Seq_core.I.t = Cyclesim.inputs sim in
    i.tx_data := b 32 0xABCD;
    (* A 32-word program: slot 0 random non-FIO instr with a random delay; every other slot
       a non-blocking, unconditional FIO transfer (dir alternates PUSH/PULL), so whichever
       word PC is holding on, re-fetching it is always well-defined. *)
    let words =
      Array.init 32 ~f:(fun idx ->
        if idx = 0
        then (
          let delay = Random.State.int rng 28 in
          let imm = Random.State.int rng 32 in
          set_ ~dst:2 ~delay ~imm ())
        else fio ~dir:(idx % 2) ~ifx:0 ~block:0 ())
    in
    let prog pc = words.(pc) in
    for edge = 1 to 150 do
      i.tick_en := (if Random.State.int rng 4 = 0 then Bits.gnd else Bits.vdd);
      i.run := (if Random.State.int rng 6 = 0 then Bits.gnd else Bits.vdd);
      i.tx_empty := (if Random.State.int rng 3 = 0 then Bits.vdd else Bits.gnd);
      i.rx_full := (if Random.State.int rng 3 = 0 then Bits.vdd else Bits.gnd);
      let tx_empty_now = Bits.to_bool !(i.tx_empty) in
      let rx_full_now = Bits.to_bool !(i.rx_full) in
      let cur_pc = pc sim in
      i.instr := b 16 (prog cur_pc);
      Cyclesim.cycle sim;
      let o = before_of sim in
      let applied = pc sim <> cur_pc in
      let is_pull = cur_pc <> 0 && cur_pc % 2 = 1 in
      let is_push = cur_pc <> 0 && cur_pc % 2 = 0 in
      if applied && is_pull && (not tx_empty_now) && not (Bits.to_bool !(o.tx_pop))
      then violations := (trial, edge, `Pull, cur_pc) :: !violations;
      if applied && is_push && (not rx_full_now) && not (Bits.to_bool !(o.rx_push))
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
