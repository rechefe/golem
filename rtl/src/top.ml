(* Tiny Tapeout top level. Spec: spec/top.md requirements TOP-xxx.

   The chip is golem_hst (the host's SPI link), golem_pmm (program memory), golem_seq_array
   (the sequencers and the protocol pin array), golem_mac (the MAC-assist units) and golem_fif
   (the FIFOs), wired by the signal names of their Interface tables. What lives here is the pin map (TOP-PIN-002..006), the
   [rst_n] and host-link synchronisers (TOP-SYN-002) and the decode of the host's configuration
   byte bus (cfg_decode.ml). The protocol pins' synchronisers and the pin output registers are
   golem_seq_array's, and MISO's and ATTN's registers are golem_hst's, so this module adds no
   flip-flop between a block and a pad (TOP-LAT-001).

   golem_mac keeps the bounds on the MAC inputs that SEQ-MAC-001 lets golem_seq_array assume,
   and takes its configuration writes (0x50 .. 0x6F, MAC-MAP-001) off the same host byte bus. *)

open! Core
open! Hardcaml
open Signal

let module_name = "tt_um_rechefe_golem"

module I = struct
  type 'a t =
    { ui_in : 'a [@bits 8]
    ; uio_in : 'a [@bits 8]
    ; ena : 'a
    ; clk : 'a
    ; rst_n : 'a
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { uo_out : 'a [@bits 8]
    ; uio_out : 'a [@bits 8]
    ; uio_oe : 'a [@bits 8]
    }
  [@@deriving hardcaml]
end

(* Read by .github/workflows/gds.yaml's "Expected divisor" step and by nothing in this design
   (#289). *)
let gate_divisor = 417

(* TOP-SYN-002: [CSn], [SCK], [MOSI] and [rst_n] synchronise at a fixed depth of 2. *)
let sync_depth = 2

let create scope (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  (* TOP-SYN-001: the first flip-flop takes the port directly. TOP-RST-006: the [rst_n] chain is
     the source of [clear] and takes no reset. The host chains take none either, so [clear]
     never invents an edge on [CSn] or [SCK] (HST-RST-001). No external input reaches a clock,
     enable or reset pin (TOP-CLK-003). *)
  let chain_spec = Reg_spec.create ~clock:i.clk () in
  let synchronise name d =
    Fn.apply_n_times ~n:sync_depth (fun d -> reg chain_spec d) d -- name
  in
  (* TOP-RST-001: [clear] is the synchronised [rst_n], inverted, and is every block's reset. *)
  let clear = ~:(synchronise "rst_n_sync" i.rst_n) -- "clear" in
  (* TOP-PIN-002: the host link is [ui_in[2:0]] and [uo_out[3]]. *)
  let csn = synchronise "csn_sync" i.ui_in.:(0) in
  let sck = synchronise "sck_sync" i.ui_in.:(1) in
  let mosi = synchronise "mosi_sync" i.ui_in.:(2) in
  (* Signals that come back from a block instantiated later. *)
  let fif = Fif.O.Of_signal.wires () in
  let mac = Mac.O.Of_signal.wires () in
  let irq_flags = wire 8 in
  let instr = List.init 4 ~f:(fun _ -> wire 16) in
  let cfg_q = List.init 4 ~f:(fun _ -> wire Seq_core.Cfg.width) in
  let pin_cfg_q = wire Seq_pins.Pin_cfg.width in
  let hst =
    Hst.hierarchical
      scope
      { Hst.I.clock = i.clk (* TOP-CLK-001 *)
      ; clear
      ; csn
      ; sck
      ; mosi
      ; irq_flags
      ; parked_s0 = fif.parked_s0
      ; parked_s1 = fif.parked_s1
      ; parked_s2 = fif.parked_s2
      ; parked_s3 = fif.parked_s3
      ; stalled_s0 = fif.stalled_s0
      ; stalled_s1 = fif.stalled_s1
      ; stalled_s2 = fif.stalled_s2
      ; stalled_s3 = fif.stalled_s3
      ; stall_cause_s0 = fif.stall_cause_s0
      ; stall_cause_s1 = fif.stall_cause_s1
      ; stall_cause_s2 = fif.stall_cause_s2
      ; stall_cause_s3 = fif.stall_cause_s3
      ; tx_level_s0 = fif.tx_level_s0
      ; tx_level_s1 = fif.tx_level_s1
      ; tx_level_s2 = fif.tx_level_s2
      ; tx_level_s3 = fif.tx_level_s3
      ; rx_level_s0 = fif.rx_level_s0
      ; rx_level_s1 = fif.rx_level_s1
      ; rx_level_s2 = fif.rx_level_s2
      ; rx_level_s3 = fif.rx_level_s3
      ; fifo_err_s0 = fif.fifo_err_s0
      ; fifo_err_s1 = fif.fifo_err_s1
      ; fifo_err_s2 = fif.fifo_err_s2
      ; fifo_err_s3 = fif.fifo_err_s3
      ; host_rx_data_s0 = fif.host_rx_data_s0
      ; host_rx_data_s1 = fif.host_rx_data_s1
      ; host_rx_data_s2 = fif.host_rx_data_s2
      ; host_rx_data_s3 = fif.host_rx_data_s3
      }
  in
  let run s = bit hst.run s in
  let srst s = bit hst.srst s in
  (* HST-MAP-004 *)
  let seq_cfg =
    List.mapi cfg_q ~f:(fun s current ->
      Cfg_decode.seq_write
        ~s
        ~cfg_we:hst.cfg_we
        ~cfg_addr:hst.cfg_addr
        ~cfg_wdata:hst.cfg_wdata
        ~current)
  in
  let pin_cfg_we, pin_cfg_wdata =
    Cfg_decode.pin_write
      ~cfg_we:hst.cfg_we
      ~cfg_addr:hst.cfg_addr
      ~cfg_wdata:hst.cfg_wdata
      ~current:pin_cfg_q
  in
  let cfg_we s = fst (List.nth_exn seq_cfg s) in
  let cfg_wdata s = snd (List.nth_exn seq_cfg s) in
  let seq =
    Seq_array.hierarchical
      scope
      { Seq_array.I.clock = i.clk
      ; clear
      ; instr_s0 = List.nth_exn instr 0
      ; instr_s1 = List.nth_exn instr 1
      ; instr_s2 = List.nth_exn instr 2
      ; instr_s3 = List.nth_exn instr 3
      ; run_s0 = run 0
      ; run_s1 = run 1
      ; run_s2 = run 2
      ; run_s3 = run 3
      ; srst_s0 = srst 0
      ; srst_s1 = srst 1
      ; srst_s2 = srst 2
      ; srst_s3 = srst 3
      ; tick_en_s0 = mac.tick_en_s0
      ; tick_en_s1 = mac.tick_en_s1
      ; tick_en_s2 = mac.tick_en_s2
      ; tick_en_s3 = mac.tick_en_s3
      ; cfg_we_s0 = cfg_we 0
      ; cfg_we_s1 = cfg_we 1
      ; cfg_we_s2 = cfg_we 2
      ; cfg_we_s3 = cfg_we 3
      ; cfg_wdata_s0 = cfg_wdata 0
      ; cfg_wdata_s1 = cfg_wdata 1
      ; cfg_wdata_s2 = cfg_wdata 2
      ; cfg_wdata_s3 = cfg_wdata 3
      ; tx_data_s0 = fif.tx_data_s0
      ; tx_data_s1 = fif.tx_data_s1
      ; tx_data_s2 = fif.tx_data_s2
      ; tx_data_s3 = fif.tx_data_s3
      ; tx_empty_s0 = fif.tx_empty_s0
      ; tx_empty_s1 = fif.tx_empty_s1
      ; tx_empty_s2 = fif.tx_empty_s2
      ; tx_empty_s3 = fif.tx_empty_s3
      ; rx_full_s0 = fif.rx_full_s0
      ; rx_full_s1 = fif.rx_full_s1
      ; rx_full_s2 = fif.rx_full_s2
      ; rx_full_s3 = fif.rx_full_s3
      (* TOP-SYN-001: raw ports, the chains are inside (seq.md "Interface"). TOP-PIN-005. *)
      ; prot_in = select i.ui_in 7 3 @: i.uio_in
      ; irq_host_clr = hst.irq_host_clr
      ; mac_flags = mac.mac_flags
      ; mac_crc = mac.mac_crc
      ; claim_ref_s0 = mac.claim_ref_s0
      ; claim_ref_s1 = mac.claim_ref_s1
      ; claim_ref_s2 = mac.claim_ref_s2
      ; claim_ref_s3 = mac.claim_ref_s3
      ; chn_out_pins_s0 = mac.chn_out_pins_s0
      ; chn_out_pins_s1 = mac.chn_out_pins_s1
      ; chn_out_pins_s2 = mac.chn_out_pins_s2
      ; chn_out_pins_s3 = mac.chn_out_pins_s3
      ; stf_we_s0 = mac.stf_we_s0
      ; stf_we_s1 = mac.stf_we_s1
      ; stf_we_s2 = mac.stf_we_s2
      ; stf_we_s3 = mac.stf_we_s3
      ; chn_in_bit_s0 = mac.chn_in_bit_s0
      ; chn_in_bit_s1 = mac.chn_in_bit_s1
      ; chn_in_bit_s2 = mac.chn_in_bit_s2
      ; chn_in_bit_s3 = mac.chn_in_bit_s3
      ; trap_s0 = mac.trap_s0
      ; trap_s1 = mac.trap_s1
      ; trap_s2 = mac.trap_s2
      ; trap_s3 = mac.trap_s3
      ; trap_pc_s0 = mac.trap_pc_s0
      ; trap_pc_s1 = mac.trap_pc_s1
      ; trap_pc_s2 = mac.trap_pc_s2
      ; trap_pc_s3 = mac.trap_pc_s3
      ; irq_set = mac.irq_set
      ; pin_cfg_we
      ; pin_cfg_wdata
      }
  in
  irq_flags <== seq.irq_flags;
  List.iter2_exn
    cfg_q
    [ seq.cfg_q_s0; seq.cfg_q_s1; seq.cfg_q_s2; seq.cfg_q_s3 ]
    ~f:( <== );
  pin_cfg_q <== seq.pin_cfg_q;
  Mac.O.Of_signal.assign
    mac
    (Mac.hierarchical
       scope
       { Mac.I.clock = i.clk
       ; clear
       ; run_s0 = run 0
       ; run_s1 = run 1
       ; run_s2 = run 2
       ; run_s3 = run 3
       ; srst_s0 = srst 0
       ; srst_s1 = srst 1
       ; srst_s2 = srst 2
       ; srst_s3 = srst 3
       ; cfg_addr = hst.cfg_addr
       ; cfg_wdata = hst.cfg_wdata
       ; cfg_we = hst.cfg_we
       ; maccfg_data_s0 = seq.maccfg_data_s0
       ; maccfg_data_s1 = seq.maccfg_data_s1
       ; maccfg_data_s2 = seq.maccfg_data_s2
       ; maccfg_data_s3 = seq.maccfg_data_s3
       ; maccfg_we_s0 = seq.maccfg_we_s0
       ; maccfg_we_s1 = seq.maccfg_we_s1
       ; maccfg_we_s2 = seq.maccfg_we_s2
       ; maccfg_we_s3 = seq.maccfg_we_s3
       ; pin_in = seq.pin_in
       ; chn_out_s0 = seq.chn_out_s0
       ; chn_out_s1 = seq.chn_out_s1
       ; chn_out_s2 = seq.chn_out_s2
       ; chn_out_s3 = seq.chn_out_s3
       ; chn_out_bit_s0 = seq.chn_out_bit_s0
       ; chn_out_bit_s1 = seq.chn_out_bit_s1
       ; chn_out_bit_s2 = seq.chn_out_bit_s2
       ; chn_out_bit_s3 = seq.chn_out_bit_s3
       ; chn_in_s0 = seq.chn_in_s0
       ; chn_in_s1 = seq.chn_in_s1
       ; chn_in_s2 = seq.chn_in_s2
       ; chn_in_s3 = seq.chn_in_s3
       ; chn_in_pin_s0 = seq.chn_in_pin_s0
       ; chn_in_pin_s1 = seq.chn_in_pin_s1
       ; chn_in_pin_s2 = seq.chn_in_pin_s2
       ; chn_in_pin_s3 = seq.chn_in_pin_s3
       });
  let pmm =
    Pmm.hierarchical
      scope
      { Pmm.I.clock = i.clk
      ; clear
      ; pc_s0 = seq.pc_s0
      ; pc_s1 = seq.pc_s1
      ; pc_s2 = seq.pc_s2
      ; pc_s3 = seq.pc_s3
      ; pmem_waddr = hst.pmem_waddr
      ; pmem_wdata = hst.pmem_wdata
      ; pmem_we = hst.pmem_we
      }
  in
  (* A stopped sequencer reads instruction 0 as all zeros, which changes no behaviour
     (SEQ-EXE-005). Program memory has no reset (PMM-RST-001), so in a gate-level simulation an
     unwritten word is X, and the synthesised decode let it into [irq_flags] although [run] = 0
     (#313). [keep] stops synthesis folding this AND into the decode. *)
  List.iteri
    [ pmm.instr_s0; pmm.instr_s1; pmm.instr_s2; pmm.instr_s3 ]
    ~f:(fun s word ->
      let gated =
        add_attribute
          (word &: repeat (run s) (width word))
          (Rtl_attribute.create ~value:(Int 1) "keep")
        -- sprintf "instr_gated_s%d" s
      in
      List.nth_exn instr s <== gated);
  Fif.O.Of_signal.assign
    fif
    (Fif.hierarchical
       scope
       { Fif.I.clock = i.clk
       ; clear
       ; run_s0 = run 0
       ; run_s1 = run 1
       ; run_s2 = run 2
       ; run_s3 = run 3
       ; stall_s0 = seq.stall_s0
       ; stall_s1 = seq.stall_s1
       ; stall_s2 = seq.stall_s2
       ; stall_s3 = seq.stall_s3
       ; tx_pop_s0 = seq.tx_pop_s0
       ; tx_pop_s1 = seq.tx_pop_s1
       ; tx_pop_s2 = seq.tx_pop_s2
       ; tx_pop_s3 = seq.tx_pop_s3
       ; rx_data_s0 = seq.rx_data_s0
       ; rx_data_s1 = seq.rx_data_s1
       ; rx_data_s2 = seq.rx_data_s2
       ; rx_data_s3 = seq.rx_data_s3
       ; rx_push_s0 = seq.rx_push_s0
       ; rx_push_s1 = seq.rx_push_s1
       ; rx_push_s2 = seq.rx_push_s2
       ; rx_push_s3 = seq.rx_push_s3
       ; fifo_err_clr_s0 = hst.fifo_err_clr_s0
       ; fifo_err_clr_s1 = hst.fifo_err_clr_s1
       ; fifo_err_clr_s2 = hst.fifo_err_clr_s2
       ; fifo_err_clr_s3 = hst.fifo_err_clr_s3
       ; host_tx_data = hst.host_tx_data
       ; host_tx_push_s0 = hst.host_tx_push_s0
       ; host_tx_push_s1 = hst.host_tx_push_s1
       ; host_tx_push_s2 = hst.host_tx_push_s2
       ; host_tx_push_s3 = hst.host_tx_push_s3
       ; host_rx_pop_s0 = hst.host_rx_pop_s0
       ; host_rx_pop_s1 = hst.host_rx_pop_s1
       ; host_rx_pop_s2 = hst.host_rx_pop_s2
       ; host_rx_pop_s3 = hst.host_rx_pop_s3
       });
  (* TOP-PIN-002, TOP-PIN-003, TOP-PIN-006: [uo_out] is ATTN on bit 0, MISO on bit 3 and the
     output pin space's indices 8..13 on bits 1, 2, 4..7 (SEQ-PIN-001). TOP-PIN-004: [uio] is
     the pin array's alone. Every bit is a block's flip-flop, wired through (TOP-LAT-001), and
     each clears to 0 (TOP-RST-002..005, TOP-RST-007). [ena] is unused (TOP-ENA-001). *)
  { O.uo_out =
      concat_msb
        [ select seq.pin_out 13 10; hst.miso; select seq.pin_out 9 8; hst.attn ] -- "uo_out"
  ; uio_out = select seq.pin_out 7 0
  ; uio_oe = seq.pin_oe
  }
;;
