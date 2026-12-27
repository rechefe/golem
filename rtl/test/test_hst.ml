(* Designer's unit tests for the host SPI link (spec/hst.md, the HST-* requirements, issue
   #180). Not exhaustive; see test_seq_core.ml's header for what that means here - this file
   checks a representative trace per requirement group rather than every clause of every
   Acceptance.

   The link is oversampled (HST-FRM-001's *sample cycle* notion), so every test below drives SCK and
   CSn directly at the cycle grain via [clock_bit]/[transfer] rather than via a byte-level
   bus-functional model: that is the whole of what this block does, and a higher-level driver
   would hide exactly the timing this file exists to check. [half] is the half-period in
   cycles; HST-FRM-002's clause 1 requires >= 4 (SCK_MIN), and every test here uses the
   minimum unless checking a slower waveform is the point. *)

open! Core
open! Hardcaml
module Hst = Golem.Hst
module Seq_array = Golem.Seq_array
module Sim = Cyclesim.With_interface (Hst.I) (Hst.O)

let create_sim () =
  let scope = Scope.create ~flatten_design:true () in
  Sim.create ~config:Cyclesim.Config.trace_all (Hst.create scope)
;;

(* The write-commit strobes (cfg_we, pmem_we, host_tx_push_*, host_rx_pop_*, irq_host_clr,
   fifo_err_clr_* ) and the bus they ride (cfg_addr/cfg_wdata/pmem_waddr/pmem_wdata/
   host_tx_data) are combinational in [bitcnt] (HST-FRM-005's byte-commit edge), and [bitcnt]
   is itself reset by that same strobe's own condition. `Cyclesim.outputs`'s default
   [~clock_edge:Side.After] settles its combinational outputs *after* this call's register
   updates, so re-deriving an expression like [cfg_we] that way reads [bitcnt] already reset to
   0 and the strobe cancels itself - every cycle would read it as 0. [Side.Before] settles the
   same expression from the registers' state *entering* this call, which is what a real
   synchronous consumer samples and what the Strobe convention (spec/hst.md Definitions) means
   by "1 during cycle p" for the sample cycle p this call's `Cyclesim.cycle` advances past.
   Every probe of one of those signals in this file reads it from the `ob` this returns, not
   from the ordinary, [After]-side `o`. *)
let outputs_before sim = Cyclesim.outputs ~clock_edge:Side.Before sim

let b n v = Bits.of_int ~width:n v

let default_inputs (i : _ Hst.I.t) =
  i.csn := Bits.vdd;
  i.sck := Bits.gnd;
  i.mosi := Bits.gnd;
  i.irq_flags := b 8 0;
  i.parked_s0 := Bits.gnd;
  i.parked_s1 := Bits.gnd;
  i.parked_s2 := Bits.gnd;
  i.parked_s3 := Bits.gnd;
  i.stalled_s0 := Bits.gnd;
  i.stalled_s1 := Bits.gnd;
  i.stalled_s2 := Bits.gnd;
  i.stalled_s3 := Bits.gnd;
  i.stall_cause_s0 := b 4 0;
  i.stall_cause_s1 := b 4 0;
  i.stall_cause_s2 := b 4 0;
  i.stall_cause_s3 := b 4 0;
  i.tx_level_s0 := b 4 0;
  i.tx_level_s1 := b 4 0;
  i.tx_level_s2 := b 4 0;
  i.tx_level_s3 := b 4 0;
  i.rx_level_s0 := b 4 0;
  i.rx_level_s1 := b 4 0;
  i.rx_level_s2 := b 4 0;
  i.rx_level_s3 := b 4 0;
  i.fifo_err_s0 := b 4 0;
  i.fifo_err_s1 := b 4 0;
  i.fifo_err_s2 := b 4 0;
  i.fifo_err_s3 := b 4 0;
  i.host_rx_data_s0 := b 32 0;
  i.host_rx_data_s1 := b 32 0;
  i.host_rx_data_s2 := b 32 0;
  i.host_rx_data_s3 := b 32 0
;;

let reset sim =
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  default_inputs i;
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd;
  (* Two idle cycles before any transfer, the ordinary shape of a host that resets the chip and
     then starts talking. The two HST-RST-001 tests at the end of this file drive the two traces
     that have no gap at all: a clear with CSn falling in the very next cycle, and a clear with
     CSn held low throughout. *)
  Cyclesim.cycle sim;
  Cyclesim.cycle sim
;;

let step sim n = for _ = 1 to n do Cyclesim.cycle sim done

(* One SPI bit, mode 0: drives [mosi_bit] before the rising edge, holds SCK low then high for
   [half] cycles each, and returns the MISO bit sampled at the end of the high phase - at least
   HST-RDL-001's 4-cycle turnaround past the rising edge when [half] >= 4. *)
(* The rising edge itself is one `Cyclesim.cycle` call (SCK low -> high); that call is this
   bit's own sample cycle p (**Definitions**), is_sample's own cycle now that it carries no
   extra register (hst.ml's [is_sample]). [miso] is a plain register one cycle behind
   [out_bit_value], so reading it right after this same call already reflects HST-RDL-001's
   turnaround correctly - it is insensitive to exactly when within the high phase it is read,
   which is why this reads it here rather than at the end of [half - 1] below. The combinational
   write-commit strobes ([cfg_we], [pmem_we], ...) are a different matter: see
   [outputs_before]'s comment, and [clock_byte_watch]'s probe, which reads them through it
   rather than through [o] directly. The remaining [half - 1] cycles only finish out a
   conformant SCK high level (HST-FRM-002's clause 1). *)
let clock_bit sim ~(i : _ Hst.I.t) ~(o : _ Hst.O.t) ~half mosi_bit =
  i.mosi := b 1 mosi_bit;
  i.sck := Bits.gnd;
  step sim half;
  i.sck := Bits.vdd;
  Cyclesim.cycle sim;
  let miso_bit = Bits.to_int !(o.miso) in
  step sim (half - 1);
  miso_bit
;;

let clock_byte sim ~i ~o ~half byte_val =
  let acc = ref 0 in
  for k = 7 downto 0 do
    let miso_bit = clock_bit sim ~i ~o ~half ((byte_val lsr k) land 1) in
    acc := (!acc lsl 1) lor miso_bit
  done;
  !acc
;;

(* [clock_byte_watch] is [clock_byte] plus a snapshot of [probe] taken at the same sample-cycle
   point as [clock_bit]'s own read of [miso] - see its comment - for the 8th bit of the byte,
   which is the sample cycle the byte commits on (HST-FRM-005). [probe] is the caller's own
   closure; every caller in this file builds it from [outputs_before]'s record for the
   combinational write-commit signals it watches, not from [o]. *)
let clock_byte_watch sim ~(i : _ Hst.I.t) ~(o : _ Hst.O.t) ~half ~probe byte_val =
  let acc = ref 0 in
  let snap = ref None in
  for k = 7 downto 0 do
    i.mosi := b 1 ((byte_val lsr k) land 1);
    i.sck := Bits.gnd;
    step sim half;
    i.sck := Bits.vdd;
    Cyclesim.cycle sim;
    if k = 0 then snap := Some (probe ());
    let miso_bit = Bits.to_int !(o.miso) in
    step sim (half - 1);
    acc := (!acc lsl 1) lor miso_bit
  done;
  !acc, Option.value_exn !snap
;;

(* A full transfer: command byte [cmd], then [data], honouring HST-FRM-002's four clauses at
   [half] >= SCK_MIN cycles. Returns the byte read back for every byte including the command
   byte (always 0, HST-RDL-002). *)
let transfer sim ~(i : _ Hst.I.t) ~(o : _ Hst.O.t) ~half ~cmd data =
  i.csn := Bits.gnd;
  step sim half;
  let results = List.map (cmd :: data) ~f:(clock_byte sim ~i ~o ~half) in
  step sim half;
  i.csn := Bits.vdd;
  step sim half;
  results
;;

(* [trace_transfer] runs the same waveform as [transfer] and returns [probe ()] for every cycle
   of it, tagged [(byte, k, n)]: byte 0 is the command byte, [k] the bit (7 first, 0 the byte's
   eighth) and [n] the cycle within that bit, so [n = half] is the bit's sample cycle p
   (HST-FRM-001). Cycles outside any bit carry byte -1 (setup) or the byte count (tail). [probe]
   reads [outputs_before], so the value is the one carried during that cycle. *)
let trace_transfer sim ~(i : _ Hst.I.t) ~half ~probe bytes =
  let trace = ref [] in
  let run tag ~offset n =
    for c = 0 to n - 1 do
      Cyclesim.cycle sim;
      let byte, k = tag in
      trace := ((byte, k, offset + c), probe ()) :: !trace
    done
  in
  i.csn := Bits.gnd;
  run (-1, 0) ~offset:0 half;
  List.iteri bytes ~f:(fun byte v ->
    for k = 7 downto 0 do
      i.mosi := b 1 ((v lsr k) land 1);
      i.sck := Bits.gnd;
      run (byte, k) ~offset:0 half;
      i.sck := Bits.vdd;
      run (byte, k) ~offset:half half
    done);
  i.sck := Bits.gnd;
  run (List.length bytes, 0) ~offset:0 half;
  i.csn := Bits.vdd;
  run (List.length bytes, 0) ~offset:half half;
  List.rev !trace
;;

(* The cycles of a transfer at which any of [irq_host_clr], [fifo_err_clr_s0..s3] is non-zero,
   with all five values. *)
let host_clear_strobes sim ~i ~(ob : _ Hst.O.t) bytes =
  let probe () =
    List.map
      [ ob.irq_host_clr
      ; ob.fifo_err_clr_s0
      ; ob.fifo_err_clr_s1
      ; ob.fifo_err_clr_s2
      ; ob.fifo_err_clr_s3
      ]
      ~f:(fun r -> Bits.to_int !r)
  in
  trace_transfer sim ~i ~half:4 ~probe bytes
  |> List.filter ~f:(fun (_, v) -> List.exists v ~f:(fun x -> x <> 0))
;;

let cmd ~rw ~addr = (rw lsl 7) lor (addr land 0x7f)
let read_cmd addr = cmd ~rw:1 ~addr
let write_cmd addr = cmd ~rw:0 ~addr

let%expect_test "HST-FRM-001: idle SCK clocking changes nothing; ID reads 0x47" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  (* 32 SCK periods with CSn held high: no sample cycle exists while csn = 1. *)
  for _ = 1 to 64 do
    i.sck := Bits.(~:(!(i.sck)));
    Cyclesim.cycle sim
  done;
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 71) |}]
;;

let%expect_test "HST-FRM-003/004: bit order MSB-first, and the command byte {rw, addr[6:0]}" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  (* Write 0x0D to ATTN_MASK (0x14); a bit-reversed write would store 0xB0. *)
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x14) [ 0x0d ] in
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x14) [ 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 13) |}]
;;

let%expect_test "HST-FRM-005/006: a write commits at the byte-commit edge and the address \
                  advances, wrapping past 0x7F"
  =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  let probe () =
    Bits.to_int !(ob.cfg_we), Bits.to_int !(ob.cfg_addr), Bits.to_int !(ob.cfg_wdata)
  in
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (write_cmd 0x20) in
  let _, snap = clock_byte_watch sim ~i ~o ~half:4 ~probe 0x21 in
  step sim 4;
  i.csn := Bits.vdd;
  step sim 4;
  print_s [%sexp (snap : int * int * int)];
  [%expect {| (1 32 33) |}];
  (* A burst from 0x7E wraps to 0x00 (ID, 0x47) on its third byte. *)
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x7e) [ 0x00; 0x00; 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 0 0 71) |}]
;;

let%expect_test "HST-FRM-007: a transfer cut short before a byte completes changes nothing" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  (* Write command byte (0x80 lor 0x14, rw=0 so 0x14) then 4 of ATTN_MASK's 8 bits, then abort. *)
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (write_cmd 0x14) in
  for k = 7 downto 4 do
    let (_ : int) = clock_bit sim ~i ~o ~half:4 ((0xff lsr k) land 1) in
    ()
  done;
  i.csn := Bits.vdd;
  step sim 4;
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x14) [ 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 0) |}]
;;

let%expect_test "HST-RDL-001/002: command byte is silent, first data bit is bit 7 of data \
                  byte 0, write transfers are silent throughout"
  =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  let got_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (got_read : int list)];
  [%expect {| (0 71) |}];
  let got_write = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x14) [ 0xff ] in
  print_s [%sexp (got_write : int list)];
  [%expect {| (0 0) |}];
  (* Same turnaround at a slower SCK (HST-FRM-002's Note: a wider clause 1 is fine). *)
  let got_slow = transfer sim ~i ~o ~half:9 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (got_slow : int list)];
  [%expect {| (0 71) |}]
;;

(* HST-RDL-001 in cycles. The command byte's eighth sample cycle is [p8] = (0 0 half), so cycle E
   is [n = half + 1] and the first data bit is due from E+1 = p8+2. ATTN_MASK = 0xAA makes every
   bit differ from the one before it, so each turnaround shows as a change. *)
let%expect_test "HST-RDL-001: miso changes two cycles after a sample cycle and at no other" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x14) [ 0xaa ] in
  let probe () = Bits.to_int !(ob.miso) in
  let read ~half =
    let trace = trace_transfer sim ~i ~half ~probe [ read_cmd 0x14; 0x00 ] in
    let at n = List.Assoc.find_exn trace ~equal:[%equal: int * int * int] (0, 0, n) in
    let e = half + 1 in
    let around_e = List.map [ e - 1; e; e + 1; e + 2 ] ~f:at in
    print_s [%message "miso in cycles E-1, E, E+1, E+2" (around_e : int list)];
    let (_ : int), changes =
      List.fold trace ~init:(0, []) ~f:(fun (prev, acc) (tag, v) ->
        v, if v = prev then acc else (tag, v) :: acc)
    in
    print_s [%sexp (List.rev changes : ((int * int * int) * int) list)]
  in
  read ~half:4;
  [%expect {|
    ("miso in cycles E-1, E, E+1, E+2" (around_e (0 0 1 1)))
    (((0 0 6) 1) ((1 7 6) 0) ((1 6 6) 1) ((1 5 6) 0) ((1 4 6) 1) ((1 3 6) 0)
     ((1 2 6) 1) ((1 1 6) 0))
    |}];
  (* A slower SCK: the change stays at p+2, i.e. n = half + 2. *)
  read ~half:9;
  [%expect {|
    ("miso in cycles E-1, E, E+1, E+2" (around_e (0 0 1 1)))
    (((0 0 11) 1) ((1 7 11) 0) ((1 6 11) 1) ((1 5 11) 0) ((1 4 11) 1)
     ((1 3 11) 0) ((1 2 11) 1) ((1 1 11) 0))
    |}]
;;

let%expect_test "HST-RDL-002: miso stays 0 after csn falls following a read" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x14) [ 0xff ] in
  (* The burst's next byte after ATTN_CAUSE is ATTN_MASK = 0xFF, so bit 7 is stale-high. *)
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x13) [ 0x00 ] in
  i.csn := Bits.gnd;
  (* miso during cycles c+1 .. c+4, c being the first cycle with csn = 0. [List.map] over a
     literal list, because [List.init] does not call [f] in index order. *)
  let got =
    List.map [ 1; 2; 3; 4 ] ~f:(fun _ ->
      Cyclesim.cycle sim;
      Bits.to_int !(o.miso))
  in
  print_s [%sexp (got : int list)];
  [%expect {| (0 0 0 0) |}]
;;

let%expect_test "HST-MAP-002/003: reserved addresses are inert; RO/WO/W1C behave per class" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x01) [ 0xff ] in
  let reserved_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x01) [ 0x00 ] in
  print_s [%sexp (reserved_read : int list)];
  [%expect {| (0 0) |}];
  (* RO: ID ignores a write of 0xFF. *)
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x00) [ 0xff ] in
  let id_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (id_read : int list)];
  [%expect {| (0 71) |}];
  (* WO: PMAP_OUT<0> (0x20) always reads 0x00 regardless of what was written. *)
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x20) [ 0xff ] in
  let wo_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x20) [ 0x00 ] in
  print_s [%sexp (wo_read : int list)];
  [%expect {| (0 0) |}]
;;

let%expect_test "HST-CTL-001/002: RUN/SRST are RW, N bits wide, 0 out of reset" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  print_s [%sexp (Bits.to_int !(o.run) : int), (Bits.to_int !(o.srst) : int)];
  [%expect {| (0 0) |}];
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x10) [ 0x02 ] in
  print_s [%sexp (Bits.to_int !(o.run) : int)];
  [%expect {| 2 |}];
  let run_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x10) [ 0x00 ] in
  print_s [%sexp (run_read : int list)];
  [%expect {| (0 2) |}];
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x11) [ 0x08 ] in
  (* Bits 7:N (N = 4) of SRST are reserved: a write of 0x08 (bit 3) is in range and sticks. *)
  print_s [%sexp (Bits.to_int !(o.srst) : int)];
  [%expect {| 8 |}]
;;

let%expect_test "HST-STA-001/002/003: SSTAT<s>/SLVL<s> compose the FIF-* inputs; SERR<s> W1C" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  (* Sequencer 1: stalled on wait (stall_cause bit2=1, so SSTAT's bit4), parked=0. *)
  i.stalled_s1 := Bits.vdd;
  i.stall_cause_s1 := b 4 0b0100;
  let sstat1 = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x0a) [ 0x00 ] in
  print_s [%sexp (sstat1 : int list)];
  [%expect {| (0 18) |}];
  i.tx_level_s1 := b 4 3;
  i.rx_level_s1 := b 4 5;
  let slvl1 = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x0b) [ 0x00 ] in
  print_s [%sexp (slvl1 : int list)];
  [%expect {| (0 83) |}];
  i.fifo_err_s1 := b 4 0b0100;
  let serr1 = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x19) [ 0x00 ] in
  print_s [%sexp (serr1 : int list)];
  [%expect {| (0 4) |}];
  (* The one non-zero cycle of the whole transfer is the sample cycle of data byte 0's eighth
     bit, so the strobe is 1 at the byte-commit edge and at no other. *)
  let strobes = host_clear_strobes sim ~i ~ob [ write_cmd 0x19; 0x04 ] in
  print_s [%sexp (strobes : ((int * int * int) * int list) list)];
  [%expect {| (((1 0 4) (0 0 4 0 0))) |}]
;;

let%expect_test "HST-CTL-003: a write of IRQ strobes irq_host_clr at exactly the byte-commit edge"
  =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  i.irq_flags := b 8 0x05;
  let strobes = host_clear_strobes sim ~i ~ob [ write_cmd 0x12; 0x01 ] in
  print_s [%sexp (strobes : ((int * int * int) * int list) list)];
  [%expect {| (((1 0 4) (1 0 0 0 0))) |}];
  (* A write of 0x00 asserts nothing. *)
  let strobes = host_clear_strobes sim ~i ~ob [ write_cmd 0x12; 0x00 ] in
  print_s [%sexp (strobes : ((int * int * int) * int list) list)];
  [%expect {| () |}]
;;

let%expect_test "HST-ATN-001/002/003: a cause latches until cleared, and attn follows the mask" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  (* Unmask every cause first (ATTN_MASK resets to 0, HST-ATN-003). *)
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x14) [ 0xff ] in
  print_s [%sexp (Bits.to_int !(o.attn) : int)];
  [%expect {| 0 |}];
  (* RXAVAIL (bit 0): a non-zero rx_level on any sequencer. *)
  i.rx_level_s2 := b 4 1;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  print_s [%sexp (Bits.to_int !(o.attn) : int)];
  [%expect {| 1 |}];
  i.rx_level_s2 := b 4 0;
  let cause_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x13) [ 0x00 ] in
  print_s [%sexp (cause_read : int list)];
  [%expect {| (0 1) |}];
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x13) [ 0x01 ] in
  Cyclesim.cycle sim;
  print_s [%sexp (Bits.to_int !(o.attn) : int)];
  [%expect {| 0 |}]
;;

let%expect_test "HST-WIN-001/HST-PGM-001/002: PMEM_DATA loads two words, high byte first, and \
                  PMEM_PTR advances"
  =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  let probe () =
    Bits.to_int !(ob.pmem_we), Bits.to_int !(ob.pmem_waddr), Bits.to_int !(ob.pmem_wdata)
  in
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (write_cmd 0x70) in
  let (_ : int) = clock_byte sim ~i ~o ~half:4 0x00 in
  (* PMEM_PTR = 0x00 *)
  let (_ : int), snap0 = clock_byte_watch sim ~i ~o ~half:4 ~probe 0xab in
  let (_ : int), snap1 = clock_byte_watch sim ~i ~o ~half:4 ~probe 0xcd in
  let (_ : int), snap2 = clock_byte_watch sim ~i ~o ~half:4 ~probe 0x12 in
  let (_ : int), snap3 = clock_byte_watch sim ~i ~o ~half:4 ~probe 0x34 in
  step sim 4;
  i.csn := Bits.vdd;
  step sim 4;
  (* [pmem_wdata] is don't-care at byte index 0 (snap0, snap2: [pmem_we] = 0, nothing samples
     it); only [pmem_we] and [pmem_waddr] matter there. *)
  let we_addr (we, addr, _) = we, addr in
  print_s [%sexp (we_addr snap0 : int * int), (snap1 : int * int * int)];
  [%expect {| ((0 0) (1 0 43981)) |}];
  print_s [%sexp (we_addr snap2 : int * int), (snap3 : int * int * int)];
  [%expect {| ((0 1) (1 1 4660)) |}];
  let ptr_read = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x70) [ 0x00 ] in
  print_s [%sexp (ptr_read : int list)];
  [%expect {| (0 2) |}]
;;

let%expect_test "HST-FIO-001: TXD<s> pushes one word per four bytes, most significant first" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  let probe () = Bits.to_int !(ob.host_tx_push_s2), Bits.to_int !(ob.host_tx_data) in
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (write_cmd 0x76) in
  let (_ : int) = clock_byte sim ~i ~o ~half:4 0x12 in
  let (_ : int) = clock_byte sim ~i ~o ~half:4 0x34 in
  let (_ : int) = clock_byte sim ~i ~o ~half:4 0x56 in
  let (_ : int), snap = clock_byte_watch sim ~i ~o ~half:4 ~probe 0x78 in
  step sim 4;
  i.csn := Bits.vdd;
  step sim 4;
  print_s [%sexp (snap : int * int)];
  [%expect {| (1 305419896) |}]
;;

let%expect_test "HST-FIO-002: RXD<s> presents the captured word MSB-first and pops at byte \
                  index 0"
  =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  i.host_rx_data_s3 := b 32 0x11223344;
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x7b) [ 0x00; 0x00; 0x00; 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 17 34 51 68) |}];
  (* A read transfer addressing RXD3 that ends with no data byte at all pops nothing. *)
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (read_cmd 0x7b) in
  step sim 4;
  i.csn := Bits.vdd;
  step sim 4;
  print_s [%sexp (Bits.to_int !(o.host_rx_pop_s3) : int)];
  [%expect {| 0 |}]
;;

let%expect_test "HST-FIO-002: each RXD<s> captures its own sequencer's head and holds it for \
                  the whole word"
  =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  let heads = [ i.host_rx_data_s0; i.host_rx_data_s1; i.host_rx_data_s2; i.host_rx_data_s3 ] in
  List.iteri heads ~f:(fun s head ->
    head := b 32 (0x01020304 + (s * 0x10101010));
    i.csn := Bits.gnd;
    step sim 4;
    let (_ : int) = clock_byte sim ~i ~o ~half:4 (read_cmd (0x78 + s)) in
    let first = clock_byte sim ~i ~o ~half:4 0 in
    (* The head moves on once popped; the word in flight must not. *)
    head := b 32 0xa1a2a3a4;
    let rest = List.map [ 1; 2; 3 ] ~f:(fun _ -> clock_byte sim ~i ~o ~half:4 0) in
    let next_word = List.map [ 0; 1; 2; 3 ] ~f:(fun _ -> clock_byte sim ~i ~o ~half:4 0) in
    step sim 4;
    i.csn := Bits.vdd;
    step sim 4;
    print_s [%sexp (first :: rest : int list), (next_word : int list)]);
  [%expect {|
    ((1 2 3 4) (161 162 163 164))
    ((17 18 19 20) (161 162 163 164))
    ((33 34 35 36) (161 162 163 164))
    ((49 50 51 52) (161 162 163 164))
    |}]
;;

let%expect_test "HST-RST-001/002: clear mid-transfer abandons it, and resets the map" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  reset sim;
  let (_ : int list) = transfer sim ~i ~o ~half:4 ~cmd:(write_cmd 0x14) [ 0x0d ] in
  (* Reset mid-byte of a read: clear arrives after 4 bits of ATTN_MASK's own data byte. *)
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (read_cmd 0x14) in
  for _ = 1 to 4 do
    let (_ : int) = clock_bit sim ~i ~o ~half:4 0 in
    ()
  done;
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd;
  print_s [%sexp (Bits.to_int !(o.miso) : int)];
  [%expect {| 0 |}];
  (* The host keeps clocking the abandoned transfer; nothing changes, and csn never rose. *)
  for _ = 1 to 4 do
    let (_ : int) = clock_bit sim ~i ~o ~half:4 1 in
    ()
  done;
  print_s [%sexp (Bits.to_int !(o.miso) : int)];
  [%expect {| 0 |}];
  i.csn := Bits.vdd;
  step sim 4;
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 71) |}];
  print_s [%sexp (Bits.to_int !(o.run) : int), (Bits.to_int !(o.attn) : int)];
  [%expect {| (0 0) |}]
;;

(* HST-RST-001's two no-gap traces, one per direction of csn_prev's history. Both turn on
   csn_prev carrying csn's *actual* previous value across a clear: a clear that rewrote it to
   either constant passes one of these two and fails the other. *)

let%expect_test "HST-RST-001: a clear with CSn held low begins no new transfer" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  let ob : _ Hst.O.t = outputs_before sim in
  reset sim;
  let probe () = Bits.to_int !(ob.cfg_we), Bits.to_int !(ob.cfg_addr) in
  (* A write transfer in progress: its command byte committed, four bits of its data byte in. *)
  i.csn := Bits.gnd;
  step sim 4;
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (write_cmd 0x14) in
  for _ = 1 to 4 do
    let (_ : int) = clock_bit sim ~i ~o ~half:4 1 in
    ()
  done;
  (* clear = 1 during one cycle, sampled at edge e, with CSn still low - TOP-RST-001's Note
     ("one pad-low cycle puts clear = 1 during one cycle"). *)
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd;
  (* The host goes on clocking with CSn never rising - HST-RST-001's "even where the host goes on
     clocking the remaining bits of a write byte with CSn still low" - here a whole would-be
     command byte for a config address plus its data byte. No transfer has begun, so nothing of
     it commits and no strobe is asserted (HST-RST-002's Acceptance at the ports): a design whose
     csn_prev reset to 1 restarts bit numbering at edge e+1 and drives cfg_we = 1 here. *)
  let (_ : int) = clock_byte sim ~i ~o ~half:4 (write_cmd 0x20) in
  let (_ : int), snap = clock_byte_watch sim ~i ~o ~half:4 ~probe 0x21 in
  print_s [%sexp (snap : int * int)];
  [%expect {| (0 0) |}];
  (* Only now does the host raise CSn, and the first transfer after that reads ID correctly. *)
  i.csn := Bits.vdd;
  step sim 4;
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 71) |}]
;;

let%expect_test "HST-RST-001: CSn falling in the cycle right after a clear starts a transfer" =
  let sim = create_sim () in
  let i : _ Hst.I.t = Cyclesim.inputs sim in
  let o : _ Hst.O.t = Cyclesim.outputs sim in
  default_inputs i;
  i.clear := Bits.vdd;
  step sim 3;
  (* clear's last cycle is e-1, with the link idle (csn = 1) through it; CSn falls during cycle e
     itself, with no idle gap - HST-RST-001's "the first transfer after CSn next falls reads ID
     correctly", which is also the very first transfer after power-on reset release. A design
     whose csn_prev took the clear to 0 never sees this fall and drops the whole transfer. *)
  i.clear := Bits.gnd;
  let got = transfer sim ~i ~o ~half:4 ~cmd:(read_cmd 0x00) [ 0x00 ] in
  print_s [%sexp (got : int list)];
  [%expect {| (0 71) |}]
;;

(* "wire run, srst, irq_flags and irq_host_clr to the real module" (issue #180): golem_seq_array
   already exists and these four need no address decode between the two modules'
   encodings (unlike cfg_addr/cfg_wdata/cfg_we - see hst.ml's header), so this test instantiates
   both and drives one straight through the other. PMM-*/FIF-* don't exist, so Seq_array's own
   per-sequencer FIFO/instruction-memory ports are stubbed here exactly as its own test does. *)
let%expect_test "run/srst/irq_flags/irq_host_clr wire straight into the real golem_seq_array" =
  let module Both = struct
    module I = Hst.I

    module O = struct
      type 'a t =
        { miso : 'a
        ; run : 'a [@bits 4]
        ; srst : 'a [@bits 4]
        ; seq_irq_flags : 'a [@bits 8]
        }
      [@@deriving hardcaml]
    end
  end
  in
  let module Sim2 = Cyclesim.With_interface (Both.I) (Both.O) in
  let create scope (i : _ Both.I.t) : _ Both.O.t =
    let open Signal in
    (* The flags are golem_seq_array's, not the test's: [i.irq_flags] is unused here. *)
    let irq_flags = wire 8 in
    let hst_o =
      Hst.hierarchical
        scope
        { Hst.I.clock = i.clock
        ; clear = i.clear
        ; csn = i.csn
        ; sck = i.sck
        ; mosi = i.mosi
        ; irq_flags
        ; parked_s0 = i.parked_s0
        ; parked_s1 = i.parked_s1
        ; parked_s2 = i.parked_s2
        ; parked_s3 = i.parked_s3
        ; stalled_s0 = i.stalled_s0
        ; stalled_s1 = i.stalled_s1
        ; stalled_s2 = i.stalled_s2
        ; stalled_s3 = i.stalled_s3
        ; stall_cause_s0 = i.stall_cause_s0
        ; stall_cause_s1 = i.stall_cause_s1
        ; stall_cause_s2 = i.stall_cause_s2
        ; stall_cause_s3 = i.stall_cause_s3
        ; tx_level_s0 = i.tx_level_s0
        ; tx_level_s1 = i.tx_level_s1
        ; tx_level_s2 = i.tx_level_s2
        ; tx_level_s3 = i.tx_level_s3
        ; rx_level_s0 = i.rx_level_s0
        ; rx_level_s1 = i.rx_level_s1
        ; rx_level_s2 = i.rx_level_s2
        ; rx_level_s3 = i.rx_level_s3
        ; fifo_err_s0 = i.fifo_err_s0
        ; fifo_err_s1 = i.fifo_err_s1
        ; fifo_err_s2 = i.fifo_err_s2
        ; fifo_err_s3 = i.fifo_err_s3
        ; host_rx_data_s0 = i.host_rx_data_s0
        ; host_rx_data_s1 = i.host_rx_data_s1
        ; host_rx_data_s2 = i.host_rx_data_s2
        ; host_rx_data_s3 = i.host_rx_data_s3
        }
    in
    let seq_o =
      Seq_array.create
        scope
        { Seq_array.I.clock = i.clock
        ; clear = i.clear
        (* SEQ-ENC-007's IRQ form, set without wait: flag 0 for sequencer 0, flag 4 for
           sequencer 2. Each sets it again at every tick for as long as that sequencer runs. *)
        ; instr_s0 = of_int ~width:16 (6 lsl 13)
        ; instr_s1 = zero 16
        ; instr_s2 = of_int ~width:16 ((6 lsl 13) lor (4 lsl 3))
        ; instr_s3 = zero 16
        ; run_s0 = bit hst_o.run 0
        ; run_s1 = bit hst_o.run 1
        ; run_s2 = bit hst_o.run 2
        ; run_s3 = bit hst_o.run 3
        ; srst_s0 = bit hst_o.srst 0
        ; srst_s1 = bit hst_o.srst 1
        ; srst_s2 = bit hst_o.srst 2
        ; srst_s3 = bit hst_o.srst 3
        ; tick_en_s0 = vdd
        ; tick_en_s1 = gnd
        ; tick_en_s2 = vdd
        ; tick_en_s3 = gnd
        ; cfg_we_s0 = gnd
        ; cfg_we_s1 = gnd
        ; cfg_we_s2 = gnd
        ; cfg_we_s3 = gnd
        ; cfg_wdata_s0 = zero 46
        ; cfg_wdata_s1 = zero 46
        ; cfg_wdata_s2 = zero 46
        ; cfg_wdata_s3 = zero 46
        ; tx_data_s0 = zero 32
        ; tx_data_s1 = zero 32
        ; tx_data_s2 = zero 32
        ; tx_data_s3 = zero 32
        ; tx_empty_s0 = vdd
        ; tx_empty_s1 = vdd
        ; tx_empty_s2 = vdd
        ; tx_empty_s3 = vdd
        ; rx_full_s0 = gnd
        ; rx_full_s1 = gnd
        ; rx_full_s2 = gnd
        ; rx_full_s3 = gnd
        ; prot_in = zero 13
        ; irq_host_clr = hst_o.irq_host_clr
        ; mac_flags = zero 8
        ; mac_crc = zero 32
        (* SEQ-MAC-001: within its bounds, and no [OUT pins, 1] or [IN pins, 1] runs here, so
           the chain inputs are not read. *)
        ; claim_ref_s0 = gnd
        ; claim_ref_s1 = gnd
        ; claim_ref_s2 = gnd
        ; claim_ref_s3 = gnd
        ; chn_out_pins_s0 = zero 2
        ; chn_out_pins_s1 = zero 2
        ; chn_out_pins_s2 = zero 2
        ; chn_out_pins_s3 = zero 2
        ; stf_we_s0 = gnd
        ; stf_we_s1 = gnd
        ; stf_we_s2 = gnd
        ; stf_we_s3 = gnd
        ; chn_in_bit_s0 = gnd
        ; chn_in_bit_s1 = gnd
        ; chn_in_bit_s2 = gnd
        ; chn_in_bit_s3 = gnd
        ; trap_s0 = gnd
        ; trap_s1 = gnd
        ; trap_s2 = gnd
        ; trap_s3 = gnd
        ; trap_pc_s0 = zero 5
        ; trap_pc_s1 = zero 5
        ; trap_pc_s2 = zero 5
        ; trap_pc_s3 = zero 5
        ; irq_set = zero 8
        ; pin_cfg_we = gnd
        ; pin_cfg_wdata = zero 48
        }
    in
    irq_flags <== seq_o.irq_flags;
    { Both.O.miso = hst_o.miso
    ; run = hst_o.run
    ; srst = hst_o.srst
    ; seq_irq_flags = seq_o.irq_flags
    }
  in
  let scope = Scope.create ~flatten_design:true () in
  let sim = Sim2.create (create scope) in
  let i : _ Both.I.t = Cyclesim.inputs sim in
  let o : _ Both.O.t = Cyclesim.outputs sim in
  default_inputs i;
  i.clear := Bits.vdd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  i.clear := Bits.gnd;
  Cyclesim.cycle sim;
  Cyclesim.cycle sim;
  let clock_bit ~half mosi_bit =
    i.mosi := b 1 mosi_bit;
    i.sck := Bits.gnd;
    step sim half;
    i.sck := Bits.vdd;
    Cyclesim.cycle sim;
    let miso_bit = Bits.to_int !(o.miso) in
    step sim (half - 1);
    miso_bit
  in
  let transfer ~half ~cmd data =
    i.csn := Bits.gnd;
    step sim half;
    let got =
      List.map (cmd :: data) ~f:(fun byte_val ->
        List.fold [ 7; 6; 5; 4; 3; 2; 1; 0 ] ~init:0 ~f:(fun acc k ->
          (acc lsl 1) lor clock_bit ~half ((byte_val lsr k) land 1)))
    in
    step sim half;
    i.csn := Bits.vdd;
    step sim half;
    got
  in
  let write ~addr v =
    let (_ : int list) = transfer ~half:4 ~cmd:(write_cmd addr) [ v ] in
    ()
  in
  let flags () = print_s [%sexp (Bits.to_int !(o.seq_irq_flags) : int)] in
  write ~addr:0x10 0x05;
  print_s [%sexp (Bits.to_int !(o.run) : int)];
  [%expect {| 5 |}];
  flags ();
  [%expect {| 17 |}];
  (* Stop both sequencers so that nothing sets a flag again; the flags stay (SEQ-IRQ-004). *)
  write ~addr:0x10 0x00;
  flags ();
  [%expect {| 17 |}];
  (* The host's W1C of bit 0 reaches golem_seq_array's irq_host_clr and clears that flag only,
     and the host reads the result back through [irq_flags] (HST-CTL-003). *)
  write ~addr:0x12 0x01;
  flags ();
  [%expect {| 16 |}];
  print_s [%sexp (transfer ~half:4 ~cmd:(read_cmd 0x12) [ 0x00 ] : int list)];
  [%expect {| (0 16) |}];
  write ~addr:0x12 0x10;
  flags ();
  [%expect {| 0 |}]
;;
