(* Designer's unit tests for the data path (spec/fif.md, the FIF-* requirements, issue #202).

   FIF-RST-003: every trace below starts with [clear] sampled, in [reset]. Outputs are read with
   [~clock_edge:Before], which is spec/fif.md's *value at edge e*: what the ports carried during
   the cycle the [Cyclesim.cycle] call just sampled. *)

open! Core
open! Hardcaml
module Fif = Golem.Fif
module Seq_array = Golem.Seq_array
module Hst = Golem.Hst
module Pmm = Golem.Pmm
module Sim = Cyclesim.With_interface (Fif.I) (Fif.O)

let b n v = Bits.of_int ~width:n v

(* The four per-sequencer copies of each port, as arrays. *)
type ports =
  { i : Bits.t ref Fif.I.t
  ; o : Bits.t ref Fif.O.t
  ; run : Bits.t ref array
  ; stall : Bits.t ref array
  ; tx_pop : Bits.t ref array
  ; rx_data : Bits.t ref array
  ; rx_push : Bits.t ref array
  ; err_clr : Bits.t ref array
  ; push : Bits.t ref array
  ; pop : Bits.t ref array
  ; tx_data : Bits.t ref array
  ; tx_empty : Bits.t ref array
  ; rx_full : Bits.t ref array
  ; parked : Bits.t ref array
  ; stalled : Bits.t ref array
  ; stall_cause : Bits.t ref array
  ; tx_level : Bits.t ref array
  ; rx_level : Bits.t ref array
  ; err : Bits.t ref array
  ; rx_head : Bits.t ref array
  }

let create ?depth () =
  let scope = Scope.create ~flatten_design:true () in
  let sim = Sim.create ~config:Cyclesim.Config.trace_all (Fif.create ?depth scope) in
  let i : _ Fif.I.t = Cyclesim.inputs sim in
  let o : _ Fif.O.t = Cyclesim.outputs ~clock_edge:Side.Before sim in
  let p =
    { i
    ; o
    ; run = [| i.run_s0; i.run_s1; i.run_s2; i.run_s3 |]
    ; stall = [| i.stall_s0; i.stall_s1; i.stall_s2; i.stall_s3 |]
    ; tx_pop = [| i.tx_pop_s0; i.tx_pop_s1; i.tx_pop_s2; i.tx_pop_s3 |]
    ; rx_data = [| i.rx_data_s0; i.rx_data_s1; i.rx_data_s2; i.rx_data_s3 |]
    ; rx_push = [| i.rx_push_s0; i.rx_push_s1; i.rx_push_s2; i.rx_push_s3 |]
    ; err_clr =
        [| i.fifo_err_clr_s0; i.fifo_err_clr_s1; i.fifo_err_clr_s2; i.fifo_err_clr_s3 |]
    ; push = [| i.host_tx_push_s0; i.host_tx_push_s1; i.host_tx_push_s2; i.host_tx_push_s3 |]
    ; pop = [| i.host_rx_pop_s0; i.host_rx_pop_s1; i.host_rx_pop_s2; i.host_rx_pop_s3 |]
    ; tx_data = [| o.tx_data_s0; o.tx_data_s1; o.tx_data_s2; o.tx_data_s3 |]
    ; tx_empty = [| o.tx_empty_s0; o.tx_empty_s1; o.tx_empty_s2; o.tx_empty_s3 |]
    ; rx_full = [| o.rx_full_s0; o.rx_full_s1; o.rx_full_s2; o.rx_full_s3 |]
    ; parked = [| o.parked_s0; o.parked_s1; o.parked_s2; o.parked_s3 |]
    ; stalled = [| o.stalled_s0; o.stalled_s1; o.stalled_s2; o.stalled_s3 |]
    ; stall_cause =
        [| o.stall_cause_s0; o.stall_cause_s1; o.stall_cause_s2; o.stall_cause_s3 |]
    ; tx_level = [| o.tx_level_s0; o.tx_level_s1; o.tx_level_s2; o.tx_level_s3 |]
    ; rx_level = [| o.rx_level_s0; o.rx_level_s1; o.rx_level_s2; o.rx_level_s3 |]
    ; err = [| o.fifo_err_s0; o.fifo_err_s1; o.fifo_err_s2; o.fifo_err_s3 |]
    ; rx_head =
        [| o.host_rx_data_s0; o.host_rx_data_s1; o.host_rx_data_s2; o.host_rx_data_s3 |]
    }
  in
  sim, p
;;

(* FIF-RST-003's anchor. *)
let reset (sim, p) =
  p.i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  p.i.clear := Bits.gnd
;;

(* One edge with the given strobes sampled; every strobe is dropped again afterwards. *)
let edge ?(push = false) ?(pop = false) ?(rx_push = false) ?(tx_pop = false) ?(clr = 0)
  ?(clear = false) ?(data = 0) (sim, p) ~s
  =
  let bit v = if v then Bits.vdd else Bits.gnd in
  p.push.(s) := bit push;
  p.pop.(s) := bit pop;
  p.rx_push.(s) := bit rx_push;
  p.tx_pop.(s) := bit tx_pop;
  p.err_clr.(s) := b 4 clr;
  p.i.clear := bit clear;
  p.i.host_tx_data := b 32 data;
  p.rx_data.(s) := b 32 data;
  Cyclesim.cycle sim;
  p.push.(s) := Bits.gnd;
  p.pop.(s) := Bits.gnd;
  p.rx_push.(s) := Bits.gnd;
  p.tx_pop.(s) := Bits.gnd;
  p.err_clr.(s) := b 4 0;
  p.i.clear := Bits.gnd
;;

let v r = Bits.to_int !r

let%expect_test "FIF-TXQ-002/003, FIF-RXQ-002/003, FIF-STA-004/005: a strobe sampled at edge e \
                 is seen at edge e+1"
  =
  let ((_, p) as t) = create () in
  reset t;
  let row name =
    printf
      "%-12s | tx_empty=%d tx_data=%08x tx_level=%d | rx_full=%d rx_head=%08x rx_level=%d\n"
      name
      (v p.tx_empty.(2))
      (v p.tx_data.(2))
      (v p.tx_level.(2))
      (v p.rx_full.(2))
      (v p.rx_head.(2))
      (v p.rx_level.(2))
  in
  edge t ~s:2 ~push:true ~data:0x12345678;
  row "tx push (e)";
  edge t ~s:2;
  row "e+1";
  edge t ~s:2 ~tx_pop:true;
  row "tx pop (f)";
  edge t ~s:2;
  row "f+1";
  List.iter [ 1; 2; 3; 4 ] ~f:(fun k ->
    edge t ~s:2 ~rx_push:true ~data:(0xa0 + k);
    row (sprintf "rx push %d" k));
  edge t ~s:2;
  row "full";
  edge t ~s:2 ~pop:true;
  row "rx pop (g)";
  edge t ~s:2;
  row "g+1";
  [%expect
    {|
    tx push (e)  | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=00000000 rx_level=0
    e+1          | tx_empty=0 tx_data=12345678 tx_level=1 | rx_full=0 rx_head=00000000 rx_level=0
    tx pop (f)   | tx_empty=0 tx_data=12345678 tx_level=1 | rx_full=0 rx_head=00000000 rx_level=0
    f+1          | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=00000000 rx_level=0
    rx push 1    | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=00000000 rx_level=0
    rx push 2    | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=000000a1 rx_level=1
    rx push 3    | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=000000a1 rx_level=2
    rx push 4    | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=000000a1 rx_level=3
    full         | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=1 rx_head=000000a1 rx_level=4
    rx pop (g)   | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=1 rx_head=000000a1 rx_level=4
    g+1          | tx_empty=1 tx_data=00000000 tx_level=0 | rx_full=0 rx_head=000000a2 rx_level=3
    |}]
;;

let%expect_test "FIF-TXQ-001, FIF-RXQ-001, FIF-ERR-001..004: every strobe pair at levels 0, 1, \
                 DEPTH-1, DEPTH"
  =
  let t = create () in
  let _, p = t in
  List.iter [ "tx"; "rx" ] ~f:(fun dir ->
    List.iter [ 0; 1; 3; 4 ] ~f:(fun level ->
      List.iter [ false, false; true, false; false, true; true, true ] ~f:(fun (w, r) ->
        reset t;
        let tx = String.equal dir "tx" in
        let access ~w ~r ~data =
          if tx
          then edge t ~s:0 ~push:w ~tx_pop:r ~data
          else edge t ~s:0 ~rx_push:w ~pop:r ~data
        in
        for k = 1 to level do
          access ~w:true ~r:false ~data:k
        done;
        access ~w ~r ~data:99;
        access ~w:false ~r:false ~data:0;
        let new_level = v (if tx then p.tx_level.(0) else p.rx_level.(0)) in
        let err = v p.err.(0) in
        printf "%s level=%d write=%b read=%b -> " dir level w r;
        printf "level=%d err=%x words=" new_level err;
        (* Oldest first. *)
        for _ = 1 to new_level do
          access ~w:false ~r:true ~data:0;
          printf "%d " (v (if tx then p.tx_data.(0) else p.rx_head.(0)))
        done;
        printf "\n")));
  [%expect
    {|
    tx level=0 write=false read=false -> level=0 err=0 words=
    tx level=0 write=true read=false -> level=1 err=0 words=99
    tx level=0 write=false read=true -> level=0 err=2 words=
    tx level=0 write=true read=true -> level=1 err=2 words=99
    tx level=1 write=false read=false -> level=1 err=0 words=1
    tx level=1 write=true read=false -> level=2 err=0 words=1 99
    tx level=1 write=false read=true -> level=0 err=0 words=
    tx level=1 write=true read=true -> level=1 err=0 words=99
    tx level=3 write=false read=false -> level=3 err=0 words=1 2 3
    tx level=3 write=true read=false -> level=4 err=0 words=1 2 3 99
    tx level=3 write=false read=true -> level=2 err=0 words=2 3
    tx level=3 write=true read=true -> level=3 err=0 words=2 3 99
    tx level=4 write=false read=false -> level=4 err=0 words=1 2 3 4
    tx level=4 write=true read=false -> level=4 err=1 words=1 2 3 4
    tx level=4 write=false read=true -> level=3 err=0 words=2 3 4
    tx level=4 write=true read=true -> level=3 err=1 words=2 3 4
    rx level=0 write=false read=false -> level=0 err=0 words=
    rx level=0 write=true read=false -> level=1 err=0 words=99
    rx level=0 write=false read=true -> level=0 err=8 words=
    rx level=0 write=true read=true -> level=1 err=8 words=99
    rx level=1 write=false read=false -> level=1 err=0 words=1
    rx level=1 write=true read=false -> level=2 err=0 words=1 99
    rx level=1 write=false read=true -> level=0 err=0 words=
    rx level=1 write=true read=true -> level=1 err=0 words=99
    rx level=3 write=false read=false -> level=3 err=0 words=1 2 3
    rx level=3 write=true read=false -> level=4 err=0 words=1 2 3 99
    rx level=3 write=false read=true -> level=2 err=0 words=2 3
    rx level=3 write=true read=true -> level=3 err=0 words=2 3 99
    rx level=4 write=false read=false -> level=4 err=0 words=1 2 3 4
    rx level=4 write=true read=false -> level=4 err=4 words=1 2 3 4
    rx level=4 write=false read=true -> level=3 err=0 words=2 3 4
    rx level=4 write=true read=true -> level=3 err=4 words=2 3 4
    |}]
;;

let%expect_test "FIF-ERR-005, FIF-RST-002: sticky until W1C, set beats clear, clear beats set" =
  let ((_, p) as t) = create () in
  reset t;
  let show name = printf "%-28s err=%x\n" name (v p.err.(1)) in
  for k = 1 to 4 do
    edge t ~s:1 ~rx_push:true ~data:k
  done;
  edge t ~s:1 ~rx_push:true;
  show "discarding push (e)";
  edge t ~s:1;
  show "e+1";
  edge t ~s:1 ~clr:0x8;
  edge t ~s:1;
  show "after W1C of another bit";
  edge t ~s:1 ~clr:0x4 ~rx_push:true;
  edge t ~s:1;
  show "clear and set together";
  edge t ~s:1 ~clr:0x4;
  show "W1C (E)";
  edge t ~s:1;
  show "E+1";
  edge t ~s:1 ~rx_push:true ~clear:true;
  edge t ~s:1;
  show "set at a clear edge";
  printf "rx_level=%d\n" (v p.rx_level.(1));
  [%expect
    {|
    discarding push (e)          err=0
    e+1                          err=4
    after W1C of another bit     err=4
    clear and set together       err=4
    W1C (E)                      err=4
    E+1                          err=0
    set at a clear edge          err=0
    rx_level=0
    |}]
;;

let%expect_test "FIF-RST-001: a write at the clear edge leaves the FIFO empty" =
  let ((_, p) as t) = create () in
  reset t;
  edge t ~s:3 ~push:true ~rx_push:true ~data:0xdead;
  edge t ~s:3 ~push:true ~rx_push:true ~clear:true ~data:0xbeef;
  edge t ~s:3;
  printf
    "tx_level=%d rx_level=%d tx_data=%x rx_head=%x\n"
    (v p.tx_level.(3))
    (v p.rx_level.(3))
    (v p.tx_data.(3))
    (v p.rx_head.(3));
  [%expect {| tx_level=0 rx_level=0 tx_data=0 rx_head=0 |}]
;;

let%expect_test "FIF-STA-001..003: parked, stalled and stall_cause follow run and stall" =
  let ((sim, p) as t) = create () in
  reset t;
  List.iter [ 0, 0b0000; 1, 0b0000; 1, 0b0001; 1, 0b0100; 1, 0b1000 ] ~f:(fun (run, stall) ->
    p.run.(2) := b 1 run;
    p.stall.(2) := b 4 stall;
    Cyclesim.cycle sim;
    printf
      "run=%d stall=%x -> parked=%d stalled=%d cause=%x\n"
      run
      stall
      (v p.parked.(2))
      (v p.stalled.(2))
      (v p.stall_cause.(2)));
  [%expect
    {|
    run=0 stall=0 -> parked=1 stalled=0 cause=0
    run=1 stall=0 -> parked=0 stalled=0 cause=0
    run=1 stall=1 -> parked=0 stalled=1 cause=1
    run=1 stall=4 -> parked=0 stalled=1 cause=4
    run=1 stall=8 -> parked=0 stalled=1 cause=8
    |}]
;;

(* A reference model of one FIFO: the contents as a list, oldest first. *)
let model_step q ~depth ~write ~read ~data =
  let full = List.length q = depth
  and empty = List.is_empty q in
  let q' = if read && not empty then List.tl_exn q else q in
  let q' = if write && not full then q' @ [ data ] else q' in
  q', write && full, read && empty
;;

let%expect_test "FIF-MEM-001/002 and every FIF-* port against a reference model, DEPTH 1, 4, 17" =
  List.iter [ 1; 4; 17 ] ~f:(fun depth ->
    let ((sim, p) as t) = create ~depth () in
    reset t;
    let rand = Random.State.make [| 202; depth |] in
    let chance pct = Random.State.int rand 100 < pct in
    let tx = Array.create ~len:4 []
    and rx = Array.create ~len:4 []
    and err = Array.create ~len:4 0 in
    let mismatches = ref 0
    and errors_seen = Array.create ~len:4 0
    and max_level = ref 0 in
    for cycle = 0 to 3999 do
      (* Alternate fill-biased and drain-biased phases so both ends are reached. *)
      let fill = cycle / 100 % 2 = 0 in
      let write_pct = if fill then 60 else 20
      and read_pct = if fill then 20 else 60 in
      let clear = chance 1 in
      p.i.clear := if clear then Bits.vdd else Bits.gnd;
      let host_data = Random.State.bits rand in
      p.i.host_tx_data := b 32 host_data;
      let inputs =
        Array.init 4 ~f:(fun s ->
          let push = chance write_pct
          and tx_pop = chance read_pct
          and rx_push = chance write_pct
          and pop = chance read_pct
          and clr = if chance 10 then Random.State.int rand 16 else 0
          and rx_data = Random.State.bits rand
          and run = chance 50
          and stall = Random.State.int rand 16 in
          p.push.(s) := Bits.of_bool push;
          p.tx_pop.(s) := Bits.of_bool tx_pop;
          p.rx_push.(s) := Bits.of_bool rx_push;
          p.pop.(s) := Bits.of_bool pop;
          p.err_clr.(s) := b 4 clr;
          p.rx_data.(s) := b 32 rx_data;
          p.run.(s) := Bits.of_bool run;
          p.stall.(s) := b 4 stall;
          push, tx_pop, rx_push, pop, clr, rx_data, run, stall)
      in
      Cyclesim.cycle sim;
      Array.iteri inputs ~f:(fun s (push, tx_pop, rx_push, pop, clr, rx_data, run, stall) ->
        let head q = Option.value (List.hd q) ~default:0 in
        let level q = Int.min 15 (List.length q) in
        let expect name port value =
          if v port <> value
          then (
            incr mismatches;
            if !mismatches < 5
            then printf "cycle %d seq %d %s: %d, model %d\n" cycle s name (v port) value)
        in
        expect "tx_data" p.tx_data.(s) (head tx.(s));
        expect "tx_empty" p.tx_empty.(s) (Bool.to_int (List.is_empty tx.(s)));
        expect "tx_level" p.tx_level.(s) (level tx.(s));
        expect "rx_head" p.rx_head.(s) (head rx.(s));
        expect "rx_full" p.rx_full.(s) (Bool.to_int (List.length rx.(s) = depth));
        expect "rx_level" p.rx_level.(s) (level rx.(s));
        expect "err" p.err.(s) err.(s);
        expect "parked" p.parked.(s) (Bool.to_int (not run));
        expect "stalled" p.stalled.(s) (Bool.to_int (stall <> 0));
        expect "stall_cause" p.stall_cause.(s) stall;
        max_level := Int.max !max_level (List.length tx.(s));
        let tx', tx_over, tx_under =
          model_step tx.(s) ~depth ~write:push ~read:tx_pop ~data:host_data
        in
        let rx', rx_over, rx_under =
          model_step rx.(s) ~depth ~write:rx_push ~read:pop ~data:rx_data
        in
        let set =
          List.foldi [ tx_over; tx_under; rx_over; rx_under ] ~init:0 ~f:(fun k acc c ->
            if c
            then (
              errors_seen.(k) <- errors_seen.(k) + 1;
              acc lor (1 lsl k))
            else acc)
        in
        tx.(s) <- (if clear then [] else tx');
        rx.(s) <- (if clear then [] else rx');
        err.(s) <- (if clear then 0 else set lor (err.(s) land lnot clr)))
    done;
    printf
      "depth=%d mismatches=%d max_level=%d every_error_reached=%b\n"
      depth
      !mismatches
      !max_level
      (Array.for_all errors_seen ~f:(fun n -> n > 0)));
  [%expect
    {|
    depth=1 mismatches=0 max_level=1 every_error_reached=true
    depth=4 mismatches=0 max_level=4 every_error_reached=true
    depth=17 mismatches=0 max_level=17 every_error_reached=true
    |}]
;;

(* FIF-MEM-001's Acceptance is about the elaborated circuit: 1024 bits of FIFO storage and no
   more. The other registers are the eight levels and the four sticky nibbles. *)
let%expect_test "FIF-MEM-001: 32 words of 32 bits, plus 8 levels and 4 sticky nibbles" =
  let module C = Circuit.With_interface (Fif.I) (Fif.O) in
  let scope = Scope.create ~flatten_design:true () in
  let circuit = C.create_exn ~name:Fif.module_name (Fif.create scope) in
  Signal_graph.filter (Circuit.signal_graph circuit) ~f:Signal.Type.is_reg
  |> List.map ~f:Signal.width
  |> List.sort_and_group ~compare:Int.compare
  |> List.iter ~f:(fun group ->
    printf "width=%d registers=%d\n" (List.hd_exn group) (List.length group));
  [%expect
    {|
    width=3 registers=8
    width=4 registers=4
    width=32 registers=32
    |}]
;;

(* golem_fif wired to golem_seq_array's FIFO ports; the host-side strobes stay inputs. *)
module With_seq = struct
  module I = struct
    type 'a t =
      { clock : 'a
      ; clear : 'a
      ; instr_s0 : 'a [@bits 16]
      ; tick_en : 'a
      ; host_tx_data : 'a [@bits 32]
      ; host_tx_push_s0 : 'a
      ; host_rx_pop_s0 : 'a
      }
    [@@deriving hardcaml]
  end

  module O = struct
    type 'a t =
      { pc : 'a [@bits 5]
      ; stall : 'a [@bits 4]
      ; host_rx_data : 'a [@bits 32]
      ; rx_level : 'a [@bits 4]
      ; fifo_err : 'a [@bits 4]
      }
    [@@deriving hardcaml]
  end

  let create scope (i : _ I.t) : _ O.t =
    let open Signal in
    let f = Fif.I.Of_signal.wires () in
    let fo = Fif.create scope f in
    let s = Seq_array.I.Of_signal.wires () in
    let so = Seq_array.create scope s in
    s.clock <== i.clock;
    s.clear <== i.clear;
    s.instr_s0 <== i.instr_s0;
    s.run_s0 <== vdd;
    s.tick_en_s0 <== i.tick_en;
    s.tx_data_s0 <== fo.tx_data_s0;
    s.tx_empty_s0 <== fo.tx_empty_s0;
    s.rx_full_s0 <== fo.rx_full_s0;
    List.iter
      [ s.instr_s1; s.instr_s2; s.instr_s3; s.run_s1; s.run_s2; s.run_s3; s.srst_s0
      ; s.srst_s1; s.srst_s2; s.srst_s3; s.tick_en_s1; s.tick_en_s2; s.tick_en_s3
      ; s.cfg_we_s0; s.cfg_we_s1; s.cfg_we_s2; s.cfg_we_s3; s.cfg_wdata_s0; s.cfg_wdata_s1
      ; s.cfg_wdata_s2; s.cfg_wdata_s3; s.tx_data_s1; s.tx_data_s2; s.tx_data_s3
      ; s.tx_empty_s1; s.tx_empty_s2; s.tx_empty_s3; s.rx_full_s1; s.rx_full_s2
      ; s.rx_full_s3; s.prot_in; s.irq_host_clr; s.mac_flags; s.mac_crc; s.pin_cfg_we
      ; s.pin_cfg_wdata; s.irq_set
      (* SEQ-MAC-001: all zero is within its bounds; no [OUT pins, 1] or [IN pins, 1] here. *)
      ; s.claim_ref_s0; s.claim_ref_s1; s.claim_ref_s2; s.claim_ref_s3
      ; s.chn_out_pins_s0; s.chn_out_pins_s1; s.chn_out_pins_s2; s.chn_out_pins_s3
      ; s.stf_we_s0; s.stf_we_s1; s.stf_we_s2; s.stf_we_s3
      ; s.chn_in_bit_s0; s.chn_in_bit_s1; s.chn_in_bit_s2; s.chn_in_bit_s3
      ; s.trap_s0; s.trap_s1; s.trap_s2; s.trap_s3
      ; s.trap_pc_s0; s.trap_pc_s1; s.trap_pc_s2; s.trap_pc_s3
      ]
      ~f:(fun w -> w <== zero (width w));
    f.clock <== i.clock;
    f.clear <== i.clear;
    f.run_s0 <== vdd;
    f.stall_s0 <== so.stall_s0;
    f.tx_pop_s0 <== so.tx_pop_s0;
    f.rx_data_s0 <== so.rx_data_s0;
    f.rx_push_s0 <== so.rx_push_s0;
    f.host_tx_data <== i.host_tx_data;
    f.host_tx_push_s0 <== i.host_tx_push_s0;
    f.host_rx_pop_s0 <== i.host_rx_pop_s0;
    List.iter
      [ f.run_s1; f.run_s2; f.run_s3; f.stall_s1; f.stall_s2; f.stall_s3; f.tx_pop_s1
      ; f.tx_pop_s2; f.tx_pop_s3; f.rx_data_s1; f.rx_data_s2; f.rx_data_s3; f.rx_push_s1
      ; f.rx_push_s2; f.rx_push_s3; f.fifo_err_clr_s0; f.fifo_err_clr_s1
      ; f.fifo_err_clr_s2; f.fifo_err_clr_s3; f.host_tx_push_s1; f.host_tx_push_s2
      ; f.host_tx_push_s3; f.host_rx_pop_s1; f.host_rx_pop_s2; f.host_rx_pop_s3
      ]
      ~f:(fun w -> w <== zero (width w));
    { O.pc = so.pc_s0
    ; stall = so.stall_s0
    ; host_rx_data = fo.host_rx_data_s0
    ; rx_level = fo.rx_level_s0
    ; fifo_err = fo.fifo_err_s0
    }
  ;;
end

(* Encodings at SIDE_WIDTH = 0 (SEQ-ENC-002, SEQ-FIO-001, SEQ-MOV-001, SEQ-JMP-001). *)
let pull_block = (4 lsl 13) lor (1 lsl 7) lor (1 lsl 5)
let push_block = (4 lsl 13) lor (1 lsl 5)
let mov_isr_osr = (5 lsl 13) lor (4 lsl 5) lor 4
let jmp_to addr = addr

let%expect_test "FIF-BLK-001/002: a blocked PULL/PUSH is applied at edge e+1, not at e" =
  let module S = Cyclesim.With_interface (With_seq.I) (With_seq.O) in
  let scope = Scope.create ~flatten_design:true () in
  let sim = S.create (With_seq.create scope) in
  let i : _ With_seq.I.t = Cyclesim.inputs sim in
  let o : _ With_seq.O.t = Cyclesim.outputs ~clock_edge:Side.Before sim in
  let step ?(push = false) ?(pop = false) ?(data = 0) ?(tick = true) instr =
    i.instr_s0 := b 16 instr;
    i.host_tx_push_s0 := Bits.of_bool push;
    i.host_rx_pop_s0 := Bits.of_bool pop;
    i.host_tx_data := b 32 data;
    i.tick_en := Bits.of_bool tick;
    Cyclesim.cycle sim
  in
  let show name =
    printf
      "%-18s pc=%d stall=%x rx_level=%d head=%x err=%x\n"
      name
      (v o.pc)
      (v o.stall)
      (v o.rx_level)
      (v o.host_rx_data)
      (v o.fifo_err)
  in
  let reset () =
    i.clear := Bits.vdd;
    for _ = 1 to 3 do
      step 0
    done;
    i.clear := Bits.gnd
  in
  reset ();
  (* [pc] is read before each edge: it moves on the row after the one that applies. *)
  step pull_block;
  show "pull, empty";
  step pull_block ~push:true ~data:0x55;
  show "host push (e)";
  step pull_block;
  show "e+1: applied";
  step mov_isr_osr;
  show "mov isr, osr";
  step push_block;
  show "push";
  step push_block;
  show "pushed word";
  for _ = 1 to 4 do
    step push_block
  done;
  show "push, full";
  step push_block ~pop:true;
  show "host pop (e)";
  step push_block;
  show "e+1: applied";
  step (jmp_to 0);
  show "after";
  (* With the tick generator dividing, the release waits for the first tick edge at or after
     e+1. *)
  reset ();
  step pull_block ~tick:false;
  step pull_block ~push:true ~data:1 ~tick:false;
  show "div: push (e)";
  step pull_block ~tick:false;
  show "div: e+1, no tick";
  step pull_block;
  show "div: tick";
  step 0 ~tick:false;
  show "div: after";
  [%expect
    {|
    pull, empty        pc=0 stall=8 rx_level=0 head=0 err=0
    host push (e)      pc=0 stall=8 rx_level=0 head=0 err=0
    e+1: applied       pc=0 stall=0 rx_level=0 head=0 err=0
    mov isr, osr       pc=1 stall=0 rx_level=0 head=0 err=0
    push               pc=2 stall=0 rx_level=0 head=0 err=0
    pushed word        pc=3 stall=0 rx_level=1 head=55 err=0
    push, full         pc=6 stall=8 rx_level=4 head=55 err=0
    host pop (e)       pc=6 stall=8 rx_level=4 head=55 err=0
    e+1: applied       pc=6 stall=0 rx_level=3 head=0 err=0
    after              pc=7 stall=0 rx_level=4 head=0 err=0
    div: push (e)      pc=0 stall=1 rx_level=0 head=0 err=0
    div: e+1, no tick  pc=0 stall=1 rx_level=0 head=0 err=0
    div: tick          pc=0 stall=0 rx_level=0 head=0 err=0
    div: after         pc=1 stall=1 rx_level=0 head=0 err=0
    |}]
;;

(* The whole data path: golem_hst, golem_pmm, golem_seq_array and golem_fif, driven over SPI.
   The chip top is issue #247; this only checks that the four blocks' ports meet. *)
module Chip = struct
  module I = struct
    type 'a t =
      { clock : 'a
      ; clear : 'a
      ; csn : 'a
      ; sck : 'a
      ; mosi : 'a
      }
    [@@deriving hardcaml]
  end

  module O = struct
    type 'a t =
      { miso : 'a
      ; attn : 'a
      }
    [@@deriving hardcaml]
  end

  let create scope (i : _ I.t) : _ O.t =
    let open Signal in
    let zero_fill w = w <== zero (width w) in
    let h = Hst.I.Of_signal.wires () in
    let ho = Hst.create scope h in
    let f = Fif.I.Of_signal.wires () in
    let fo = Fif.create scope f in
    let s = Seq_array.I.Of_signal.wires () in
    let so = Seq_array.create scope s in
    let p = Pmm.I.Of_signal.wires () in
    let po = Pmm.create scope p in
    h.clock <== i.clock;
    h.clear <== i.clear;
    h.csn <== i.csn;
    h.sck <== i.sck;
    h.mosi <== i.mosi;
    h.irq_flags <== so.irq_flags;
    h.parked_s0 <== fo.parked_s0;
    h.parked_s1 <== fo.parked_s1;
    h.parked_s2 <== fo.parked_s2;
    h.parked_s3 <== fo.parked_s3;
    h.stalled_s0 <== fo.stalled_s0;
    h.stalled_s1 <== fo.stalled_s1;
    h.stalled_s2 <== fo.stalled_s2;
    h.stalled_s3 <== fo.stalled_s3;
    h.stall_cause_s0 <== fo.stall_cause_s0;
    h.stall_cause_s1 <== fo.stall_cause_s1;
    h.stall_cause_s2 <== fo.stall_cause_s2;
    h.stall_cause_s3 <== fo.stall_cause_s3;
    h.tx_level_s0 <== fo.tx_level_s0;
    h.tx_level_s1 <== fo.tx_level_s1;
    h.tx_level_s2 <== fo.tx_level_s2;
    h.tx_level_s3 <== fo.tx_level_s3;
    h.rx_level_s0 <== fo.rx_level_s0;
    h.rx_level_s1 <== fo.rx_level_s1;
    h.rx_level_s2 <== fo.rx_level_s2;
    h.rx_level_s3 <== fo.rx_level_s3;
    h.fifo_err_s0 <== fo.fifo_err_s0;
    h.fifo_err_s1 <== fo.fifo_err_s1;
    h.fifo_err_s2 <== fo.fifo_err_s2;
    h.fifo_err_s3 <== fo.fifo_err_s3;
    h.host_rx_data_s0 <== fo.host_rx_data_s0;
    h.host_rx_data_s1 <== fo.host_rx_data_s1;
    h.host_rx_data_s2 <== fo.host_rx_data_s2;
    h.host_rx_data_s3 <== fo.host_rx_data_s3;
    f.clock <== i.clock;
    f.clear <== i.clear;
    f.run_s0 <== bit ho.run 0;
    f.run_s1 <== bit ho.run 1;
    f.run_s2 <== bit ho.run 2;
    f.run_s3 <== bit ho.run 3;
    f.stall_s0 <== so.stall_s0;
    f.stall_s1 <== so.stall_s1;
    f.stall_s2 <== so.stall_s2;
    f.stall_s3 <== so.stall_s3;
    f.tx_pop_s0 <== so.tx_pop_s0;
    f.tx_pop_s1 <== so.tx_pop_s1;
    f.tx_pop_s2 <== so.tx_pop_s2;
    f.tx_pop_s3 <== so.tx_pop_s3;
    f.rx_data_s0 <== so.rx_data_s0;
    f.rx_data_s1 <== so.rx_data_s1;
    f.rx_data_s2 <== so.rx_data_s2;
    f.rx_data_s3 <== so.rx_data_s3;
    f.rx_push_s0 <== so.rx_push_s0;
    f.rx_push_s1 <== so.rx_push_s1;
    f.rx_push_s2 <== so.rx_push_s2;
    f.rx_push_s3 <== so.rx_push_s3;
    f.fifo_err_clr_s0 <== ho.fifo_err_clr_s0;
    f.fifo_err_clr_s1 <== ho.fifo_err_clr_s1;
    f.fifo_err_clr_s2 <== ho.fifo_err_clr_s2;
    f.fifo_err_clr_s3 <== ho.fifo_err_clr_s3;
    f.host_tx_data <== ho.host_tx_data;
    f.host_tx_push_s0 <== ho.host_tx_push_s0;
    f.host_tx_push_s1 <== ho.host_tx_push_s1;
    f.host_tx_push_s2 <== ho.host_tx_push_s2;
    f.host_tx_push_s3 <== ho.host_tx_push_s3;
    f.host_rx_pop_s0 <== ho.host_rx_pop_s0;
    f.host_rx_pop_s1 <== ho.host_rx_pop_s1;
    f.host_rx_pop_s2 <== ho.host_rx_pop_s2;
    f.host_rx_pop_s3 <== ho.host_rx_pop_s3;
    s.clock <== i.clock;
    s.clear <== i.clear;
    s.instr_s0 <== po.instr_s0;
    s.instr_s1 <== po.instr_s1;
    s.instr_s2 <== po.instr_s2;
    s.instr_s3 <== po.instr_s3;
    s.run_s0 <== bit ho.run 0;
    s.run_s1 <== bit ho.run 1;
    s.run_s2 <== bit ho.run 2;
    s.run_s3 <== bit ho.run 3;
    s.srst_s0 <== bit ho.srst 0;
    s.srst_s1 <== bit ho.srst 1;
    s.srst_s2 <== bit ho.srst 2;
    s.srst_s3 <== bit ho.srst 3;
    List.iter [ s.tick_en_s0; s.tick_en_s1; s.tick_en_s2; s.tick_en_s3 ] ~f:(fun w ->
      w <== vdd);
    s.tx_data_s0 <== fo.tx_data_s0;
    s.tx_data_s1 <== fo.tx_data_s1;
    s.tx_data_s2 <== fo.tx_data_s2;
    s.tx_data_s3 <== fo.tx_data_s3;
    s.tx_empty_s0 <== fo.tx_empty_s0;
    s.tx_empty_s1 <== fo.tx_empty_s1;
    s.tx_empty_s2 <== fo.tx_empty_s2;
    s.tx_empty_s3 <== fo.tx_empty_s3;
    s.rx_full_s0 <== fo.rx_full_s0;
    s.rx_full_s1 <== fo.rx_full_s1;
    s.rx_full_s2 <== fo.rx_full_s2;
    s.rx_full_s3 <== fo.rx_full_s3;
    s.irq_host_clr <== ho.irq_host_clr;
    (* The cfg_* byte bus decode is issue #247's; every config register stays at reset. *)
    List.iter
      [ s.cfg_we_s0; s.cfg_we_s1; s.cfg_we_s2; s.cfg_we_s3; s.cfg_wdata_s0; s.cfg_wdata_s1
      ; s.cfg_wdata_s2; s.cfg_wdata_s3; s.prot_in; s.mac_flags; s.mac_crc; s.pin_cfg_we
      ; s.pin_cfg_wdata; s.irq_set
      (* SEQ-MAC-001: all zero is within its bounds; no [OUT pins, 1] or [IN pins, 1] here. *)
      ; s.claim_ref_s0; s.claim_ref_s1; s.claim_ref_s2; s.claim_ref_s3
      ; s.chn_out_pins_s0; s.chn_out_pins_s1; s.chn_out_pins_s2; s.chn_out_pins_s3
      ; s.stf_we_s0; s.stf_we_s1; s.stf_we_s2; s.stf_we_s3
      ; s.chn_in_bit_s0; s.chn_in_bit_s1; s.chn_in_bit_s2; s.chn_in_bit_s3
      ; s.trap_s0; s.trap_s1; s.trap_s2; s.trap_s3
      ; s.trap_pc_s0; s.trap_pc_s1; s.trap_pc_s2; s.trap_pc_s3
      ]
      ~f:zero_fill;
    p.clock <== i.clock;
    p.clear <== i.clear;
    p.pc_s0 <== so.pc_s0;
    p.pc_s1 <== so.pc_s1;
    p.pc_s2 <== so.pc_s2;
    p.pc_s3 <== so.pc_s3;
    p.pmem_waddr <== ho.pmem_waddr;
    p.pmem_wdata <== ho.pmem_wdata;
    p.pmem_we <== ho.pmem_we;
    { O.miso = ho.miso; attn = ho.attn }
  ;;
end

let%expect_test "FIF-MEM-002, FIF-BLK-001/002, FIF-ERR-001: a loopback program served over SPI" =
  let module S = Cyclesim.With_interface (Chip.I) (Chip.O) in
  let scope = Scope.create ~flatten_design:true () in
  let sim = S.create (Chip.create scope) in
  let i : _ Chip.I.t = Cyclesim.inputs sim in
  let o : _ Chip.O.t = Cyclesim.outputs sim in
  let step n =
    for _ = 1 to n do
      Cyclesim.cycle sim
    done
  in
  i.csn := Bits.vdd;
  i.clear := Bits.vdd;
  step 3;
  i.clear := Bits.gnd;
  step 2;
  let byte value =
    let acc = ref 0 in
    for k = 7 downto 0 do
      i.mosi := b 1 ((value lsr k) land 1);
      i.sck := Bits.gnd;
      step 4;
      i.sck := Bits.vdd;
      step 1;
      acc := (!acc lsl 1) lor v o.miso;
      step 3
    done;
    !acc
  in
  let transfer cmd data =
    i.sck := Bits.gnd;
    i.csn := Bits.gnd;
    step 4;
    ignore (byte cmd : int);
    let got = List.map data ~f:byte in
    i.sck := Bits.gnd;
    step 4;
    i.csn := Bits.vdd;
    step 4;
    got
  in
  let write addr data = ignore (transfer addr data : int list) in
  let read addr n = transfer (0x80 lor addr) (List.init n ~f:(fun _ -> 0)) in
  let word w = List.map [ 24; 16; 8; 0 ] ~f:(fun sh -> (w lsr sh) land 0xff) in
  let words bytes =
    List.chunks_of bytes ~length:4
    |> List.map ~f:(List.fold ~init:0 ~f:(fun acc x -> (acc lsl 8) lor x))
    |> List.map ~f:(sprintf "%08x")
    |> String.concat ~sep:" "
  in
  (* SSTAT0, SLVL0 (0x08, 0x09) and SERR0 (0x18). *)
  let status name =
    let st = read 0x08 2
    and serr = read 0x18 1 in
    printf
      "%-24s SSTAT0=%02x SLVL0=%02x SERR0=%02x attn=%d\n"
      name
      (List.nth_exn st 0)
      (List.nth_exn st 1)
      (List.nth_exn serr 0)
      (v o.attn)
  in
  write 0x70 [ 0 ];
  write
    0x71
    (List.concat_map [ pull_block; mov_isr_osr; push_block; jmp_to 0 ] ~f:(fun instr ->
       [ instr lsr 8; instr land 0xff ]));
  write 0x14 [ 0x04 ] (* ATTN_MASK: FERR *);
  status "parked";
  write 0x10 [ 0x01 ] (* RUN0 *);
  status "waiting for data";
  write 0x74 (word 0x11223344 @ word 0x55667788);
  status "two words looped";
  printf "RXD0: %s\n" (words (read 0x78 8));
  status "drained";
  (* Ten words and no read: RX fills, the fifth waits in ISR, TX fills, the tenth is lost. *)
  write 0x74 (List.concat_map (List.range 1 11) ~f:word);
  status "backpressure + overflow";
  write 0x18 [ 0x01 ];
  status "after W1C";
  printf
    "RXD0: %s\n"
    (words (List.concat_map (List.range 0 9) ~f:(fun _ -> read 0x78 4)));
  status "drained again";
  (* HST-ATN-001: the FERR cause is itself sticky, so [attn] holds until it is cleared too. *)
  write 0x13 [ 0x04 ];
  status "ATTN_CAUSE cleared";
  [%expect
    {|
    parked                   SSTAT0=01 SLVL0=00 SERR0=00 attn=0
    waiting for data         SSTAT0=22 SLVL0=00 SERR0=00 attn=0
    two words looped         SSTAT0=22 SLVL0=20 SERR0=00 attn=0
    RXD0: 11223344 55667788
    drained                  SSTAT0=22 SLVL0=00 SERR0=00 attn=0
    backpressure + overflow  SSTAT0=22 SLVL0=44 SERR0=01 attn=1
    after W1C                SSTAT0=22 SLVL0=44 SERR0=00 attn=1
    RXD0: 00000001 00000002 00000003 00000004 00000005 00000006 00000007 00000008 00000009
    drained again            SSTAT0=22 SLVL0=00 SERR0=00 attn=1
    ATTN_CAUSE cleared       SSTAT0=22 SLVL0=00 SERR0=00 attn=0
    |}]
;;
