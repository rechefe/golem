# Tiny Tapeout top level (`TOP`)

Status: **v2, the MAS v1 top level.** Fixes the pin map, the clock, the reset, the input
synchronisers and the pad latency constants that every other block is written against. It
replaces the v1 gate wiring (`TOP-PIN-001`, **Withdrawn**), which exposed the UART transmitter
directly on pins to prove the flow.

Module name: `tt_um_rechefe_golem` (Tiny Tapeout standard ports).

**Applicability during the transition.** The requirements below describe the top level once the
host link (`HST-*`), the sequencer (`SEQ-*`) and the data path (`FIF-*`) blocks exist. Until
they are instantiated the top level still carries the v1 gate wiring; see
**Withdrawn requirements** at the end of this file for exactly which requirement that wiring
contradicts and what may still be built against it.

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
clock-inverter cell, and every property in `formal/` proves unbounded with no multi-clock
assumption.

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
`CLOCK_PERIOD` to 20.833 ns **or shorter**, and the GDS closes timing at the period it sets.

**Note**: the bound on `CLOCK_PERIOD` is an upper bound because `CLOCK_PERIOD` is the static
timing constraint, not a declaration of operating speed. A longer period closes timing more
easily and at a lower frequency, so any `CLOCK_PERIOD` above 20.833 ns leaves a chip that is
not shown to run at 48 MHz; tightening it below 20.833 ns for margin is always conformant.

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
correctly when it does.

**Acceptance**: a cocotb test drives a host transfer at exactly 4 `clk` cycles per `SCK` level
and reads back a known register correctly; the `HST-*` properties are proven with `SCK`
otherwise free under exactly this Statement as the assumption — each level held for at least 4
`clk` cycles — so the assumption admits every `SCK` waveform this Statement declares legal and
no other.

**Note**: the obligation is stated on the level width and not on the period alone because a
period bound admits an arbitrarily short level. A host at 6 MHz with a 1:7 duty cycle obeys an
8-cycle period while presenting a one-cycle, 20.833 ns high level, which a depth-2
synchroniser (`TOP-SYN-002`) may sample once or not at all: Golem would drop bits against a
host the spec called compliant. 4 cycles per level is the bound the `HST-*` proofs need, so it
is the bound the Statement places on the host.

**Note**: this is a bound on the host, which owns the link clock, and is the price of
`TOP-CLK-001`. It bounds only the host link. It is unrelated to the SCK a sequencer *generates*
when Golem emulates an SPI master, which `TOP-LAT-004` bounds instead.

### TOP-RST-001 — `clear` is the synchronised `rst_n`, inverted

**Statement**: every block's `clear` is the logical inverse of `rst_n` after that input's
synchroniser (`TOP-SYN-002`): synchronous and active high, as `README.md` defines. For every
cycle `c` in which the `rst_n` pad carries 0, `clear` carries 1 during cycle `c+2`; for every
cycle `c` in which it carries 1, `clear` carries 0 during cycle `c+2`. One `clear` drives every
block; there is no second, local or asynchronous reset anywhere (`TOP-CLK-003`).

**Acceptance**: with the `rst_n` pad driven low for at least one cycle and then high, `clear`
carries 1 during exactly the cycles two after each cycle in which the pad carried 0, every block
is in its own reset state at the following edge (for the gate block, `UTX-RST-001`), and no
block leaves reset earlier.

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

**Note**: Tiny Tapeout forces no value on `uio_oe`, and an unselected tile's pins float. The
reset value has to be a requirement or it is an accident of whatever the RTL happens to do.

### TOP-RST-003 — `uio_out` is zero after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uio_out = 8'h00`,
and it stays so until a sequencer drives a pin or a `SEQ-*` pin-configuration write changes it.

**Acceptance**: as `TOP-RST-002`, for `uio_out`.

### TOP-RST-004 — `ATTN` is low after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uo_out[0]`
(`ATTN`) = 0, and it stays so until an event the `FIF-*` block defines raises it. Reset raises
no attention.

**Acceptance**: from any state, with `clear = 1` sampled at edge e, `uo_out[0] = 0` at edge e+1
and at every edge after it until the first `ATTN` cause fires.

### TOP-RST-005 — MISO is low after reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `uo_out[3]`
(MISO) = 0. The `HST-*` block owns MISO from the first host transfer onwards and takes this as
its idle value.

**Acceptance**: from any state, with `clear = 1` sampled at edge e, `uo_out[3] = 0` at edge e+1
and at every edge after it at which `CSn` has not been low since the reset.

**Note**: the reset value of the output-only protocol and trace pins `uo_out[7:4]` and
`uo_out[2:1]` is set by the `SEQ-*` pin configuration, not here: they are driven by the pin
array, whose configuration reset values that block states.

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
Golem signals the host without being asked. What raises and clears it is `FIF-*`.

**Acceptance**: the top level connects the `FIF-*` block's `attn` output to `uo_out[0]` and to
no other pin.

### TOP-PIN-004 — `uio[7:0]` are the protocol pin array

**Statement**: all eight bidirectional pins `uio[7:0]` are the protocol pin array. Each has a
per-pin output enable, open-drain mode, output invert and input invert; the configuration
fields, their encodings and their reset values are `SEQ-*`. Every sequencer can sample all
eight `uio` inputs.

**Acceptance**: `uio_out[n]` and `uio_oe[n]` for every `n` in 0..7 are driven only by the pin
array of the `SEQ-*` block, and no `uio` bit is reserved by any other block.

**Note**: the eight `uio` stay free because the host link needs no bidirectional pin
(`TOP-PIN-002`). The worst case across the five studied workloads uses 5 of the 8, so the pin
array is not the binding resource.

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
synchroniser chain output.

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
cycle in which its depth change takes effect; and `SEQ-*` carries a requirement that names
that cycle, together with a property showing that for a pad held at a constant value across a
depth change, the synchronised value the core reads shows no transition.

**Note**: without this, "depth is selectable 1 or 2" reads as "any implementation is
conformant" for the transition itself. A configuration write that drops a toggling pin from
depth 2 to depth 1 otherwise makes the core's view of that pin jump a cycle of history in one
cycle: one corrupted bit on a sampled data line, or a phantom edge on a pin a sequencer
branches on. The mechanism is the sequencer's, but the hole is this file's to close.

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

**Acceptance**: with the core wired so that an output pin carries the synchronised value of
the input pin under test, a cocotb test that changes that input pad at a known cycle boundary
observes the output pad change exactly `d + L_out` = `d + 1` cycles later, for `d` = 2 and
`d` = 1; `L_in` is that pad-to-pad count minus `L_out`.

**Note**: the Acceptance is stated pad to pad because "the core reads it" is not observable at
the chip boundary — a test sees a synchronised value only after an output register
(`TOP-LAT-001`), one cycle further on. A test written to observe `L_in` directly would assert
`d` where the pad-to-pad truth is `d + 1`.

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

**Acceptance**: with the core wired so that an output pin carries the synchronised value of the
sampled pin, a cocotb test in which the far-end model changes its output exactly one cycle
after the driving edge shows that output pad carrying the response from cycle
`c + L_rt + L_out` — `c+5` with depth 2 and `c+4` with depth 1 — and carrying the pre-response
value during every earlier cycle. `L_rt` is that pad-to-pad count minus `L_out`.

**Note**: as in `TOP-LAT-002`, the count is given pad to pad because the cycle in which "the
core reads" a value is not observable at the chip boundary; the extra cycle is the output
register of `TOP-LAT-001`, which is also the `L_out` already inside `L_rt` for the *driving*
direction, counted once there and once again on the way back out.

**Note**: `L_rt` caps the pin rate only for a program loop that must contain the whole trip.
At 48 MHz: 6 cycles per bit (8 MHz) for the single-sequencer SPI master, 4 ticks per bit
(12 MHz) for SWD. Breaking the trip across loop iterations lifts the ceiling to 12 MHz
pipelined and 24 MHz split across two sequencers. These numbers are consequences for the
`SEQ-*` programs that use them and are proven there, not here.

**Note**: `L_out` and `L_in` are ours to measure and `t_co` stays a stated assumption. The
designer confirms the first two against the real silicon.

## Withdrawn requirements

### TOP-PIN-001 — Gate pin map — **Withdrawn 2026-12-13**

Superseded by `TOP-PIN-002` … `TOP-PIN-006`. Its text, kept verbatim as `spec/README.md`
requires:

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
describe the gate wiring and nothing else, so they cite this ID with its marker —
`TOP-PIN-001 (Withdrawn 2026-12-13)` — which is how a reader tells transitional wiring from a
live requirement. Retiming or re-dividing that wiring is a change *to* withdrawn wiring and not
new behaviour: the 48 MHz divisor (#8, #25) replaces `divisor = 433` / 434 cycles per bit above
with the 48 MHz value and cites this ID for the wiring and `TOP-CLK-002` for the frequency.
Both citations disappear when the wiring does.

The wiring may remain in the RTL until the `HST-*`, `SEQ-*` and `FIF-*` blocks are instantiated,
so that `main` keeps a submittable GDS (`PLAN.md`). While it does, this file's requirements
divide three ways.

- **Contradicted by the gate wiring**, and so not checked until it is gone: `TOP-RST-004`, whose
  `ATTN` pin carries the gate's `tx`, which idles high; and `TOP-PIN-005`, whose input-only
  protocol pins carry the gate's `data`.
- **Not yet instantiable**, because they name a block that does not exist: `TOP-CLK-004`,
  `TOP-PIN-002`, `TOP-PIN-003`, `TOP-PIN-004`, `TOP-PIN-006`, the configuration half of
  `TOP-SYN-003`, `TOP-SYN-004`, and the far-end halves of `TOP-LAT-003` and `TOP-LAT-004`.
- **Checkable against the transitional top level**, and therefore designer work now rather than
  later: `TOP-CLK-001` … `TOP-CLK-003`, `TOP-RST-001`, `TOP-RST-002`, `TOP-RST-003`,
  `TOP-RST-005`, `TOP-ENA-001`, `TOP-SYN-001`, `TOP-SYN-002`, `TOP-LAT-001` and `TOP-LAT-002`.

Of that last group, these six `main` does **not** meet as of 2026-12-13, listed rather than
counted so the list stays checkable against the repo:

| ID | How `main` fails it | Lands with |
|---|---|---|
| `TOP-CLK-002` | `info.yaml` declares `clock_hz: 50000000`, and the gate `divisor = 433` is a 50 MHz divisor. (`src/config.json`'s `CLOCK_PERIOD: 20` already conforms — the bound is an upper one.) | #8, #25 |
| `TOP-RST-001` | `rst_n` drives `clear` directly, so `clear` follows the pad in the same cycle, not two behind. | #52 |
| `TOP-SYN-001` | `ui_in` and `uio_in[0]` reach `golem_uart_tx`'s data path with no synchroniser. | #52 |
| `TOP-SYN-002` | None of the four fixed-depth inputs has a chain at all. | #52 |
| `TOP-LAT-001` | `uo_out[0]` and `uo_out[1]` are *inverted* register outputs (`golem_uart_tx`'s `tx` and `ready`) and `uo_out[7:2]`, `uio_out` and `uio_oe` are tied to constants. No input port reaches an output port combinationally today, but no output port is driven *directly* by a flip-flop either. | #52 |
| `TOP-LAT-002` | No external input has a synchroniser, so no input has a depth `d` for `L_in` to equal. | #52 |

The other six — `TOP-CLK-001`, `TOP-CLK-003`, `TOP-RST-002`, `TOP-RST-003`, `TOP-RST-005` and
`TOP-ENA-001` — `main` meets today.

Meeting the six moves the gate's waveform at the chip boundary later by `L_in` on its inputs and
`L_out` on its outputs, and changes no `UTX-*` requirement: all of those are stated at
`golem_uart_tx`'s own ports, which these registers sit outside. A top-level test that counts
cycles from `ui_in` to `uo_out` is retimed by the same amounts.
