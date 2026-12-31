(* The PHY sequencer block: [N] = 4 sequencers (SEQ-* "Parameters and named constants"), the
   shared protocol pin array (seq_pins.ml) and the shared IRQ flags (SEQ-IRQ-001..005). Spec:
   spec/seq.md. top.ml instantiates it between golem_pmm, golem_fif, golem_hst and golem_mac.

   [N] is a build parameter (SEQ "Parameters and named constants"); this module hard-codes 4
   rather than threading it through the generator, since Hardcaml's generated Verilog is not
   itself parameterised and a different [N] is a rebuild. Changing it means editing the four
   [s0..s3] field groups below and in Seq_pins' [seqs] list, not a generator flag.

   SEQ-EXE-006: every piece of state [pin_out]/[pin_oe] can depend on is named in the
   Interface table and reachable from this module's own ports - [irq_flags_wire] and
   [input_space_wire] close the two feedback loops the block itself owns (IRQ flags, the pin
   array), and nothing here reads an unnamed signal - so the design has no determinant of its
   output traces beyond this module's inputs and its own state. *)

open! Core
open! Hardcaml
open Signal

module I = struct
  type 'a t =
    { clock : 'a
    ; clear : 'a
    ; instr_s0 : 'a [@bits 16]
    ; instr_s1 : 'a [@bits 16]
    ; instr_s2 : 'a [@bits 16]
    ; instr_s3 : 'a [@bits 16]
    ; run_s0 : 'a
    ; run_s1 : 'a
    ; run_s2 : 'a
    ; run_s3 : 'a
    ; srst_s0 : 'a
    ; srst_s1 : 'a
    ; srst_s2 : 'a
    ; srst_s3 : 'a
    ; tick_en_s0 : 'a
    ; tick_en_s1 : 'a
    ; tick_en_s2 : 'a
    ; tick_en_s3 : 'a
    ; cfg_we_s0 : 'a
    ; cfg_we_s1 : 'a
    ; cfg_we_s2 : 'a
    ; cfg_we_s3 : 'a
    ; cfg_wdata_s0 : 'a [@bits 46]
    ; cfg_wdata_s1 : 'a [@bits 46]
    ; cfg_wdata_s2 : 'a [@bits 46]
    ; cfg_wdata_s3 : 'a [@bits 46]
    ; tx_data_s0 : 'a [@bits 32]
    ; tx_data_s1 : 'a [@bits 32]
    ; tx_data_s2 : 'a [@bits 32]
    ; tx_data_s3 : 'a [@bits 32]
    ; tx_empty_s0 : 'a
    ; tx_empty_s1 : 'a
    ; tx_empty_s2 : 'a
    ; tx_empty_s3 : 'a
    ; rx_full_s0 : 'a
    ; rx_full_s1 : 'a
    ; rx_full_s2 : 'a
    ; rx_full_s3 : 'a
    ; prot_in : 'a [@bits 13]
    ; irq_host_clr : 'a [@bits 8]
    ; mac_flags : 'a [@bits 8]
    ; mac_crc : 'a [@bits 32]
    ; claim_ref_s0 : 'a
    ; claim_ref_s1 : 'a
    ; claim_ref_s2 : 'a
    ; claim_ref_s3 : 'a
    ; chn_out_pins_s0 : 'a [@bits 2]
    ; chn_out_pins_s1 : 'a [@bits 2]
    ; chn_out_pins_s2 : 'a [@bits 2]
    ; chn_out_pins_s3 : 'a [@bits 2]
    ; stf_we_s0 : 'a
    ; stf_we_s1 : 'a
    ; stf_we_s2 : 'a
    ; stf_we_s3 : 'a
    ; chn_in_bit_s0 : 'a
    ; chn_in_bit_s1 : 'a
    ; chn_in_bit_s2 : 'a
    ; chn_in_bit_s3 : 'a
    ; trap_s0 : 'a
    ; trap_s1 : 'a
    ; trap_s2 : 'a
    ; trap_s3 : 'a
    ; trap_pc_s0 : 'a [@bits 5]
    ; trap_pc_s1 : 'a [@bits 5]
    ; trap_pc_s2 : 'a [@bits 5]
    ; trap_pc_s3 : 'a [@bits 5]
    ; irq_set : 'a [@bits 8] (* SEQ-IRQ-004 *)
    ; pin_cfg_we : 'a
    ; pin_cfg_wdata : 'a [@bits 48]
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { pc_s0 : 'a [@bits 5]
    ; pc_s1 : 'a [@bits 5]
    ; pc_s2 : 'a [@bits 5]
    ; pc_s3 : 'a [@bits 5]
    ; stall_s0 : 'a [@bits 4]
    ; stall_s1 : 'a [@bits 4]
    ; stall_s2 : 'a [@bits 4]
    ; stall_s3 : 'a [@bits 4]
    ; tx_pop_s0 : 'a
    ; tx_pop_s1 : 'a
    ; tx_pop_s2 : 'a
    ; tx_pop_s3 : 'a
    ; rx_data_s0 : 'a [@bits 32]
    ; rx_data_s1 : 'a [@bits 32]
    ; rx_data_s2 : 'a [@bits 32]
    ; rx_data_s3 : 'a [@bits 32]
    ; rx_push_s0 : 'a
    ; rx_push_s1 : 'a
    ; rx_push_s2 : 'a
    ; rx_push_s3 : 'a
    ; maccfg_data_s0 : 'a [@bits 5]
    ; maccfg_data_s1 : 'a [@bits 5]
    ; maccfg_data_s2 : 'a [@bits 5]
    ; maccfg_data_s3 : 'a [@bits 5]
    ; maccfg_we_s0 : 'a
    ; maccfg_we_s1 : 'a
    ; maccfg_we_s2 : 'a
    ; maccfg_we_s3 : 'a
    ; chn_out_s0 : 'a
    ; chn_out_s1 : 'a
    ; chn_out_s2 : 'a
    ; chn_out_s3 : 'a
    ; chn_out_bit_s0 : 'a
    ; chn_out_bit_s1 : 'a
    ; chn_out_bit_s2 : 'a
    ; chn_out_bit_s3 : 'a
    ; chn_in_s0 : 'a
    ; chn_in_s1 : 'a
    ; chn_in_s2 : 'a
    ; chn_in_s3 : 'a
    ; chn_in_pin_s0 : 'a
    ; chn_in_pin_s1 : 'a
    ; chn_in_pin_s2 : 'a
    ; chn_in_pin_s3 : 'a
    ; pin_in : 'a [@bits 16] (* SEQ-MAC-004 *)
    ; pin_out : 'a [@bits 14] (* TOP-LAT-001 *)
    ; pin_oe : 'a [@bits 8] (* TOP-LAT-001 *)
    ; irq_flags : 'a [@bits 8] (* SEQ-IRQ-001 *)
    ; cfg_q_s0 : 'a [@bits 46]
      (* The configuration registers' current values (SEQ-RST-003), from which the chip top
         builds [cfg_wdata]/[pin_cfg_wdata] for a host byte write (cfg_decode.ml). *)
    ; cfg_q_s1 : 'a [@bits 46]
    ; cfg_q_s2 : 'a [@bits 46]
    ; cfg_q_s3 : 'a [@bits 46]
    ; pin_cfg_q : 'a [@bits 48]
    }
  [@@deriving hardcaml]
end

let module_name = "golem_seq_array"

let create (scope : Scope.t) (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  let spec = Reg_spec.create ~clock:i.clock ~clear:i.clear () in
  (* -- The shared IRQ flags (SEQ-IRQ-001..004, SEQ-RST-005): every flag resets to 0, a
     sequencer's set wins a simultaneous host clear, and the writers are exactly the six
     SEQ-IRQ-004 names. Built below once every sequencer's [irq_we]/[irq_idx]/[irq_val] is
     known, via a forward reference resolved by [irq_flags_wire]. -- *)
  let irq_flags_wire = wire 8 in
  let per_seq
    idx
    ~instr
    ~run
    ~srst
    ~tick_en
    ~cfg_we
    ~cfg_wdata
    ~tx_data
    ~tx_empty
    ~rx_full
    ~input_space
    ~claim_ref
    ~chn_out_pins
    ~stf_we
    ~chn_in_bit
    ~trap
    ~trap_pc
    =
    Seq_core.hierarchical
      ~instance:(sprintf "seq%d" idx)
      scope
      { Seq_core.I.clock = i.clock
      ; clear = i.clear
      ; run
      ; srst
      ; tick_en
      ; instr
      ; cfg_we
      ; cfg_wdata
      ; input_space
      ; tx_data
      ; tx_empty
      ; rx_full
      ; irq_flags = irq_flags_wire
      ; mac_flags = i.mac_flags
      ; mac_crc = i.mac_crc
      ; claim_ref
      ; chn_out_pins
      ; stf_we
      ; chn_in_bit
      ; trap
      ; trap_pc
      }
  in
  (* Pin array built first against a provisional, empty [seqs] list would be circular (the
     pin array needs every sequencer's write request, and every sequencer needs the pin
     array's [input_space]); break the loop with a wire for [input_space] instead. *)
  let input_space_wire = wire 16 in
  let s0 =
    per_seq
      0
      ~instr:i.instr_s0
      ~run:i.run_s0
      ~srst:i.srst_s0
      ~tick_en:i.tick_en_s0
      ~cfg_we:i.cfg_we_s0
      ~cfg_wdata:i.cfg_wdata_s0
      ~tx_data:i.tx_data_s0
      ~tx_empty:i.tx_empty_s0
      ~rx_full:i.rx_full_s0
      ~input_space:input_space_wire
      ~claim_ref:i.claim_ref_s0
      ~chn_out_pins:i.chn_out_pins_s0
      ~stf_we:i.stf_we_s0
      ~chn_in_bit:i.chn_in_bit_s0
      ~trap:i.trap_s0
      ~trap_pc:i.trap_pc_s0
  in
  let s1 =
    per_seq
      1
      ~instr:i.instr_s1
      ~run:i.run_s1
      ~srst:i.srst_s1
      ~tick_en:i.tick_en_s1
      ~cfg_we:i.cfg_we_s1
      ~cfg_wdata:i.cfg_wdata_s1
      ~tx_data:i.tx_data_s1
      ~tx_empty:i.tx_empty_s1
      ~rx_full:i.rx_full_s1
      ~input_space:input_space_wire
      ~claim_ref:i.claim_ref_s1
      ~chn_out_pins:i.chn_out_pins_s1
      ~stf_we:i.stf_we_s1
      ~chn_in_bit:i.chn_in_bit_s1
      ~trap:i.trap_s1
      ~trap_pc:i.trap_pc_s1
  in
  let s2 =
    per_seq
      2
      ~instr:i.instr_s2
      ~run:i.run_s2
      ~srst:i.srst_s2
      ~tick_en:i.tick_en_s2
      ~cfg_we:i.cfg_we_s2
      ~cfg_wdata:i.cfg_wdata_s2
      ~tx_data:i.tx_data_s2
      ~tx_empty:i.tx_empty_s2
      ~rx_full:i.rx_full_s2
      ~input_space:input_space_wire
      ~claim_ref:i.claim_ref_s2
      ~chn_out_pins:i.chn_out_pins_s2
      ~stf_we:i.stf_we_s2
      ~chn_in_bit:i.chn_in_bit_s2
      ~trap:i.trap_s2
      ~trap_pc:i.trap_pc_s2
  in
  let s3 =
    per_seq
      3
      ~instr:i.instr_s3
      ~run:i.run_s3
      ~srst:i.srst_s3
      ~tick_en:i.tick_en_s3
      ~cfg_we:i.cfg_we_s3
      ~cfg_wdata:i.cfg_wdata_s3
      ~tx_data:i.tx_data_s3
      ~tx_empty:i.tx_empty_s3
      ~rx_full:i.rx_full_s3
      ~input_space:input_space_wire
      ~claim_ref:i.claim_ref_s3
      ~chn_out_pins:i.chn_out_pins_s3
      ~stf_we:i.stf_we_s3
      ~chn_in_bit:i.chn_in_bit_s3
      ~trap:i.trap_s3
      ~trap_pc:i.trap_pc_s3
  in
  let seqs = [ s0; s1; s2; s3 ] in
  let pins =
    Seq_pins.create
      scope
      ~clock:i.clock
      ~clear:i.clear
      ~cfg_we:i.pin_cfg_we
      ~cfg_wdata:i.pin_cfg_wdata
      ~prot_in:i.prot_in
      ~seqs
  in
  input_space_wire <== pins.input_space;
  (* -- SEQ-IRQ-002/003/004: for flag [k], the writers are every sequencer's [irq_we] at its
     own [irq_idx] (set when [irq_val] = 1, clear when 0), the deadline timers' [irq_set k]
     (SEQ-IRQ-004) and the host's [irq_host_clr k]; a set beats a simultaneous clear. -- *)
  let irq_flags =
    List.init 8 ~f:(fun k ->
      let writes =
        List.map seqs ~f:(fun s -> s.irq_we &: (s.irq_idx ==:. k), s.irq_val)
      in
      let any_set =
        reduce ~f:( |: ) (bit i.irq_set k :: List.map writes ~f:(fun (we, v) -> we &: v))
      in
      let any_clear = reduce ~f:( |: ) (List.map writes ~f:(fun (we, v) -> we &: ~:v)) in
      (* SEQ-IRQ-005: set beats clear whoever the other writer is, so no arbitration by
         sequencer index enters here: a set from any sequencer or [irq_set] leaves the flag 1,
         a clear from any sequencer (or the host) with no set leaves it 0, and with neither it
         holds. *)
      let next =
        mux2 any_set vdd (mux2 (any_clear |: bit i.irq_host_clr k) gnd (bit irq_flags_wire k))
      in
      reg spec next -- sprintf "irq_flag_%d" k)
    |> List.rev
    |> concat_msb
  in
  irq_flags_wire <== irq_flags;
  { O.pc_s0 = s0.pc
  ; pc_s1 = s1.pc
  ; pc_s2 = s2.pc
  ; pc_s3 = s3.pc
  ; stall_s0 = s0.stall
  ; stall_s1 = s1.stall
  ; stall_s2 = s2.stall
  ; stall_s3 = s3.stall
  ; tx_pop_s0 = s0.tx_pop
  ; tx_pop_s1 = s1.tx_pop
  ; tx_pop_s2 = s2.tx_pop
  ; tx_pop_s3 = s3.tx_pop
  ; rx_data_s0 = s0.rx_data
  ; rx_data_s1 = s1.rx_data
  ; rx_data_s2 = s2.rx_data
  ; rx_data_s3 = s3.rx_data
  ; rx_push_s0 = s0.rx_push
  ; rx_push_s1 = s1.rx_push
  ; rx_push_s2 = s2.rx_push
  ; rx_push_s3 = s3.rx_push
  ; maccfg_data_s0 = s0.maccfg_data
  ; maccfg_data_s1 = s1.maccfg_data
  ; maccfg_data_s2 = s2.maccfg_data
  ; maccfg_data_s3 = s3.maccfg_data
  ; maccfg_we_s0 = s0.maccfg_we
  ; maccfg_we_s1 = s1.maccfg_we
  ; maccfg_we_s2 = s2.maccfg_we
  ; maccfg_we_s3 = s3.maccfg_we
  ; chn_out_s0 = s0.chn_out
  ; chn_out_s1 = s1.chn_out
  ; chn_out_s2 = s2.chn_out
  ; chn_out_s3 = s3.chn_out
  ; chn_out_bit_s0 = s0.chn_out_bit
  ; chn_out_bit_s1 = s1.chn_out_bit
  ; chn_out_bit_s2 = s2.chn_out_bit
  ; chn_out_bit_s3 = s3.chn_out_bit
  ; chn_in_s0 = s0.chn_in
  ; chn_in_s1 = s1.chn_in
  ; chn_in_s2 = s2.chn_in
  ; chn_in_s3 = s3.chn_in
  ; chn_in_pin_s0 = s0.chn_in_pin
  ; chn_in_pin_s1 = s1.chn_in_pin
  ; chn_in_pin_s2 = s2.chn_in_pin
  ; chn_in_pin_s3 = s3.chn_in_pin
  ; pin_in = pins.input_space
  ; pin_out = pins.pin_out
  ; pin_oe = pins.pin_oe
  ; irq_flags
  ; cfg_q_s0 = s0.cfg_q
  ; cfg_q_s1 = s1.cfg_q
  ; cfg_q_s2 = s2.cfg_q
  ; cfg_q_s3 = s3.cfg_q
  ; pin_cfg_q = pins.pin_cfg_q
  }
;;

let hierarchical ?instance scope i =
  let module H = Hierarchy.In_scope (I) (O) in
  H.hierarchical ?instance ~scope ~name:module_name create i
;;
