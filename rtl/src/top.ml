(* Tiny Tapeout top level. Spec: spec/top.md requirements TOP-xxx. *)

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

(* 115200 baud at 48 MHz: divisor 417, so T = 418 cycles per bit. TOP-PIN-001 (Withdrawn
   2026-12-13) for the wiring, TOP-CLK-002 for the frequency. *)
let gate_divisor = 417

(* Synchroniser depth fixed at 2: the depth TOP-SYN-002 requires of the host link and [rst_n],
   and the depth TOP-SYN-003 requires of every protocol pin before any configuration write.
   TOP-SYN-003's reset default holds here for the six of the thirteen protocol input bits the
   gate wiring reads - [ui_in[7:3]], read as data bits, and [uio_in.:(0)], read as valid - and
   not for the other seven: nothing reads [uio_in[7:1]], and a chain on an input nothing reads
   is dead logic synthesis removes. Those seven get their chains with the pin array
   (TOP-PIN-004) and the pins it configures, outside this issue's L_out/L_in scope (#52);
   the selectable depth-1 leg is SEQ-* configuration state that does not exist yet. *)
let sync_depth = 2

(* How far TOP-LAT-001's flip-flop clause reaches on this wiring. Its Acceptance is stated
   against the generated Verilog, and there all 24 output bits are flip-flop outputs (the
   expect test in rtl/test/test_top.ml checks exactly that). In the *synthesised netlist* only
   the two bits that carry a value the core computes survive as flip-flops: [uo_out[7:2]],
   [uio_out] and [uio_oe] are tied to a constant that is also their reset value
   (TOP-RST-002, TOP-RST-003), so every one of those flip-flops has D = Q-at-reset and any
   optimiser folds it to a tie - `yosys -p "synth"` leaves `assign uio_oe = 8'h00`. An RTL
   `keep` attribute does not change that: yosys 0.72's `opt_dff` rewires the constant through
   and `opt_clean` drops the dead flip-flop, keep or no keep (measured on this design and on a
   six-line test case). So L_out = 1 is confirmed in the netlist for the bits that have a
   latency to measure, and the remaining 22 bits get theirs when the pin array (TOP-PIN-004)
   drives them from real logic. Area cost of the registers on the tied ports: zero. *)

(* L_out and L_in at the 48 MHz retarget (TOP-LAT-001, TOP-LAT-002, TOP-CLK-002; #80):
   unchanged - still L_out = 1 and L_in = 2 cycles. Both constants are re-measured against this
   design at 48 MHz by the two expect tests in rtl/test/test_top.ml, green under `make unit`:
   the port-register test for TOP-LAT-001's netlist clause, and the N-free shift-of-3 test
   that gives TOP-LAT-002's L_in = 2. What those tests cannot see is whether closing timing at
   the new period forced a pipeline stage in somewhere, which would raise the constants. It
   did not, and the evidence is:

   - The retarget's entire netlist delta is one constant. src/golem.v at c634a04 (48 MHz)
     differs from 504989b (50 MHz) in exactly one line - the gate_divisor literal above - and
     a flattened `yosys synth` of the two netlists has the same 53 flip-flops either way (and
     one combinational cell fewer at 48 MHz). No register was added anywhere, in the pin path
     or outside it.
   - That netlist already closes against the *tighter* of the two constraints. The gds
     workflow's post-PnR STA at CLOCK_PERIOD = 20 ns (run 50479472818, commit 504989b) reports
     0 setup, 0 hold, 0 max-cap and 0 max-slew violations in all three PVT corners
     (nom_fast_1p32V_m40C, nom_slow_1p08V_125C, nom_typ_1p20V_25C), worst setup slack
     15.1061 ns - a worst path near 4.9 ns, under a quarter of the period. Growing the period
     to 20.833 ns relaxes setup on identical logic, and hold does not depend on the period at
     all, so no closure fix is due at 48 MHz. A post-PnR STA constrained at 20.833 ns will
     confirm this rather than decide it; none exists yet, because gds runs nightly and did not
     fire on c634a04's push.

   The pads themselves guarantee something narrower, worth keeping separate from the above:
   there is no combinational logic between a pad and the first flip-flop (the sync_depth
   chains, TOP-SYN-001/TOP-SYN-002) nor between the last flip-flop and a pad (uo_out_spec,
   TOP-LAT-001). So a closure fix, if one were ever needed, would have to land inside a core
   block - golem_uart_tx's 16-bit compare-and-increment is the deep path there - and not at
   the pins. That says where a fix would go, not that none is needed; only STA says that. *)

let create scope (i : _ I.t) : _ O.t =
  let ( -- ) = Scope.naming scope in
  (* TOP-SYN-002: [rst_n] synchronises at depth 2. TOP-RST-006: this chain's two stages take
     no reset at all - they are the source of [clear], so a chain cleared by its own output
     would never leave reset - and an external input may not be an asynchronous reset
     (TOP-CLK-003) either. No set, reset or clock-enable pin is connected on either stage. *)
  let rst_spec = Reg_spec.create ~clock:i.clk () in
  let rst_n_sync =
    Fn.apply_n_times ~n:sync_depth (fun d -> reg rst_spec d) i.rst_n -- "rst_n_sync"
  in
  let clear = (~:rst_n_sync -- "clear") in
  (* TOP-RST-001: [clear] is the synchronised [rst_n], inverted. *)
  let spec = Reg_spec.create ~clock:i.clk ~clear () in
  (* TOP-SYN-001, TOP-SYN-002: every external input the gate reads is synchronised at depth 2,
     first stage on the port directly, before the core (the gate) uses it. *)
  let synchronise x = Fn.apply_n_times ~n:sync_depth (fun d -> reg spec d) x in
  let data = synchronise i.ui_in -- "data_sync" in
  let valid = synchronise i.uio_in.:(0) -- "valid_sync" in
  let uart =
    Uart_tx.hierarchical
      scope
      { Uart_tx.I.clock = i.clk (* TOP-CLK-001 *)
      ; clear
      ; data
      ; valid
      ; divisor = of_int ~width:16 gate_divisor
      }
  in
  (* TOP-LAT-001: every [uo_out]/[uio_out]/[uio_oe] bit is a flip-flop output, L_out = 1
     cycle - the value the core computes during cycle [c] is captured at edge [c+1] and
     carried on the pad during cycle [c+1]. *)
  (* [uo_out]'s register must clear to the gate's own idle value (ready = 1, tx = 1 -
     UTX-RST-001), not to 0: otherwise the extra register this requirement adds would hold
     the pad low for one cycle after reset even though the core it latches from is already
     idle, regressing TOP-RST-001 / UTX-RST-001's "idles high immediately" behaviour. *)
  let uo_out_spec = Reg_spec.override spec ~clear_to:(of_int ~width:8 0b11) in
  let uo_out_d = (zero 6 @: uart.ready @: uart.tx) -- "uo_out_d" in
  (* [ena] (always 1 while powered) and uio_in[7:1] are unused in the gate wiring. *)
  (* TOP-RST-002, TOP-RST-003: both clear to 8'h00 and the gate wiring never changes them, so
     every bidirectional pin is an input out of reset and Golem drives nothing it was not told
     to drive. These two registers are the ones synthesis folds (see above). *)
  { O.uo_out = reg uo_out_spec uo_out_d -- "uo_out"
  ; uio_out = reg spec (zero 8)
  ; uio_oe = reg spec (zero 8)
  }
;;
