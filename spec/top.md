# Tiny Tapeout top level (`TOP`)

Status: **v2, the MAS v1 top level.** Fixes the pin map, the clock, the reset, the input
synchronisers and the pad latency constants that every other block is written against. It
replaces the v1 gate wiring (`TOP-PIN-001`, **Withdrawn**), which exposed the UART transmitter
directly on pins to prove the flow.

Module name: `tt_um_rechefe_golem` (Tiny Tapeout standard ports).

**Applicability during the transition.** The requirements below describe the top level once the
host link (`HST-*`), the sequencer (`SEQ-*`) and the data path (`FIF-*`) blocks exist. Until
they are instantiated the top level still carries the v1 gate wiring; see
**Withdrawn requirements** at the end of this file for the criterion that sorts the
requirements, exactly which five that wiring contradicts, and what may still be built against
it.

## Interface

The Tiny Tapeout standard ports, and nothing else. Widths are fixed by Tiny Tapeout.

| Port      | Dir | Width | Description                                                     |
|-----------|-----|-------|-----------------------------------------------------------------|
| `clk`     | in  | 1     | The only clock. Rising edge. 48 MHz (`TOP-CLK-002`).             |
| `rst_n`   | in  | 1     | Active-low external reset. Source of `clear` (`TOP-RST-001`).    |
| `ena`     | in  | 1     | Tile enable. Gates nothing (`TOP-ENA-001`).                      |
| `ui_in`   | in  | 8     | Dedicated inputs: host link (`[2:0]`) and input-only protocol pins (`[7:3]`). |
| `uo_out`  | out | 8     | Dedicated outputs: `ATTN` (`[0]`), MISO (`[3]`), output-only protocol/trace pins. |
| `uio_in`  | in  | 8     | Bidirectional pin array, input side. The protocol pin array.     |
| `uio_out` | out | 8     | Bidirectional pin array, output data.                            |
| `uio_oe`  | out | 8     | Bidirectional pin array, output enable. 1 = drive, 0 = input.    |

## Definitions

- *Edge e*, *value at edge e*: as `README.md` defines them, for `clk`.
- *Cycle c*: the interval between edge `c` and edge `c+1`. A port, pad or internal signal
  *carries* a value *during cycle c* when it holds that value for the whole of that interval.
  A signal carrying a value during cycle `c` is the value that a flip-flop reading it captures
  at edge `c+1` — "carries during cycle `c`" and `README.md`'s "value at edge `c+1`" are the
  same statement, and this file uses cycles because pad latency is counted in them.
- *Pad*: the chip pin outside the Tiny Tapeout mux. `uo_out`, `uio_out` and `uio_oe` reach
  their pads, and `ui_in` and `uio_in` come from theirs, through the mux and the pad cells
  only — combinational wiring Golem does not build and this file charges no cycle for.
- *External input*: a bit of `ui_in`, a bit of `uio_in`, or `rst_n`. `ena` and `clk` are not
  external inputs; `TOP-ENA-001` and `TOP-CLK-001` cover them.
- *Core*: every block inside `tt_um_rechefe_golem`, i.e. everything after an input
  synchroniser and before an output register.
- *Far end*: the device at the other end of a protocol link — an SPI slave, an SWD target, an
  I2C peripheral. Not built by us and not modelled by any requirement here except
  `TOP-LAT-003`.

### Named constants

| Constant | Value | Meaning                                                               |
|----------|-------|-----------------------------------------------------------------------|
| `L_out`  | 1 cycle | Core writes a pin value during cycle `c`; the pad carries it during cycle `c+1` (`TOP-LAT-001`). |
| `t_co`   | 1 cycle | Budgeted **assumption** about the far end's clock-to-out (`TOP-LAT-003`). |
| `L_in`   | `d` cycles, `d` = 2 at reset | Pad carries a value during cycle `c`; the core reads it during cycle `c+d` (`TOP-LAT-002`). |
| `L_rt`   | `L_out + t_co + L_in` = 4 cycles at `d` = 2 | Pad round trip: drive a pin, read the far end's answer (`TOP-LAT-004`). |

## Pin map

The host link needs no bidirectional pin — `CSn`, `SCK` and `MOSI` are inputs and `MISO` is an
output — so all eight `uio` stay free for protocols. The assignment is chosen so that both demo
board generations can drive the link with a **hardware** SPI peripheral rather than bit-banging
it.

| Signal    | TT pin      | RP2040 demo board      | RP2350 demo board v3 |
|-----------|-------------|------------------------|----------------------|
| Host CSn  | `ui_in[0]`  | GPIO9 `SPI1_SS_N`      | GPIO17 `SPI0.cs`     |
| Host SCK  | `ui_in[1]`  | GPIO10 `SPI1_SCLK`     | GPIO18 `SPI0.sck`    |
| Host MOSI | `ui_in[2]`  | GPIO11 `SPI1_TX`       | GPIO19 `SPI0.tx`     |
| Host MISO | `uo_out[3]` | GPIO8 `SPI1_RX`        | GPIO36 `SPI0.rx`     |
| `ATTN`    | `uo_out[0]` | —                      | —                    |

MISO is `uo_out[3]` and not `uo_out[0]` because `uo_out[0]` is GPIO5 = `SPI0_SS_N` on the
RP2040 board, which is not a receive-capable pin; with MISO there the host would have to
bit-bang the whole link.

## Requirements

### TOP-CLK-001 — One clock domain

**Statement**: `clk` is the only clock on the chip. Every flip-flop in
`tt_um_rechefe_golem` is clocked by the rising edge of `clk`. No block derives, divides, gates
or inverts a clock, and no signal crosses from one clock domain to another, because there is
only one.

**Acceptance**: a clock report over the synthesised netlist names exactly one clock net,
`clk`, driving every flip-flop; the netlist contains no clock-gate, clock-divider and no
clock-inverter cell, and every **assertion** in `formal/` proves unbounded with no multi-clock
assumption.

**Note**: the last clause is about assertions alone. A `cover` job is bounded by construction —
`formal/uart_tx.sby` runs its covers at `depth 40` — so "proves unbounded" is not a thing a
cover can satisfy, and a clause that demanded it of every property would be false as soon as
the first reachability cover was written.

**Note**: this is the verification thesis, not an implementation preference. One domain is
what keeps every proof unbounded and cheap. It is also what forces `TOP-CLK-003`
(`SCK` is data) and `TOP-SYN-001` (every input is synchronised).

**Note**: this requirement is `TOP-CLK-001` amended. In v1 it also carried `clear = not rst_n`;
that half is now `TOP-RST-001`, stated cycle-exactly. No behaviour named by the v1 text is
dropped.

### TOP-CLK-002 — Core clock frequency is 48 MHz

**Statement**: the target frequency of `clk` is 48 MHz, a period of 20.833 ns. Every cycle
count in this directory is a count of `clk` cycles and converts to time at that period; every
frequency this directory derives is derived from 48 MHz.

**Acceptance**: `info.yaml` declares `clock_hz: 48000000`, `src/config.json` sets
`CLOCK_PERIOD` to 20.833 ns **or shorter**, and the GDS closes timing at the period it sets:
the static timing analysis of the routed layout reports a worst setup slack and a worst hold
slack that are both at least 0 at **each** of the three corners `nom_fast_1p32V_m40C`,
`nom_typ_1p20V_25C` and `nom_slow_1p08V_125C`.

**Note**: the bound on `CLOCK_PERIOD` is an upper bound because `CLOCK_PERIOD` is the static
timing constraint, not a declaration of operating speed. A longer period closes timing more
easily and at a lower frequency, so any `CLOCK_PERIOD` above 20.833 ns leaves a chip that is
not shown to run at 48 MHz; tightening it below 20.833 ns for margin is always conformant.

**Note**: the slacks are read from the hardening run's own summary,
`runs/wokwi/*-openroad-stapostpnr/summary.rpt` in the `GDS_logs` artifact of the `gds` workflow:
one row per corner, columns *Setup Worst Slack* and *Hold Worst Slack*. A green `gds` job is not
evidence for this clause. The flow fails the job on a setup violation at the typical corner
alone (`TIMING_VIOLATION_CORNERS` is `*typ*`) and reports one at the slow or fast corner as a
warning, so a layout that misses setup at the slow corner still hardens green.

**Note**: all three corners and not the typical one, because nothing selects the parts or
controls their supply and temperature. A layout that closes only at the typical corner shows
48 MHz for a typical die at 1.20 V and 25 °C, and the Statement carries no such condition.

**Note**: the summary's *Max Slew* and *Max Cap* counts are no part of this clause. They count
pins over a cell library's transition and load limits, not paths short of slack. A run can
therefore meet this clause and still report them.

**Note**: 48 MHz and not 50 because USB low speed is 1.5 Mbit/s, which is exactly 32 cycles per
bit at 48 MHz and 33.33 at 50. A fractional divider at 50 MHz places edges ±1.5 % of a bit time
from nominal, the entire low-speed tolerance before the host's own error. Every other workload
is indifferent.

### TOP-CLK-003 — No external input is a clock or an asynchronous reset

**Statement**: no external input drives any flip-flop's clock pin, clock enable, or
asynchronous set or reset. In particular the host's `SCK` (`ui_in[1]`) is
sampled as data in the `clk` domain and is never a clock: the host link oversamples it rather
than being clocked by it.

**Acceptance**: in the synthesised netlist no flip-flop has a connected asynchronous set or
reset pin, and no path from `ui_in`, `uio_in` or `rst_n` reaches any flip-flop's clock pin,
clock-enable pin or asynchronous set or reset pin.

**Note**: that those inputs reach *only* flip-flop **data** pins — that none of them reaches the
core through combinational logic instead of a synchroniser — is `TOP-SYN-001`'s Acceptance, not
this one's. This requirement is about clock and asynchronous-reset pins alone, so that the two
can be checked, and fail, independently.

### TOP-CLK-004 — Minimum host `SCK` level width, and hence maximum `SCK` frequency

**Statement**: the host holds each `SCK` level — high and low alike — for at least 4 `clk`
cycles, measured at the `SCK` pad; hence an `SCK` period spans at least 8 `clk` cycles and
`SCK` does not exceed `clk` / 8 = 6 MHz. A host that presents a shorter level, at any
frequency and any duty cycle, violates this requirement; Golem is not required to transfer
correctly when it does. This is not the whole of what the host owes the link:
`HST-FRM-002` places three further clauses on `CSn` and on `SCK` at `CSn` falling, and carries
this Statement as its clause 1.

**Acceptance**: a cocotb test drives a host transfer at exactly 4 `clk` cycles per `SCK` level
and reads back a known register correctly (`HST-MAP-001`'s `ID`); and no Acceptance line in `spec/`
constrains the host's `SCK` waveform beyond the four clauses `HST-FRM-002` places on it, of which
this Statement is clause 1 — so nothing checked assumes a longer level, a bounded period or a
duty cycle. The matching half over `formal/` and `test/` is `HST-FRM-002`'s own Acceptance, which
states it of every property and every test.

**Note**: this requirement is `TOP-CLK-004` amended: its Acceptance is rewritten and its Statement
gains the closing pointer to `HST-FRM-002`, which places no obligation this requirement did not
already place and exists so that a designer reading `top.md` alone does not take these four cycles
for the whole contract. The bound on the host is untouched. The clause removed read "the `HST-*`
properties are proven with `SCK` otherwise free under exactly this Statement as the assumption —
each level held for at least 4 `clk` cycles — so the assumption admits every `SCK` waveform this
Statement declares legal and no other", and `hst.md` makes both of its halves wrong. There are no `HST-*` **properties**:
every check in that file is a prose Acceptance line, by decision (`hst.md`, head, and
`README.md`, "Why `hst.md` is prose"), so a clause quantifying over them could only pass
vacuously. And what those checks do assume is `HST-FRM-002`'s four clauses, which are *stricter*
than this Statement — clause 2 requires `SCK` to carry 0 while `CSn` falls, so a waveform this
Statement declares legal is left untested rather than admitted. Neither is a weakening: the three
extra clauses are obligations this file never placed and `hst.md` states for the first time, and
the one clause this file does place is the one that keeps its teeth here. What the Acceptance now
says is that no check assumes *more* than the host was told, which is the half that was ever
falsifiable.

**Note**: the obligation is stated on the level width and not on the period alone because a
period bound admits an arbitrarily short level. A host at 6 MHz with a 1:7 duty cycle obeys an
8-cycle period while presenting a one-cycle, 20.833 ns high level, which a depth-2
synchroniser (`TOP-SYN-002`) may sample once or not at all: Golem would drop bits against a
host the spec called compliant. 4 cycles per level is the bound the `HST-*` checks need — it is
what makes a bit the host presents survive a depth-2 chain and what gives `HST-RDL-001`'s
turnaround its margin — so it is the bound the Statement places on the host.

**Note**: this is a bound on the host, which owns the link clock, and is the price of
`TOP-CLK-001`. It bounds only the host link. It is unrelated to the SCK a sequencer *generates*
when Golem emulates an SPI master, which `TOP-LAT-004` bounds instead.

### TOP-RST-001 — `clear` is the synchronised `rst_n`, inverted

**Statement**: every block's `clear` is the logical inverse of `rst_n` after that input's
synchroniser (`TOP-SYN-002`): synchronous and active high, as `README.md` defines. For every
cycle `c` in which the `rst_n` pad carries 0, `clear` carries 1 during cycle `c+2`; for every
cycle `c` in which it carries 1, `clear` carries 0 during cycle `c+2`. One `clear` drives every
block; there is no second, local or asynchronous reset anywhere (`TOP-CLK-003`).

**Acceptance**: with the `rst_n` pad driven low for at least two cycles and then high, `clear`
carries 1 during exactly the cycles two after each cycle in which the pad carried 0, every block
is in its own reset state at the following edge (for the gate block, `UTX-RST-001`), and no
block leaves reset earlier.

**Note**: the floor of two pad-low cycles is a floor on this line's own stimulus and not on the
Statement, whose per-cycle rule holds for a pad-low pulse of any length, one cycle included. Two
is what this check needs to be a legal check: it reads a `UTX-*` check on the trace it presents,
so that trace is a trace presented to a checker of the gate block, and `uart_tx.md`'s
`UTX-RST-002` asks every such trace to carry `clear = 1` at two consecutive sampled edges before
the first `UTX-*` check read on it. Two pad-low cycles `c` and `c+1` put `clear = 1` during
cycles `c+2` and `c+3`, which is those two edges; one pad-low cycle puts `clear = 1` during one
cycle only, so a harness built to the one-cycle floor would read `UTX-RST-001` on a trace
`UTX-RST-002` leaves unanchored. The anchor needs the second cycle, the gate block's reset
latency does not (`UTX-RST-001` reaches its reset state from one asserted edge), and this line
asks for the anchor's floor because it is the larger of the two.

**Note**: `rst_n` is an external input, so `TOP-SYN-001` applies to it and `clear` is `L_in` = 2
cycles behind the pin on both edges. A requirement elsewhere in this directory that says
"`clear = not rst_n`" means it after the synchroniser, which is the only `rst_n` the core sees.
The two cycles cost nothing: the demo board holds the button far longer, and nothing is
required to react to reset faster than it is required to react to any other input.

### TOP-RST-002 — `uio_oe` is zero after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uio_oe = 8'h00`,
and it stays so until a `SEQ-*` pin-configuration write enables an output. Every bidirectional
pin is therefore an input out of reset and Golem drives nothing it has not been told to drive.

**Acceptance**: from any state, with `clear = 1` sampled at edge e, `uio_oe = 8'h00` at edge
e+1 and at every edge after it at which no pin-configuration write has occurred.

**Note**: the window starts at the edge **after** an edge at which `clear = 1` was sampled, and
excludes the asserting edge itself, here and in `TOP-RST-003`, `TOP-RST-004`, `TOP-RST-005` and
`TOP-RST-007`. That is not a concession to the pads and not a latency this file charges but what a
synchronous reset does, for the reason `README.md`, **Reset** gives for the whole directory: the
flip-flop behind `uio_oe` captures `0` *at* the edge at which `clear = 1` is sampled, and the value
a flip-flop captures at edge e is its value at edge e+1 — "carries during cycle `e`" and "value at
edge `e+1`" being the same statement (**Definitions**, *Cycle c*). Its value *at* edge e is
whatever `uio_oe` was carrying when the reset arrived. `TOP-LAT-001`'s output register adds nothing
to that in either direction: the register this requirement constrains is the one the block that
owns the port clears (`seq.md`, **Interface**: the register `TOP-LAT-001` requires **is** that
block's, with `pin_out` and `pin_oe` wired straight to `uio_out`, `uio_oe` and the `uo_out` bits
through the mux and the pad cells only), so the asserting edge is the same edge at the port as at
`pin_oe`, and it is outside the window at both.

**Note**: so at the asserting edge this requirement pins no value, and that silence is stated here
rather than left to inference. It is this requirement's silence and not the directory's: at an
interior `clear` edge `uio_oe` carries whatever that trace's own execution produced, which the
preceding edges' writes determine — `seq.md`'s `SEQ-PIN-012` holds the direction a sequencer last
wrote until another write reaches that pin, and `SEQ-EXE-006`'s Acceptance compares `pin_oe`, the
port this one is wired to, against the reference model at that edge like any other, `clear`
asserted mid-instruction among its traces — so nothing here carves the asserting edge out of a
check that reaches it (`SEQ-EXE-005`'s carve-out Note puts it the same way: the pin clauses "stand
at a `clear` or `srst` edge exactly as they stand at a `run = 0` edge"). Only at edge 1 of a
presented trace is there no such history, and there what keeps a checker away from `uio_oe` is a
trace anchor (`SEQ-RST-006`, `uart_tx.md`'s `UTX-RST-002`) rather than a value requirement. What
no requirement anywhere may assert is `uio_oe = 8'h00` *at* the asserting edge: that would be met
by no synchronous reset at all, which is why this window and `TOP-RST-003` to `TOP-RST-005` and
`TOP-RST-007`'s are not widened to reach it.

**Note**: Tiny Tapeout forces no value on `uio_oe`, and an unselected tile's pins float. The
reset value has to be a requirement or it is an accident of whatever the RTL happens to do.

### TOP-RST-003 — `uio_out` is zero after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uio_out = 8'h00`,
and it stays so until a sequencer drives a pin or a `SEQ-*` pin-configuration write changes it.

**Acceptance**: as `TOP-RST-002`, for `uio_out`.

**Note**: the window is `TOP-RST-002`'s, the asserting edge excluded and for the reason its first
Note gives.

### TOP-RST-004 — `ATTN` is low after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uo_out[0]`
(`ATTN`) = 0, and it stays so until an unmasked bit of `ATTN_CAUSE` stands — `ATTN_CAUSE &
ATTN_MASK` ≠ `0x00` (`HST-ATN-001` … `HST-ATN-003`). Reset raises no attention, and reset leaves
every cause masked, so nothing the chip does raises one until the host writes `ATTN_MASK`.

**Acceptance**: from any state, with `clear = 1` sampled at edge e, `uo_out[0] = 0` at edge e+1,
and after it `uo_out[0]` carries 0 during every cycle `c+1` for which `ATTN_CAUSE & ATTN_MASK` was
`0x00` during cycle `c` (`HST-ATN-003`).

**Note**: this requirement is `TOP-RST-004` amended. Its release read "until an event the `FIF-*`
block defines raises it", which `TOP-PIN-003`'s Note replaces with the cause register and the mask
`hst.md` puts in the register map. The release is stated against `ATTN_CAUSE & ATTN_MASK` and not
against a cause *holding*, because `HST-ATN-001` **latches**: a condition true for one edge only
keeps its bit set until the host writes 1 to it, so after one momentary unmasked cause `ATTN` is 1
at every edge until that write, at none of which this check may require 0. And the condition is
read one cycle back, in cycles rather than at edges, because the pin is this block's output
register (`TOP-LAT-001`) and carries the expression's value from the following cycle — the same
off-by-one `HST-ATN-003`'s Note works through at the `attn` port.

**Note**: the window is `TOP-RST-002`'s, the asserting edge excluded and for the reason its first
Note gives. The cause register and the mask are `HST-*`'s — `ATTN_CAUSE` is `HST-ATN-001` and
`ATTN_MASK` is `HST-ATN-003` — so this window is **not** stated here alone: `HST-ATN-003`'s
Statement states it at the `attn` port and closes "which is `TOP-RST-004` read at this port". Read
the two together. The port-level half is the one stated **in cycles** rather than at edges, for the
off-by-one `HST-ATN-003`'s first Note works through and the amendment Note above restates.

### TOP-RST-005 — MISO is low after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uo_out[3]`
(MISO) = 0. The `HST-*` block owns MISO from the first host transfer onwards and takes this as
its idle value.

**Acceptance**: from any state, with `clear = 1` sampled at edge e, `uo_out[3] = 0` at edge e+1
and at every edge after it at which `CSn` has not been low since the reset.

**Note**: the window is `TOP-RST-002`'s, the asserting edge excluded and for the reason its first
Note gives. The register is `HST-*`'s, so this pin stands with `ATTN` rather than with `uio_out`:
`hst.md` states the same window at the `miso` port, in `HST-RST-001`'s Statement, which closes "the
last of which is `TOP-RST-005` read at this port". Read the two together, as with `ATTN`.

### TOP-RST-006 — The synchroniser chains carry no required value at reset

**Statement**: the flip-flops of the synchroniser chains (`TOP-SYN-001`) are the one state in
this file with no required reset value: `clear` may or may not be wired to the stages of a
protocol pin's chain and no requirement in this directory depends on which. The `rst_n` chain's
two stages take no reset at all, because they are the source of `clear` and cannot be reset by
it. Consequently the core's view of a protocol input pin during cycles `e` through `e + d - 1`,
for an edge `e` at which `clear = 1` was sampled — the first of those being the cycle that begins
at the asserting edge itself — is a pad value sampled *before* that edge, a power-up
value, or — where `clear` is wired to the stages — the value that reset loads into them, and no
requirement in this file constrains it.

**Acceptance**: no `TOP-*` property constrains the value of a synchroniser stage; no `TOP-*`
property reads a protocol input pin's synchronised value during cycles `e` through `e + d - 1`
for an edge `e` at which `clear = 1` was sampled; and in the synthesised netlist neither stage of
the `rst_n` chain has a connected set, reset or clock-enable pin.

**Note**: this is the same `d` cycles it always was, and the range is written out because this is
the one requirement here that says anything at all about the asserting edge — it is a carve-out
rather than a value, and it reaches that edge where `TOP-RST-002` to `TOP-RST-005` and
`TOP-RST-007` cannot. Counting it from the asserting edge is what the arithmetic requires: with
`d` = 2 and `clear` sampled at edge `e`, the core's view during cycle `e` is the second stage's
capture at edge `e`, which is the pad's value during cycle `e-2`, and its view during cycle `e+1`
is the pad's during cycle `e-1` — both from before the asserting edge; only from cycle `e+2` is
the view a function of the pad at or after it. `seq.md`'s `SEQ-PIN-011` already reads the
carve-out as "cycles `e` to `e + d - 1`", and writing the range out here is what makes that
reading exact rather than inferred.

**Note**: every other piece of state here has its reset value pinned down as a requirement
(`TOP-RST-002` … `TOP-RST-005` and `TOP-RST-007`, which between them cover every bit of every
output port `TOP-LAT-001` requires a register on) because Tiny Tapeout forces nothing. The
chains are the exception, and saying so is the requirement: an unreset chain is only a hazard if
something reads it, and nothing does. For `rst_n` there is no choice to make — a chain that
reset itself from its own output would never leave reset — so `TOP-RST-001`'s per-cycle
guarantee, `clear` carrying 1 during cycle `c+2` for every cycle `c` in which the pad carries 0,
is the whole of what reset guarantees, and it does not depend on the chain's power-up value.

### TOP-RST-007 — The output-only protocol and trace pins are low after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled,
`uo_out[7:4] = 4'h0` and `uo_out[2:1] = 2'b00`, and they stay so until `SEQ-*` — the only block
that may drive them (`TOP-PIN-006`) — changes one of them, by a pin-configuration write, a pin
drive or a trace output.

**Acceptance**: from any state, with `clear = 1` sampled at edge e, `uo_out[7:4] = 4'h0` and
`uo_out[2:1] = 2'b00` at edge e+1 and at every edge after it at which no pin-configuration write
has occurred and `SEQ-*` has driven none of those six pins.

**Note**: the window is `TOP-RST-002`'s, the asserting edge excluded and for the reason its first
Note gives; and as in its second Note, the value these six pins carry at the asserting edge is
pinned by `SEQ-*` — they are `pin_out` bits, held by `SEQ-PIN-012` and compared by `SEQ-EXE-006` at
that edge like any other — and not by this requirement.

**Note**: `uo_out` has no output enable, so every one of its bits drives its pad unconditionally
and these six leave reset carrying a value visible outside the chip, exactly as `ATTN`
(`TOP-RST-004`) and MISO (`TOP-RST-005`) do. `uio` is the case that differs: `TOP-RST-002` makes
every bidirectional pin an input out of reset, so `uio_out`'s reset value never reaches a pad —
and `TOP-RST-003` pins it regardless. Tiny Tapeout forces nothing on any of them and an
unselected tile's pins float, so the value has to be a requirement or it is an accident of
whatever the RTL happens to do.

**Note**: `TOP-LAT-001` makes each of these pins the output of a flip-flop holding the **final**
pin value, so what this requirement pins is that register, and whatever configuration `SEQ-*`
places before it — an output invert on these pins, if that block gives them one — is constrained
only through it: whatever its fields reset to, their composition at these six ports after reset
is 0. The value is stated here rather than deferred to `SEQ-*`, exactly as `TOP-RST-003` states
`uio_out`'s rather than deferring it to the block that configures the array.

### TOP-ENA-001 — `ena` gates nothing

**Statement**: no block gates logic on `ena`. It drives no clock enable, no reset, no
multiplexer select and no output. The chip's behaviour is identical with `ena` tied 0, tied 1
or free.

**Acceptance**: `ena` appears in the generated Verilog only in the port list of
`tt_um_rechefe_golem` and in no expression. That is the whole check. Every property in
`formal/` proving with `ena` left free is a corroboration and not a substitute: it shows that
no *proven* behaviour depends on `ena`, which leaves anything no property covers free to be
gated on it.

**Note**: Tiny Tapeout's mux already blocks an unselected tile's outputs. A second enable
inside the design would only add a state in which the chip is awake and silent, which no
requirement here would cover.

### TOP-PIN-002 — Host link pins

**Statement**: the host link uses `CSn = ui_in[0]`, `SCK = ui_in[1]`, `MOSI = ui_in[2]` and
`MISO = uo_out[3]`, each as the **Pin map** table above assigns it. The link uses no `uio` pin.

**Acceptance**: the top level connects the synchronised `ui_in[2:0]` to the `HST-*` block's
`csn`, `sck` and `mosi` inputs and that block's `miso` output to `uo_out[3]`; a cocotb test that
drives a mode-0 transfer on those four pins only, with every `uio` held at its reset value,
reads back a known register.

### TOP-PIN-003 — `ATTN` pin

**Statement**: `ATTN` is `uo_out[0]`. It is an output at all times and the only pin by which
Golem signals the host without being asked. What raises and clears it is `HST-*`
(`HST-ATN-001` … `HST-ATN-003`): the pin carries the masked OR of a cause register, and both
registers are addresses of the host register map. The conditions behind the causes belong to the
blocks that own the signals they read — `FIF-*` for the FIFO levels and the sticky errors, `SEQ-*`
for the IRQ flags.

**Acceptance**: the top level connects the `HST-*` block's `attn` output to `uo_out[0]` and to
no other pin.

**Note**: this requirement is `TOP-PIN-003` amended. It named `FIF-*` as the owner of the raising
and the clearing, as issue #12 asks of that block; `hst.md` places the cause register and the mask
in the register map, because both are registers the host writes over the link and splitting one
pin's value across two blocks would mean one of them reading the other's flip-flops. No behaviour
named by the earlier text is dropped: the events are still `FIF-*`'s, as the Statement says.

### TOP-PIN-004 — `uio[7:0]` are the protocol pin array

**Statement**: all eight bidirectional pins `uio[7:0]` are the protocol pin array. Each has a
per-pin output enable, open-drain mode, output invert and input invert; the configuration
fields, their encodings and their reset values are `SEQ-*`. Every sequencer can sample all
eight `uio` inputs.

**Acceptance**: `uio_out[n]` and `uio_oe[n]` for every `n` in 0..7 are driven only by the pin
array of the `SEQ-*` block, and no `uio` bit is reserved by any other block.

**Note**: where each of the four per-pin stages sits in the pin path is a requirement, not an
implementation choice, because it is what decides whether the stage costs a cycle: output
enable, open-drain and output invert are before the output register (`TOP-LAT-001`), and input
invert is after the synchroniser chain (`TOP-SYN-005`). Both cycle counts hold in every
configuration of all four.

**Note**: the eight `uio` stay free because the host link needs no bidirectional pin
(`TOP-PIN-002`). Eight is not the binding resource for any protocol Golem targets: the widest
is 4-wire JTAG at 4 pins (`TCK`, `TMS`, `TDI`, `TDO`), 5 with `TRST`; SPI needs 4, I2C 2, SWD 2
and UART 2.

### TOP-PIN-005 — `ui_in[7:3]` are input-only protocol pins

**Statement**: `ui_in[7:3]` are protocol input pins. They carry no host link signal, they are
readable by the sequencers, and like every external input they are synchronised
(`TOP-SYN-001`) with a per-pin selectable depth (`TOP-SYN-003`).

**Acceptance**: no block other than the pin array of `SEQ-*` reads `ui_in[7:3]`.

### TOP-PIN-006 — `uo_out[7:4]` and `uo_out[2:1]` are output-only protocol and trace pins

**Statement**: `uo_out[7:4]` and `uo_out[2:1]` — every `uo_out` bit except `ATTN` (`[0]`) and
MISO (`[3]`) — are protocol output and trace pins. They carry no host link signal.

**Acceptance**: no block other than the pin array and the trace outputs of `SEQ-*` drives
`uo_out[7:4]` or `uo_out[2:1]`.

### TOP-SYN-001 — Every external input is synchronised before use

**Statement**: every external input reaches the core only through a synchroniser chain whose
first flip-flop takes the input port directly, with no logic between port and data pin. No
other path from an external input into the core exists, and in particular no combinational
function of two external inputs is formed before synchronisation.

**Acceptance**: in the synthesised netlist every path from `ui_in`, `uio_in` or `rst_n` reaches
a flip-flop data pin with no cell in between, and every other reader of those signals reads a
synchroniser chain output, or the per-pin input invert of one (`TOP-SYN-005`), and nothing else.

**Note**: one clock domain (`TOP-CLK-001`) means no input is in that domain to begin with;
the host's `SCK` and every protocol pin's far end are asynchronous to `clk`. The synchroniser is
what makes the rest of the chip a single synchronous design that formal can reason about.

### TOP-SYN-002 — The host link and `rst_n` synchronise at depth 2

**Statement**: the synchroniser chains for `CSn`, `SCK`, `MOSI` and `rst_n` are two flip-flops
deep. The depth is fixed: these four inputs are not part of the per-pin selectable set in
`TOP-SYN-003`.

**Acceptance**: the generated Verilog has exactly two flip-flop stages between each of
`ui_in[2:0]` and `rst_n` and their first reader, and no configuration register can change that
count.

**Note**: fixed at 2 because the host and the reset button are asynchronous to `clk` by
construction — nothing Golem drives determines when they change — so depth 1 has no defensible
case for them, unlike a protocol pin whose far end is clocked by a pin Golem itself drives.

### TOP-SYN-003 — Protocol pin synchroniser depth is selectable per pin

**Statement**: for each of the thirteen protocol input bits — `uio_in[7:0]` and `ui_in[7:3]` —
the synchroniser depth is selectable as 1 or 2 flip-flops, independently per pin. The depth
is 2 at every edge after an edge at which `clear = 1` was sampled. The configuration field and
its encoding are `SEQ-*`.

**Acceptance**: for each of the thirteen bits, with depth 2 selected a pad value carried during
cycle c is read by the core during cycle c+2, and with depth 1 selected during cycle c+1
(`TOP-LAT-002`); after reset and before any configuration write, every one of them behaves as
depth 2. What happens *at* a change of depth is `TOP-SYN-004`, not this requirement.

**Note**: the depth sentence is a reset-value clause and takes `TOP-RST-002`'s window, the
asserting edge excluded and for the reason its first Note gives: the field that selects the depth
is a flip-flop `clear` resets (`SEQ-RST-003`), so it reads the depth-2 encoding from the edge
after the asserting edge and not at that edge itself. The stages that depth selects take no reset
value from this; they are `TOP-RST-006`'s.

**Note**: depth 1 exists because of the round trip. A pin whose far end is clocked by an `SCK`
or `SWCLK` that Golem itself drives is not free-running against `clk`, and one stage of
metastability filtering buys a cycle back in a loop that must contain the whole trip — 9.6 MHz
instead of 8 MHz for the single-sequencer SPI master. Depth 2 is the safe default, so reset
selects it.

### TOP-SYN-004 — A depth change is not transparent

**Statement**: changing a protocol input pin's synchroniser depth (`TOP-SYN-003`) may change
the value the core reads from that pin without the pad having changed. At depth 2 the core
reads the chain's second stage and at depth 1 its first; the two stages hold the pad value one
cycle apart, so they differ during every cycle following one in which the pad toggled.
Therefore `L_in` for a pin (`TOP-LAT-002`) is defined only across cycles in which that pin's
depth selection does not change, and no requirement in this file constrains what the core
reads from a pin during the cycle in which its depth change takes effect. Two obligations are
`SEQ-*`: the cycle at which a depth write takes effect relative to the write, and the rule
that keeps the change from presenting the sequencers with an edge the far end never drove —
whether by restricting the write to a pin that is idle, by holding the discarded stage, or by
any other means that block states.

**Acceptance**: no `TOP-*` property constrains the synchronised value of a pin during the
cycle in which its depth change takes effect; and `SEQ-*` carries a requirement that names that
cycle, together with a property that the core reads only values the pad carried, in the order
the pad carried them, across a depth change as well as away from one — cycle-exactly: for every
cycle `k` in which the synchronised value of a pin differs from its value during cycle `k-1`,
there is a cycle `j` with `j+1 ≤ k ≤ j+2` such that the pad's value during cycle `j` differs
from its value during cycle `j-1` and the synchronised value during cycle `k` equals the pad's
value during cycle `j`. That property is required of a cycle `k` only where neither cycle `k`
nor cycle `k-1` is one of the first `d` cycles after an edge at which `clear = 1` was sampled,
with `d` = 2, the depth `TOP-SYN-003` leaves selected at every edge after such an edge — the
window `TOP-RST-006` puts out of contract. `SEQ-PIN-011` carries the property and that
carve-out.

**Note**: that property must be the general one. The pad *held at a constant value* across a
depth change is the one case that cannot fail — both stages hold the same value, so every
implementation passes, including one that ships the phantom edge this requirement exists to
forbid. The constant pad follows from the general property as a corollary (a constant pad drove
no transition, so the synchronised value can show none) rather than standing in for it. The
toggling pad, where the two stages differ, is the only case that discriminates.

**Note**: the window `j+1 ≤ k ≤ j+2` is `L_in` at its two legal values (`TOP-LAT-002`), so the
property is satisfied by the natural implementation — two chained flip-flops with the depth
selecting which stage the core reads — under any schedule of depth writes. A write may cost the
core a pad value (depth 2 → 1 skips one cycle of history) or repeat one (depth 1 → 2 stalls for
one cycle); what it may not do is show the core a value or an order the pad never carried, which
is what an implementation that reloads or clears a stage on a depth write would do.

**Note**: the reset carve-out above is not a relaxation this requirement chose but one
`TOP-RST-006` already forced: it leaves `clear` free to reach the chain stages or not, and over
the first `d` cycles after a `clear` edge a design on which it does reach them transitions out of
the loaded value with no pad edge anywhere to witness it. A property quantified over every cycle
`k` is therefore false of a legal design and depends on the wiring that requirement forbids every
requirement here to depend on. It is stated over the pair `k` and `k-1`, and not over the window
alone, because the unwitnessed transition is the one *out of* the window: its own value is the
first the trace determined while its predecessor's is still the loaded one. `d` is fixed at 2
rather than read per cycle so that the window has a length a depth selection changing inside it
cannot move; at depth 1 that gives up cycle `e + 2`, which would be checkable, and `SEQ-PIN-011`'s
Note owns that cost. `SEQ-PIN-011`'s Notes carry the counterexample and the arithmetic.

**Note**: without this, "depth is selectable 1 or 2" reads as "any implementation is
conformant" for the transition itself. A configuration write that drops a toggling pin from
depth 2 to depth 1 otherwise makes the core's view of that pin jump a cycle of history in one
cycle: one corrupted bit on a sampled data line, or a phantom edge on a pin a sequencer
branches on. The mechanism is the sequencer's, but the hole is this file's to close.

### TOP-SYN-005 — Input invert is applied after the synchroniser chain

**Statement**: the per-pin input invert of the protocol pin array (`TOP-PIN-004`) is applied to
the chain output the depth selection (`TOP-SYN-003`) has chosen, after the last synchroniser
stage. It is combinational and no flip-flop sits between it and the core, so `L_in` = `d`
(`TOP-LAT-002`) with input invert enabled exactly as with it disabled. No invert stage sits
between a port and its chain's first flip-flop.

**Acceptance**: in the synthesised netlist, for every pin with an input invert, the invert cell
sits between a synchroniser chain output and that chain's readers and on no path between the
port and the chain's first flip-flop (`TOP-SYN-001`); and `TOP-LAT-002`'s pad-to-pad count is
the same with input invert enabled and disabled.

**Note**: this places the stage that `TOP-PIN-004` names, and the placement is forced. At the
pad, an inverter is a cell between port and synchroniser, which `TOP-SYN-001`'s Acceptance
forbids on all thirteen selectable pins — a designer implementing input invert there would fail
that netlist check. Inside the chain it would be unpriced: nothing would say whether an inverted
pin costs a cycle, and so whether `L_rt` is 4 or 5 on it. After the chain it is a function of an
already-synchronised value and no number in the **Named constants** table moves. This is the
input-side counterpart of the output-side stage order in `TOP-LAT-001`.

### TOP-LAT-001 — Registered pin outputs, `L_out` = 1 cycle

**Statement**: every bit of `uo_out`, `uio_out` and `uio_oe` is the output of a flip-flop
clocked by `clk`; no combinational path runs from any input port to any output port. That
flip-flop holds the **final** pin value: the output invert and open-drain stages of the pin
array (`TOP-PIN-004`) are computed before it, never between it and the port, so adding or
configuring them costs no cycle. A value the core computes during cycle `c` is captured at edge
`c+1` and carried on the pad during cycle `c+1` and until the output register next changes.
`L_out` = 1 cycle, counted from the cycle in which the core computes the value to the first
cycle in which the pad carries it.

**Acceptance**: every output port of the generated Verilog is driven directly by a flip-flop,
with no invert, open-drain or multiplexer cell between that flip-flop and the port, and a
cocotb test that writes a pin at a known cycle observes the change on that port exactly one
cycle later — the same count with output invert enabled and with open-drain enabled.

**Note**: the stage order is a requirement and not a confirmation. If invert or open-drain sat
after the output register, `L_out` would be 2 and every number in the **Named constants** table
would move.

### TOP-LAT-002 — Synchronised pin inputs, `L_in` = the synchroniser depth

**Statement**: an external input whose synchroniser depth is `d` (`TOP-SYN-002`,
`TOP-SYN-003`) and whose pad carries a value throughout cycle `c` is captured by the first
stage at edge `c+1` and is readable by the core during cycle `c+d`. `L_in` = `d` cycles:
2 at the reset default and 1 where depth 1 is selected. `d` is the depth selected throughout
the cycles counted; across a cycle in which the depth changes, `L_in` is undefined
(`TOP-SYN-004`).

**Acceptance**: through a named core path that carries the synchronised value of the input pin
under test to a named output pin and that costs `N` cycles of its own — `N` stated by the block
that provides the path — a cocotb test that changes that input pad at a known cycle boundary
observes the output pad change exactly `d + N + L_out` = `d + N + 1` cycles later, with input
invert enabled and with it disabled (`TOP-SYN-005`). A check must name the path it used and the
`N` that path's own block states; no requirement in this file provides a path, so no check may
assume `N` = 0.

**Acceptance (`N`-free form, and the one that runs on the transitional top level)**: the
pad-to-pad timing of a *fixed* core path shifts later by exactly `d` cycles when synchronisers
are added to the inputs it reads, and by exactly 1 cycle when that `d` changes from 1 to 2 —
a difference, which cancels `N` whatever it is. Concretely for the transitional top level: the
gate wiring's `ui_in`/`uio_in[0]` → `uo_out[0]` frame timing, whose core path is
`golem_uart_tx`'s own and is unchanged by the synchronisers, moves later by exactly
`L_in + L_out` = 3 cycles and by nothing else once the registers and chains land; `L_out` = 1 is
fixed independently by `TOP-LAT-001`'s netlist clause, so the measured shift of 3 gives
`L_in` = 2. The `d` = 1 leg of both forms is checkable only once the depth configuration of
`TOP-SYN-003` exists.

**Note**: the Acceptance is stated pad to pad because "the core reads it" is not observable at
the chip boundary — a test sees a synchronised value only after an output register
(`TOP-LAT-001`), one cycle further on. A test written to observe `L_in` directly would assert
`d` where the pad-to-pad truth is `d + N + 1`.

**Note**: `N` is carried as a term rather than assumed zero because no path from a synchroniser
output to an output register exists for free, and because which path a check used decides the
count. `SEQ-PIN-013` provides one and states its `N`: `MOV pins, pins` is one instruction that
reads and writes within its own tick, `N` = 0. A second route exists — the three instructions
`IN pins, 1`, `MOV osr, isr`, `OUT pins, 1` — and `SEQ-PIN-013`'s Note costs it at 2 ticks, but
in a Note, which is explanatory and never a check, and in ticks rather than cycles. That route
therefore has no stated `N` for a check to cite under the Acceptance above, and a check wanting
it needs the `N`-free form or a `SEQ-*` Statement that states its cost. A test that runs it
against a `d + 1` count measures `d + 3` and reports this requirement violated when `L_in` was
exactly right, which is why a check must name its path rather than assume one. Today there is no
such path at all: `uo_out[0]` and `uo_out[1]` carry the gate's `tx` and `ready` and every other
output bit is tied to a constant. That is why the `N`-free form is the one a designer runs now.

### TOP-LAT-003 — `t_co` = 1 cycle, budgeted for the far end

**Statement**: Golem budgets one `clk` cycle — 20.833 ns at 48 MHz — for the far end's
clock-to-out: the delay from the far end seeing the edge Golem drove to its response being
stable on the pad. `t_co` is an **assumption about a device Golem does not build**, not a
property of Golem: nothing in this repository implements or constrains it. A far end slower
than one cycle needs a longer bit period — a slower `SCK` or `SWCLK` — not a different program.

**Acceptance**: no property or test constrains `t_co`; the check is on the assumption's users.
Every far-end model in `test/` changes its outputs no sooner than one full `clk` cycle after the
edge that drove it, and every requirement or program listing that samples a pin Golem has just
driven places the sample no earlier than `L_out + t_co + L_in` cycles after the driving cycle
(`TOP-LAT-004`).

**Note**: `t_co` is named rather than assumed zero because an earlier derivation of `L_rt` left
it out and so required a slave to change MISO in no time at all. A constant that belongs to the
other device has to appear in the spec to be visible when it is wrong.

### TOP-LAT-004 — Pad round trip, `L_rt` = `L_out` + `t_co` + `L_in`

**Statement**: the round trip from the core driving a pin to the core being able to read the
far end's response to it is `L_rt = L_out + t_co + L_in` cycles: **4** cycles at the reset
synchroniser depth of 2, and 3 where depth 1 is selected for the sampled pin. Concretely, for a
value the core writes during cycle `c`: the pad carries it during cycle `c+1`
(`TOP-LAT-001`), the far end's response is stable on the pad from cycle `c+1+t_co` = `c+2`
(`TOP-LAT-003`), and the core reads that response during cycle `c+2+L_in` = `c+4`
(`TOP-LAT-002`). No read of the response earlier than cycle `c + L_rt` is correct.

**Acceptance**: through a named core path that carries the synchronised value of the sampled
pin to a named output pin and that costs `N` cycles of its own — `N` stated by the block that
provides the path, as in `TOP-LAT-002` — a cocotb test in which the far-end model changes its
output exactly one cycle after the driving edge shows that output pad carrying the response from
cycle `c + L_rt + N + L_out` — `c+5+N` with depth 2 and `c+4+N` with depth 1 — and carrying the
pre-response value during every earlier cycle. The check must name the path and its `N`.

**Note**: as in `TOP-LAT-002`, the count is given pad to pad because the cycle in which "the
core reads" a value is not observable at the chip boundary; the trailing `L_out` is the output
register of `TOP-LAT-001`, which is also the `L_out` already inside `L_rt` for the *driving*
direction, counted once there and once again on the way back out. `N` is the observing path's
own cost and is zero for no path this file provides.

**Note**: this check needs both a far-end model and a core path that drives a pin and samples
it, so it runs only once `SEQ-*` exists; the file's transition classification lists it as not
yet instantiable for that reason. The sequencer program that provides the path states its `N`,
and `L_rt` is then the measured count minus `N` minus `L_out`.

**Note**: `L_rt` caps the pin rate only for a program loop that must contain the whole trip,
and the ceilings follow from `L_rt` and the clock alone. A loop that drives one `SCK` level,
drives the other and samples the far end's answer no earlier than `L_rt` cycles after the edge
that drove it is `L_rt + 2` cycles long: 6 cycles per bit at depth 2 (48 / 6 = **8 MHz**) and 5
at depth 1 (48 / 5 = **9.6 MHz**) for a single-sequencer SPI master. SWD's read turnaround gives
the trip a whole bit period instead of half of one, so 4 cycles per bit (48 / 4 = **12 MHz**)
already satisfies `L_rt` = 4. Breaking the trip across loop iterations takes it out of the loop
entirely and the ceiling becomes the per-bit instruction count: 4 cycles (12 MHz) pipelined and
2 (24 MHz) split across two sequencers. These numbers are consequences for the `SEQ-*` programs
that use them and are proven there, not here.

**Note**: `L_out` and `L_in` are ours to measure and `t_co` stays a stated assumption. The
designer confirms the first two against the real silicon.

## Withdrawn requirements

### TOP-PIN-001 — Gate pin map — **Withdrawn 2026-12-13**

Superseded by `TOP-PIN-002` … `TOP-PIN-006`. `spec/README.md` requires the ID to be marked
**Withdrawn** with its date and never deleted or renumbered; keeping the text verbatim as well is
this file's own choice, so a reader of the transitional wiring's citations can see what they cite:

> **Statement**: The UART transmitter is wired as follows, with `divisor = 433`
> (115200 baud at a 50 MHz clock).
>
> | Pin          | Signal         |
> |--------------|----------------|
> | `ui_in[7:0]` | UART `data`    |
> | `uio_in[0]`  | UART `valid`   |
> | `uo_out[0]`  | UART `tx`      |
> | `uo_out[1]`  | UART `ready`   |
>
> All other `uo_out` bits are 0. `uio_oe = 0` (all bidirectional pins are inputs) and
> `uio_out = 0`.
>
> **Acceptance**: a byte presented on `ui_in` with `uio_in[0] = 1` appears on `uo_out[0]` as
> an 8N1 frame at 434 cycles per bit.

It existed to prove the Hardcaml → formal → GDS flow end to end. The ID is not reused and the
gate wiring is not a live requirement: no new behaviour may be built against it, and the
`UTX-*` requirements it exposed are checked at `golem_uart_tx`'s own ports.

**What the transitional wiring cites while it lives.** `rtl/src/top.ml` and `test/test.py`
describe the gate wiring and nothing else, so they cite this ID. Citing it with its marker —
`TOP-PIN-001 (Withdrawn 2026-12-13)` — is how a reader tells transitional wiring from a live
requirement, and as of 2026-12-25 both lanes do: `rtl/src/top.ml:29` and
`test/test.py:28,112,179,214` carry the marker, the verifier's through #89 (`af75b1e`) and the
designer's through #96 (`ad77ddd`). Retiming or re-dividing that wiring is a change *to*
withdrawn wiring and not new behaviour: the 48 MHz divisor has landed (#102, commit `c634a04`,
which reworded that comment without adding the marker), replacing `divisor = 433` / 434 cycles
per bit above with `divisor = 417` / 418 cycles per bit, and citing this ID for the wiring and
`TOP-CLK-002` for the frequency (`rtl/src/top.ml:29-31`). Both citations disappear when the
wiring does.

**One more citation moved with this file.** `test/test.py` cites `TOP-RST-001 / UTX-RST-001`
for "after reset the line idles high and ready is set" (`test/test.py:167`). The reset half of
`TOP-CLK-001` is `TOP-RST-001`, and that is the ID the test carries as of 2026-12-25: it was
noted on #25, which closed on 2026-12-16 without landing it, and #89 landed it. That test's
`TOP-RST-001` assertions are unchanged since — #30 added an `assert_emet_ok` call beside them
and nothing else — and the file is the verifier's. `rtl/src/top.ml:107`'s `TOP-CLK-001` on
`clock = i.clk` is still the right ID.

The wiring may remain in the RTL until the `HST-*`, `SEQ-*` and `FIF-*` blocks are instantiated,
so that `main` keeps a submittable GDS (`PLAN.md`). While it does, this file's 26 live
requirements divide three ways, by this criterion:

- **Contradicted by the gate wiring** — some clause of its check is runnable today and *fails*
  because of that wiring. A clause that constrains which blocks may drive or read a named pin is
  runnable today, because the gate drives and reads pins; a clause that constrains where a
  missing block's port goes is not.
- **Not yet instantiable** — every clause of its check either names a block that does not exist
  or has nothing in the repository to range over, so running it today proves nothing. A clause
  that can only pass vacuously is not a check.
- **Checkable against the transitional top level**, and therefore designer work now rather than
  later — at least one clause is runnable today and not vacuous.

A requirement that qualifies under both the first and the third is listed as contradicted. Where
only part of a check is runnable, the requirement sits in the bucket of its runnable part and the
clause that waits is named below. The three buckets are disjoint and cover all 26.

- **Contradicted by the gate wiring**, and so not checked until it is gone, five: `TOP-RST-004`,
  whose `ATTN` pin carries the gate's `tx`, which idles high; `TOP-RST-007`, whose `uo_out[1]`
  carries `golem_uart_tx`'s `ready` = `~busy` (`rtl/src/top.ml:122`, and
  `src/golem.v:23346,23438` in the generated `golem_uart_tx` module), which is 1 out of reset —
  the other five of its six pins carry 0 and conform, and it is the same `ready` wiring that
  breaks `TOP-PIN-006`; `TOP-PIN-004`, whose `uio_out` and `uio_oe` are driven by the top
  level's own registers holding a constant 0 (`rtl/src/top.ml:128-129`) rather than only by the
  `SEQ-*` pin array; `TOP-PIN-005`, whose input-only protocol pins are read by the gate as
  `data` (`rtl/src/top.ml:102`); and `TOP-PIN-006`, whose output-only protocol pins include
  `uo_out[1]`, driven by `golem_uart_tx`'s `ready` (`rtl/src/top.ml:122`). The last three are
  the same negative check in three directions — who may drive or read these pins — and the same
  wiring breaks all of them.
- **Not yet instantiable**, seven: `TOP-CLK-004`, `TOP-PIN-002`, `TOP-PIN-003`,
  `TOP-SYN-004`, `TOP-SYN-005`, `TOP-LAT-003` and `TOP-LAT-004`. `TOP-PIN-003`'s check constrains
  only where `HST-*`'s `attn` port goes, which is why it is here and not with `TOP-PIN-004` —
  nothing about it is falsifiable before that block exists, even though `uo_out[0]` carries the
  gate's `tx` (that is `TOP-RST-004`'s contradiction, already listed). `TOP-LAT-003` is here
  rather than met: its prohibition on constraining `t_co` holds today only because there is no
  far-end model in `test/` and no program that samples a just-driven pin, which is a vacuous
  pass, not a check. `TOP-SYN-004` is here partly for a related reason: its first clause ("no
  `TOP-*` property constrains the synchronised value of a pin during the cycle in which its depth
  change takes effect") quantifies over an empty set — no `TOP-*` requirement has a property at
  all, which `formal/emet/generated/traceability.md` records by listing every one of them as
  `(none — prose Acceptance)`, and the two hand-written jobs in `formal/`, `uart_tx.sby` and
  `uart_tx_props.v`, prove `UTX-*` only — on top of the depth configuration it waits on.
  `TOP-RST-006` sat in this bucket until 2026-12-19, for the same empty-set reason in two of its
  three clauses plus a netlist clause with no `rst_n` chain to inspect; #96 built the chain, so
  that third clause now has two stages to read and the requirement moves to the bucket below.
- **Checkable against the transitional top level**, fourteen: `TOP-CLK-001` … `TOP-CLK-003`,
  `TOP-RST-001`, `TOP-RST-002`, `TOP-RST-003`, `TOP-RST-005`, `TOP-RST-006`, `TOP-ENA-001`,
  `TOP-SYN-001`, `TOP-SYN-002`, `TOP-SYN-003`, `TOP-LAT-001` and `TOP-LAT-002`. Four are runnable
  in part only: `TOP-SYN-003`'s reset default (every protocol pin behaves as depth 2 before any
  configuration write) is runnable and its depth-1 selection is not; `TOP-LAT-002`'s `N`-free
  form at `d` = 2 is runnable and its `d` = 1 leg is not — both wait on the depth configuration,
  which is `SEQ-*`; `TOP-LAT-001`'s generated-Verilog clause (every output port driven directly
  by a flip-flop, with no invert, open-drain or multiplexer cell after it) is runnable, while its
  cocotb clause needs a core that writes a pin on command and waits on `SEQ-*` too; and
  `TOP-RST-006`'s netlist clause (neither stage of the `rst_n` chain has a connected set, reset or
  clock-enable pin) is runnable, while its two clauses quantifying over `TOP-*` properties still
  range over the empty set named above. The one row below cites its runnable clause; the other
  three are met on theirs. `TOP-LAT-001`'s first clause is stated on the *generated Verilog*, as
  its Acceptance says, and not on the synthesised netlist: 22 of the 24 output registers fold to
  ties under `yosys synth`, because each one's data input equals its reset value, so the two
  readings differ materially and the Acceptance's is the one that holds. #57 reported that and
  `rtl/src/top.ml:43-54` records it.

Of that last group, these are the requirements `main` does **not** meet — `TOP-CLK-002` as of
2026-12-30, `TOP-SYN-003` as of 2026-12-25 — listed rather than counted so each stays checkable.
Each row fails non-vacuously: it names something that exists today, in the repository or in a
hardening run of it, that the requirement's check reads and rejects, which is what separates
this table from the bucket above it.

| ID | How `main` fails it | Filed as |
|---|---|---|
| `TOP-CLK-002` | The third Acceptance clause fails at one corner of three. The hardening of `8a7486f` (run `52604828586`, 2026-12-29) has a worst setup slack of -8.07 ns at `nom_slow_1p08V_125C`, over 1177 violating endpoints, all register to register; it is +2.91 ns at `nom_typ_1p20V_25C` and +9.03 ns at `nom_fast_1p32V_m40C`. Hold is met at all three. The first two clauses are met (#102, `c634a04`). | #329 |
| `TOP-SYN-003` | Seven of the thirteen protocol input bits — `uio_in[7:1]` — reach no flip-flop at all, so none of those seven has a depth to select and none has the depth-2 reset default. The other six (`ui_in[7:3]` as the gate's `data` and `uio_in[0]` as its `valid`) have it, at `rtl/src/top.ml:101-103`. | unfiled |

**Unfiled** means exactly that: as of 2026-12-25 no issue *asks* for the work `TOP-SYN-003`'s row
needs, and this table names none. The column names the issue whose text asks for a row's work,
which is why #52 and #80 are not in it: they ask the designer to *measure* `L_out` and `L_in`
separately and report them — the constants in `TOP-LAT-001` and `TOP-LAT-002`, against RTL and
GDS that exist — and ask for no chain, no `rst_n` chain, no depth default and no output register.

The unfiled row's work is `TOP-SYN-003` in two parts: the chains on `uio_in[7:1]`, the seven of
the thirteen protocol input bits nothing reads today, which #96 left to the pin array
(`TOP-PIN-004`) because a chain on an unread input is dead logic synthesis removes
(`rtl/src/top.ml:33-40` records that scoping); and the depth-1 selection, which is `SEQ-*`
configuration state. Both are outside this file's lane, so they travel as an `agent:designer`
issue with an `agent:verifier` issue for the same ID (`CLAUDE.md`, **Lanes**). Neither is filed
yet; filing them is the orchestrator's **Plan ahead** step (`agents/orchestrator.md`, step 6),
whose scope comes from requirements merged into `spec/` on `main` — which these now are, through
#53.

**The rows that flipped to met, and what met each.** This table carried seven rows until
2026-12-19. Six of them name work that has since landed on `main`; five are listed here with the
PR and merge commit that met each, so the flip stays as checkable as the row was. The sixth,
`TOP-CLK-002`, flipped to met with #102 and has since flipped back, so it is in the table above.

| ID | What `main` has now | Landed by |
|---|---|---|
| `TOP-RST-001` | `clear` is the depth-2 synchronised `rst_n`, inverted, so it follows the pad two cycles behind on both edges (`rtl/src/top.ml:92-97`). | #96, `ad77ddd` |
| `TOP-SYN-001` | Every external input the core reads reaches it only through a chain whose first stage sits on the port (`rtl/src/top.ml:101-103`); `uio_in[7:1]`, which no path reads, forms no other path either. | #96, `ad77ddd` |
| `TOP-SYN-002` | `rst_n` and `ui_in[2:0]` each have exactly two stages, from the generator constant `sync_depth = 2` that no configuration register can change (`rtl/src/top.ml:41,92-102`). | #96, `ad77ddd` |
| `TOP-LAT-001` | All 24 output bits of the generated Verilog are flip-flop outputs with no cell between register and port, checked structurally rather than by cycle count (`rtl/src/top.ml:127-129`, expect test at `rtl/test/test_top.ml:68-96`). | #96, `ad77ddd` |
| `TOP-LAT-002` | `L_in` = 2 from the shift the `N`-free form prescribes, with its pre-chain leg taken at `golem_uart_tx`'s own ports in the same design rather than from an older pad-to-pad measurement: the gate's core path costs `N` = 1 there, pad to pad costs 4, so the shift is 3 and `L_in` = 3 − `L_out` = 2 (`rtl/test/test_top.ml:160-181`). | #96, `ad77ddd` |

`TOP-CLK-002` flipped back because the design grew, not because its period changed. While the
top level held the UART gate alone, its third clause was met at all three corners: the first
hardening at 20.833 ns (`b048537`, run `50552054044`, 2026-12-19) and the last one before the
whole chip was wired in (`ccdcadd`, run `52082384546`, 2026-12-27) both report a worst setup
slack of +15.78 ns, at the slow corner, and a worst hold slack of +0.11 ns, at the fast one.
#294 (`db8ad91`) wired the whole chip in, and both hardenings of `main` that completed since
miss setup at the slow corner: `42b2201` (run `52267922940`, 2026-12-28) by 13.77 ns on the
smaller 6x4 die, where it missed the typical corner by 0.72 ns too and so failed the job, and
`8a7486f` by 8.07 ns on 8x4, where the job is green. `gds` does not run on pull requests, and
its push runs on `main` do not always fire (#82 records one that did not), so this row speaks
for the most recently hardened `main` and not for its head. It flips again when a hardening of
`main` reports all six slacks at 0 or more, and it then cites that run's six slacks, not the
job's conclusion.

Two of the rows above need reading exactly. `TOP-LAT-001` and `TOP-LAT-002` are met on their
runnable clauses alone, as the bucket above says: the cocotb clause of the first and the `d` = 1
leg of the second still wait on `SEQ-*`. Both constants are measured against the generated
Verilog; #80's PR #82 landed as `03184b2` and re-measures them against that same generated
Verilog at 48 MHz, by the two expect tests, arguing the GDS case from the post-PnR STA of
`504989b`'s hardening at `CLOCK_PERIOD` = 20 ns (run `50479472818`, 2026-12-19) rather than from
a 48 MHz hardening run, which did not exist when it was written. So it corroborates these two
rows rather than being what met them.

`TOP-RST-006` needs the same care one bucket up: it is met **by construction**, and its netlist
clause is unread. `Reg_spec.create ~clock:i.clk ()` on the `rst_n` chain
(`rtl/src/top.ml:88-95`) connects no set, reset or clock-enable pin on either stage, which is
what the clause asks, but nothing in the repository reads the *synthesised netlist* for those
pins. Its evidence is the generator source, not a check that reads what the clause names.

None of the five **contradicted** requirements flipped with them. What #96 registered and
synchronised is the same gate wiring, and it clears `uo_out` to the gate's idle value (`tx` = 1,
`ready` = 1) rather than to 0, so `uo_out[0]` still contradicts `TOP-RST-004` and `uo_out[1]`
still contradicts `TOP-RST-007` and `TOP-PIN-006`.

The other twelve — `TOP-CLK-001`, `TOP-CLK-003`, `TOP-RST-001`, `TOP-RST-002`, `TOP-RST-003`,
`TOP-RST-005`, `TOP-RST-006`, `TOP-ENA-001`, `TOP-SYN-001`, `TOP-SYN-002`, `TOP-LAT-001` and
`TOP-LAT-002` — `main` meets today: the fourteen checkable against the transitional top level,
less `TOP-CLK-002` and `TOP-SYN-003`.

Meeting them moved the gate's waveform at the chip boundary later by `L_in` on its inputs
and `L_out` on its outputs, and changed no `UTX-*` requirement: all of those are stated at
`golem_uart_tx`'s own ports, which these registers sit outside. A top-level test that counts
cycles from `ui_in` to `uo_out` is retimed by the same amounts — and that retiming is itself
`TOP-LAT-002`'s `N`-free check, so the same measurement that keeps `test/test.py` passing is the
one that proves `L_in` = 2.
