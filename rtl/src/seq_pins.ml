(* The protocol pin array: synchroniser chains, per-pin configuration and the composition of
   every sequencer's group and side-set writes into the shared pins. Spec: spec/seq.md,
   SEQ-PIN-* (the per-pin configuration registers, reset by SEQ-RST-003/004) and TOP-LAT-001
   (the output register, which seq.md's Interface table assigns to this block). Flattened into
   the top-level generated module (seq_array.ml) rather than its own Hierarchy boundary, since
   its inputs are N sequencers' write requests rather than a fixed per-sequencer port list.

   Like seq_core's [cfg_*], the per-pin configuration write port's shape is this module's own
   choice pending HST-* (issue #9): one write-enable/data pair, data a single 48-bit word packed
   OD, then OINV, then IINV, then SDEPTH, each in pin-index order (Pin_cfg below).

   SEQ-IN-003's and SEQ-PIN-013's Acceptance clauses about the generated Verilog - no flip-flop
   between a synchroniser chain output and the decode that reads it, and none between that
   decode's write and [pin_out]/[pin_oe] below - are statements about elaborated structure, not
   port behaviour, so no cocotb test against src/*.v's ports can check them (agents/verifier.md
   reads only module headers there; PR #211/#213 hit the same wall for PMM-MEM-001/
   PMM-MEM-002). test_seq_array.ml's "SEQ-IN-003" and "SEQ-PIN-013" tests check both directly
   on the Hardcaml signal graph of this module composed with seq_core.ml's (issue #231), since
   seq_core.ml owns the decode in between. *)

open! Core
open! Hardcaml
open Signal

module Pin_cfg = struct
  let od_lo = 0 (* 8 instances: uio[7:0]. SEQ-PIN-007. *)
  let oinv_lo = 8 (* 14 instances: the output pin space. SEQ-PIN-008. *)
  let iinv_lo = 22 (* 13 instances: the input pin space. SEQ-PIN-009. *)
  let sdepth_lo = 35 (* 13 instances: same as IINV. SEQ-PIN-010. *)
  let width = 48
end

(* [group_pin ~base ~width ~data index] is seq.md's "group pin k = (base + k) mod 16": the
   write-present and write-value this group contributes to output pin [index] (SEQ-PIN-002).
   [base] and [width] are 4 bits; [data] is 16 bits wide, bit k the value for group pin k. *)
let group_pin ~base ~width ~data index =
  let k = of_int ~width:4 index -: base in
  let present = k <: width in
  let value = mux k (List.init 16 ~f:(fun j -> bit data j)) in
  present, value
;;

type t =
  { input_space : Signal.t (* 16 bits: SEQ-PIN-003's source, after sync + input invert. *)
  ; pin_out : Signal.t (* 14 bits: TOP-LAT-001's register. *)
  ; pin_oe : Signal.t (* 8 bits: TOP-LAT-001's register. *)
  ; pin_cfg_q : Signal.t (* 48 bits: the configuration register, for cfg_decode.ml. *)
  }

let create
  (scope : Scope.t)
  ~clock
  ~clear
  ~(cfg_we : Signal.t)
  ~(cfg_wdata : Signal.t)
  ~(prot_in : Signal.t)
  ~(seqs : Signal.t Seq_core.O.t list)
  : t
  =
  let ( -- ) = Scope.naming scope in
  let spec = Reg_spec.create ~clock ~clear () in
  let cfg = reg spec ~enable:cfg_we cfg_wdata -- "pin_cfg" in
  let field lo w = select cfg (lo + w - 1) lo in
  let od = field Pin_cfg.od_lo 8 in
  let oinv = field Pin_cfg.oinv_lo 14 in
  let iinv = field Pin_cfg.iinv_lo 13 in
  let sdepth = field Pin_cfg.sdepth_lo 13 in
  (* -- Synchroniser chains (SEQ-PIN-010, TOP-SYN-001): two flip-flops per protocol input bit,
     the first taking [prot_in] directly, clocked at every edge regardless of [SDEPTH]. SDEPTH
     selects which stage the readers see; neither stage is reset by a write to SDEPTH. The
     stages take no [clear] either (TOP-RST-006 leaves that choice open): the library has no
     synchronous-clear flip-flop, so a clear would synthesise to a gate between the pad and the
     first stage's data pin, which TOP-SYN-001 forbids. -- *)
  let chain_spec = Reg_spec.create ~clock () in
  (* SEQ-PIN-011: neither stage is loaded, cleared or held by a write to SDEPTH - [sdepth]
     reaches only the output mux below, never a stage's data, enable, set or reset. Its
     excluded window is [clear]'s alone (TOP-RST-006): SEQ-RST-007's srst is a writer of no
     field of either Configuration registers table, SDEPTH included, and this module has no
     per-sequencer input at all - a sequencer's srst reaches neither [cfg] nor a chain stage
     here, so no second excluded window arises from it. *)
  let read_bits =
    List.init 13 ~f:(fun idx ->
      let stage1 = reg chain_spec (bit prot_in idx) -- sprintf "sync1_%d" idx in
      let stage2 = reg chain_spec stage1 -- sprintf "sync2_%d" idx in
      let synchronised = mux2 (bit sdepth idx) stage1 stage2 in
      synchronised ^: bit iinv idx)
  in
  (* SEQ-PIN-001: indices 13..15 of the 16-entry input pin space are "no pin" - a read always
     0, here by construction rather than by any mux case. *)
  let input_space =
    concat_msb (List.rev (read_bits @ [ gnd; gnd; gnd ])) -- "input_space"
  in
  (* -- Per-sequencer write requests, composed per pin (SEQ-PIN-002, SEQ-PIN-004,
     SEQ-PIN-005, SEQ-PIN-006): side-set beats a sequencer's own destination-group write, and
     the lowest-numbered sequencer among those that write a pin this edge wins. -- *)
  let value_domain = gnd in
  let dir_domain = vdd in
  let writer_for_domain domain (s : Signal.t Seq_core.O.t) index =
    let own_present, own_value = group_pin ~base:s.own_base ~width:s.own_width ~data:s.own_data index in
    let side_present, side_value =
      group_pin ~base:s.side_base ~width:(uresize s.side_width 4) ~data:s.side_data index
    in
    let own_write = s.own_active &: (s.own_domain ==: domain) &: own_present in
    let side_write = s.side_active &: (s.side_domain ==: domain) &: side_present in
    let valid = own_write |: side_write in
    let value = mux2 side_write side_value own_value in
    { With_valid.valid; value }
  in
  let composed domain index =
    let cases = List.map seqs ~f:(fun s -> writer_for_domain domain s index) in
    let write_en = reduce ~f:( |: ) (List.map cases ~f:(fun c -> c.valid)) in
    let write_val = priority_select_with_default cases ~default:gnd in
    write_en, write_val
  in
  (* -- SEQ-PIN-012: the pin (and uio direction) last written is held until another write
     reaches it - a register per pin, fed back through [mux2 en v cur]. SEQ-PIN-013 requires
     this not to cost a second register on the path to TOP-LAT-001: [next_val_raw]/
     [next_dir_raw] below are that same mux's *value*, used directly for this edge's
     composition into [pin_out]/[pin_oe] rather than waiting a cycle for [pin_val_raw]'s own
     output to catch up. -- *)
  (* SEQ-PIN-001: output pin space indices 14, 15 are "no pin" - a write to one is discarded
     simply by there being no index-14/15 register below, [pin_out] being 14 bits
     (Interface). SEQ-PIN-014: indices 8..13 (uo_out[1], uo_out[2], uo_out[4:7]) have no
     direction, likewise by [next_dir_raw] below only spanning 0..7 - [pin_oe] is 8 bits. *)
  let next_val_raw =
    List.init 14 ~f:(fun index ->
      let en, v = composed value_domain index in
      let cur = reg_fb spec ~width:1 ~f:(fun cur -> mux2 en v cur) -- sprintf "pin_val_raw_%d" index in
      mux2 en v cur)
  in
  let next_dir_raw =
    List.init 8 ~f:(fun index ->
      let en, v = composed dir_domain index in
      let cur = reg_fb spec ~width:1 ~f:(fun cur -> mux2 en v cur) -- sprintf "pin_dir_raw_%d" index in
      mux2 en v cur)
  in
  (* -- Open drain (SEQ-PIN-007) and output invert (SEQ-PIN-008), combinational, before
     TOP-LAT-001's register. -- *)
  let after_od =
    List.mapi next_val_raw ~f:(fun index v -> if index < 8 then mux2 (bit od index) gnd v else v)
  in
  let after_oinv = List.mapi after_od ~f:(fun index v -> v ^: bit oinv index) in
  (* SEQ-RST-004: [pin_out]/[pin_oe] clear to 0 (the base [spec]'s default clear_to), and stay
     so until a write reaches them - [next_val_raw]/[next_dir_raw] hold at 0 with no writer.
     SEQ-PIN-015: this is the only driver of [pin_out]; no other signal reaches it. *)
  let pin_out = reg spec (concat_msb (List.rev after_oinv)) -- "pin_out" in
  let pin_oe = reg spec (concat_msb (List.rev next_dir_raw)) -- "pin_oe" in
  { input_space; pin_out; pin_oe; pin_cfg_q = cfg }
;;
