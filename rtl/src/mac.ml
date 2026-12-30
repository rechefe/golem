(* The MAC-assist units: spec/mac.md, the MAC-* requirements. Issue #279.

   Per sequencer: the fractional tick divider with resync, the deadline timer and the CRC. Once:
   the bit stuffer and the NRZI coder (claimable) and the SOP/EOP detector (MAC-CLM-006).

   Ports follow spec/mac.md's Interface table, the dagger-marked ones included, with each
   *per sequencer* signal split into [_s0]..[_s3] as fif.ml does (N = 4 is hard-coded).
   [CRC_W] is the [?crc_w] argument of [create] (MAC-CRC-005).

   Generated to src/golem.v as its own top-level circuit and not instantiated in the chip top:
   the peers' halves of the dagger signals are spec/mac.md's "Open points". *)

open! Core
open! Hardcaml
open Signal

let n = 4
let default_crc_w = 16 (* spec/mac.md "Parameters and named constants". *)
let tmr_w = 24

module I = struct
  type 'a t =
    { clock : 'a
    ; clear : 'a
    ; run_s0 : 'a
    ; run_s1 : 'a
    ; run_s2 : 'a
    ; run_s3 : 'a
    ; srst_s0 : 'a
    ; srst_s1 : 'a
    ; srst_s2 : 'a
    ; srst_s3 : 'a
    ; cfg_addr : 'a [@bits 7]
    ; cfg_wdata : 'a [@bits 8]
    ; cfg_we : 'a
    ; maccfg_data_s0 : 'a [@bits 5]
    ; maccfg_data_s1 : 'a [@bits 5]
    ; maccfg_data_s2 : 'a [@bits 5]
    ; maccfg_data_s3 : 'a [@bits 5]
    ; maccfg_we_s0 : 'a
    ; maccfg_we_s1 : 'a
    ; maccfg_we_s2 : 'a
    ; maccfg_we_s3 : 'a
    ; pin_in : 'a [@bits 16]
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
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { tick_en_s0 : 'a
    ; tick_en_s1 : 'a
    ; tick_en_s2 : 'a
    ; tick_en_s3 : 'a
    ; mac_flags : 'a [@bits 8]
    ; mac_crc : 'a [@bits 32]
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
    ; claim_ref_s0 : 'a
    ; claim_ref_s1 : 'a
    ; claim_ref_s2 : 'a
    ; claim_ref_s3 : 'a
    ; trap_s0 : 'a
    ; trap_s1 : 'a
    ; trap_s2 : 'a
    ; trap_s3 : 'a
    ; trap_pc_s0 : 'a [@bits 5]
    ; trap_pc_s1 : 'a [@bits 5]
    ; trap_pc_s2 : 'a [@bits 5]
    ; trap_pc_s3 : 'a [@bits 5]
    ; irq_set : 'a [@bits 8]
    }
  [@@deriving hardcaml]
end

let module_name = "golem_mac"

(* The configuration fields of one sequencer (MAC-MAP-001, 0x51 .. 0x66). *)
type seq_cfg =
  { tdiv_int : Signal.t
  ; tdiv_frac : Signal.t
  ; bt : Signal.t
  ; rs_en : Signal.t
  ; rs_pin : Signal.t
  ; tmr_load : Signal.t
  ; tmr_trap : Signal.t
  ; tmr_irq : Signal.t
  ; refin : Signal.t
  ; refout : Signal.t
  ; xorout : Signal.t
  ; poly : Signal.t
  ; init : Signal.t
  ; res : Signal.t
  }

let create ?(crc_w = default_crc_w) (scope : Scope.t) (i : _ I.t) : _ O.t =
  if crc_w < 16 || crc_w > 32 then raise_s [%message "CRC_W out of range" (crc_w : int)];
  let ( -- ) = Scope.naming scope in
  let spec = Reg_spec.create ~clock:i.clock ~clear:i.clear () in
  let per f = Array.init n ~f in
  let port a b c d = [| a; b; c; d |] in
  let run = port i.run_s0 i.run_s1 i.run_s2 i.run_s3 in
  let srst = port i.srst_s0 i.srst_s1 i.srst_s2 i.srst_s3 in
  let maccfg_data =
    port i.maccfg_data_s0 i.maccfg_data_s1 i.maccfg_data_s2 i.maccfg_data_s3
  in
  let maccfg_we = port i.maccfg_we_s0 i.maccfg_we_s1 i.maccfg_we_s2 i.maccfg_we_s3 in
  let chn_out = port i.chn_out_s0 i.chn_out_s1 i.chn_out_s2 i.chn_out_s3 in
  let chn_out_bit =
    port i.chn_out_bit_s0 i.chn_out_bit_s1 i.chn_out_bit_s2 i.chn_out_bit_s3
  in
  let chn_in = port i.chn_in_s0 i.chn_in_s1 i.chn_in_s2 i.chn_in_s3 in
  let chn_in_pin =
    port i.chn_in_pin_s0 i.chn_in_pin_s1 i.chn_in_pin_s2 i.chn_in_pin_s3
  in
  let pins = bits_lsb i.pin_in in
  let any list = reduce ~f:( |: ) list in

  (* Configuration fields, MAC-MAP-001 and MAC-MAP-002: each byte lands on its own edge. *)
  let at addr = i.cfg_we &: (i.cfg_addr ==:. addr) in
  let field ?(when_ = vdd) addr hi lo =
    reg spec ~enable:(at addr &: when_) (select i.cfg_wdata hi lo)
  in
  let msel = field 0x50 1 0 in
  let cfg =
    per (fun s ->
      let field = field ~when_:(msel ==:. s) in
      let byte addr = field addr 7 0 in
      (* A CRC_W-bit value: bytes 0 and 1 at [lo], bytes 2 and 3 at [hi] (MAC-CRC-005). *)
      let wide ~lo ~hi =
        [ lo; lo + 1; hi; hi + 1 ]
        |> List.filteri ~f:(fun k _ -> 8 * k < crc_w)
        |> List.mapi ~f:(fun k addr -> field addr (Int.min 7 (crc_w - (8 * k) - 1)) 0)
        |> concat_lsb
      in
      { tdiv_int = concat_lsb [ byte 0x52; byte 0x53 ]
      ; tdiv_frac = byte 0x51
      ; bt = field 0x55 4 0
      ; rs_en = field 0x54 7 7
      ; rs_pin = field 0x54 3 0
      ; tmr_load = concat_lsb [ byte 0x56; byte 0x57; byte 0x58 ]
      ; tmr_trap = field 0x59 4 0
      ; tmr_irq = field 0x59 7 5
      ; refin = field 0x5A 0 0
      ; refout = field 0x5A 1 1
      ; xorout = field 0x5A 2 2
      ; poly = wide ~lo:0x5B ~hi:0x61
      ; init = wide ~lo:0x5D ~hi:0x63
      ; res = wide ~lo:0x5F ~hi:0x65
      })
  in
  let stf_len = field 0x67 2 0 in
  let cod_diff = field 0x68 0 0 in
  let idle = field 0x68 1 1 in
  let det_dp = field 0x69 3 0 in
  let det_dm = field 0x69 7 4 in
  let det_src = field 0x6A 1 0 in
  let det_en = field 0x6A 7 7 in
  let eop_len = field 0x6B 5 0 in
  let crc_sel = field 0x6C 1 0 in
  let at_det_src x = mux det_src (Array.to_list x) in

  (* State registers, declared ahead of their next-value logic. *)
  let stuff_own = per (fun _ -> wire 1) in
  let coder_own = per (fun _ -> wire 1) in
  let dir = per (fun _ -> wire 1) in
  let crc_en = per (fun _ -> wire 1) in
  let tmr = per (fun _ -> wire tmr_w) in
  let crc = per (fun _ -> wire crc_w) in
  let cnt = per (fun _ -> wire 16) in
  let acc = per (fun _ -> wire 8) in
  let owe = per (fun _ -> wire 6) in
  let ph = per (fun _ -> wire 6) in
  let stf_pend = wire 1 in
  let stf_stall = wire 1 in
  let stf_cnt = wire 5 in
  let run_count = wire 3 in
  let lv = wire 1 in

  let running = per (fun s -> ~:(i.clear) &: ~:(srst.(s)) &: run.(s)) in
  (* [srst] outranks a [maccfg] write at the same edge (MAC-RST-002). *)
  let we = per (fun s -> maccfg_we.(s) &: ~:(srst.(s))) in
  let wr_reset = per (fun s -> we.(s) &: bit maccfg_data.(s) 4) in
  let dir_next =
    per (fun s -> ~:(srst.(s)) &: mux2 we.(s) (bit maccfg_data.(s) 0) dir.(s))
  in

  (* The divider's tick and the raw tick (MAC-CLK-001, the MAC-CLK-004 table). *)
  let dtick = per (fun s -> cnt.(s) ==:. 0) in
  let raw =
    per (fun s ->
      mux2 dtick.(s) ~:(msb owe.(s)) (~:(msb owe.(s)) &: (owe.(s) <>:. 0))
      -- sprintf "raw%d" s)
  in
  let raw_running = per (fun s -> running.(s) &: raw.(s)) in
  let trap = per (fun s -> tmr.(s) ==:. 1) (* MAC-TMR-001 *) in

  (* Claims, in ascending sequencer order against the owners at this edge
     (MAC-CLM-001, MAC-CLM-002). *)
  let stuff_req = per (fun s -> bit maccfg_data.(s) 2) in
  let coder_req = per (fun s -> bit maccfg_data.(s) 1) in
  let stuff_free = ~:(any (Array.to_list stuff_own)) in
  let coder_free = ~:(any (Array.to_list coder_own)) in
  let granted =
    List.folding_map (List.range 0 n) ~init:(gnd, gnd) ~f:(fun (stuff_taken, coder_taken) s ->
      let stuff_available = (stuff_free |: stuff_own.(s)) &: ~:stuff_taken in
      let coder_available = (coder_free |: coder_own.(s)) &: ~:coder_taken in
      let grant =
        we.(s)
        &: (~:(stuff_req.(s)) |: stuff_available)
        &: (~:(coder_req.(s)) |: coder_available)
      in
      ( ( stuff_taken |: (grant &: stuff_req.(s))
        , coder_taken |: (grant &: coder_req.(s)) )
      , grant ))
    |> Array.of_list
  in
  (* A 0 bit releases even in a refused write; [srst] releases (MAC-CLM-004). *)
  let own_next own req =
    per (fun s ->
      ~:(srst.(s))
      &: mux2 we.(s) (req.(s) &: (granted.(s) |: own.(s))) own.(s))
  in
  let stuff_own_next = own_next stuff_own stuff_req in
  let coder_own_next = own_next coder_own coder_req in
  (* Unit start: a new owner (MAC-CLM-005), or the owner's [reset] (MAC-CFG-002). *)
  let unit_start own own_next =
    any
      (List.init n ~f:(fun s -> own_next.(s) &: (~:(own.(s)) |: wr_reset.(s))))
  in
  let stuff_start = unit_start stuff_own stuff_own_next in
  let coder_start = unit_start coder_own coder_own_next in
  let stuff_release =
    any (List.init n ~f:(fun s -> stuff_own.(s) &: ~:(stuff_own_next.(s))))
  in

  (* The line state, encoded SE0 = 0, J = 1, K = 2, SE1 = 3 (MAC-CLK-002, "Line state"). *)
  let dp = mux det_dp pins in
  let dm = mux det_dm pins in
  let line = mux2 idle (dm @: dp) (dp @: dm) -- "line_state" in
  (* MAC-CLK-007: a sample of DET_SRC in SE0 is not data. *)
  let se0 = per (fun s -> det_en &: (line ==:. 0) &: (det_src ==:. s)) in

  (* The stuffed bit's edge, r(B) (MAC-STF-001, MAC-STF-003, MAC-STF-004). *)
  let stf_due = stf_pend &: (stf_cnt ==:. 0) in
  let at_rb = per (fun s -> stuff_own.(s) &: raw_running.(s) &: stf_due) in
  let stf_we = per (fun s -> at_rb.(s) &: ~:(dir.(s))) in
  let stf_rx = per (fun s -> at_rb.(s) &: dir.(s)) in

  (* Chain bits (MAC-CFG-006) and the coder's two directions (MAC-COD-001, MAC-COD-002). *)
  let tx_bit = per (fun s -> chn_out.(s) &: ~:(dir.(s))) in
  let rx_bit = per (fun s -> chn_in.(s) &: dir.(s)) in
  let decoded =
    per (fun s -> mux2 coder_own.(s) ~:(chn_in_pin.(s) ^: lv) chn_in_pin.(s))
  in
  let bit_driven = per (fun s -> chn_out_bit.(s) &: ~:(stf_we.(s))) (* MAC-CHN-002 *) in
  let coded = per (fun s -> ~:(bit_driven.(s) ^: lv)) in

  (* The CRC (MAC-CFG-003, MAC-CRC-001, MAC-CRC-002). *)
  Array.iteri crc ~f:(fun s r ->
    let c = cfg.(s) in
    let b = mux2 dir.(s) decoded.(s) chn_out_bit.(s) in
    let step = crc_en.(s) &: (tx_bit.(s) |: (rx_bit.(s) &: ~:(se0.(s)))) in
    let feedback = mux2 c.refin (lsb r) (msb r) ^: b in
    let shifted =
      mux2 c.refin (gnd @: select r (crc_w - 1) 1) (select r (crc_w - 2) 0 @: gnd)
    in
    let stepped = shifted ^: mux2 feedback c.poly (zero crc_w) in
    r
    <== reg
          spec
          (mux2
             srst.(s)
             (zero crc_w)
             (mux2 wr_reset.(s) c.init (mux2 step stepped r)));
    ignore (r -- sprintf "crc%d" s : Signal.t));

  (* The detector (MAC-CLK-002, MAC-CLK-005, MAC-CLK-008). *)
  let prev_line = reg spec line in
  let changed = line <>: prev_line in
  let det_raw = at_det_src raw_running in
  let det_srst = at_det_src srst in
  let lc = wire 6 in
  let lc_step = det_raw &: ~:changed &: (lc <>:. 63) in
  lc
  <== reg
        spec
        (mux2
           (det_srst |: changed)
           (zero 6)
           (mux2 lc_step (lc +:. 1) lc));
  ignore (lc -- "lc" : Signal.t);
  let lc_becomes = uresize lc 7 +:. 1 in
  let det_b = uresize (at_det_src (per (fun s -> cfg.(s).bt))) 7 +:. 1 in
  (* floor (3 * B / 2) = B + floor (B / 2) *)
  let sop_at = det_b +: (gnd @: select det_b 6 1) in
  let act = wire 1 in
  let sop_event =
    (det_en &: lc_step &: (lc_becomes ==: sop_at) &: (line ==:. 2) &: ~:act) -- "sop_ev"
  in
  (* MAC-CLK-005: one stretch of SE0 gives at most one EOP, an EOP_LEN rewrite included. *)
  let eop_seen = wire 1 in
  let eop_event =
    (det_en
     &: lc_step
     &: (lc_becomes ==: uresize eop_len 7)
     &: (line ==:. 0)
     &: ~:eop_seen)
    -- "eop_ev"
  in
  eop_seen
  <== reg spec (~:(det_srst |: changed) &: (eop_event |: eop_seen));
  let det_off = det_srst |: ~:det_en in
  let det_wr_reset = at_det_src wr_reset in
  (* The event wins over a [reset] write; [srst] and DET_EN = 0 win over the event. *)
  let flag ~set ~reset =
    let q = wire 1 in
    q <== reg spec (~:det_off &: (set |: (q &: ~:reset)));
    q
  in
  let sop = flag ~set:sop_event ~reset:(eop_event |: det_wr_reset) -- "sop" in
  let eop = flag ~set:eop_event ~reset:(sop_event |: det_wr_reset) -- "eop" in
  act <== reg spec (~:det_off &: (sop_event |: (act &: ~:eop_event)));
  let sop_loads_coder =
    sop_event &: at_det_src coder_own_next &: at_det_src dir_next
  in
  let sop_loads_stuffer =
    sop_event &: at_det_src stuff_own_next &: at_det_src dir_next
  in

  (* The stuffer (MAC-STF-001, MAC-STF-002, MAC-STF-007). *)
  let owner x = any (List.init n ~f:(fun s -> stuff_own.(s) &: x.(s))) in
  let owner_chain =
    owner (per (fun s -> tx_bit.(s) |: (rx_bit.(s) &: ~:(se0.(s)))))
  in
  let owner_bit = owner (per (fun s -> mux2 dir.(s) decoded.(s) chn_out_bit.(s))) in
  let count_up = uresize run_count 4 +:. 1 in
  let complete =
    owner_chain &: owner_bit &: (stf_len <>:. 0) &: (count_up >=: uresize stf_len 4)
  in
  run_count
  <== reg
        spec
        (priority_select_with_default
           ~default:run_count
           [ { With_valid.valid = sop_loads_stuffer; value = of_int ~width:3 1 }
           ; { valid = stuff_start; value = zero 3 }
           ; { valid = complete |: (owner_chain &: ~:owner_bit); value = zero 3 }
           ; { valid = owner_chain &: (run_count <>:. 7); value = run_count +:. 1 }
           ]);
  ignore (run_count -- "run_count" : Signal.t);
  let cancel = stuff_release |: stuff_start |: sop_loads_stuffer in
  let owner_tick = owner raw_running in
  (* B - 1 = BT of the owner, read at the completing edge and again at r(B). *)
  let owner_bt =
    any (List.init n ~f:(fun s -> mux2 stuff_own.(s) cfg.(s).bt (zero 5)))
  in
  stf_pend <== reg spec (~:cancel &: (complete |: (stf_pend &: ~:(owner_tick &: stf_due))));
  stf_stall
  <== reg
        spec
        (~:cancel
         &: ~:complete
         &: mux2
              (owner_tick &: stf_due)
              (owner_bt <>:. 0)
              (stf_stall &: ~:(owner_tick &: (stf_cnt ==:. 1))));
  stf_cnt
  <== reg
        spec
        (mux2
           (complete |: (owner_tick &: stf_due))
           owner_bt
           (mux2 (owner_tick &: (stf_pend |: stf_stall)) (stf_cnt -:. 1) stf_cnt));
  ignore (stf_pend -- "stf_pend" : Signal.t);
  ignore (stf_stall -- "stf_stall" : Signal.t);
  ignore (stf_cnt -- "stf_cnt" : Signal.t);
  let withhold = stf_stall |: stf_due in
  (* STFERR (MAC-STF-004): [srst] of the owner and a unit start clear it, a release does not. *)
  let stferr = wire 1 in
  let stf_error =
    any (List.init n ~f:(fun s -> stf_rx.(s) &: ~:(se0.(s)) &: decoded.(s)))
  in
  stferr
  <== reg spec (~:(stuff_start |: owner srst) &: (stferr |: stf_error));

  (* The coder's one bit, LV (MAC-COD-001, MAC-COD-002, MAC-CLM-005). *)
  let tx_code = per (fun s -> coder_own.(s) &: (tx_bit.(s) |: stf_we.(s))) in
  let rx_code =
    per (fun s -> coder_own.(s) &: (rx_bit.(s) |: stf_rx.(s)) &: ~:(se0.(s)))
  in
  lv
  <== reg
        spec
        (priority_select_with_default
           ~default:lv
           ([ { With_valid.valid = sop_loads_coder; value = dp }
            ; { valid = coder_start; value = idle }
            ]
            @ List.init n ~f:(fun s ->
              { With_valid.valid = tx_code.(s); value = coded.(s) })
            @ List.init n ~f:(fun s ->
              { With_valid.valid = rx_code.(s); value = chn_in_pin.(s) })));
  ignore (lv -- "lv" : Signal.t);

  (* Ownership, MACCFG<s> and REF<s> (MAC-CFG-001, MAC-CLM-003). *)
  let claim_ref =
    per (fun s ->
      stuff_own.(s) <== reg spec stuff_own_next.(s);
      coder_own.(s) <== reg spec coder_own_next.(s);
      ignore (stuff_own.(s) -- sprintf "stuff_own%d" s : Signal.t);
      ignore (coder_own.(s) -- sprintf "coder_own%d" s : Signal.t);
      dir.(s) <== reg spec dir_next.(s);
      crc_en.(s)
      <== reg spec (~:(srst.(s)) &: mux2 we.(s) (bit maccfg_data.(s) 3) crc_en.(s));
      let q = wire 1 in
      let refused = ~:(granted.(s)) &: (stuff_req.(s) |: coder_req.(s)) in
      q <== reg spec (~:(srst.(s)) &: mux2 we.(s) refused q);
      q)
  in

  (* The deadline timer (MAC-TMR-001, -002, -006, -007). *)
  Array.iteri tmr ~f:(fun s t ->
    let disarm = srst.(s) |: (we.(s) &: (maccfg_data.(s) ==:. 0)) in
    let count =
      mux2 (t >:. 1) (t -:. 1) (mux2 (trap.(s) &: running.(s)) (zero tmr_w) t)
    in
    t <== reg spec (mux2 disarm (zero tmr_w) (mux2 wr_reset.(s) cfg.(s).tmr_load count));
    ignore (t -- sprintf "tmr%d" s : Signal.t));

  (* The divider, the resync and the bit phase (MAC-CLK-001, -003, -004). *)
  Array.iteri cnt ~f:(fun s cnt ->
    let c = cfg.(s) in
    let running = running.(s) in
    let bypass = c.tdiv_int ==:. 0 in
    let watched = mux c.rs_pin pins in
    let transition =
      (running &: c.rs_en &: dir.(s) &: ~:bypass &: (watched <>: reg spec watched))
      -- sprintf "transition%d" s
    in
    let sum = uresize acc.(s) 9 +: uresize c.tdiv_frac 9 in
    let period = c.tdiv_int -:. 1 in
    cnt
    <== reg
          spec
          (mux2
             ~:running
             (zero 16)
             (mux2
                transition
                period
                (mux2
                   dtick.(s)
                   (mux2 bypass (zero 16) (period +: uresize (msb sum) 16))
                   (cnt -:. 1))));
    acc.(s)
    <== reg
          spec
          (mux2
             (~:running |: transition)
             (zero 8)
             (mux2 dtick.(s) (mux2 bypass (zero 8) (select sum 7 0)) acc.(s)));
    let b = uresize c.bt 6 +:. 1 in
    let sample = rx_bit.(s) |: stf_rx.(s) in
    let ph_tick = mux2 sample (zero 6) (mux2 (ph.(s) >=: b) b (ph.(s) +:. 1)) in
    let ph_running = mux2 raw.(s) ph_tick ph.(s) in
    (* B = 1 after [clear] (MAC-RST-001). *)
    let ph_spec = Reg_spec.override spec ~clear_to:(of_int ~width:6 1) in
    ph.(s) <== reg ph_spec (mux2 running ph_running b);
    let owed = mux2 (ph_running <: b) (srl b 1 -: ph_running) (zero 6) in
    let owe_now = owe.(s) in
    let negative = msb owe_now in
    owe.(s)
    <== reg
          spec
          (mux2
             ~:running
             (zero 6)
             (mux2
                transition
                owed
                (priority_select_with_default
                   ~default:owe_now
                   [ { With_valid.valid = dtick.(s) &: bypass; value = zero 6 }
                   ; { valid = dtick.(s) &: negative; value = owe_now +:. 1 }
                   ; { valid = ~:(dtick.(s)) &: ~:negative &: (owe_now <>:. 0)
                     ; value = owe_now -:. 1
                     }
                   ])));
    ignore (cnt -- sprintf "div_cnt%d" s : Signal.t);
    ignore (acc.(s) -- sprintf "div_acc%d" s : Signal.t);
    ignore (owe_now -- sprintf "owe%d" s : Signal.t);
    ignore (ph.(s) -- sprintf "ph%d" s : Signal.t));

  (* MAC-CLK-006: a function of this block's registers alone. *)
  let tick_en =
    per (fun s -> raw.(s) &: ~:(stuff_own.(s) &: withhold) &: ~:(trap.(s)))
  in
  (* MAC-CHN-002, MAC-CHN-004: combinational. *)
  let chn_out_pins =
    per (fun s ->
      let encodes = coder_own.(s) &: ~:(dir.(s)) in
      let pin0 = mux2 encodes coded.(s) bit_driven.(s) in
      let pin1 = encodes &: cod_diff &: ~:pin0 in
      pin1 @: pin0)
  in
  let chn_in_bit =
    per (fun s ->
      mux2 (coder_own.(s) &: dir.(s) &: ~:(se0.(s))) decoded.(s) chn_in_pin.(s))
  in
  (* MAC-CRC-003 *)
  let mac_crc =
    mux
      crc_sel
      (List.init n ~f:(fun s ->
         let c = cfg.(s) in
         let out = mux2 c.refout (reverse crc.(s)) crc.(s) in
         uresize (mux2 c.xorout ~:out out) 32))
  in
  (* MAC-FLG-001, MAC-CRC-004 *)
  let crc_ok = per (fun s -> crc.(s) ==: cfg.(s).res) in
  let mac_flags =
    concat_msb
      ([ any (Array.to_list claim_ref); stferr; eop; sop ]
       @ List.rev (Array.to_list crc_ok))
  in
  (* MAC-TMR-005 *)
  let irq_set =
    any
      (List.init n ~f:(fun s ->
         mux2 (trap.(s) &: running.(s)) (binary_to_onehot cfg.(s).tmr_irq) (zero 8)))
  in
  { O.tick_en_s0 = tick_en.(0)
  ; tick_en_s1 = tick_en.(1)
  ; tick_en_s2 = tick_en.(2)
  ; tick_en_s3 = tick_en.(3)
  ; mac_flags
  ; mac_crc
  ; chn_out_pins_s0 = chn_out_pins.(0)
  ; chn_out_pins_s1 = chn_out_pins.(1)
  ; chn_out_pins_s2 = chn_out_pins.(2)
  ; chn_out_pins_s3 = chn_out_pins.(3)
  ; stf_we_s0 = stf_we.(0)
  ; stf_we_s1 = stf_we.(1)
  ; stf_we_s2 = stf_we.(2)
  ; stf_we_s3 = stf_we.(3)
  ; chn_in_bit_s0 = chn_in_bit.(0)
  ; chn_in_bit_s1 = chn_in_bit.(1)
  ; chn_in_bit_s2 = chn_in_bit.(2)
  ; chn_in_bit_s3 = chn_in_bit.(3)
  ; claim_ref_s0 = claim_ref.(0)
  ; claim_ref_s1 = claim_ref.(1)
  ; claim_ref_s2 = claim_ref.(2)
  ; claim_ref_s3 = claim_ref.(3)
  ; trap_s0 = trap.(0)
  ; trap_s1 = trap.(1)
  ; trap_s2 = trap.(2)
  ; trap_s3 = trap.(3)
  ; trap_pc_s0 = cfg.(0).tmr_trap
  ; trap_pc_s1 = cfg.(1).tmr_trap
  ; trap_pc_s2 = cfg.(2).tmr_trap
  ; trap_pc_s3 = cfg.(3).tmr_trap
  ; irq_set
  }
;;

let hierarchical ?instance ?crc_w scope i =
  let module H = Hierarchy.In_scope (I) (O) in
  H.hierarchical ?instance ~scope ~name:module_name (create ?crc_w) i
;;
