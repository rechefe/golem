(* Designer's unit tests for program memory (spec/pmm.md, the PMM-* requirements, issue #190).
   Not exhaustive; see test_seq_core.ml's header for what that means here.

   PMM-RST-002's anchor - "every word an instruction reads holds a value the harness put there"
   - is established in every test below by writing the words a test goes on to read before it
   reads them (Cyclesim's own all-zero register reset for every other word read, which is the
   initialising-the-whole-memory route the Acceptance also allows). *)

open! Core
open! Hardcaml
module Pmm = Golem.Pmm
module Sim = Cyclesim.With_interface (Pmm.I) (Pmm.O)
module Circuit_pmm = Circuit.With_interface (Pmm.I) (Pmm.O)

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  Sim.create ~config:Cyclesim.Config.trace_all (Pmm.create scope)
;;

let b n = Bits.of_int ~width:n

let default_inputs (i : _ Pmm.I.t) =
  i.clear := Bits.gnd;
  i.pc_s0 := b 5 0;
  i.pc_s1 := b 5 0;
  i.pc_s2 := b 5 0;
  i.pc_s3 := b 5 0;
  i.pmem_waddr := b 8 0;
  i.pmem_wdata := b 16 0;
  i.pmem_we := Bits.gnd
;;

(* [waddr s w] is HST-PGM-001's packing, {sequencer[2:0], word[4:0]}. *)
let waddr s w = (s lsl 5) lor w

(* A single write edge: [pmem_waddr]/[pmem_wdata] carry during the cycle before, [pmem_we] = 1
   at the edge this call's [Cyclesim.cycle] advances past (PMM-LD-001's Definitions). *)
let write sim ~s ~w ~data =
  let i : _ Pmm.I.t = Cyclesim.inputs sim in
  i.pmem_waddr := b 8 (waddr s w);
  i.pmem_wdata := b 16 data;
  i.pmem_we := Bits.vdd;
  Cyclesim.cycle sim;
  i.pmem_we := Bits.gnd
;;

let pc_field (i : _ Pmm.I.t) s =
  match s with
  | 0 -> i.pc_s0
  | 1 -> i.pc_s1
  | 2 -> i.pc_s2
  | 3 -> i.pc_s3
  | _ -> assert false
;;

let instr_field (o : _ Pmm.O.t) s =
  match s with
  | 0 -> o.instr_s0
  | 1 -> o.instr_s1
  | 2 -> o.instr_s2
  | 3 -> o.instr_s3
  | _ -> assert false
;;

(* Sets sequencer [s]'s [pc] to [w], steps one cycle (holding every other input, in particular
   [pmem_we] = 0) and reads [instr] back after it (PMM-MEM-002: combinational, so this is just
   the read, not a second write edge). *)
let read sim ~s ~w =
  let i : _ Pmm.I.t = Cyclesim.inputs sim in
  pc_field i s := b 5 w;
  Cyclesim.cycle sim;
  let o : _ Pmm.O.t = Cyclesim.outputs ~clock_edge:Side.After sim in
  Bits.to_int !(instr_field o s)
;;

let%expect_test "PMM-MEM-001/PMM-MEM-002: four independent memories, each read combinationally \
                 at its own pc" =
  let sim = create_sim () in
  default_inputs (Cyclesim.inputs sim);
  (* A distinct program per sequencer, two words each. *)
  write sim ~s:0 ~w:0 ~data:0x1111;
  write sim ~s:0 ~w:5 ~data:0x2222;
  write sim ~s:1 ~w:0 ~data:0x3333;
  write sim ~s:1 ~w:5 ~data:0x4444;
  write sim ~s:2 ~w:0 ~data:0x5555;
  write sim ~s:2 ~w:5 ~data:0x6666;
  write sim ~s:3 ~w:0 ~data:0x7777;
  write sim ~s:3 ~w:5 ~data:0x8888;
  printf
    "s0[0]=%04x s0[5]=%04x s1[0]=%04x s1[5]=%04x s2[0]=%04x s2[5]=%04x s3[0]=%04x s3[5]=%04x\n"
    (read sim ~s:0 ~w:0)
    (read sim ~s:0 ~w:5)
    (read sim ~s:1 ~w:0)
    (read sim ~s:1 ~w:5)
    (read sim ~s:2 ~w:0)
    (read sim ~s:2 ~w:5)
    (read sim ~s:3 ~w:0)
    (read sim ~s:3 ~w:5);
  [%expect
    {| s0[0]=1111 s0[5]=2222 s1[0]=3333 s1[5]=4444 s2[0]=5555 s2[5]=6666 s3[0]=7777 s3[5]=8888 |}];
  (* A full 32-word load of sequencer 1 changes no word of sequencers 0, 2 and 3. *)
  for w = 0 to 31 do
    write sim ~s:1 ~w ~data:0xbeef
  done;
  printf
    "after reload: s0[0]=%04x s0[5]=%04x s2[0]=%04x s2[5]=%04x s3[0]=%04x s3[5]=%04x\n"
    (read sim ~s:0 ~w:0)
    (read sim ~s:0 ~w:5)
    (read sim ~s:2 ~w:0)
    (read sim ~s:2 ~w:5)
    (read sim ~s:3 ~w:0)
    (read sim ~s:3 ~w:5);
  [%expect
    {| after reload: s0[0]=1111 s0[5]=2222 s2[0]=5555 s2[5]=6666 s3[0]=7777 s3[5]=8888 |}]
;;

let%expect_test "PMM-LD-001: a write edge writes exactly one word" =
  let sim = create_sim () in
  default_inputs (Cyclesim.inputs sim);
  (* Baseline: word 4, 5 and 6 of every sequencer start at the reset-contents 0. *)
  write sim ~s:1 ~w:5 ~data:0x1234;
  write sim ~s:2 ~w:5 ~data:0x5678;
  write sim ~s:3 ~w:5 ~data:0x9abc;
  write sim ~s:0 ~w:5 ~data:0xa53c;
  (* The Acceptance's own example. *)
  printf
    "s0[4]=%04x s0[5]=%04x s0[6]=%04x s1[5]=%04x s2[5]=%04x s3[5]=%04x\n"
    (read sim ~s:0 ~w:4)
    (read sim ~s:0 ~w:5)
    (read sim ~s:0 ~w:6)
    (read sim ~s:1 ~w:5)
    (read sim ~s:2 ~w:5)
    (read sim ~s:3 ~w:5);
  [%expect {| s0[4]=0000 s0[5]=a53c s0[6]=0000 s1[5]=1234 s2[5]=5678 s3[5]=9abc |}];
  (* It holds at every edge after that until the next write edge whose word it is. *)
  for _ = 1 to 5 do
    ignore (read sim ~s:0 ~w:5 : int)
  done;
  printf "s0[5] after five idle edges=%04x\n" (read sim ~s:0 ~w:5);
  [%expect {| s0[5] after five idle edges=a53c |}]
;;

let%expect_test "PMM-LD-002: a write to a sequencer index at or above N reaches no memory" =
  let sim = create_sim () in
  default_inputs (Cyclesim.inputs sim);
  write sim ~s:0 ~w:5 ~data:0x1111;
  write sim ~s:1 ~w:5 ~data:0x2222;
  write sim ~s:2 ~w:5 ~data:0x3333;
  write sim ~s:3 ~w:5 ~data:0x4444;
  (* waddr = 8'h85: sequencer index 4 (at or above N = 4), word 5. *)
  write sim ~s:4 ~w:5 ~data:0xdead;
  printf
    "s0[5]=%04x s1[5]=%04x s2[5]=%04x s3[5]=%04x\n"
    (read sim ~s:0 ~w:5)
    (read sim ~s:1 ~w:5)
    (read sim ~s:2 ~w:5)
    (read sim ~s:3 ~w:5);
  [%expect {| s0[5]=1111 s1[5]=2222 s2[5]=3333 s3[5]=4444 |}]
;;

let%expect_test "PMM-LD-003: a rewrite under a running sequencer takes effect immediately, at \
                 the write edge and not before" =
  let sim = create_sim () in
  default_inputs (Cyclesim.inputs sim);
  write sim ~s:0 ~w:1 ~data:0x0001;
  (* Holding pc = 1 across the rewrite: the old word reads up to and including the write edge,
     the new word from the edge right after it, with no edge at which neither has been read
     (PMM-MEM-002 composed with PMM-LD-001, as PMM-LD-003's Statement spells out). *)
  let before = read sim ~s:0 ~w:1 in
  write sim ~s:0 ~w:1 ~data:0x0002;
  let after = read sim ~s:0 ~w:1 in
  printf "before=%04x after=%04x\n" before after;
  [%expect {| before=0001 after=0002 |}]
;;

(* PMM-MEM-001 and PMM-MEM-002's Acceptance clauses are about the generated Verilog's own
   structure, not its behaviour at the ports -- a 2048-bit storage count and the absence of a
   flip-flop on the read path are both facts about what [golem_pmm] elaborates to, and
   agents/verifier.md reads only module headers in src/*.v, never registers behind them (issue
   #211). The two tests below check those facts on the circuit this file's own [Pmm.create]
   elaborates, the same one [make rtl] writes to src/golem.v.

   [registers_feeding signal] walks [signal]'s fan-in backward, collecting every register it
   meets and *not* recursing past one once found. A register on the returned list is therefore
   separated from [signal] by combinational logic only, and nothing on the walk to it -- the
   mux and select nodes of [Pmm.instr_for] -- is itself a register: exactly the condition
   PMM-MEM-002 states as "no flip-flop sits on any path ... to instr", applied with [signal]
   itself as the output port and the returned registers standing in for "an instruction-memory
   flip-flop's output". *)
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

let%expect_test "PMM-MEM-001: 2048 bits of instruction storage and no more, one 16-bit read \
                 path per sequencer, one write path in all" =
  let scope = Scope.create ~flatten_design:false () in
  let circuit = Circuit_pmm.create_exn ~name:Pmm.module_name (Pmm.create scope) in
  (* The storage count: every register the circuit's outputs depend on, counted once each. *)
  let registers = Signal_graph.filter (Circuit.signal_graph circuit) ~f:Signal.Type.is_reg in
  let widths = List.map registers ~f:Signal.width in
  print_s
    [%message
      "storage"
        ~register_count:(List.length registers : int)
        ~total_bits:(List.sum (module Int) widths ~f:Fn.id : int)
        ~every_register_is_16_bits:(List.for_all widths ~f:(fun w -> w = 16) : bool)];
  [%expect
    {|
    (storage (register_count 128) (total_bits 2048)
     (every_register_is_16_bits true))
    |}];
  (* One 16-bit read path per sequencer: exactly the four [instr_sN] output ports, 16 bits
     each. *)
  Circuit.outputs circuit
  |> List.map ~f:(fun o -> List.hd_exn (Signal.names o), Signal.width o)
  |> List.sort ~compare:[%compare: string * int]
  |> [%sexp_of: (string * int) list]
  |> print_s;
  [%expect
    {|
    ((instr_s0 16) (instr_s1 16) (instr_s2 16) (instr_s3 16))
    |}];
  (* One write path in all: a single occurrence each of [pmem_waddr]/[pmem_wdata]/[pmem_we],
     not duplicated per sequencer the way the read ports are. *)
  Circuit.inputs circuit
  |> List.filter_map ~f:(fun i ->
    let name = List.hd_exn (Signal.names i) in
    if String.is_prefix name ~prefix:"pmem_" then Some (name, Signal.width i) else None)
  |> List.sort ~compare:[%compare: string * int]
  |> [%sexp_of: (string * int) list]
  |> print_s;
  [%expect {| ((pmem_waddr 8) (pmem_wdata 16) (pmem_we 1)) |}]
;;

let%expect_test "PMM-MEM-002: no flip-flop sits on any path from pc, or from a memory \
                 register's output, to instr" =
  let scope = Scope.create ~flatten_design:false () in
  let circuit = Circuit_pmm.create_exn ~name:Pmm.module_name (Pmm.create scope) in
  Circuit.outputs circuit
  |> List.map ~f:(fun port ->
    let name = List.hd_exn (Signal.names port) in
    let feeding = registers_feeding port in
    ( name
    , (if Signal.Type.is_reg port then "flip-flop" else "combinational")
    , List.length feeding
    , List.for_all feeding ~f:(fun r -> Signal.width r = 16) ))
  |> List.sort ~compare:[%compare: string * string * int * bool]
  |> List.iter ~f:(fun (name, driven_by, registers_behind_it, all_16_bits) ->
    print_s
      [%message
        name
          driven_by
          ~registers_behind_it:(registers_behind_it : int)
          ~all_16_bits:(all_16_bits : bool)]);
  [%expect
    {|
    (instr_s0 combinational (registers_behind_it 32) (all_16_bits true))
    (instr_s1 combinational (registers_behind_it 32) (all_16_bits true))
    (instr_s2 combinational (registers_behind_it 32) (all_16_bits true))
    (instr_s3 combinational (registers_behind_it 32) (all_16_bits true))
    |}]
;;

let%expect_test "PMM-RST-001: clear writes no word" =
  let sim = create_sim () in
  default_inputs (Cyclesim.inputs sim);
  write sim ~s:0 ~w:0 ~data:0x1111;
  write sim ~s:1 ~w:17 ~data:0x2222;
  write sim ~s:2 ~w:31 ~data:0x3333;
  write sim ~s:3 ~w:9 ~data:0x4444;
  let i : _ Pmm.I.t = Cyclesim.inputs sim in
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd;
  printf
    "s0[0]=%04x s1[17]=%04x s2[31]=%04x s3[9]=%04x\n"
    (read sim ~s:0 ~w:0)
    (read sim ~s:1 ~w:17)
    (read sim ~s:2 ~w:31)
    (read sim ~s:3 ~w:9);
  [%expect {| s0[0]=1111 s1[17]=2222 s2[31]=3333 s3[9]=4444 |}]
;;
