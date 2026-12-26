(* Designer's unit tests for the MAC-assist units (spec/mac.md, the MAC-* requirements, issue
   #279), following that file's Acceptance lines.

   MAC-RST-003: every trace below starts with [clear] sampled, in [create]. [before] is
   spec/mac.md's *value at edge e* for the edge just sampled; [after] shows the registers as they
   stand for the next edge, which is how a test reads [tick_en] (registers only, MAC-CLK-006)
   before deciding what to apply at that edge. *)

open! Core
open! Hardcaml
module Mac = Golem.Mac
module Sim = Cyclesim.With_interface (Mac.I) (Mac.O)

let b n v = Bits.of_int ~width:n v
let bit v = if v then Bits.vdd else Bits.gnd
let int r = Bits.to_int !r
let high r = int r = 1

type t =
  { cycle : unit -> unit
  ; i : Bits.t ref Mac.I.t
  ; before : Bits.t ref Mac.O.t
  ; after : Bits.t ref Mac.O.t
  }

let run_of t = [| t.i.run_s0; t.i.run_s1; t.i.run_s2; t.i.run_s3 |]
let srst_of t = [| t.i.srst_s0; t.i.srst_s1; t.i.srst_s2; t.i.srst_s3 |]
let we_of t = [| t.i.maccfg_we_s0; t.i.maccfg_we_s1; t.i.maccfg_we_s2; t.i.maccfg_we_s3 |]

let data_of t =
  [| t.i.maccfg_data_s0; t.i.maccfg_data_s1; t.i.maccfg_data_s2; t.i.maccfg_data_s3 |]
;;

let out_of t = [| t.i.chn_out_s0; t.i.chn_out_s1; t.i.chn_out_s2; t.i.chn_out_s3 |]

let out_bit_of t =
  [| t.i.chn_out_bit_s0; t.i.chn_out_bit_s1; t.i.chn_out_bit_s2; t.i.chn_out_bit_s3 |]
;;

let in_of t = [| t.i.chn_in_s0; t.i.chn_in_s1; t.i.chn_in_s2; t.i.chn_in_s3 |]

let in_pin_of t =
  [| t.i.chn_in_pin_s0; t.i.chn_in_pin_s1; t.i.chn_in_pin_s2; t.i.chn_in_pin_s3 |]
;;

let claim_refs (o : _ Mac.O.t) =
  [| o.claim_ref_s0; o.claim_ref_s1; o.claim_ref_s2; o.claim_ref_s3 |]
;;

(* maccfg's bits (MAC-CFG-001). *)
let reset_ = 16
let crc_en = 8
let stuff = 4
let coder = 2
let dir = 1
let flags t = int t.before.mac_flags
let flag t k = (flags t lsr k) land 1 = 1
let sop t = flag t 4
let eop t = flag t 5
let stferr t = flag t 6

let create ?crc_w () =
  let scope = Scope.create ~flatten_design:true () in
  let sim = Sim.create (Mac.create ?crc_w scope) in
  let t =
    { cycle = (fun () -> Cyclesim.cycle sim)
    ; i = Cyclesim.inputs sim
    ; before = Cyclesim.outputs ~clock_edge:Side.Before sim
    ; after = Cyclesim.outputs ~clock_edge:Side.After sim
    }
  in
  t.i.clear := Bits.vdd;
  t.cycle ();
  t.i.clear := Bits.gnd;
  t
;;

(* One edge; every strobe is dropped again afterwards. *)
let edge t =
  t.cycle ();
  List.iter [ we_of t; out_of t; in_of t; srst_of t ] ~f:(fun a ->
    Array.iter a ~f:(fun r -> r := Bits.gnd));
  t.i.cfg_we := Bits.gnd
;;

let cfg t addr data =
  t.i.cfg_addr := b 7 addr;
  t.i.cfg_wdata := b 8 data;
  t.i.cfg_we := Bits.vdd;
  edge t
;;

(* A field of [bytes] bytes, low byte at [addr]. *)
let cfg_wide t addr ~bytes v =
  for k = 0 to bytes - 1 do
    cfg t (addr + k) ((v lsr (8 * k)) land 0xff)
  done
;;

let maccfg t s data =
  (data_of t).(s) := b 5 data;
  (we_of t).(s) := Bits.vdd;
  edge t
;;

let tx t s v =
  (out_of t).(s) := Bits.vdd;
  (out_bit_of t).(s) := bit v;
  edge t
;;

let rx t s v =
  (in_of t).(s) := Bits.vdd;
  (in_pin_of t).(s) := bit v;
  edge t
;;

let run t s v = (run_of t).(s) := bit v

let bits_lsb_first ?(n = 8) byte = List.init n ~f:(fun k -> (byte lsr k) land 1 = 1)
let message = List.map (String.to_list "123456789") ~f:Char.to_int

let crc_setup t ~refin ~poly ~init ~res ~bytes =
  cfg t 0x5A (Bool.to_int refin);
  cfg_wide t 0x5B ~bytes:(Int.min 2 bytes) poly;
  cfg_wide t 0x5D ~bytes:(Int.min 2 bytes) init;
  cfg_wide t 0x5F ~bytes:(Int.min 2 bytes) res;
  if bytes = 4
  then (
    cfg_wide t 0x61 ~bytes:2 (poly lsr 16);
    cfg_wide t 0x63 ~bytes:2 (init lsr 16);
    cfg_wide t 0x65 ~bytes:2 (res lsr 16))
;;

let crc_of t =
  edge t;
  int t.before.mac_crc
;;

let%expect_test "MAC-RST-001, MAC-CHN-003: from clear every unit is bypassed" =
  let t = create () in
  let i = t.i
  and o = t.before in
  i.chn_out_bit_s0 := Bits.vdd;
  i.chn_in_pin_s0 := Bits.vdd;
  for _ = 1 to 3 do
    edge t;
    printf
      "tick=%d flags=%02x crc=%d pins=%d in=%d ref=%d trap=%d stf_we=%d irq=%d\n"
      (int o.tick_en_s0)
      (flags t)
      (int o.mac_crc)
      (int o.chn_out_pins_s0)
      (int o.chn_in_bit_s0)
      (int o.claim_ref_s0)
      (int o.trap_s0)
      (int o.stf_we_s0)
      (int o.irq_set)
  done;
  [%expect {|
    tick=1 flags=0f crc=0 pins=1 in=1 ref=0 trap=0 stf_we=0 irq=0
    tick=1 flags=0f crc=0 pins=1 in=1 ref=0 trap=0 stf_we=0 irq=0
    tick=1 flags=0f crc=0 pins=1 in=1 ref=0 trap=0 stf_we=0 irq=0
    |}]
;;

(* Edges, counted from the first running edge, at which [tick_en] is 1. *)
let tick_edges t ~edges =
  List.filter (List.range 0 edges) ~f:(fun _ ->
    edge t;
    high t.before.tick_en_s0)
;;

let gaps = function
  | [] -> []
  | first :: rest ->
    List.folding_map rest ~init:first ~f:(fun last e -> e, e - last)
;;

let%expect_test "MAC-CLK-001, MAC-CLK-003: the fractional divider" =
  let t = create () in
  cfg t 0x52 12;
  edge t;
  run t 0 true;
  print_s [%sexp (tick_edges t ~edges:30 : int list)];
  (* A park of any length restarts the phase. *)
  run t 0 false;
  for _ = 1 to 7 do
    edge t
  done;
  run t 0 true;
  print_s [%sexp (tick_edges t ~edges:30 : int list)];
  (* 52 + 21/256: any 256 consecutive gaps sum to 13 333 edges. *)
  run t 0 false;
  cfg t 0x52 52;
  cfg t 0x51 21;
  run t 0 true;
  let g = gaps (tick_edges t ~edges:30_000) in
  let window = List.take g 256 in
  printf
    "min=%d max=%d sum256=%d\n"
    (List.min_elt g ~compare |> Option.value_exn)
    (List.max_elt g ~compare |> Option.value_exn)
    (List.sum (module Int) window ~f:Fn.id);
  [%expect {|
    (0 12 24)
    (0 12 24)
    min=52 max=53 sum256=13333
    |}];
  (* TDIV_INT written from 0 to 4 and back on a running sequencer, F = 128. *)
  let t = create () in
  cfg t 0x51 128;
  run t 0 true;
  ignore (tick_edges t ~edges:5 : int list);
  cfg t 0x52 4;
  print_s [%sexp (gaps (tick_edges t ~edges:24) : int list)];
  cfg t 0x52 0;
  print_s [%sexp (tick_edges t ~edges:12 : int list)];
  [%expect {|
    (4 5 4 5 4)
    (2 3 4 5 6 7 8 9 10 11)
    |}]
;;

(* MAC-CLK-004's Acceptance: I = 4, B = 8, and a transition seen with [PH] = [p]. *)
let resync_trace ?(bypass_after = false) p =
  let t = create () in
  cfg t 0x52 4;
  cfg t 0x55 7;
  cfg t 0x54 0x80;
  maccfg t 0 dir;
  run t 0 true;
  (* The first running edge is a sample, so PH = 0; then [p] more raw ticks. *)
  rx t 0 false;
  let seen = ref 0 in
  while !seen < p do
    edge t;
    if high t.before.tick_en_s0 then incr seen
  done;
  (* Move the line: the first edge after the [p]th tick is [t]. *)
  t.i.pin_in := b 16 1;
  let ticks = ref [] in
  for k = 0 to 24 do
    if bypass_after && k = 1 then cfg t 0x52 0 else edge t;
    if k > 0 && high t.before.tick_en_s0 then ticks := k :: !ticks
  done;
  printf "p=%d ticks at t+ %s\n" p (Sexp.to_string [%sexp (List.rev !ticks : int list)])
;;

let%expect_test "MAC-CLK-004: the resync moves the next sample to mid-bit" =
  List.iter [ 2; 6; 4; 8 ] ~f:resync_trace;
  resync_trace ~bypass_after:true 7;
  [%expect {|
    p=2 ticks at t+ (1 2 4 8 12 16 20 24)
    p=6 ticks at t+ (12 16 20 24)
    p=4 ticks at t+ (4 8 12 16 20 24)
    p=8 ticks at t+ (4 8 12 16 20 24)
    p=7 ticks at t+ (5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24)
    |}]
;;

(* A program on sequencer 0 applying one [OUT pins, 1] of [bits] every 8 ticks, the first at
   relative edge 0; [parked r] drops RUN at relative edge [r]. *)
let out_program ?(parked = fun _ -> false) ?(tdiv = 1) t bits ~edges =
  let bits = ref bits
  and wait = ref 0
  and outs = ref []
  and held = ref []
  and ticked = ref []
  and stuffed = ref []
  and levels = ref []
  and crcs = ref [] in
  for r = 0 to edges - 1 do
    let running = not (parked r) in
    run t 0 running;
    let tick = high t.after.tick_en_s0 in
    let applied =
      running
      && tick
      && !wait = 0
      &&
      match !bits with
      | [] -> false
      | v :: rest ->
        bits := rest;
        (out_of t).(0) := Bits.vdd;
        (out_bit_of t).(0) := bit v;
        true
    in
    if running && tick then if applied then wait := 7 else wait := Int.max 0 (!wait - 1);
    edge t;
    if high t.before.tick_en_s0
    then ticked := r :: !ticked
    else held := r :: !held;
    if high t.before.stf_we_s0 then stuffed := r :: !stuffed;
    if applied then outs := r :: !outs;
    if applied || high t.before.stf_we_s0
    then levels := int t.before.chn_out_pins_s0 :: !levels;
    crcs := int t.before.mac_crc :: !crcs
  done;
  let show name l =
    printf "%s %s\n" name (Sexp.to_string [%sexp (List.rev !l : int list)])
  in
  show "OUT at " outs;
  if tdiv > 1
  then show "ticks in 161..224" (ref (List.filter !ticked ~f:(fun r -> r > 160 && r <= 224)))
  else if not (List.is_empty !held)
  then
    printf
      "tick_en=0 at %d..%d (%d edges)\n"
      (List.last_exn !held)
      (List.hd_exn !held)
      (List.length !held);
  show "stf_we at" stuffed;
  show "pins    " levels;
  List.rev !crcs |> Array.of_list
;;

let stuffing_setup ?(tdiv = 1) () =
  let t = create () in
  cfg t 0x52 tdiv;
  cfg t 0x55 7;
  cfg t 0x67 6;
  cfg t 0x68 1 (* IDLE = 0, COD_DIFF = 1 *);
  crc_setup t ~refin:true ~poly:0xA001 ~init:0xFFFF ~res:0 ~bytes:2;
  maccfg t 0 (reset_ lor crc_en lor stuff lor coder);
  t
;;

let usb_bits = [ true; true; true; true; true; true; false ]

let%expect_test "MAC-STF-001, MAC-STF-003, MAC-CHN-001: a stuffed bit on TX" =
  let t = stuffing_setup () in
  let crcs = out_program t usb_bits ~edges:64 in
  printf "crc at e+41 %04x, at e+56 %04x, at end %04x\n" crcs.(41) crcs.(56) crcs.(63);
  let software =
    List.fold usb_bits ~init:0xFFFF ~f:(fun r v ->
      let f = r land 1 <> Bool.to_int v in
      (r lsr 1) lxor if f then 0xA001 else 0)
  in
  printf "seven-bit CRC %04x\n" software;
  [%expect {|
    OUT at  (0 8 16 24 32 40 56)
    tick_en=0 at 48..55 (8 edges)
    stf_we at (48)
    pins     (2 2 2 2 2 2 1 2)
    crc at e+41 03ff, at e+56 03ff, at end a1fe
    seven-bit CRC a1fe
    |}];
  (* Parked at e+48 .. e+57: the stall neither advances nor ends. *)
  let t = stuffing_setup () in
  ignore
    (out_program t usb_bits ~edges:72 ~parked:(fun r -> r >= 48 && r <= 57) : int array);
  [%expect {|
    OUT at  (0 8 16 24 32 40 66)
    tick_en=0 at 48..65 (18 edges)
    stf_we at (58)
    pins     (2 2 2 2 2 2 1 2)
    |}];
  (* TDIV_INT = 4: the same, counted in raw ticks. *)
  let t = stuffing_setup ~tdiv:4 () in
  ignore (out_program ~tdiv:4 t usb_bits ~edges:240 : int array);
  [%expect {|
    OUT at  (0 32 64 96 128 160 224)
    ticks in 161..224 (164 168 172 176 180 184 188 224)
    stf_we at (192)
    pins     (2 2 2 2 2 2 1 2)
    |}]
;;

(* Sample each level of [levels] with [IN pins, 1], 8 ticks apart, stalls included. *)
let in_program t levels =
  let got =
    List.map levels ~f:(fun v ->
      while not (high t.after.tick_en_s0) do
        (in_pin_of t).(0) := bit v;
        edge t
      done;
      rx t 0 v;
      let sampled = int t.before.chn_in_bit_s0 in
      let wait = ref 7 in
      while !wait > 0 do
        if high t.after.tick_en_s0 then decr wait;
        (in_pin_of t).(0) := bit v;
        edge t
      done;
      sampled)
  in
  printf "ISR bits %s\n" (Sexp.to_string [%sexp (got : int list)])
;;

(* [wire] runs on its own clock, one level every 8 edges, while the program applies an
   [IN pins, 1] every 8 ticks: across a stuffed bit it samples one level fewer. TDIV = 1. *)
let rx_wire t wire ~program_samples =
  let wire = Array.of_list wire in
  let pos = ref 0
  and wait = ref 0
  and got = ref [] in
  let level () = wire.(Int.min !pos (Array.length wire - 1)) in
  run t 0 true;
  let ticks_in_bit = ref 0 in
  while List.length !got < program_samples do
    (in_pin_of t).(0) := bit (level ());
    let tick = high t.after.tick_en_s0 in
    let sample = tick && !wait = 0 in
    if sample then (in_of t).(0) := Bits.vdd;
    edge t;
    if sample then got := int t.before.chn_in_bit_s0 :: !got;
    if tick then if sample then wait := 7 else decr wait;
    incr ticks_in_bit;
    if !ticks_in_bit = 8
    then (
      ticks_in_bit := 0;
      incr pos)
  done;
  printf "ISR bits %s\n" (Sexp.to_string [%sexp (List.rev !got : int list)])
;;

let rx_setup () =
  let t = create () in
  cfg t 0x52 1;
  cfg t 0x55 7;
  cfg t 0x67 6;
  maccfg t 0 (reset_ lor stuff lor coder lor dir);
  t
;;

let%expect_test "MAC-STF-004: a received stuffed bit is dropped and checked" =
  (* IDLE = 0, so LV starts at 0: a held level is a run of ones. *)
  let t = rx_setup () in
  rx_wire t (List.init 7 ~f:(fun _ -> false) @ [ true ]) ~program_samples:6;
  for _ = 1 to 20 do
    (in_pin_of t).(0) := Bits.gnd;
    edge t
  done;
  printf "STFERR after seven ones: %b\n" (stferr t);
  [%expect {|
    ISR bits (1 1 1 1 1 1)
    STFERR after seven ones: true
    |}];
  (* Six ones, a stuffed 0, then a 1 (no transition): the bit after the 0 reaches ISR next. *)
  let t = rx_setup () in
  rx_wire
    t
    (List.init 6 ~f:(fun _ -> false) @ [ true; true ])
    ~program_samples:7;
  printf "STFERR: %b\n" (stferr t);
  [%expect {|
    ISR bits (1 1 1 1 1 1 1)
    STFERR: false
    |}]
;;

let%expect_test "MAC-COD-001, MAC-COD-002: NRZI both ways" =
  let t = create () in
  cfg t 0x68 1;
  maccfg t 0 (reset_ lor coder);
  let levels =
    List.map (bits_lsb_first 0x80) ~f:(fun v ->
      tx t 0 v;
      int t.before.chn_out_pins_s0)
  in
  print_s [%sexp (levels : int list)];
  maccfg t 0 (reset_ lor coder lor dir);
  in_program t (List.map levels ~f:(fun p -> p land 1 = 1));
  [%expect {|
    (1 2 1 2 1 2 1 1)
    ISR bits (0 0 0 0 0 0 0 1)
    |}]
;;

let%expect_test "MAC-CRC-001, MAC-CRC-003, MAC-CRC-004: the 16-bit CRC" =
  let t = create () in
  let crc ?(msb_first = false) ~refin ~poly ~init () =
    crc_setup t ~refin ~poly ~init ~res:0 ~bytes:2;
    maccfg t 0 (reset_ lor crc_en);
    List.iter message ~f:(fun byte ->
      let l = bits_lsb_first byte in
      List.iter (if msb_first then List.rev l else l) ~f:(tx t 0));
    crc_of t
  in
  printf "%04x\n" (crc ~refin:true ~poly:0xA001 ~init:0xFFFF ());
  printf "%04x\n" (crc ~refin:false ~poly:0x8005 ~init:0xFFFF ());
  printf "%04x\n" (crc ~msb_first:true ~refin:false ~poly:0x1021 ~init:0 ());
  printf "%04x\n" (crc ~refin:true ~poly:0x0014 ~init:0x001F ());
  [%expect {|
    4b37
    ecd2
    31c3
    0006
    |}];
  let check = crc ~refin:true ~poly:0xA001 ~init:0xFFFF () in
  List.iter [ 0; 2; 4; 6 ] ~f:(fun v ->
    cfg t 0x5A (v lor 1);
    printf "%04x " (crc_of t));
  print_endline "";
  [%expect {| 4b37 ecd2 b4c8 132d |}];
  (* The payload followed by its complemented CRC leaves the residue. *)
  cfg t 0x5A 1;
  cfg_wide t 0x5F ~bytes:2 0xB001;
  List.iter (bits_lsb_first ~n:16 (check lxor 0xFFFF)) ~f:(tx t 0);
  let residue = crc_of t in
  printf "%04x CRCOK0=%b\n" residue (flag t 0);
  [%expect {| b001 CRCOK0=true |}]
;;

let%expect_test "MAC-CRC-005: CRC_W = 32" =
  let t = create ~crc_w:32 () in
  crc_setup t ~refin:true ~poly:0xEDB88320 ~init:0xFFFFFFFF ~res:0xDEBB20E3 ~bytes:4;
  cfg t 0x5A 5 (* REFIN, XOROUT *);
  maccfg t 0 (reset_ lor crc_en);
  List.iter message ~f:(fun byte -> List.iter (bits_lsb_first byte) ~f:(tx t 0));
  let crc = crc_of t in
  printf "%08x\n" crc;
  List.iter (bits_lsb_first ~n:32 crc) ~f:(tx t 0);
  cfg t 0x5A 1;
  let residue = crc_of t in
  printf "%08x CRCOK0=%b\n" residue (flag t 0);
  [%expect {|
    cbf43926
    debb20e3 CRCOK0=true
    |}]
;;

(* The owner of each unit, probed through the coder: the owner's TX 0 toggles the line. *)
let claims t =
  edge t;
  printf
    "ref=%s flag7=%b own="
    (Array.to_list (claim_refs t.before)
     |> List.map ~f:(fun r -> Int.to_string (int r))
     |> String.concat)
    (flag t 7)
;;

let coder_owner t =
  List.filter (List.range 0 4) ~f:(fun s ->
    (out_bit_of t).(s) := Bits.gnd;
    (* A TX 0 from the owner of the coder is coded as [not LV] = 1 while LV = 0. *)
    edge t;
    let pins =
      [| t.before.chn_out_pins_s0
       ; t.before.chn_out_pins_s1
       ; t.before.chn_out_pins_s2
       ; t.before.chn_out_pins_s3
      |]
    in
    high pins.(s))
;;

let show_claims t =
  claims t;
  printf "coder:%s\n" (Sexp.to_string [%sexp (coder_owner t : int list)])
;;

let%expect_test "MAC-CLM-001 .. MAC-CLM-004: claim, refusal and release" =
  let t = create () in
  let both = stuff lor coder in
  let same_edge l =
    List.iter l ~f:(fun (s, d) ->
      (data_of t).(s) := b 5 d;
      (we_of t).(s) := Bits.vdd);
    edge t
  in
  same_edge [ 0, both; 1, both ];
  show_claims t;
  (* A release is not seen by another claim at the same edge. *)
  same_edge [ 0, 0; 1, coder ];
  show_claims t;
  maccfg t 1 coder;
  show_claims t;
  (* A refused write takes nothing and denies nothing to a higher index. *)
  same_edge [ 0, stuff; 1, 0 ];
  same_edge [ 1, both; 2, coder ];
  show_claims t;
  (* A refused write keeps what [s] owns and still releases a 0 bit. *)
  maccfg t 2 both;
  show_claims t;
  maccfg t 2 stuff;
  show_claims t;
  (* [run] low releases nothing; [srst] does. *)
  maccfg t 3 coder;
  show_claims t;
  (srst_of t).(3) := Bits.vdd;
  edge t;
  show_claims t;
  [%expect {|
    ref=0100 flag7=true own=coder:(0)
    ref=0100 flag7=true own=coder:()
    ref=0000 flag7=false own=coder:(1)
    ref=0100 flag7=true own=coder:(2)
    ref=0110 flag7=true own=coder:(2)
    ref=0110 flag7=true own=coder:()
    ref=0110 flag7=true own=coder:(3)
    ref=0110 flag7=true own=coder:()
    |}]
;;

(* The level of each TX bit from [s]; a stuffed bit is taken as it comes due, shown as [s<level>]. *)
let send t s bits =
  let level (o : _ Mac.O.t) =
    int
      [| o.chn_out_pins_s0; o.chn_out_pins_s1; o.chn_out_pins_s2; o.chn_out_pins_s3 |].(s)
  and stf_we (o : _ Mac.O.t) =
    high [| o.stf_we_s0; o.stf_we_s1; o.stf_we_s2; o.stf_we_s3 |].(s)
  in
  List.concat_map bits ~f:(fun v ->
    tx t s v;
    let sent = Int.to_string (level t.before) in
    if stf_we t.after
    then (
      edge t;
      [ sent; "s" ^ Int.to_string (level t.before) ])
    else [ sent ])
  |> String.concat ~sep:" "
  |> print_endline
;;

let%expect_test "MAC-CLM-005: a new owner finds a clean unit, a re-claim keeps it" =
  let t = create () in
  cfg t 0x67 6 (* B = 1, IDLE = 0 *);
  run t 0 true;
  run t 1 true;
  (* Sequencer 0 leaves LV = 1 and a run of three ones behind. *)
  maccfg t 0 (reset_ lor stuff lor coder);
  send t 0 [ false; true; true; true ];
  maccfg t 0 0;
  (* The new owner's ones are coded from IDLE and stall after six, not three. *)
  maccfg t 1 (stuff lor coder);
  send t 1 (List.init 6 ~f:(fun _ -> true));
  (* A re-claim by the owner mid-run keeps LV and the run count. *)
  send t 1 [ true; true; true ];
  maccfg t 1 (stuff lor coder);
  send t 1 [ true; true; true ];
  [%expect {|
    1 1 1 1
    0 0 0 0 0 0 s1
    1 1 1
    1 1 1 s0
    |}]
;;

let%expect_test "MAC-TMR-001, -005, -006, -007: the deadline timer" =
  let t = create () in
  cfg t 0x56 5;
  cfg t 0x59 ((3 lsl 5) lor 17);
  run t 0 true;
  let trace ?(parked = fun _ -> false) () =
    let traps = ref []
    and irqs = ref [] in
    for r = 1 to 110 do
      run t 0 (not (parked r));
      edge t;
      if high t.before.trap_s0 then traps := r :: !traps;
      if int t.before.irq_set <> 0 then irqs := (r, int t.before.irq_set) :: !irqs
    done;
    printf
      "trap_pc=%d trap %d edges %s irq_set %s\n"
      (int t.before.trap_pc_s0)
      (List.length !traps)
      (match List.rev !traps with
       | [] -> "-"
       | first :: _ -> sprintf "from e+%d to e+%d" first (List.hd_exn !traps))
      (Sexp.to_string [%sexp (List.rev !irqs : (int * int) list)])
  in
  maccfg t 0 reset_;
  trace ();
  (* Parked from e+2 to e+99: the trap waits for the first running edge. *)
  maccfg t 0 reset_;
  trace () ~parked:(fun r -> r >= 2 && r <= 99);
  (* 5'd0 disarms; a reset = 0 write with another bit set does not. *)
  maccfg t 0 reset_;
  maccfg t 0 0;
  trace ();
  maccfg t 0 reset_;
  maccfg t 0 crc_en;
  trace ();
  maccfg t 0 reset_;
  (srst_of t).(0) := Bits.vdd;
  edge t;
  trace ();
  [%expect {|
    trap_pc=17 trap 1 edges from e+5 to e+5 irq_set ((5 8))
    trap_pc=17 trap 96 edges from e+5 to e+100 irq_set ((100 8))
    trap_pc=17 trap 0 edges - irq_set ()
    trap_pc=17 trap 1 edges from e+4 to e+4 irq_set ((4 8))
    trap_pc=17 trap 0 edges - irq_set ()
    |}]
;;

(* USB low speed receive on sequencer 0: D+ is pin 0, D- pin 1, IDLE = 0, B = 8. *)
let j = 0b10
let k = 0b01
let se0 = 0b00

let usb_setup ~tdiv =
  let t = create () in
  cfg t 0x52 tdiv;
  cfg t 0x55 7;
  cfg t 0x54 0x80 (* resync on D+ *);
  cfg t 0x69 0x10;
  cfg t 0x6A 0x80;
  cfg t 0x6B 10;
  cfg t 0x67 6;
  t.i.pin_in := b 16 j;
  maccfg t 0 (reset_ lor stuff lor coder lor dir);
  run t 0 true;
  t
;;

let line t state n =
  t.i.pin_in := b 16 state;
  for _ = 1 to n do
    edge t
  done
;;

let%expect_test "MAC-CLK-002: SOP at 1.5 bit times into SYNC's KK" =
  let t = usb_setup ~tdiv:4 in
  line t j 100;
  List.iter [ k; j; k; j; k; j ] ~f:(fun s -> line t s 32);
  printf "before the last J->K: SOP=%b\n" (sop t);
  t.i.pin_in := b 16 k;
  let first = ref None in
  for r = 0 to 63 do
    edge t;
    if sop t && Option.is_none !first then first := Some r
  done;
  printf "SOP first 1 at t+%d\n" (Option.value_exn !first);
  (* The first bit after it decodes against K: a held K is a 1. *)
  rx t 0 true;
  printf "first bit %d\n" (int t.before.chn_in_bit_s0);
  (* A reset mid-packet clears SOP and ACT keeps a later K from setting it again. *)
  maccfg t 0 (reset_ lor stuff lor coder lor dir);
  line t j 64;
  line t k 64;
  printf "after reset and another long K: SOP=%b\n" (sop t);
  [%expect {|
    before the last J->K: SOP=false
    SOP first 1 at t+49
    first bit 1
    after reset and another long K: SOP=false
    |}]
;;

let%expect_test "MAC-CLK-005, MAC-CLK-007, MAC-CLK-008: EOP and samples in SE0" =
  let t = usb_setup ~tdiv:1 in
  let eops n =
    let count = ref 0
    and was = ref (eop t) in
    t.i.pin_in := b 16 se0;
    for _ = 1 to n do
      edge t;
      if eop t && not !was then incr count;
      was := eop t
    done;
    line t j 3;
    let set = eop t in
    maccfg t 0 (reset_ lor stuff lor coder lor dir);
    edge t;
    printf "SE0 of %d: set %d time(s), EOP=%b, after reset %b\n" n !count set (eop t)
  in
  line t j 20;
  eops 16;
  eops 9;
  eops 1000;
  [%expect {|
    SE0 of 16: set 1 time(s), EOP=true, after reset false
    SE0 of 9: set 0 time(s), EOP=false, after reset false
    SE0 of 1000: set 1 time(s), EOP=true, after reset false
    |}];
  (* A reset during a long SE0 leaves EOP clear to its end. *)
  line t se0 30;
  maccfg t 0 (reset_ lor stuff lor coder lor dir);
  line t se0 100;
  printf "EOP=%b\n" (eop t);
  [%expect {| EOP=false |}];
  (* Nor does a longer EOP_LEN written during an SE0 that already gave its one. *)
  line t j 20;
  line t se0 20;
  maccfg t 0 (reset_ lor stuff lor coder lor dir);
  cfg t 0x6B 40;
  line t se0 60;
  printf "EOP=%b\n" (eop t);
  [%expect {| EOP=false |}];
  cfg t 0x6B 10;
  (* A sample taken in SE0 changes no CRC, and ISR takes the raw bit. *)
  line t j 20;
  crc_setup t ~refin:true ~poly:0xA001 ~init:0xFFFF ~res:0xFFFF ~bytes:2;
  maccfg t 0 (reset_ lor crc_en lor coder lor dir);
  t.i.pin_in := b 16 se0;
  rx t 0 false;
  printf "in=%d " (int t.before.chn_in_bit_s0);
  rx t 0 true;
  printf "in=%d " (int t.before.chn_in_bit_s0);
  printf "crc=%04x\n" (crc_of t);
  [%expect {| in=0 in=1 crc=ffff |}]
;;

let%expect_test "MAC-RST-002: srst drops units, claims and the deadline" =
  let t = stuffing_setup () in
  cfg t 0x56 200;
  maccfg t 0 (reset_ lor crc_en lor stuff lor coder);
  run t 0 true;
  (* Into the middle of a stall. *)
  ignore (out_program t (List.take usb_bits 6) ~edges:52 : int array);
  maccfg t 1 (stuff lor coder);
  edge t;
  printf "claim_ref1=%d tick0=%d\n" (int t.before.claim_ref_s1) (int t.before.tick_en_s0);
  (srst_of t).(0) := Bits.vdd;
  edge t;
  maccfg t 1 (stuff lor coder);
  edge t;
  printf
    "claim_ref1=%d tick0=%d flags=%02x crc=%04x\n"
    (int t.before.claim_ref_s1)
    (int t.before.tick_en_s0)
    (flags t)
    (int t.before.mac_crc);
  let traps = ref 0 in
  for _ = 1 to 300 do
    edge t;
    if high t.before.trap_s0 then incr traps
  done;
  printf "traps=%d\n" !traps;
  [%expect {|
    OUT at  (0 8 16 24 32 40)
    tick_en=0 at 48..51 (4 edges)
    stf_we at (48)
    pins     (2 2 2 2 2 2 1)
    claim_ref1=1 tick0=0
    claim_ref1=0 tick0=1 flags=0f crc=0000
    traps=0
    |}]
;;

let%expect_test "MAC-RST-001: clear mid-stall with a deadline running" =
  let t = stuffing_setup () in
  cfg t 0x56 200;
  cfg t 0x59 ((3 lsl 5) lor 17);
  maccfg t 0 (reset_ lor crc_en lor stuff lor coder);
  run t 0 true;
  ignore (out_program t (List.take usb_bits 6) ~edges:52 : int array);
  maccfg t 1 (stuff lor coder);
  let show () =
    let o = t.before in
    edge t;
    printf
      "tick=%d flags=%02x crc=%04x ref1=%d trap=%d stf_we=%d irq=%d trap_pc=%d\n"
      (int o.tick_en_s0)
      (flags t)
      (int o.mac_crc)
      (int o.claim_ref_s1)
      (int o.trap_s0)
      (int o.stf_we_s0)
      (int o.irq_set)
      (int o.trap_pc_s0)
  in
  show ();
  t.i.clear := Bits.vdd;
  edge t;
  t.i.clear := Bits.gnd;
  show ();
  let traps = ref 0 in
  for _ = 1 to 300 do
    edge t;
    if high t.before.trap_s0 then incr traps
  done;
  printf "traps=%d\n" !traps;
  [%expect {|
    OUT at  (0 8 16 24 32 40)
    tick_en=0 at 48..51 (4 edges)
    stf_we at (48)
    pins     (2 2 2 2 2 2 1)
    tick=0 flags=8e crc=03ff ref1=1 trap=0 stf_we=0 irq=0 trap_pc=17
    tick=1 flags=0f crc=0000 ref1=0 trap=0 stf_we=0 irq=0 trap_pc=0
    traps=0
    |}]
;;
