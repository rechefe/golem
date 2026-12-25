(* Program memory: spec/pmm.md, the PMM-* requirements. Issue #190 (owner's storage decision,
   issue #11).

   N = 4 flip-flop memories of WORDS = 32 words of IW = 16 bits each (PMM-MEM-001), one per
   sequencer, each read combinationally at that sequencer's [pc] (PMM-MEM-002) and written
   through the single host-driven port [pmem_waddr]/[pmem_wdata]/[pmem_we] (PMM-LD-001..003).
   No instruction-memory flip-flop carries a reset term: [clear] reaches none of them
   (PMM-RST-001), so it is read nowhere below and the port exists only so that negative is
   stated at a port rather than inferred from a missing row (spec/pmm.md's Interface table,
   last Note on [clear]).

   Ports follow spec/pmm.md's Interface table exactly, with the *per sequencer* [pc]/[instr]
   pair split into one port per sequencer ([_s0]..[_s3]), the same convention seq_array.ml and
   hst.ml use for the same reason: N = 4 is hard-coded, since Hardcaml's generated Verilog is
   not itself parameterised. [pmem_waddr] is the one 8-bit port both this file and hst.md's
   table name, decoded here into a sequencer index ([pmem_waddr[7:5]]) and a word index
   ([pmem_waddr[4:0]]) rather than split at the port, matching hst.md's own `{sequencer[2:0],
   word[4:0]}` packing (HST-PGM-001).

   Generated to src/golem.v (rtl/bin/generate.ml) as its own top-level circuit, standing
   alongside golem_seq_array and golem_hst rather than wired into either: FIF-* (issue #12)
   does not exist yet and the chip-top wiring (tt_um_rechefe_golem) is deferred to the
   whole-chip integration step (PLAN.md's Focus item 6).

   PMM-MEM-001 and PMM-MEM-002's Acceptance clauses are statements about the elaborated
   circuit itself (4 x 32 x 16 = 2048 bits of storage and no more; no flip-flop on the path
   from [pc], or from a word's own flip-flop, to [instr]) rather than about behaviour at the
   ports, so no cocotb test against src/golem.v's ports can check them (agents/verifier.md
   reads only module headers there). test_pmm.ml's "PMM-MEM-001" and "PMM-MEM-002" structural
   tests check both directly on the circuit this function elaborates, by walking its
   Hardcaml signal graph (issue #211). *)

open! Core
open! Hardcaml
open Signal

module I = struct
  type 'a t =
    { clock : 'a
    ; clear : 'a
    ; pc_s0 : 'a [@bits 5]
    ; pc_s1 : 'a [@bits 5]
    ; pc_s2 : 'a [@bits 5]
    ; pc_s3 : 'a [@bits 5]
    ; pmem_waddr : 'a [@bits 8]
    ; pmem_wdata : 'a [@bits 16]
    ; pmem_we : 'a
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { instr_s0 : 'a [@bits 16]
    ; instr_s1 : 'a [@bits 16]
    ; instr_s2 : 'a [@bits 16]
    ; instr_s3 : 'a [@bits 16]
    }
  [@@deriving hardcaml]
end

let module_name = "golem_pmm"

let create (scope : Scope.t) (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  (* No [clear] term: [mem_spec] carries no [~clear], so a word's flip-flops have no reset, no
     clear and no set input (PMM-RST-001's Acceptance). *)
  let mem_spec = Reg_spec.create ~clock:i.clock () in
  let seq_idx = select i.pmem_waddr 7 5 in
  let word_idx = select i.pmem_waddr 4 0 in
  (* [instr_for s pc] is sequencer [s]'s whole memory: 32 words, each its own feedback
     register that loads [pmem_wdata] on the one edge its own [we] is asserted and otherwise
     holds (PMM-LD-001), combinationally read back at [pc] (PMM-MEM-002) through [mux], which
     elaborates to a wire with no register on the read path. [we] is low for every word here
     whenever [seq_idx] names a sequencer at or above 4: with only four [instr_for] calls below,
     no word of any of them is written in that case (PMM-LD-002). *)
  let instr_for s pc =
    let words =
      List.init 32 ~f:(fun w ->
        let we = i.pmem_we &: (seq_idx ==:. s) &: (word_idx ==:. w) in
        reg_fb mem_spec ~width:16 ~f:(fun cur -> mux2 we i.pmem_wdata cur))
    in
    mux pc words -- sprintf "instr_s%d" s
  in
  { O.instr_s0 = instr_for 0 i.pc_s0
  ; instr_s1 = instr_for 1 i.pc_s1
  ; instr_s2 = instr_for 2 i.pc_s2
  ; instr_s3 = instr_for 3 i.pc_s3
  }
;;

let hierarchical ?instance scope i =
  let module H = Hierarchy.In_scope (I) (O) in
  H.hierarchical ?instance ~scope ~name:module_name create i
;;
