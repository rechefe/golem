(* The host's configuration byte bus (HST-MAP-004's [cfg_addr]/[cfg_wdata]/[cfg_we]) decoded
   into the packed words golem_seq_array's configuration registers take (seq_core.ml's [Cfg],
   seq_pins.ml's [Pin_cfg]). Spec: spec/hst.md, "The register map".

   Purely combinational: each word is the register's current value with the addressed byte's
   fields replaced, so the register itself captures the write at the byte-commit edge
   (HST-FRM-005, SEQ-PIN-010) and no second copy of the configuration exists. The MAC region,
   0x50..0x6F, decodes to nothing here. *)

open! Core
open! Hardcaml
open Signal
module Cfg = Seq_core.Cfg
module Pin_cfg = Seq_pins.Pin_cfg

(* [(offset, byte_lo, word_lo, width)]: bits [byte_lo +: width] of the byte at [offset] are bits
   [word_lo +: width] of the packed word. A byte bit no row names is reserved and discarded. *)

(* PMAP_OUT, PMAP_SET, PMAP_IN, PMAP_SIDE, OSHIFT, ISHIFT at 0x20 + 8s + offset. *)
let seq_fields =
  [ 0, 0, Cfg.out_base_lo, 4
  ; 0, 4, Cfg.out_width_lo, 4
  ; 1, 0, Cfg.set_base_lo, 4
  ; 1, 4, Cfg.set_width_lo, 4
  ; 2, 0, Cfg.in_base_lo, 4
  ; 2, 4, Cfg.in_width_lo, 4
  ; 3, 0, Cfg.side_base_lo, 4
  ; 3, 4, Cfg.side_width_lo, 3
  ; 3, 7, Cfg.side_pindirs_lo, 1
  ; 4, 0, Cfg.pull_thresh_lo, 5
  ; 4, 5, Cfg.osr_dir_lo, 1
  ; 4, 6, Cfg.autopull_lo, 1
  ; 5, 0, Cfg.push_thresh_lo, 5
  ; 5, 5, Cfg.isr_dir_lo, 1
  ; 5, 6, Cfg.autopush_lo, 1
  ]
;;

(* OD, OINV0, OINV1, IINV0, IINV1, SDEPTH0, SDEPTH1 at 0x40 + offset. *)
let pin_fields =
  [ 0, 0, Pin_cfg.od_lo, 8
  ; 1, 0, Pin_cfg.oinv_lo, 8
  ; 2, 0, Pin_cfg.oinv_lo + 8, 6
  ; 3, 0, Pin_cfg.iinv_lo, 8
  ; 4, 0, Pin_cfg.iinv_lo + 8, 5
  ; 5, 0, Pin_cfg.sdepth_lo, 8
  ; 6, 0, Pin_cfg.sdepth_lo + 8, 5
  ]
;;

let merge fields ~offset ~wdata word =
  let bits = Array.of_list (bits_lsb word) in
  List.iter fields ~f:(fun (field_offset, byte_lo, word_lo, width) ->
    let hit = offset ==:. field_offset in
    for k = 0 to width - 1 do
      bits.(word_lo + k) <- mux2 hit (bit wdata (byte_lo + k)) bits.(word_lo + k)
    done);
  concat_lsb (Array.to_list bits)
;;

(* Sequencer [s]'s block, 0x20 + 8s .. 0x27 + 8s: the write enable and the word to write. *)
let seq_write ~s ~cfg_we ~cfg_addr ~cfg_wdata ~current =
  let we = cfg_we &: (select cfg_addr 6 3 ==:. 0b0100 + s) in
  we, merge seq_fields ~offset:(select cfg_addr 2 0) ~wdata:cfg_wdata current
;;

(* The per-pin block, 0x40 .. 0x47. *)
let pin_write ~cfg_we ~cfg_addr ~cfg_wdata ~current =
  let we = cfg_we &: (select cfg_addr 6 3 ==:. 0b1000) in
  we, merge pin_fields ~offset:(select cfg_addr 2 0) ~wdata:cfg_wdata current
;;
