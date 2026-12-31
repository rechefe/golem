(* Designer's unit tests for the chip top (spec/top.md TOP-xxx) and its configuration decode
   (HST-MAP-004). The end-to-end tests drive nothing but the Tiny Tapeout ports, as a host on
   the SPI link would. *)

open! Core
open! Hardcaml
module Top = Golem.Top
module Cfg_decode = Golem.Cfg_decode
module Sim = Cyclesim.With_interface (Top.I) (Top.O)
module Circuit_top = Circuit.With_interface (Top.I) (Top.O)

(* -- Port-level driver ------------------------------------------------------------------- *)

let half = 4 (* TOP-CLK-004's minimum SCK level width. *)
let csn_bit = 0
let sck_bit = 1
let mosi_bit = 2

let inputs sim : _ Top.I.t = Cyclesim.inputs sim
let outputs sim : _ Top.O.t = Cyclesim.outputs ~clock_edge:Before sim
let step sim n = for _ = 1 to n do Cyclesim.cycle sim done

let set_bit port ~bit value =
  let mask = 1 lsl bit in
  let current = Bits.to_int !port in
  port := Bits.of_int ~width:8 (if value then current lor mask else current land lnot mask)
;;

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  let sim = Sim.create (Top.create scope) in
  let i = inputs sim in
  i.ena := Bits.vdd;
  i.uio_in := Bits.zero 8;
  i.ui_in := Bits.of_int ~width:8 (1 lsl csn_bit);
  i.rst_n := Bits.gnd;
  step sim 3;
  i.rst_n := Bits.vdd;
  step sim 4;
  sim
;;

(* One SPI mode-0 frame; returns the byte MISO carried during each byte sent. *)
let frame sim bytes =
  let i = inputs sim in
  set_bit i.ui_in ~bit:csn_bit false;
  step sim half;
  let received =
    List.map bytes ~f:(fun byte ->
      List.fold (List.range ~stride:(-1) 7 (-1)) ~init:0 ~f:(fun acc k ->
        set_bit i.ui_in ~bit:mosi_bit ((byte lsr k) land 1 = 1);
        set_bit i.ui_in ~bit:sck_bit false;
        step sim half;
        let miso = (Bits.to_int !((outputs sim).uo_out) lsr 3) land 1 in
        set_bit i.ui_in ~bit:sck_bit true;
        step sim half;
        (acc lsl 1) lor miso))
  in
  set_bit i.ui_in ~bit:sck_bit false;
  step sim half;
  set_bit i.ui_in ~bit:csn_bit true;
  step sim half;
  received
;;

let write sim addr data = ignore (frame sim (addr :: data) : int list)

let read sim addr n =
  List.tl_exn (frame sim ((0x80 lor addr) :: List.init n ~f:(fun _ -> 0)))
;;

(* [words] into sequencer [s]'s 32-word bank (PMEM pointer and data window). *)
let load sim ~s words =
  write sim 0x70 [ s * 32 ];
  write sim 0x71 (List.concat_map words ~f:(fun w -> [ w lsr 8; w land 0xff ]))
;;

let run sim mask = write sim 0x10 [ mask ]

(* Instruction words (spec/seq.md SEQ-ENC-002). *)
let jmp addr = addr
let in_x_32 = (2 lsl 13) lor (1 lsl 5)
let out_x_32 = (3 lsl 13) lor (2 lsl 5)
let push_block = (4 lsl 13) lor (1 lsl 5)
let pull_block = (4 lsl 13) lor (1 lsl 7) lor (1 lsl 5)
let mov_pins_x = (5 lsl 13) lor 1
let mov_pins_pins = 5 lsl 13
let irq_set i = (6 lsl 13) lor (i lsl 3)
let set_pins imm = (7 lsl 13) lor imm
let set_pindirs imm = (7 lsl 13) lor (1 lsl 5) lor imm
let set_x imm = (7 lsl 13) lor (2 lsl 5) lor imm

let show sim =
  let o = outputs sim in
  printf
    "uo_out=%02x uio_out=%02x uio_oe=%02x\n"
    (Bits.to_int !(o.uo_out))
    (Bits.to_int !(o.uio_out))
    (Bits.to_int !(o.uio_oe))
;;

(* -- End to end -------------------------------------------------------------------------- *)

let%expect_test "host link and output pin map: ID on uo_out[3], output pin space indices \
                 0..13 on uio_out and uo_out[1,2,4..7] (TOP-PIN-002, TOP-PIN-006)" =
  let sim = create_sim () in
  print_s [%sexp (read sim 0x00 1 : int list)];
  (* One output invert bit at a time (SEQ-PIN-008): index k is then the only pin at 1. *)
  for k = 0 to 13 do
    write sim 0x41 [ (1 lsl k) land 0xff ];
    write sim 0x42 [ (1 lsl k) lsr 8 ];
    printf "index %2d: " k;
    show sim
  done;
  [%expect
    {|
    (71)
    index  0: uo_out=00 uio_out=01 uio_oe=00
    index  1: uo_out=00 uio_out=02 uio_oe=00
    index  2: uo_out=00 uio_out=04 uio_oe=00
    index  3: uo_out=00 uio_out=08 uio_oe=00
    index  4: uo_out=00 uio_out=10 uio_oe=00
    index  5: uo_out=00 uio_out=20 uio_oe=00
    index  6: uo_out=00 uio_out=40 uio_oe=00
    index  7: uo_out=00 uio_out=80 uio_oe=00
    index  8: uo_out=02 uio_out=00 uio_oe=00
    index  9: uo_out=04 uio_out=00 uio_oe=00
    index 10: uo_out=10 uio_out=00 uio_oe=00
    index 11: uo_out=20 uio_out=00 uio_oe=00
    index 12: uo_out=40 uio_out=00 uio_oe=00
    index 13: uo_out=80 uio_out=00 uio_oe=00
    |}]
;;

let%expect_test "a host byte write to PMAP_OUT moves the OUT group a loaded program drives \
                 (HST-MAP-004)" =
  let sim = create_sim () in
  load sim ~s:0 [ set_x 31; mov_pins_x; jmp 2 ];
  write sim 0x20 [ 0x21 ];
  print_s [%sexp (read sim 0x20 1 : int list)];
  run sim 1;
  step sim 8;
  show sim;
  [%expect
    {|
    (0)
    uo_out=00 uio_out=06 uio_oe=00
    |}]
;;

let%expect_test "a word goes host -> TX FIFO -> sequencer -> RX FIFO -> host" =
  let sim = create_sim () in
  load sim ~s:2 [ pull_block; out_x_32; in_x_32; push_block; jmp 0 ];
  run sim 0b100;
  write sim 0x76 [ 0xDE; 0xAD; 0xBE; 0xEF ];
  step sim 16;
  print_s [%sexp (List.map (read sim 0x7A 4) ~f:(sprintf "%02x") : string list)];
  [%expect {| (de ad be ef) |}]
;;

(* #313: the gate that keeps unwritten (X at gate level) program words out of the decode of a
   stopped sequencer. Two-state simulation has no X, so this reads the gated nets. *)
let%expect_test "a stopped sequencer's instruction word is zero; a running one reads its \
                 program"
  =
  let scope = Scope.create ~flatten_design:true () in
  let sim = Sim.create ~config:Cyclesim.Config.trace_all (Top.create scope) in
  let i = inputs sim in
  i.ena := Bits.vdd;
  i.ui_in := Bits.of_int ~width:8 (1 lsl csn_bit);
  i.rst_n := Bits.vdd;
  step sim 4;
  List.iter [ 0; 1; 2; 3 ] ~f:(fun s -> load sim ~s [ irq_set 7 ]);
  let show () =
    let words =
      List.init 4 ~f:(fun s ->
        Cyclesim.lookup_node_or_reg_by_name sim (sprintf "instr_gated_s%d" s)
        |> Option.value_exn
        |> Cyclesim.Node.to_int
        |> sprintf "%04x")
    in
    print_s [%sexp (words : string list)]
  in
  show ();
  run sim 0b0101;
  show ();
  [%expect
    {|
    (0000 0000 0000 0000)
    (c038 0000 c038 0000)
    |}]
;;

(* Cycle 0 is the first cycle in which the pad carries the new value; the result is the first
   cycle in which [uio_out] does (TOP-LAT-002's pad-to-pad count, SEQ-PIN-013's d + 1). *)
let pad_to_pad sim port ~pad ~out =
  let value () = (Bits.to_int !((outputs sim).uio_out) lsr out) land 1 in
  set_bit port ~bit:pad false;
  step sim 6;
  set_bit port ~bit:pad true;
  let rec go cycle =
    Cyclesim.cycle sim;
    if value () = 1
    then cycle
    else if cycle > 8
    then failwithf "pad %d never reached uio_out[%d]" pad out ()
    else go (cycle + 1)
  in
  let cycles = go 0 in
  set_bit port ~bit:pad false;
  cycles
;;

(* Sequencer 0 applies [MOV pins, pins] every cycle; OUT group = uio[7:0], IN base
   [in_base], 8 pins wide. *)
let mirror ~in_base ~sdepth1 =
  let sim = create_sim () in
  load sim ~s:0 (List.init 32 ~f:(fun _ -> mov_pins_pins));
  write sim 0x20 [ 0x80 ];
  write sim 0x22 [ 0x80 lor in_base ];
  if sdepth1
  then (
    write sim 0x45 [ 0xff ];
    write sim 0x46 [ 0x1f ]);
  run sim 1;
  step sim 4;
  sim
;;

let%expect_test "every protocol input pin reaches the input pin space at its own index, \
                 pad to pad in d + 1 cycles (TOP-PIN-005, TOP-LAT-002, TOP-SYN-003)" =
  List.iter [ false; true ] ~f:(fun sdepth1 ->
    let low = mirror ~in_base:0 ~sdepth1 in
    let uio =
      List.init 8 ~f:(fun k -> pad_to_pad low (inputs low).uio_in ~pad:k ~out:k)
    in
    let high = mirror ~in_base:8 ~sdepth1 in
    (* [ui_in[7:3]] are input indices 8..12. *)
    let ui =
      List.init 5 ~f:(fun k -> pad_to_pad high (inputs high).ui_in ~pad:(k + 3) ~out:k)
    in
    print_s
      [%message
        (if sdepth1 then "d = 1" else "d = 2 (reset)")
          ~uio_in:(uio : int list)
          ~ui_in_7_3:(ui : int list)]);
  [%expect
    {|
    ("d = 2 (reset)" (uio_in (3 3 3 3 3 3 3 3)) (ui_in_7_3 (3 3 3 3 3)))
    ("d = 1" (uio_in (2 2 2 2 2 2 2 2)) (ui_in_7_3 (2 2 2 2 2)))
    |}]
;;

let%expect_test "rst_n low during cycle 0 has every output low from cycle 3, and they stay \
                 low (TOP-RST-001, TOP-RST-002, TOP-RST-003, TOP-RST-004, TOP-RST-007, \
                 TOP-SYN-002, TOP-PIN-003)" =
  let sim = create_sim () in
  load sim ~s:0 [ set_pindirs 31; set_pins 31; irq_set 0; jmp 3 ];
  write sim 0x21 [ 0x80 ];
  write sim 0x42 [ 0x3f ];
  write sim 0x14 [ 0x08 ];
  run sim 1;
  step sim 12;
  let i = inputs sim in
  i.rst_n := Bits.gnd;
  for cycle = 0 to 3 do
    Cyclesim.cycle sim;
    printf "cycle %d: " cycle;
    show sim
  done;
  i.rst_n := Bits.vdd;
  step sim 20;
  show sim;
  [%expect
    {|
    cycle 0: uo_out=f7 uio_out=1f uio_oe=1f
    cycle 1: uo_out=f7 uio_out=1f uio_oe=1f
    cycle 2: uo_out=f7 uio_out=1f uio_oe=1f
    cycle 3: uo_out=00 uio_out=00 uio_oe=00
    uo_out=00 uio_out=00 uio_oe=00
    |}]
;;

(* -- The MAC-assist units (spec/seq.md, "SEQ-MAC") ---------------------------------------- *)

let wait_pin idx = (1 lsl 13) lor (1 lsl 7) lor idx
let wait_macflag idx = (1 lsl 13) lor (1 lsl 7) lor (2 lsl 5) lor idx
let jmp_x_dec addr = (2 lsl 5) lor addr
let jmp_macflag i addr = ((0x10 lor i) lsl 8) lor (7 lsl 5) lor addr
let in_pins_1 = (2 lsl 13) lor 1
let out_pins_1 = (3 lsl 13) lor 1
let mov_isr_mac_crc = (5 lsl 13) lor (4 lsl 5) lor 5
let set_maccfg imm = (7 lsl 13) lor (5 lsl 5) lor imm

(* Input pin 5 holds a loaded program at its [wait_pin 5] until the trace starts. *)
let go sim = set_bit (inputs sim).uio_in ~bit:5 true

(* [uio_out land mask], one hex digit a cycle, earliest first. *)
let trace sim ~mask n =
  let digits = Buffer.create n in
  for _ = 1 to n do
    Cyclesim.cycle sim;
    let value = Bits.to_int !((outputs sim).uio_out) land mask in
    Buffer.add_string digits (sprintf "%x" value)
  done;
  Buffer.contents digits
;;

let%expect_test "TDIV_INT slows one sequencer's ticks and no other's: the dividers drive tick_en" =
  let sim = create_sim () in
  let prog = [ set_pins 1; set_pins 0; jmp 0 ] in
  load sim ~s:0 prog;
  load sim ~s:2 prog;
  write sim 0x21 [ 0x10 ];
  write sim 0x31 [ 0x12 ];
  write sim 0x50 [ 2 ];
  write sim 0x52 [ 3 ];
  run sim 0b101;
  step sim 4;
  print_endline (trace sim ~mask:1 27);
  print_endline (trace sim ~mask:4 27);
  [%expect
    {|
    100100100100100100100100100
    000000444000000444000000444
    |}]
;;

let%expect_test "OUT pins, 1 reaches the pins through the NRZI coder (SEQ-MAC-002)" =
  let sim = create_sim () in
  load sim ~s:0
    [ wait_pin 5; set_maccfg 18; pull_block; set_x 7; out_pins_1; jmp_x_dec 4; jmp 6 ];
  write sim 0x20 [ 0x20 ];
  write sim 0x68 [ 0x01 ];
  write sim 0x74 [ 0; 0; 0; 0x80 ];
  run sim 1;
  go sim;
  print_endline (trace sim ~mask:3 26);
  [%expect {| 00000001122112211221111111 |}]
;;

let%expect_test "IN pins, 1 takes the decoded bit and MOV reads the CRC of those bits \
                 (SEQ-MAC-003)" =
  let sim = create_sim () in
  set_bit (inputs sim).uio_in ~bit:4 true;
  load sim ~s:2
    [ wait_pin 5
    ; set_maccfg 27
    ; set_x 7
    ; in_pins_1
    ; jmp_x_dec 3
    ; push_block
    ; mov_isr_mac_crc
    ; push_block
    ; jmp 8
    ];
  write sim 0x32 [ 0x14 ];
  write sim 0x68 [ 0x01 ];
  write sim 0x50 [ 2 ];
  write sim 0x5A [ 0x01 ];
  write sim 0x5B [ 0x01 ];
  write sim 0x5C [ 0xA0 ];
  write sim 0x6C [ 2 ];
  run sim 0b100;
  go sim;
  step sim 30;
  print_s [%sexp (List.map (read sim 0x7A 8) ~f:(sprintf "%02x") : string list)];
  [%expect {| (fe 00 00 00 00 00 80 81) |}]
;;

let%expect_test "a stuffed bit reaches the pins while the program waits (SEQ-MAC-005)" =
  let sim = create_sim () in
  (* One bit every [B] = [BT] + 1 = 4 cycles: [OUT] with a delay of 2, then [JMP]. *)
  load sim ~s:0 [ wait_pin 5; set_maccfg 20; pull_block; (2 lsl 8) lor out_pins_1; jmp 3 ];
  write sim 0x20 [ 0x10 ];
  write sim 0x55 [ 3 ];
  write sim 0x67 [ 3 ];
  write sim 0x74 [ 0xff; 0xff; 0xff; 0xff ];
  run sim 1;
  go sim;
  print_endline (trace sim ~mask:1 40);
  [%expect {| 0000001111111111110000111111111111000011 |}]
;;

let%expect_test "a deadline trap moves a blocked sequencer to TMR_TRAP and raises its IRQ \
                 (SEQ-MAC-006)" =
  let sim = create_sim () in
  load sim ~s:1 [ set_maccfg 16; wait_pin 5; jmp 2; jmp 3; set_pins 1; jmp 5 ];
  write sim 0x29 [ 0x11 ];
  write sim 0x50 [ 1 ];
  write sim 0x56 [ 200 ];
  write sim 0x59 [ (3 lsl 5) lor 4 ];
  run sim 0b10;
  show sim;
  step sim 200;
  show sim;
  print_s [%sexp (read sim 0x12 1 : int list)];
  [%expect
    {|
    uo_out=00 uio_out=00 uio_oe=00
    uo_out=00 uio_out=02 uio_oe=00
    (8)
    |}]
;;

let%expect_test "a sequencer reads its own refused claim as MAC flag 7, and not another's \
                 (SEQ-JMP-005)" =
  let sim = create_sim () in
  load sim ~s:0 [ set_maccfg 2; wait_pin 5; jmp_macflag 7 4; jmp 3; set_pins 1; jmp 5 ];
  load sim ~s:1 [ set_maccfg 2; jmp_macflag 7 3; jmp 2; set_pins 1; jmp 4 ];
  write sim 0x21 [ 0x10 ];
  write sim 0x29 [ 0x11 ];
  run sim 0b01;
  run sim 0b11;
  go sim;
  step sim 20;
  show sim;
  [%expect {| uo_out=00 uio_out=02 uio_oe=00 |}]
;;

let%expect_test "the packet detector reads the input pins: an SE0 ends a WAIT on EOP \
                 (SEQ-MAC-004)" =
  let sim = create_sim () in
  set_bit (inputs sim).uio_in ~bit:6 true;
  load sim ~s:0 [ wait_macflag 5; set_pins 1; jmp 2 ];
  write sim 0x21 [ 0x10 ];
  write sim 0x69 [ 0x76 ];
  write sim 0x6B [ 4 ];
  write sim 0x6A [ 0x80 ];
  run sim 1;
  step sim 20;
  show sim;
  set_bit (inputs sim).uio_in ~bit:6 false;
  step sim 12;
  show sim;
  [%expect
    {|
    uo_out=00 uio_out=00 uio_oe=00
    uo_out=00 uio_out=01 uio_oe=00
    |}]
;;

(* -- Netlist structure ------------------------------------------------------------------- *)

let circuit () =
  let scope = Scope.create ~flatten_design:true () in
  Circuit_top.create_exn ~name:Top.module_name (Top.create scope)
;;

type source =
  | Input of string * int
  | Flop of Signal.t * int
  | Other

(* What drives bit [bit] of [signal], looking through wiring only (no cell). *)
let rec resolve (signal : Signal.t) bit =
  match signal with
  | Wire { driver; _ } ->
    (match !driver with
     | Empty -> Input (List.hd_exn (Signal.names signal), bit)
     | driver -> resolve driver bit)
  | Select { arg; low; _ } -> resolve arg (low + bit)
  | Cat { args; _ } ->
    let rec find bit = function
      | [] -> failwith "bit out of range"
      | arg :: rest ->
        let w = Signal.width arg in
        if bit < w then resolve arg bit else find (bit - w) rest
    in
    find bit (List.rev args)
  | Reg _ -> Flop (signal, bit)
  | _ -> Other
;;

let bits_of signal = List.init (Signal.width signal) ~f:(resolve signal)

type reader =
  | Data of Signal.t * int (* A flip-flop's data pin, with no cell in front. *)
  | Gated_data (* A data pin behind the cell a synchronous clear or an enable becomes. *)
  | Control
  | Logic
  | Pad
[@@deriving sexp_of]

let always_on (s : Signal.t) =
  match s with
  | Empty -> true
  | Const { constant; _ } -> Bits.to_bool constant
  | _ -> false
;;

(* Every reader of every bit, keyed by the input pad or flip-flop bit it reads. *)
let readers circuit =
  let table = Hashtbl.Poly.create () in
  let note source reader =
    let key =
      match source with
      | Input (name, bit) -> Some (`Input (name, bit))
      | Flop (flop, bit) ->
        Some (`Flop (Signal.Uid.to_int (Signal.uid flop), bit))
      | Other -> None
    in
    Option.iter key ~f:(fun key -> Hashtbl.add_multi table ~key ~data:reader)
  in
  let nodes =
    Signal_graph.filter (Circuit.signal_graph circuit) ~f:(fun _ -> true)
  in
  List.iter nodes ~f:(fun node ->
    match (node : Signal.t) with
    | Empty | Const _ | Wire _ | Select _ | Cat _ -> ()
    | Reg { d; register; _ } ->
      let gated =
        (not (Signal.is_empty register.reg_clear))
        || not (always_on register.reg_enable)
      in
      List.iteri (bits_of d) ~f:(fun bit source ->
        note source (if gated then Gated_data else Data (node, bit)));
      List.iter
        [ register.reg_reset; register.reg_clear; register.reg_enable ]
        ~f:(fun control ->
          if not (Signal.is_empty control)
          then List.iter (bits_of control) ~f:(fun source -> note source Control))
    | _ ->
      List.iter (Signal.Type.Deps.to_list node) ~f:(fun dep ->
        List.iter (bits_of dep) ~f:(fun source -> note source Logic)));
  List.iter (Circuit.outputs circuit) ~f:(fun port ->
    List.iter (bits_of port) ~f:(fun source -> note source Pad));
  fun key -> Option.value (Hashtbl.find table key) ~default:[]
;;

let kind = function
  | Data _ -> "flop-data"
  | Gated_data -> "gated-flop-data"
  | Control -> "control"
  | Logic -> "logic"
  | Pad -> "pad"
;;

let%expect_test "every output bit is a flip-flop's output, with no cell after it \
                 (TOP-LAT-001)" =
  List.iter (Circuit.outputs (circuit ())) ~f:(fun port ->
    let flops =
      List.count (bits_of port) ~f:(function
        | Flop _ -> true
        | Input _ | Other -> false)
    in
    print_s
      [%message
        (List.hd_exn (Signal.names port))
          ~bits:(Signal.width port : int)
          (flops : int)]);
  [%expect
    {|
    (uo_out (bits 8) (flops 8))
    (uio_out (bits 8) (flops 8))
    (uio_oe (bits 8) (flops 8))
    |}]
;;

let%expect_test "every external input goes straight to a flip-flop data pin and nowhere \
                 else; ena is unread (TOP-SYN-001, TOP-ENA-001)" =
  let circuit = circuit () in
  let readers = readers circuit in
  List.iter [ "ena", 1; "rst_n", 1; "ui_in", 8; "uio_in", 8 ] ~f:(fun (name, width) ->
    let kinds =
      List.init width ~f:(fun bit ->
        List.map (readers (`Input (name, bit))) ~f:kind
        |> List.dedup_and_sort ~compare:String.compare
        |> String.concat ~sep:"+")
    in
    print_s [%message name ~readers_per_bit:(kinds : string list)]);
  [%expect
    {|
    (ena (readers_per_bit ("")))
    (rst_n (readers_per_bit (flop-data)))
    (ui_in
     (readers_per_bit
      (flop-data flop-data flop-data flop-data flop-data flop-data flop-data
       flop-data)))
    (uio_in
     (readers_per_bit
      (flop-data flop-data flop-data flop-data flop-data flop-data flop-data
       flop-data)))
    |}]
;;

let%expect_test "rst_n, CSn, SCK and MOSI pass exactly two flip-flops before their first \
                 reader (TOP-SYN-002)" =
  let readers = readers (circuit ()) in
  let rec stages key =
    match readers key with
    | [ Data (flop, bit) ] ->
      1 + stages (`Flop (Signal.Uid.to_int (Signal.uid flop), bit))
    | _ -> 0
  in
  List.iter [ "rst_n", 0; "ui_in", 0; "ui_in", 1; "ui_in", 2 ] ~f:(fun (name, bit) ->
    printf "%s[%d]: %d\n" name bit (stages (`Input (name, bit))));
  [%expect
    {|
    rst_n[0]: 2
    ui_in[0]: 2
    ui_in[1]: 2
    ui_in[2]: 2
    |}]
;;

let%expect_test "clk is the only clock and no flip-flop has an asynchronous reset \
                 (TOP-CLK-001, TOP-CLK-003)" =
  let clocks, resets =
    Signal_graph.filter (Circuit.signal_graph (circuit ())) ~f:Signal.Type.is_reg
    |> List.map ~f:(fun (node : Signal.t) ->
      match node with
      | Reg { register; _ } ->
        let clock =
          match resolve register.reg_clock 0 with
          | Input (name, _) -> name
          | Flop _ | Other -> "not an input"
        in
        clock, not (Signal.is_empty register.reg_reset)
      | _ -> failwith "not a register")
    |> List.unzip
  in
  print_s
    [%message
      ""
        ~clocks:(List.dedup_and_sort clocks ~compare:String.compare : string list)
        ~async_resets:(List.count resets ~f:Fn.id : int)];
  [%expect {| ((clocks (clk)) (async_resets 0)) |}]
;;

(* -- Configuration decode ---------------------------------------------------------------- *)

(* For each host address that writes a configuration word, the word bit each byte bit
   (7 first) lands in, "-" for a reserved bit. *)
let%expect_test "the host's configuration bytes land in the packed words' fields \
                 (HST-MAP-004)" =
  let open Signal in
  let cfg_addr = input "cfg_addr" 7 in
  let cfg_wdata = input "cfg_wdata" 8 in
  let base = input "base" 1 in
  let seq_current = repeat base Golem.Seq_core.Cfg.width in
  let pin_current = repeat base Golem.Seq_pins.Pin_cfg.width in
  let seqs =
    List.init 4 ~f:(fun s ->
      Cfg_decode.seq_write ~s ~cfg_we:vdd ~cfg_addr ~cfg_wdata ~current:seq_current)
  in
  let pin =
    Cfg_decode.pin_write ~cfg_we:vdd ~cfg_addr ~cfg_wdata ~current:pin_current
  in
  let blocks = seqs @ [ pin ] in
  let sim =
    Cyclesim.create
      (Circuit.create_exn
         ~name:"decode"
         (List.concat_mapi blocks ~f:(fun n (we, word) ->
            [ output (sprintf "we%d" n) we; output (sprintf "word%d" n) word ])))
  in
  let drive name width v = Cyclesim.in_port sim name := Bits.of_int ~width v in
  let out name = !(Cyclesim.out_port sim name) in
  let changed n =
    let bits = Bits.to_string (out (sprintf "word%d" n)) |> String.rev |> String.to_list in
    let base = Char.of_int_exn (48 + Bits.to_int !(Cyclesim.in_port sim "base")) in
    List.filter_mapi bits ~f:(fun i c -> Option.some_if (not (Char.equal c base)) i)
  in
  let hits = Array.create ~len:5 [] in
  for addr = 0 to 127 do
    drive "cfg_addr" 7 addr;
    let selected =
      drive "base" 1 0;
      drive "cfg_wdata" 8 0;
      Cyclesim.cycle sim;
      List.filter (List.range 0 5) ~f:(fun n -> Bits.to_bool (out (sprintf "we%d" n)))
    in
    List.iter selected ~f:(fun n ->
      hits.(n) <- addr :: hits.(n);
      (* Writing a 1 into an all-zero word and a 0 into an all-one word move the same bit. *)
      let landing =
        List.map (List.range ~stride:(-1) 7 (-1)) ~f:(fun k ->
          drive "base" 1 0;
          drive "cfg_wdata" 8 (1 lsl k);
          Cyclesim.cycle sim;
          let set = changed n in
          drive "base" 1 1;
          drive "cfg_wdata" 8 (0xff lxor (1 lsl k));
          Cyclesim.cycle sim;
          let cleared = changed n in
          if not ([%equal: int list] set cleared)
          then raise_s [%message (addr : int) (set : int list) (cleared : int list)];
          match set with
          | [] -> "-"
          | [ i ] -> Int.to_string i
          | _ -> raise_s [%message "one byte bit moved several" (set : int list)])
      in
      if n = 0 || n = 4
      then printf "0x%02x: %s\n" addr (String.concat ~sep:" " landing))
  done;
  Array.iteri hits ~f:(fun n addrs ->
    printf
      "%s: %s\n"
      (if n < 4 then sprintf "seq %d" n else "pins")
      (String.concat ~sep:" " (List.rev_map addrs ~f:(sprintf "0x%02x"))));
  [%expect {|
    0x20: 7 6 5 4 3 2 1 0
    0x21: 15 14 13 12 11 10 9 8
    0x22: 23 22 21 20 19 18 17 16
    0x23: 31 30 29 28 27 26 25 24
    0x24: - 44 32 38 37 36 35 34
    0x25: - 45 33 43 42 41 40 39
    0x26: - - - - - - - -
    0x27: - - - - - - - -
    0x40: 7 6 5 4 3 2 1 0
    0x41: 15 14 13 12 11 10 9 8
    0x42: - - 21 20 19 18 17 16
    0x43: 29 28 27 26 25 24 23 22
    0x44: - - - 34 33 32 31 30
    0x45: 42 41 40 39 38 37 36 35
    0x46: - - - 47 46 45 44 43
    0x47: - - - - - - - -
    seq 0: 0x20 0x21 0x22 0x23 0x24 0x25 0x26 0x27
    seq 1: 0x28 0x29 0x2a 0x2b 0x2c 0x2d 0x2e 0x2f
    seq 2: 0x30 0x31 0x32 0x33 0x34 0x35 0x36 0x37
    seq 3: 0x38 0x39 0x3a 0x3b 0x3c 0x3d 0x3e 0x3f
    pins: 0x40 0x41 0x42 0x43 0x44 0x45 0x46 0x47
    |}]
;;
