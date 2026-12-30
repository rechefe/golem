# PHY sequencer (`SEQ`)

Status: **v1, MAS v1.** The programmable core that makes pins move at exact times, its
instruction set, and the pin array every sequencer drives and reads. The instruction set is
frozen with MAS v1: after the freeze a protocol is written against this file, so an encoding
here is permanent in the way a requirement ID is.

Every behaviour in this file traces to the **workload study**, which derived the instruction set
from five protocols written as pseudo-assembly and recorded each gap as `GAP-<WL>-nnn`. This
file specifies that result; it does not re-derive it. Where the study and issue #10 disagree,
issue #10 wins, and the places where they do are named in the Notes that cite them.

**Where the study is, and what citing it means here.** It is not in this directory. The owner
closed PR #5 without merging it on 2026-09-20 — "not a rejection of the study", but it was
unmergeable and held the spec slot — and preserved the work on the branch
`spec/3-workload-study`, where `spec/workloads/` holds `README.md` (the baseline machine **B0**
and the notation), `uart.md`, `spi.md`, `i2c.md`, `swd.md`, `usb_ls.md` and `summary.md`. Every
citation below of one of those files, of a `GAP-<WL>-nnn` or of a `Q-nnn` is a citation of that
branch and of proposal identifiers local to it, never of a requirement. **No Statement and no
Acceptance line in this file depends on reading it**: the citations record where a decision came
from, and a reader who never opens the branch reaches the same answer from the requirement text.
The one place the study is quoted as evidence rather than as provenance is the delay-field table
under **Observations**, which is filed for the owner and is not a requirement either.

Checks in this file are **prose Acceptance lines throughout**, and that is a decision rather
than a conversion still pending: `README.md`, "Which files carry emet" carries the row, and
"Why `seq.md` is prose" under it works the five tests over the shapes a `SEQ-*` Statement takes.
There is no `unit` block, so nothing here compiles to a monitor.

This file states no **Proof bound** (`README.md`, "Proof obligations"), and needs none: an
Acceptance line is not a proof obligation and takes no bound, as that section says. Every check
here is discharged by simulation, by an executable reference model, or by reading the generated
Verilog.

**Note** paragraphs are explanatory and are never checks, as `README.md` defines them.

## Scope

This file owns:

- the instruction word, the eight opcodes, and every operand field;
- the architectural state of one sequencer — `PC`, `X`, `Y`, `OSR`, `ISR` and their shift
  counters — and its reset values, under `clear` and under the per-sequencer `srst`
  (`SEQ-RST-007`);
- the per-sequencer configuration registers that map instructions onto pins, and the per-pin
  modes of the protocol pin array, with their encodings and reset values;
- the synchroniser chains of the thirteen protocol input bits, the depth selection
  (`TOP-SYN-003`) and what a depth change does (`TOP-SYN-004`), and the input invert
  (`TOP-SYN-005`);
- the composition of a pin's final value and direction, and `TOP-LAT-001`'s output register,
  which is this block's — `pin_out` and `pin_oe` are its outputs (**Interface**);
- which traces a harness may present to a checker of this block (`SEQ-RST-006`).

It does **not** own, and names only across an interface:

| Block   | File / issue | What it owns that this file reads or writes |
|---------|--------------|----------------------------------------------|
| `TOP-*` | `top.md`     | The pads, the clock, `clear`, `L_out`, `L_in`, `L_rt`. |
| `PMM-*` | `pmm.md`     | Instruction memory: 32 words × 16 bits per sequencer, read combinationally at `PC`, the load path, park-and-reload. |
| `FIF-*` | `fif.md`     | The TX and RX FIFOs, backpressure, and the status bits (`parked`, `stalled` and why, levels, sticky overflow and underflow). The levels and sticky bits that three of `ATTN_CAUSE`'s four conditions read are its (`HST-ATN-002`); the register itself is not. |
| `HST-*` | `hst.md`     | The host SPI link and the register map the configuration registers below are written through, including each one's address, the per-sequencer `run` and `srst` controls, and `ATTN`: the cause register, the mask and the pin's value (`HST-ATN-001` … `HST-ATN-003`). |
| `MAC-*` | `mac.md`     | The six MAC-assist units: the tick generator that drives `tick_en`, the stuffer that stalls it and writes stuffed bits, the line coder on the chain an `OUT pins, 1` and an `IN pins, 1` pass through, the CRC whose register `MOV` reads, the eight MAC flags, the `maccfg` bits and the deadline timer. |

## Parameters and named constants

| Name | v1 value | Kind | Meaning |
|------|----------|------|---------|
| `N` | 4 | Build parameter | Sequencers. USB low speed needs two concurrently (`GAP-USB-008`), and four is the minimum that runs the flagship alongside a second protocol. |
| `WORDS` | 32 | **Not** a parameter | Instruction words per sequencer. A hard ceiling: `SEQ-ENC-002` spends `JMP`'s whole operand field on `cond[2:0]` + `addr[4:0]`, so a 6-bit address does not fit a 16-bit word (`SEQ-JMP-001`). |
| `IW` | 16 | **Not** a parameter | Instruction word width in bits. |
| `PINS` | 16 | **Not** a parameter | Entries in each pin index space (`SEQ-PIN-001`). |
| `FLAGS` | 8 | **Not** a parameter | IRQ flags (`SEQ-IRQ-001`) and, separately, MAC flags (`SEQ-JMP-005`). |

A **build parameter** is a value the generator takes and the spec quotes a v1 value for; `N` is
the only one here. Everything else in the table is fixed by the encoding, and changing it is a
new instruction set rather than a rebuild.

**Note**: 32 words is the ceiling the study already touches — SWD is 28 words — and the two
escapes are both outside this file: split a program across two sequencers with an `IRQ` handoff
(`SEQ-IRQ-002`), or use park-and-reload (`PMM-PAR-001`), which must never be used inside a
deadline window (`PMM-PAR-005`).

## Interface

**Module name: not fixed by this file**, and deliberately so. This file declares no `unit`
block (`README.md`, "Which files carry emet"), so no requirement here binds to a Verilog
module's ports. What this table fixes is the **name and width of every signal a `SEQ-*`
requirement mentions**, which is what `agents/spec.md` asks of an interface table and what a
designer and a verifier need in order to read the same requirement the same way. How those
signals are partitioned into Hardcaml modules is the designer's lane.

Signals marked *per sequencer* exist once per sequencer; `s` is the sequencer index, `0` to
`N-1`, and for those signals the width in this table is the width of **one sequencer's copy**. A
signal not so marked is shared by the whole block and carries its whole width here, `pin_out` 14
bits and `irq_flags` 8. So a peer that bundles the `N` copies of a per-sequencer signal into a
single port — `HST-*` does, for `run` and for `srst` (issue #9) — declares that port `N` bits wide
for a signal of width 1 here, and the two tables agree rather than disagree.

| Signal | Dir | Width | Peer | Description |
|--------|-----|-------|------|-------------|
| `clock` | in | 1 | `TOP-*` | The only clock, rising edge (`TOP-CLK-001`). |
| `clear` | in | 1 | `TOP-*` | Synchronous reset, active high (`TOP-RST-001`). |
| `prot_in` | in | 13 | `TOP-*` | The raw protocol pin inputs, straight from the ports with no cell between (`TOP-SYN-001`): `prot_in[7:0]` = `uio_in[7:0]`, `prot_in[12:8]` = `ui_in[7:3]`. |
| `pin_out` | out | 14 | `TOP-*` | Final pin values, **the outputs of `TOP-LAT-001`'s output register, which is this block's**: `pin_out[7:0]` → `uio_out[7:0]`, `pin_out[13:8]` → `uo_out[1]`, `uo_out[2]`, `uo_out[4]`, `uo_out[5]`, `uo_out[6]`, `uo_out[7]`, in that order. |
| `pin_oe` | out | 8 | `TOP-*` | Final output enables, registered as `pin_out` is → `uio_oe[7:0]`. 1 = drive. |
| `pc` | out | 5 | `PMM-*` | *Per sequencer.* The instruction address. |
| `instr` | in | 16 | `PMM-*` | *Per sequencer.* The instruction word stored at `pc`, read combinationally. |
| `run` | in | 1 | `HST-*` | *Per sequencer.* 1 = the sequencer retires instructions (`SEQ-EXE-005`). |
| `srst` | in | 1 | `HST-*` | *Per sequencer.* 1 = the sequencer is held in reset and applies no instruction (`SEQ-RST-007`). Its register is `HST-*`'s, as `run`'s is (`HST-CTL-002`, issue #9), so this file states the architectural effect and `HST-*` carries the register's own reset check. |
| `tick_en` | in | 1 | `MAC-*` | *Per sequencer.* 1 = this edge is a tick edge (`SEQ-EXE-001`). |
| `stall` | out | 4 | `FIF-*` | *Per sequencer.* The stall cause, one bit per cause: `stall[0]` tick, `stall[1]` delay, `stall[2]` wait, `stall[3]` fifo (`SEQ-EXE-004`). |
| `tx_data` | in | 32 | `FIF-*` | *Per sequencer.* The word at the head of the TX FIFO. |
| `tx_empty` | in | 1 | `FIF-*` | *Per sequencer.* |
| `tx_pop` | out | 1 | `FIF-*` | *Per sequencer.* 1 at an edge at which the sequencer takes `tx_data`, **or attempts to and the FIFO is empty** (`SEQ-FIO-003`). |
| `rx_data` | out | 32 | `FIF-*` | *Per sequencer.* The word the sequencer pushes. |
| `rx_full` | in | 1 | `FIF-*` | *Per sequencer.* |
| `rx_push` | out | 1 | `FIF-*` | *Per sequencer.* 1 at an edge at which the sequencer pushes `rx_data`, **or attempts to and the FIFO is full** (`SEQ-FIO-002`). |
| `irq_flags` | out | 8 | `HST-*`, `FIF-*` | The eight IRQ flags, shared by every sequencer and readable by the host (`SEQ-IRQ-001`). |
| `irq_host_clr` | in | 8 | `HST-*` | Host clears of the IRQ flags (`SEQ-IRQ-004`). |
| `mac_flags` | in | 8 | `MAC-*` | The eight MAC flags. A sequencer reads bits 0 to 6 of this bus, and `claim_ref` in place of bit 7 (`SEQ-JMP-005`). |
| `claim_ref` | in | 1 | `MAC-*` | *Per sequencer.* MAC flag 7 as that sequencer reads it: 1 = its last claim of a MAC unit was refused (`SEQ-JMP-005`, `MAC-CLM-003`). |
| `mac_crc` | in | 32 | `MAC-*` | The CRC/LFSR register, zero-extended (`SEQ-MOV-002`). |
| `maccfg_data` | out | 5 | `MAC-*` | *Per sequencer.* The value a `SET`/`OUT` to `maccfg` writes (`SEQ-OUT-003`). |
| `maccfg_we` | out | 1 | `MAC-*` | *Per sequencer.* 1 at the edge at which `maccfg_data` is written. |
| `pin_in` | out | 16 | `MAC-*` | The input pin space, each entry after its synchroniser and input invert and before any `IN_BASE` rotation (`SEQ-MAC-004`). |
| `chn_out` | out | 1 | `MAC-*` | *Per sequencer.* 1 at the edge at which an `OUT pins, 1` is applied (`SEQ-MAC-002`). |
| `chn_out_bit` | out | 1 | `MAC-*` | *Per sequencer.* The bit that `OUT` takes from `OSR` (`SEQ-MAC-002`). |
| `chn_out_pins` | in | 2 | `MAC-*` | *Per sequencer.* What `OUT` group pins 0 and 1 take from an `OUT pins, 1` (`SEQ-MAC-002`) and from the stuffer's write (`SEQ-MAC-005`). |
| `stf_we` | in | 1 | `MAC-*` | *Per sequencer.* 1 at the edge at which the stuffer writes that sequencer's `OUT` group (`SEQ-MAC-005`). |
| `chn_in` | out | 1 | `MAC-*` | *Per sequencer.* 1 at the edge at which an `IN pins, 1` is applied (`SEQ-MAC-003`). |
| `chn_in_pin` | out | 1 | `MAC-*` | *Per sequencer.* Bit 0 of the value `IN pins` reads, at every edge (`SEQ-MAC-003`). |
| `chn_in_bit` | in | 1 | `MAC-*` | *Per sequencer.* The bit `ISR` takes from an `IN pins, 1` (`SEQ-MAC-003`). |
| `trap` | in | 1 | `MAC-*` | *Per sequencer.* 1 = that sequencer's deadline has expired (`SEQ-MAC-006`). |
| `trap_pc` | in | 5 | `MAC-*` | *Per sequencer.* The address `PC` takes at a trap edge (`SEQ-MAC-006`). |
| `irq_set` | in | 8 | `MAC-*` | Bit `k` = 1 sets `irq_flags[k]` at this edge (`SEQ-IRQ-004`). |
| `cfg_*` | in | — | `HST-*` | The host's write path into the configuration registers of the next section. What arrives on this port is the write; the **registers themselves are this block's flip-flops**, which is why `SEQ-RST-003` asserts their reset as this block's own check. `HST-*` owns each field's **address** and nothing else about it (**What this file does not specify**); this file owns the name, width, encoding and reset value (**Configuration registers**). Contrast `run` above, whose register is `HST-*`'s and whose reset check lives there (`SEQ-RST-001`). |

**Note**: `prot_in` is the raw pad value and not a synchronised one, because the synchroniser
chains are inside this block: `TOP-SYN-003` makes the depth of all thirteen protocol input bits
selectable and puts the configuration field here, and `TOP-SYN-001` requires the chain's first
flip-flop to take the input port with no logic in between — so the port a chain's first stage
sits on is this block's.

**Note**: `pin_out` and `pin_oe` are the register's outputs and not its inputs, and the table says
so because the reading decides a cycle. The output register `TOP-LAT-001` requires **is** this
block's, with these two ports wired straight to `uio_out`, `uio_oe` and the `uo_out` bits through
the Tiny Tapeout mux and the pad cells only. Read the other way — combinational here, registered
downstream in `top.md` — `SEQ-RST-004`'s "`pin_out` = 0 and `pin_oe` = 0 at edge `e+1`" would put
`uio_oe` at 0 only at edge `e+2`, a cycle later than `TOP-RST-002` requires; `SEQ-PIN-012`'s hold
would need a register enable no port here carries; and `SEQ-PIN-013`'s `N` = 0 would be `N` = 1.
`SEQ-PIN-013`'s "adds no register of its own before that one" and `SEQ-PIN-012`'s "There is no
second register" are this reading.

**Note**: the host link's `CSn`, `SCK`, `MOSI` and `MISO` (`TOP-PIN-002`) and `ATTN`
(`TOP-PIN-003`) appear nowhere above. No sequencer reads or drives them, which is the positive
half of `TOP-PIN-002`'s and `TOP-PIN-003`'s Acceptance lines.

## Configuration registers

Every field below is written by the host through the `HST-*` register map, which owns each
one's address and the byte order it arrives in. This file owns the field's name, its width, its
encoding and its reset value.

**Per sequencer** — these map an instruction's pin operands onto the pin index spaces:

| Field | Bits | Reset | Encoding |
|-------|------|-------|----------|
| `OUT_BASE` | 4 | 0 | First pin of the `OUT` group, an index into the pin spaces. |
| `OUT_WIDTH` | 4 | 0 | Pins in the `OUT` group, 0 to 15. 0 = the group is empty. |
| `SET_BASE` | 4 | 0 | First pin of the `SET` group. |
| `SET_WIDTH` | 4 | 0 | Pins in the `SET` group, 0 to 15. |
| `IN_BASE` | 4 | 0 | Rotation of the input pin space for `IN pins` and `MOV …, pins`. |
| `IN_WIDTH` | 4 | 0 | Readable bits of the rotated input value, 0 to 15. |
| `SIDE_BASE` | 4 | 0 | First pin of the side-set group. |
| `SIDE_WIDTH` | 3 | 0 | Bits of `instr[12:8]` the side-set takes, 0 to 5. Values 6 and 7 are reserved (`SEQ-ENC-008`). |
| `SIDE_PINDIRS` | 1 | 0 | 0 = the side-set writes pin values; 1 = it writes pin directions. |
| `OSR_DIR` | 1 | 0 | `OSR` shift direction: 0 = right (LSB first), 1 = left (MSB first). |
| `ISR_DIR` | 1 | 0 | `ISR` shift direction, same encoding. |
| `PULL_THRESH` | 5 | 0 | Autopull threshold in bits, 1 to 32, with 0 encoding 32. |
| `PUSH_THRESH` | 5 | 0 | Autopush threshold in bits, 1 to 32, with 0 encoding 32. |
| `AUTOPULL` | 1 | 0 | 1 = autopull enabled (`SEQ-REG-005`). |
| `AUTOPUSH` | 1 | 0 | 1 = autopush enabled (`SEQ-REG-006`). |

**Per pin of the protocol pin array** — these are not per sequencer; one pin has one mode
whichever sequencer drives or reads it:

| Field | Instances | Bits each | Reset | Encoding |
|-------|-----------|-----------|-------|----------|
| `OD` | 8 — `uio[7:0]` | 1 | 0 | 1 = open drain (`SEQ-PIN-007`). |
| `OINV` | 14 — every pin of the output pin space that exists | 1 | 0 | 1 = output invert (`SEQ-PIN-008`). |
| `IINV` | 13 — every pin of the input pin space that exists | 1 | 0 | 1 = input invert (`SEQ-PIN-009`). |
| `SDEPTH` | 13 — the same thirteen | 1 | 0 | Synchroniser depth: **0 = depth 2, 1 = depth 1** (`SEQ-PIN-010`). |

**Every configuration bit in both tables resets to 0** (`SEQ-RST-003`). The encodings above are
chosen so that the all-zero state is the safe one: no pin driven, no group populated, no invert,
no open drain, depth 2 (`TOP-SYN-003` requires depth 2 out of reset), both shift registers
LSB-first, both thresholds 32 and both automatic transfers off.

## Definitions

- *Edge e*, *value at edge e*, *cycle c*, *pad*: as `README.md` and `top.md`, "Definitions"
  define them for `clk`. `clock` here is that `clk` (`TOP-CLK-001`).
- *Tick edge* of sequencer `s`: an edge at which `clear = 0`, `srst = 0`, `run = 1` and
  `tick_en = 1` are all sampled; `srst = 0` is a conjunct of this term and is stated nowhere else
  (`SEQ-RST-007`). Ticks are counted in tick edges and never in cycles; where the tick generator
  holds `tick_en` at 1, a tick edge is every edge and a tick is one cycle.
- *Presented instruction*: the instruction word `instr` carries while `pc` holds the
  sequencer's `PC`. The read is combinational (`PMM-MEM-002`), so the presented instruction is a
  function of `PC` and of the addressed word's contents at the same edge, with no stage between
  them: a word rewritten under a running sequencer is presented from the edge it lands at
  (`PMM-LD-003`), so two edges with the same `PC` present different words where a write edge falls
  between them. That is why `SEQ-EXE-006` carries "every sequencer's program in instruction memory"
  among the inputs its waveform is a function of, and compares two runs on it at *every* edge.
- *Applied*: an instruction is applied at the tick edge at which its state effects take place
  (`SEQ-EXE-001`). "An instruction applied at edge `e`" always means a tick edge.
- *Blocked*: the presented instruction cannot be applied at this tick edge, for one of the two
  blocking causes `SEQ-EXE-004` names — `stall[2]`, a `WAIT` whose condition is false or an
  `IRQ … wait` at its own first tick edge or with its flag still set (`SEQ-IRQ-003`), or
  `stall[3]`, a FIFO access that cannot proceed. The
  other two causes that table lists are not blocking: they are the absence of a tick edge and the
  previous instruction's delay. *Not blocked* is not the same as *applicable*: a tick edge at
  which a delay of the instruction last applied is outstanding is excluded by `SEQ-EXE-001`'s own
  Statement and not by this term, which keeps *blocked* the two-cause word that `SEQ-WAI-002`,
  `SEQ-IRQ-003` and `SEQ-ENC-007` read.
- *Synchronised value* of an input pin during a cycle: the output of the chain stage that pin's
  `SDEPTH` selects during that cycle, **before** the input invert (`SEQ-PIN-011`). It is
  `top.md`'s *synchronised value* (`TOP-SYN-004`) and is not the value a sequencer reads, which
  is this one through the invert (`SEQ-PIN-003`, `SEQ-PIN-009`).
- *Group*: one of the four windows into the pin index spaces that the configuration registers
  define — `OUT`, `SET`, `IN` and side-set.
- *Group pin k* of a group with base `b` and width `w`: the pin at index `(b + k) mod 16`, for
  `k` in `0 .. w-1`. A group of width 0 has no pins.

## Pin index spaces

Every base and every pin index in an instruction addresses one of two 16-entry spaces. The
spaces agree on `uio`, which is the only hardware that is both an input and an output.

**Input pin space** — what `IN pins`, `MOV …, pins`, `JMP pin` and `WAIT …, pin` read:

| Index | Pin | Index | Pin |
|-------|-----|-------|-----|
| 0 … 7 | `uio_in[0]` … `uio_in[7]` | 11 | `ui_in[6]` |
| 8 | `ui_in[3]` | 12 | `ui_in[7]` |
| 9 | `ui_in[4]` | 13 … 15 | **no pin** |
| 10 | `ui_in[5]` | | |

**Output pin space** — what `OUT pins`, `SET pins`, `MOV pins`, the three `pindirs` forms and
the side-set write:

| Index | Pin | Index | Pin |
|-------|-----|-------|-----|
| 0 … 7 | `uio[0]` … `uio[7]` | 11 | `uo_out[5]` |
| 8 | `uo_out[1]` | 12 | `uo_out[6]` |
| 9 | `uo_out[2]` | 13 | `uo_out[7]` |
| 10 | `uo_out[4]` | 14 … 15 | **no pin** |

`uo_out[0]` is `ATTN` and `uo_out[3]` is MISO (`TOP-PIN-003`, `TOP-PIN-002`); neither is in
either space, which is why the output space skips them and holds fourteen pins rather than
sixteen.

## Requirements

### SEQ-EXE-001 — One instruction per tick

**Statement**: the presented instruction of a running sequencer is applied at the first tick
edge at which it is both not blocked and not preceded by an outstanding delay — that is, at
which no delay tick that `SEQ-EXE-003` gives the instruction that sequencer last applied remains
— and at exactly one tick edge. Where this requirement and `SEQ-EXE-003` could be read to
disagree about an edge, **`SEQ-EXE-003` decides it**: a delay tick edge is not an edge at which
the following instruction is applied, and it is not one of that instruction's own tick edges, so
"its first tick edge" is the edge `SEQ-ENC-005` names — `k + d + 1` for a predecessor applied at
tick edge `k` with delay `d` — and never one of the `d` edges before it. At the applied edge, and
at no other
edge, every state effect this file gives that instruction takes place: the `PC` update, the
writes to `X`, `Y`, `OSR`, `ISR` and their shift counters, the pin and pin-direction writes, the
FIFO transfer, the IRQ flag write and the `maccfg` write. No instruction has a second stage and
none is applied partially. An instruction that a reset or the deadline timer's trap
(`SEQ-MAC-006`) abandons before that edge is not applied at all.

**Acceptance**: a cocotb test runs each of the eight opcodes with `tick_en` held at 1, `run` =
1 and nothing blocking, and observes every state effect of each one at exactly one edge, one
edge after the preceding instruction's last delay tick edge; and the reference model of
`SEQ-EXE-006` applies each instruction at that same edge. A design that applies the instruction
following a `set x, 7 [1]` at the tick edge after that `set`, rather than two edges after it,
fails both clauses and `SEQ-EXE-003`'s Acceptance with them.

**Note**: the delay clause is in this Statement rather than in the *Blocked* term, and that is
the choice between the two fixes. `PC` advances at the edge the predecessor is applied
(`SEQ-EXE-002`) and the presented instruction is a function of `PC` alone (**Definitions**), so
during a predecessor's delay the next instruction is already presented, at a tick edge, and not
blocked — and this requirement read without the clause would apply it there, which is
`SEQ-EXE-003` contradicted outright and a word `SEQ-ENC-001` has the reference model decode
against the RTL. Folding `stall[1]` into *Blocked* would also fix the arithmetic, and it is
rejected: *blocked* is read by `SEQ-ENC-005` ("whether or not the instruction is blocked there",
"the later tick edges it spends blocked"), by `SEQ-IRQ-003` and by `SEQ-ENC-007`, whose override
paragraph lists the requirements that may not block a reserved-field instruction. Under that
reading a reader has to ask whether a reserved-field instruction skips its predecessor's delay,
and whether the delay edges are "tick edges it spends blocked" at which a side-set might land —
two new questions in place of one answered. The clause here changes no term and leaves
`SEQ-ENC-005`, `SEQ-IRQ-003` and this requirement's own Acceptance line reading exactly as they
already did.

**Note**: this is the owner's "every instruction retires in exactly one cycle" (issue #10),
counted in tick edges rather than clock edges. The two readings coincide exactly where
`tick_en` is 1 at every edge, and they must be distinguished because three of the five workloads
need a tick longer than a cycle: I2C's is 12 cycles, UART's at 115200 baud is 52, and USB low
speed's is 4. SPI's and SWD's are one cycle, which is the same thing as the tick generator
bypassed. The tick generator `MAC-CLK-001` supplies `tick_en`, the stuffer gates it
(`MAC-STF-001`), and both are `mac.md`'s; the sequencer counts ticks and never cycles.
Reading "cycle" literally would delete the tick divider, and with it the three programs above —
and the study is the input this issue names as primary.

**Note**: two writes are not applied here, and both for the same reason — they have to happen
even when the instruction is blocked. The side-set is one (`SEQ-ENC-005`) and the flag write of
an `IRQ` with `wait` = 1 is the other (`SEQ-IRQ-003`); each lands at the instruction's first tick
edge instead, and each lands there once.

### SEQ-EXE-002 — `PC` advances by one, wrapping at `WORDS`

**Statement**: at the tick edge at which an instruction is applied, `PC` becomes `(PC + 1) mod
32`, except where `SEQ-JMP-001` gives it a branch target instead. `PC` changes at no other edge
and by no other amount, with two exceptions that are not instructions: reset (`SEQ-RST-001`,
`SEQ-RST-007`) and the deadline timer's trap (`SEQ-MAC-006`). There is no wrap register, no skip
and no instruction longer than one word.

**Acceptance**: a program of 32 `MOV y, y` instructions, started at `PC` = 0 with no delay,
visits `pc` = 0, 1, … 31, 0 on consecutive tick edges and nothing else; and a `MOV y, y` at
`PC` = 31 is followed by `pc` = 0.

**Note**: an address beyond 31 is not writable — `addr` is 5 bits (`SEQ-JMP-001`) — so the wrap
is the only way to leave word 31, and every program in `spec/workloads/` ends in an explicit
`jmp` rather than relying on it.

### SEQ-EXE-003 — Delay ticks

**Statement**: for an instruction applied at tick edge `k` whose delay field decodes to `d`
(`SEQ-ENC-003`), no instruction is applied at the `d` tick edges following `k`, and `PC`, `X`,
`Y`, `OSR`, `ISR`, both shift counters, every pin value and direction, every IRQ flag and
`maccfg` are unchanged at each of them. The next instruction is applied at the `(d+1)`-th tick
edge after `k` unless it is blocked there. An instruction therefore occupies `d + 1` tick edges.
Those `d` edges are not tick edges of the next instruction and are not edges at which it may be
applied, which is the clause `SEQ-EXE-001` carries to that effect. Delay ticks still outstanding
at a trap edge (`SEQ-MAC-006`) do not elapse.

**Acceptance**: `MOV y, y [d]` for every `d` the field can hold at each `SIDE_WIDTH` from 0 to 5
advances `pc` once every `d + 1` tick edges, and `stall[1]` is 1 at exactly the `d` tick edges
between.

**Note**: the delay is spent *after* the instruction's effects and before the next
instruction's, which is what makes a program's waveform readable off its source: `set pins, 0`
followed by `set x, 7 [6]` drives the pin at the first tick of the pair and holds it for the
seven ticks that follow, which is `uart.md`'s 8-tick start bit.

### SEQ-EXE-004 — The four stall causes, and no fifth

**Statement**: at every edge at which `clear = 0`, `srst = 0` and `run = 1` are sampled and no
instruction is applied, exactly one bit of `stall` is 1, and it is the first of these that holds:

| Bit | Cause | Holds when |
|-----|-------|-----------|
| `stall[0]` | tick | `tick_en = 0`. |
| `stall[1]` | delay | A delay tick of `SEQ-EXE-003` is outstanding. |
| `stall[2]` | wait | The presented instruction is a `WAIT` whose condition is false (`SEQ-WAI-002`), or an `IRQ` with `wait` = 1 at its own first tick edge or whose flag has not been cleared since (`SEQ-IRQ-003`). |
| `stall[3]` | fifo | The presented instruction is a blocking FIFO access that cannot proceed (`SEQ-FIO-002`, `SEQ-FIO-003`, `SEQ-OUT-004`), or is any instruction that a due autopush blocks (`SEQ-REG-006`). |

At every edge at which an instruction is applied, and at every edge at which `clear = 1`,
`srst = 1` or `run = 0` is sampled, `stall = 4'b0000`. No other condition stops a
sequencer: there is no fetch stall, no pipeline bubble, no memory wait state and no
arbitration between sequencers for a pin or a MAC unit.

A blocked instruction is re-evaluated **only at tick edges**, `stall[0]` and the two blocking
causes compose accordingly, and the priority order above does not change that: a blocked `WAIT`,
`PUSH`, `PULL` or `OUT` whose condition comes true at an edge that is not a tick edge is applied
at the next tick edge and not before, whether `tick_en` is 0 because the tick divider is between
ticks or because the stuffer is stalling it (`MAC-STF-001`). The sequencer cannot tell the two
apart, which is why one bit covers both.

**Acceptance**: over a directed cocotb test that reaches each of the four causes and over a
randomised one, `stall` is one-hot at every edge at which the sequencer is running, is not held
in reset (`SEQ-RST-007`) and applies
no instruction, zero at every other edge, and the bit set is the first one in the table
above whose condition holds; and no trace of the reference model of `SEQ-EXE-006` stops a
sequencer for any other reason. The `stalled` status bit a host reads is `FIF-*` (issue #12) and
is checked there.

**Note**: the owner pinned three stalls — "an explicit `delay`/`WAIT`, a blocking FIFO access,
and the bit stuffer's tick stall" (issue #10). `stall[0]` is that third one: the stuffer stalls
the sequencer by withholding `tick_en` (`MAC-STF-001`), so from here it is indistinguishable
from the tick divider's ordinary gaps between ticks, and one bit covers both. The fourth bit in
the table is the split of "an explicit `delay`/`WAIT`" into its two halves, which are observable
apart and have different causes: a delay is the program's own arithmetic and a `WAIT` is the
far end's.

**Note**: `srst` sits in both clauses of the Statement exactly where `clear` does, because it is
the per-sequencer mirror of it (`SEQ-RST-007`): a sequencer held in reset is reset, not stalled.
Without the conjunct the one-hot clause would be false at an edge at which `srst` = 1 and
`run` = 1 are both sampled, and one program is enough to show it: take the second edge of a run of
`srst` = 1, where that sequencer's `PC` is 0 and no delay is outstanding (`SEQ-RST-007`, whose
window opens one edge after the run's first edge); with `tick_en` = 1 and a non-blocking
instruction at address 0 — the instruction such an edge presents, since that `PC` is 0 — no row of
the table holds there, so the table would owe a stall bit for a sequencer that is not stalled, or
a fifth cause the first sentence of this Statement's last paragraph denies. Some programs do
satisfy a row at such an edge — a blocking FIFO access at address 0 satisfies `stall[3]`'s — and
that is beside the point: the clause is false of the design as soon as one program falsifies it.

**Note**: the priority order is what makes the one-hot true rather than merely intended. A
`WAIT` whose condition is false during a gap between ticks satisfies two rows at once, and
without an order both bits or neither would be defensible.

**Note**: `IRQ … wait` is classified as a wait and not as a fifth cause because it is a `WAIT`
on an IRQ flag fused into the instruction that sets it; `SEQ-IRQ-003` says so where the
instruction is specified.

**Note**: the last paragraph of the Statement is the owner's decision of issue #105, and `MAC-*`
states the same rule from its side as `MAC-STF-006`. A `WAIT` whose pin releases during a stuffer
stall resumes at the first tick edge after the stall, up to one bit time late. Resuming inside the
stall would need the sequencer to tell the stuffer's stall from the divider's gaps, which costs a
second `MAC-*` input beside `tick_en` and a fifth `stall` bit; the rule as written costs no hardware.
What does end a blocked instruction at an edge with `tick_en` = 0 is the deadline timer's trap,
which abandons the instruction and does not apply it (`SEQ-MAC-006`).

**Note**: a trap edge (`SEQ-MAC-006`) needs no row of its own. `tick_en` is 0 there
(`SEQ-MAC-001`), so `stall` reads `4'b0001`.

### SEQ-EXE-005 — A sequencer retires nothing while `run` is 0

**Statement**: at every edge at which sequencer `s`'s `run = 0` or `clear = 1` is sampled, no
instruction of sequencer `s` is applied: that sequencer's `PC`, `X`, `Y`, `OSR`, `ISR` and both
shift counters hold, **reset aside** (`SEQ-RST-001`, `SEQ-RST-002`, `SEQ-RST-007`); it writes no
pin value and no pin direction through any of its groups —
`OUT`, `SET` and side-set alike — so it does not take part in `SEQ-PIN-006`'s resolution at that
edge; its `tx_pop` and `rx_push` are 0; it writes no bit of `irq_flags`; and its `maccfg_we`
is 0.
`SEQ-RST-001` requires `run` to be 0 out of reset and leaves the check with `HST-*`, so a
sequencer runs nothing until the host starts it.

**Acceptance**: with a program loaded in sequencer `s` and that sequencer's `run` = 0 and
`srst` = 0, its `pc`,
`tx_pop`, `rx_push` and `maccfg_we` are unchanged over an arbitrary number of edges whatever its
`instr`, `tick_en` and `prot_in` do. Its `run` *rises at edge `r`* when `run` = 0 is sampled at
edge `r-1` and `run` = 1 at edge `r`. With `k` the first tick edge **at or after** edge `r`, edge
`r` itself included, a `MOV y, y` presented at edge `k`, no delay outstanding there, and `clear` = 0,
that sequencer's `srst` = 0 and no trap edge of it (`SEQ-MAC-006`) at every
edge from `r` to `k`: that `MOV` is applied at edge `k`, `pc` holds one value `p` at every edge from
`r` to `k`, and `pc` = `(p + 1) mod 32` at edge `k+1`.
Where `tick_en` = 1 at edge `r`, `k` is `r` and `pc` first changes at edge `r+1`. For the three
shared ports the check is run two ways: with every other sequencer's `run` = 0 and
`irq_host_clr` = 0, `pin_out`, `pin_oe` and `irq_flags` are unchanged over the same run of
`run` = 0 edges; and with another sequencer running and `irq_host_clr` driven, every change on
those three is accounted for by that sequencer's program (`SEQ-PIN-006`, `SEQ-PIN-012`), by the
stuffer's write for it (`SEQ-MAC-005`) or by `SEQ-IRQ-004`, which the reference model of
`SEQ-EXE-006` settles edge by edge. The register that drives `run`, and the `parked` status that
reports it, are `HST-*` (issue #9) and `FIF-*` (issue #12).

**Note**: "reset aside" names what the hold is about — the effects of an instruction, not the
reset of the block. An edge at which `clear = 1` is sampled falls in this requirement's trigger,
and so does an edge at which that sequencer's `srst = 1` is sampled whenever its `run` = 0 falls
there too. The hold decides what such a register carries at the edge *after* that one — an
instruction applied at edge `e` is what would change it there — and that edge is inside a reset
window of this file: at the window's start where `e` is the asserting edge of a `clear` or `srst`
run, and at a later edge of that same window where `e` is a later edge of the same run. `SEQ-RST-001`,
`SEQ-RST-002` and `SEQ-RST-007` put `PC` at `5'd0` and `X`, `Y`, `OSR`, `ISR` and both shift
counters at their reset values at edge `e+1` whatever `run` carries. Without the carve-out the two
contradict each other outright: a hold says `PC` keeps the value it had and a synchronous reset says
it captures 0, and no design satisfies both from a non-zero `PC`. The reset is what decides such an
edge, and a parked sequencer the host then resets does restart at address 0. The carve-out is
confined to the register-hold clause — "no instruction is applied" and the pin, FIFO, `irq_flags`
and `maccfg_we` clauses stand at a `clear` or `srst` edge exactly as they stand at a `run = 0`
edge, and no reset requirement writes any of those *through* sequencer `s`: `SEQ-RST-004` and
`SEQ-RST-005` are writers of `pin_out`, `pin_oe` and `irq_flags` in their own right, which is not
this sequencer taking part in `SEQ-PIN-006`'s resolution or setting a flag. For `irq_flags` that
standing is explicit — `SEQ-IRQ-004` names reset as one of exactly six writers. For the pins it is
a reading rather than an enumeration: `SEQ-PIN-012` holds a pin "until another write reaches that
pin" and names reset nowhere, and `SEQ-RST-004`'s is such a write — the reading every edge of a
`clear` window already forces.

**Note**: every clause is scoped to the one sequencer the requirement is about, because `run` is
per sequencer (Interface) while `pin_out`, `pin_oe` and `irq_flags` are shared ports of the whole
block with several writers specified in this file. Globally — "no pin value changes at an edge at
which some sequencer's `run` is 0" — the requirement would be false at v1's `N` = 4 for two cases
this file requires: sequencer 1 applying a `SET pins` while sequencer 0 is stopped
(`SEQ-OUT-003`, `SEQ-PIN-012`), and the host clearing a flag through `irq_host_clr` while any
sequencer is stopped (`SEQ-IRQ-004`).

**Note**: the edge at which `run` rises is itself an edge at which an instruction may be applied,
because a *tick edge* asks for `run` = 1 at that edge and nothing of the edge before it
(**Definitions**). `SEQ-RST-006`'s first Note counts the same way: with `clear` = 1 at edges 1 to 3,
`run` = 0 at edge 3, and `clear` = 0, `run` = 1 and `tick_en` = 1 from edge 4 on, `r` and `k` are
both 4, so a `MOV y, y` at address 0 is applied at edge 4 and `pc` is 0 at edge 4 and 1 at edge 5.
"Applied at edge 4" and "1 at edge 5" are one event and not two: the value a flip-flop captures at
edge `k` is its value at edge `k+1` (`README.md`, **Reset**).

**Note**: `run` = 0 in every sequencer out of reset is what keeps `TOP-RST-002` and
`TOP-RST-003` true — `uio_oe` and `uio_out` are 0 "until a `SEQ-*` pin-configuration write
enables an output" — on a chip whose instruction memory has no defined reset contents
(`PMM-RST-001`). A sequencer that ran out of reset would execute whatever the memory powered up
holding. The per-sequencer scoping above does not weaken that: `SEQ-RST-001` resets `run` for
every sequencer, so out of reset no sequencer is a writer of either port.

### SEQ-EXE-006 — A program's pin waveform is computable from its source

**Statement**: in a trace `SEQ-RST-006` admits, the sequence of values on `pin_out` and `pin_oe`
**at every edge after edge 1** is a function of every sequencer's program in instruction memory
and configuration registers, of the per-pin configuration, and of `clear`, every sequencer's
`run`, `srst`, `tick_en`, `prot_in`, FIFO interface and MAC inputs, and `irq_host_clr`, and of
nothing else. The MAC inputs are every signal of **Interface** that has direction *in* and peer
`MAC-*`: `tick_en`, `mac_flags`, `claim_ref`, `mac_crc`, `chn_out_pins`, `stf_we`, `chn_in_bit`,
`trap`, `trap_pc` and `irq_set`. Two runs of the block, **each a trace `SEQ-RST-006` admits**, that
agree on all of those at every edge agree on `pin_out` and `pin_oe` at every edge after edge 1. No
instruction's timing depends on a value this file does not name, on the history of another sequencer
except through `irq_flags`, or on arbitration.

**Acceptance**: an executable reference model (PLAN.md) that implements this file's instruction
semantics and nothing else, and takes the MAC inputs as inputs, agrees with the RTL on `pin_out`,
`pin_oe`, `pc`, `stall`, `tx_pop`, `rx_push`, `irq_flags`, `maccfg_we`, `chn_out` and `chn_in` at
every edge after edge 1; on `rx_data` at every edge after edge 1 at which `rx_push` is 1; on
`chn_out_bit` at every edge after edge 1 at which `chn_out` is 1; and on `pin_in` and `chn_in_pin` at
every edge after edge 1 except the first two edges after each edge at which `clear = 1` was sampled.
The comparison is made over a set of programs that
between them execute every opcode, every `JMP` condition, every destination and source of the
tables below and every stall cause, and over randomised programs, configurations and input
traces, `clear` asserted mid-instruction and mid-stall among them (`SEQ-RST-001` to
`SEQ-RST-005`), one sequencer's `srst` asserted mid-instruction and mid-stall while the others
run (`SEQ-RST-007`), and the MAC inputs driven to every value `SEQ-MAC-001` admits. Every trace in
that set begins as `SEQ-RST-006` requires, and the model and the RTL are compared from edge 2 on.

**Note**: `rx_data` is compared at the edges at which `rx_push` is 1 and not at every edge,
because no Statement in this file pins it away from such an edge. `SEQ-FIO-002` and
`SEQ-REG-006` drive it from `ISR` at every tick edge at which a push is applied — the discarded
push of a non-blocking `PUSH` on a full FIFO included — and say nothing about any other edge, and
the Interface calls it "the word the sequencer pushes" against an `rx_push` that is "1 at an edge
at which the sequencer pushes `rx_data`, **or attempts to and the FIFO is full**" — so the value
off such an edge is not part of what this file hands `FIF-*`. An RTL that leaves `ISR` on the port continuously and a
model that holds 0 between pushes are both conformant and disagree at every non-push edge, so
compared at every edge this check would fail a correct design. `chn_out_bit` is restricted to the
edges at which `chn_out` is 1 for the same reason (`SEQ-MAC-002`). `pin_in` and `chn_in_pin` skip the
two edges after a `clear` edge because they carry the synchroniser chains, whose stages
`TOP-RST-006` leaves unconstrained in the two cycles those edges sample. The other ten signals are
pinned at every edge, by the reset requirements out of reset and by this file's instruction
semantics after it, and stay in the every-edge list — `rx_push` among them, which is what makes
the restricted `rx_data` comparison a check of when a push happens as well as of what it carries.

**Note**: the two runs are restricted to the traces `SEQ-RST-006` admits, and the comparison
starts at edge 2, because without both this requirement is a counterexample to itself. `clear` is
among the named inputs, so two runs may agree on it by both never asserting it — and then every
piece of this block's state is an unlisted determinant of `pin_out`: `PC`, `X`, `Y`, `OSR`, `ISR`,
`osc`, `isc` (`SEQ-REG-001` to `SEQ-REG-004`), every field of both **Configuration registers**
tables, the outstanding delay and instruction boundary (`SEQ-RST-002`), the pin values
`SEQ-PIN-012` holds between writes, and `irq_flags`. Two runs differing only in those agree on
every named input at every edge and differ on `pin_out` at edge 1. The anchor pins all of it:
`SEQ-RST-001` to `SEQ-RST-005` hold at every edge after a `clear` edge, so from edge 2 on every
register this file resets reads its reset value in both runs. The chain flip-flops, which no
requirement of this file resets (`TOP-RST-006`, `SEQ-RST-003`'s second Note), are pinned by the
anchor's length instead, and `SEQ-RST-006`'s first Note does that arithmetic. Edge 1 is excluded
because the reset requirements hold at every edge *after* a `clear` edge and not at the first one
itself, so edge 1 still reads the state the trace inherited.

**Note**: this is the requirement the whole block exists for — "a program's pin waveform must
be computable from its source alone. Anything weaker and no protocol timing requirement is
provable, only testable" (issue #10). It is stated as determinism against the named inputs
rather than as "the waveform is the program's", because three of those inputs are genuinely
external (`prot_in`, the FIFO interface and the MAC inputs) and a protocol program's waveform
depends on the far end through them by design.

**Note**: it is also the requirement that forbids the conveniences a larger core would have.
Two sequencers driving one pin would make a waveform depend on the other sequencer's program;
`SEQ-PIN-006` admits that case and makes it deterministic rather than leaving it out of
contract. That case is why the subject is the block and not one sequencer: `pin_out` and
`pin_oe` are shared ports, so two runs differing only in another sequencer's program or
configuration may legitimately differ on a pin both groups reach, and a per-sequencer reading
would make `SEQ-PIN-006` a counterexample to this requirement. The determinism claimed is
therefore over every sequencer's inputs at once, which is also what the reference model of the
Acceptance implements.

### SEQ-ENC-001 — The instruction word

**Statement**: an instruction is 16 bits: `instr[15:13]` is the opcode, `instr[12:8]` is the
delay/side-set field, and `instr[7:0]` is the operand field. Every opcode uses all eight
operand bits or declares the unused ones don't-care (`SEQ-ENC-008`); there is no second word
length, no prefix and no escape encoding.

**Acceptance**: the reference model of `SEQ-EXE-006` decodes every one of the 65 536 words, and
for each one the RTL applies the same effects; no word decodes to an exception, a trap or a
stall other than the four causes of `SEQ-EXE-004`.

### SEQ-ENC-002 — The opcode map

**Statement**: `instr[15:13]` selects the instruction:

| `instr[15:13]` | Mnemonic | Operand field `instr[7:0]` | Specified by |
|----------------|----------|----------------------------|--------------|
| `3'd0` | `JMP cond, addr` | `cond[2:0]` = `instr[7:5]`, `addr[4:0]` = `instr[4:0]` | `SEQ-JMP-001` |
| `3'd1` | `WAIT pol, src, idx` | `pol` = `instr[7]`, `src[1:0]` = `instr[6:5]`, `idx[4:0]` = `instr[4:0]` | `SEQ-WAI-001` |
| `3'd2` | `IN src, n` | `src[2:0]` = `instr[7:5]`, `n[4:0]` = `instr[4:0]` | `SEQ-IN-001` |
| `3'd3` | `OUT dst, n` | `dst[2:0]` = `instr[7:5]`, `n[4:0]` = `instr[4:0]` | `SEQ-OUT-001` |
| `3'd4` | `PUSH` / `PULL` | `dir` = `instr[7]`, `ifx` = `instr[6]`, `block` = `instr[5]`, `instr[4:0]` don't-care | `SEQ-FIO-001` |
| `3'd5` | `MOV dst, op src` | `dst[2:0]` = `instr[7:5]`, `op[1:0]` = `instr[4:3]`, `src[2:0]` = `instr[2:0]` | `SEQ-MOV-001` |
| `3'd6` | `IRQ` | `clear` = `instr[7]`, `wait` = `instr[6]`, `i[2:0]` = `instr[5:3]`, `instr[2:0]` don't-care | `SEQ-IRQ-001` |
| `3'd7` | `SET dst, imm` | `dst[2:0]` = `instr[7:5]`, `imm[4:0]` = `instr[4:0]` | `SEQ-SET-001` |

**Acceptance**: the reference model and the RTL agree on which of the eight behaviours each
value of `instr[15:13]` selects, for every value of the other thirteen bits.

**Note**: the encoding is full — eight opcodes in three bits, with no spare — which is why the
freeze matters. A ninth instruction is a new instruction set, not an addition.

**Note**: `nop [d]` is an assembler alias for `JMP always, PC+1 [d]` and not an opcode, which is
how the study's `README.md` defines it. The Acceptance lines below write `MOV y, y` where they
want an instruction with no effect at all; `nop` would do as well, both advancing `PC` by one,
and `MOV y, y` is written out so that no Acceptance line rests on an alias this file does not
define (**What this file does not specify**).

### SEQ-ENC-003 — The delay/side-set field splits by `SIDE_WIDTH`

**Statement**: let `w` = `SIDE_WIDTH`. The field `instr[12:8]` splits into a side-set value of
the top `w` bits, `instr[12 : 13-w]`, and a delay of the remaining `5-w` bits,
`instr[12-w : 8]`. With `w` = 0 there is no side-set value and the delay is `instr[12:8]`, 0 to
31. With `w` = 5 the side-set value is the whole field and the delay is 0. The delay `d` is the
unsigned value of its bits and the instruction occupies `d + 1` tick edges (`SEQ-EXE-003`).

**Acceptance**: for each `w` from 0 to 5, an instruction whose field holds a known value drives
the side-set pins with the top `w` bits of it (`SEQ-ENC-005`) and delays by the bottom `5-w`
bits; the same word at a different `w` delays and side-sets differently, and nothing else about
it changes.

**Note**: the study proposes 5 bits of delay and issue #10 asks whether any of the five
programs needs more than 15 ticks. None does — the largest delay written in
`spec/workloads/` is `[11]` in `usb_ls.md`, at `SIDE_WIDTH` = 0 — so a 4-bit field would carry
every program and free `instr[12]` for a 6-bit `JMP` address and 64-word programs. The encoding
is **not** changed on that evidence here, because issue #10 reserves it to the owner; the
evidence is filed as issue #103 and this file specifies the 32-word version meanwhile.

**Note**: side-set takes the *top* bits so that a given `SIDE_WIDTH` leaves the delay in the low
bits whatever `w` is, which is what lets `JMP pin` reuse the field as `{pol, —, i[2:0]}`
(`SEQ-ENC-006`) with the polarity where the side-set's most significant bit would be.

### SEQ-ENC-004 — The delay/side-set field of an opcode that uses it

**Statement**: every opcode except the two conditional branches of `SEQ-ENC-006` reads
`instr[12:8]` as `SEQ-ENC-003` splits it. `JMP` with a condition other than `pin` or `macflag`,
`WAIT`, `IN`, `OUT`, `PUSH`/`PULL`, `MOV`, `IRQ` and `SET` all carry both a delay and a
side-set.

**Acceptance**: for each of those opcodes a program that writes a known side-set value and a
known delay produces both, with the instruction's own effect unchanged; in particular
`pull block side 1` drives the side-set pins at its first tick edge whether or not it blocks
(`SEQ-ENC-005`).

### SEQ-ENC-005 — The side-set is written at the instruction's first tick edge

**Statement**: for an instruction whose predecessor was applied at tick edge `k` with delay `d`,
the side-set write of `SEQ-PIN-004` takes place at tick edge `k + d + 1` — the instruction's
first tick edge — whether or not the instruction is blocked there, and at that edge only. A
blocked instruction does not repeat its side-set write at the later tick edges it spends
blocked. An instruction at `SIDE_WIDTH` = 0 writes no side-set. For an instruction that has no
predecessor at this `PC` — the first after `run` rises, the first after `srst` falls
(`SEQ-RST-007`), and the one at a `PC` the deadline timer loaded (`SEQ-MAC-006`) — "its first tick
edge" is the first tick edge at which it is the presented instruction.

**Acceptance**: `pull block side 1` on an empty TX FIFO drives the side-set pins at its first
tick edge and holds them for the whole stall, changing them at no later edge of it; and the
same instruction on a non-empty FIFO drives them at the same edge relative to its predecessor.

**Note**: this is what `i2c.md` and `spi.md` need and the reason it is a requirement rather than
an implementation detail. `pull block side 1` in `i2c.md` must take SCL low at its own tick even
while the pull stalls, because the slave is entitled to stretch the clock there; and `spi.md`'s
whole argument rests on SCK changing in the same tick as MOSI.

**Note**: a blocked instruction's side-set is written once and not per tick edge, so a side-set
that *changes* a pin during a stall is not writable. Nothing in the five programs wants one, and
a repeated write would be indistinguishable from a held value anyway — the distinction is
observable only through `TOP-LAT-001`'s register enable, which no requirement reads.

### SEQ-ENC-006 — `JMP pin` and `JMP macflag` carry neither a delay nor a side-set

**Statement**: where `instr[15:13]` is `3'd0` and `cond` selects `pin` or `macflag`
(`SEQ-JMP-002`), the field `instr[12:8]` is not a delay and not a side-set. It is read as
`{pol, —, i[2:0]}`: `pol` = `instr[12]`, `i` = `instr[10:8]`, and `instr[11]` is don't-care
(`SEQ-ENC-008`). Such an instruction has a delay of 0, writes no side-set value, and leaves
every pin of the side-set group holding the value it already had, at every `SIDE_WIDTH`.

**Acceptance**: with `SIDE_WIDTH` = 1 and a side-set group covering a driven pin, a
`JMP pin` instruction leaves that pin unchanged across its tick edge and occupies exactly one
tick edge, for all 32 values of `instr[12:8]`; and the branch it takes is the one `pol` and `i`
as read above select, not the one a delay or side-set reading would give.

**Note**: issue #10 asks what an encoding that tries to carry both means, and the answer is that
there is no such encoding — the bits are the index and the polarity, so a delay or a side-set
written there is silently *read as* a polarity and a pin index. `jmp pin SDA [3] side 1` at
`SIDE_WIDTH` = 1 assembles to `instr[12] = 1` and `instr[10:8] = 3'd3`, which the hardware
executes as "branch if input pin 3 reads 1" — a branch whose pin is the delay and whose polarity is
the side-set value, whatever pin and polarity were written, with no delay and no side-set change.
Rejecting it is the assembler's job; there is nothing for the hardware to reject, and inventing an
illegal-instruction trap would add a stall cause `SEQ-EXE-004` does not have.

**Note**: the assembly in this directory writes `pol` as the presence or absence of a `!`.
`jmp pin` and `jmp macflag` are `pol` = 1, a branch taken where the bit reads 1; `jmp !pin` and
`jmp !macflag` are `pol` = 0, a branch taken where it reads 0.

**Note**: this is `GAP-I2C-003`, the third of the four departures from PIO that the study's
`summary.md` lists, and the reason the index is in the instruction rather than in a configured
register: `i2c.md`
has `wait 1, pin SCL` and `jmp pin SDA` live four ticks apart, and a single configured "the JMP
pin" cannot serve both. `SEQ-JMP-004` carries the cost that pays for it.

**Note**: `instr[11]` is don't-care rather than reserved because `SEQ-ENC-007` would otherwise
turn a `JMP pin` with a stray bit into a no-operation, which changes control flow. A don't-care
bit changes nothing, which is the weaker and therefore safer answer for a field a mis-assembled
delay lands in.

### SEQ-ENC-007 — A reserved field value is a no-operation

**Statement**: where a field of the presented instruction, or the `SIDE_WIDTH` configuration
field, holds a value this file marks **reserved**, the instruction is applied as `SEQ-EXE-001`
requires, occupies `d + 1` tick edges, writes its side-set, sets `PC` to `(PC + 1) mod 32`, and
changes no other state. That `PC` update is `SEQ-EXE-002`'s increment and **never a branch
target**: the exception `SEQ-EXE-002` carries for `SEQ-JMP-001` is one of the effects this
requirement suppresses, so a `JMP` reached this way falls through to the next word for every one
of the eight `cond` values (`SEQ-JMP-002`), whether its condition holds or not, and wraps from
word 31 to word 0 like any other instruction. It does not stall, trap, or leave any register,
pin, FIFO, IRQ flag or `maccfg` write in an unspecified state. The stall it does not take is
**its own**: a delay tick of
its predecessor is outstanding at the edges `SEQ-EXE-003` gives that predecessor, `stall[1]` is 1
there, and a reserved-field instruction is applied at the first tick edge after them exactly as
`SEQ-EXE-001` requires. Where the reserved value is `SIDE_WIDTH`'s, `d` is 0 and
no side-set is written, there being no reading of a five-bit field that gives six side-set bits.

Those four effects — applied, `d + 1` tick edges, the side-set, the `PC` update — are the whole
of what such an instruction does, and **where any other requirement in this file would give it a
further effect or a stall, this requirement overrides that one**. A *further* effect is anything
beyond those four, and the requirements that would give one divide into two classes, by two
routes: a reserved *instruction* field, and a reserved `SIDE_WIDTH`, which makes **every**
presented instruction a reserved-field instruction while that value is selected.

**The instruction's own decoded semantics do not happen**, which is what *no-operation* means.
Every requirement that states what a decoded opcode does to state is overridden, and on the
`SIDE_WIDTH` route every one of them is reached: there every instruction field is legal, so each
opcode's semantics requirement applies on its own terms and has to be overridden on its own
terms. Those are `SEQ-JMP-001`'s branch target and `SEQ-JMP-003`'s `X` decrement, `SEQ-IN-001`'s
shift into `ISR` and `SEQ-OUT-001`'s out of `OSR` with the zeros `SEQ-OUT-002` names, the
destination writes of `SEQ-OUT-003`, `SEQ-SET-001` and `SEQ-MOV-003` (`SEQ-OUT-003`'s `maccfg`
write included, so `maccfg_we` is 0 at the edge), the chain bits of `SEQ-MAC-002` and `SEQ-MAC-003`
(so `chn_out` and `chn_in` are 0 at the edge), `SEQ-IRQ-002`'s flag write, the push of
`SEQ-FIO-002` and the load of `SEQ-FIO-003`, and the shift-counter updates `SEQ-REG-003` and
`SEQ-REG-004` give an `OUT` or an `IN`. The branch target is the only one of them that lands on
`PC` rather than on "other state", which is why the paragraph above settles it in the `PC` clause
and does not leave it to this one.

**An effect or a stall fired by the configuration, the FIFO levels or an IRQ flag at the
instruction's edge**, rather than by its decoded semantics, is the second class. **Seven**
requirements give one, and the two routes reach them differently. Four
are reached by either route: no autopull happens at its edge (`SEQ-REG-005`), no autopush happens
at its edge (`SEQ-REG-006`), it is not blocked by `SEQ-OUT-004`, whatever `AUTOPULL`, `AUTOPUSH`,
`osc`, `isc`, `tx_empty` and `rx_full` hold, and a `WAIT` is not blocked by `SEQ-WAI-002`. By the
instruction-field route those are reached by an `OUT` whose `dst` is `3'd6`, an `IN` whose `src` is
`3'd4` and a `WAIT` whose `src` is `2'd3`; by the `SIDE_WIDTH` route they are reached over
instructions whose every field is legal, so that at `SIDE_WIDTH` = `3'd6` an `OUT` with a legal
`dst` escapes `SEQ-OUT-004` and takes no autopull, an `IN` with a legal `src` takes no autopush,
and a `WAIT` with any `src` is unblocked. The last three are reached by the
`SIDE_WIDTH` route alone, no field of `PUSH`, `PULL` or `IRQ` being itself reserved: a `PUSH` is
not blocked by `SEQ-FIO-002`, a `PULL` not by `SEQ-FIO-003` and an `IRQ … wait` not by
`SEQ-IRQ-003`; each is
applied at its first tick edge and does nothing but update `PC`. In all seven cases `tx_pop`
and `rx_push` are 0 at its edge. `SEQ-FIO-002`, `SEQ-FIO-003` and `SEQ-IRQ-003` state a clause of
each class and are counted in this one only: the push of the first, the load of the second and the
flag write of the third are decoded semantics and the paragraph above overrides them, and it is
their block that the count of seven counts.

The test is on the **field**: an instruction one of whose fields holds a reserved value is a
no-operation whatever its other fields hold, so a `MOV` to `osr` with a reserved `op` or `src`
neither loads
`OSR` nor autopulls, and an `OUT` with a reserved `dst` neither shifts nor pops nor blocks.

The reserved values are exactly these:

| Field | Reserved values | Named by |
|-------|-----------------|----------|
| `WAIT` `src` | `2'd3` | `SEQ-WAI-001` |
| `IN` `src` | `3'd4` … `3'd7` | `SEQ-IN-002` |
| `OUT`/`SET` `dst` | `3'd6`, `3'd7` | `SEQ-OUT-003` |
| `MOV` `dst` | `3'd6`, `3'd7` | `SEQ-MOV-003` |
| `MOV` `src` | `3'd7` | `SEQ-MOV-002` |
| `MOV` `op` | `2'd3` | `SEQ-MOV-004` |
| `SIDE_WIDTH` | `3'd6`, `3'd7` | `SEQ-ENC-008` |

**Acceptance**: for every reserved value in the table, the instruction changes `PC` and nothing
else that this file names, and `stall` is 0 at the edge it is applied; the reference model of
`SEQ-EXE-006` agrees. A design that stalls, traps or writes a register on any of them fails. An
`OUT pins, 1` and an `IN pins, 1` at `SIDE_WIDTH` = `3'd6` leave `chn_out` and `chn_in` at 0.
Each of the seven overrides is reached as well: an `OUT` with `dst` = `3'd6` at `AUTOPULL` = 1,
`osc` ≥ `PULL_THRESH` and `tx_empty` = 1 is applied at its first tick edge with `stall` = 0 and
`tx_pop` = 0; a `MOV osr, …` with `op` = `2'd3` under the same conditions leaves `OSR`, `osc`
and `tx_pop` alone; an instruction with any reserved *instruction* field at `AUTOPUSH` = 1,
`isc` ≥ `PUSH_THRESH` and `rx_full` = 1 is applied with `stall` = 0 and `rx_push` = 0; a `WAIT`
with `src` = `2'd3` is applied at its first tick edge with `stall` = 0 for every `pol` and every
`idx`, and whatever the pin, IRQ flag and MAC flag those fields would name under a legal `src`
hold, at every `SIDE_WIDTH` from 0 to 5; and at
`SIDE_WIDTH` = `3'd6` a `WAIT` whose condition is false, a `PUSH` at `rx_full` = 1, a `PULL` at
`tx_empty` = 1 and an `irq set i wait` are each applied at their first tick edge with `stall` = 0,
`PC` advanced and no other state changed. The four overrides reachable by either route are reached
by the `SIDE_WIDTH` route as well, over instructions whose every field is legal: at
`SIDE_WIDTH` = `3'd6`, an `OUT` with `dst` = `3'd0` (`pins`) at `AUTOPULL` = 1,
`osc` ≥ `PULL_THRESH` and `tx_empty` = 1 is applied at its first tick edge with `stall` = 0 and
`tx_pop` = 0, leaving `OSR` and `osc` alone, and an `IN` with `src` = `3'd0` (`pins`) at
`AUTOPUSH` = 1, `isc` ≥ `PUSH_THRESH` and `rx_full` = 1 is applied with `stall` = 0 and
`rx_push` = 0, leaving `ISR` and `isc` alone. The suppressed branch target is reached too: at
`SIDE_WIDTH` = `3'd6`, a `JMP cond, addr` at `addr` = 0 placed at `PC` = 1 advances to `pc` = 2
for each of the eight `cond` values with the named state driven to both sides of the predicate
(`SEQ-JMP-002`) — sixteen cases — and a `JMP x--` so placed leaves `X` unchanged as well; the
same `JMP always, 0` at `PC` = 31 advances to `pc` = 0, and `SEQ-JMP-003`'s own Acceptance
program run at `SIDE_WIDTH` = `3'd6` falls straight through its `JMP x--` on the first iteration
rather than closing its loop eight times.

**Note**: a reserved `SIDE_WIDTH` is the one reserved value that reaches every opcode, so while
it is selected no instruction blocks and none does anything but advance `PC`: a program runs
straight through its `WAIT`s and straight past its `JMP`s, one word per tick edge, wrapping from
word 31 to word 0. That is the no-operation rule applied consistently rather than a separate
decision, and it is the answer this
file can give without the illegal-configuration trap the Note on `SEQ-ENC-006` rules out. A host
that writes `3'd6` has mis-programmed the sequencer; `SEQ-ENC-008` marks the value reserved so
that what happens next is still a function of the program and the configuration, which is what
`SEQ-EXE-006` requires of every configuration, legal or not.

**Note**: the branch is suppressed rather than kept, and the alternative is recorded because both
readings were available in this requirement's earlier wording. Kept, a reserved `SIDE_WIDTH` would
leave a program's control flow intact with only its data effects gone, which is the worse of the
two: a counted loop closed by `JMP x--` would branch for ever on an `X` the same configuration
stops decrementing, so the one state a program has to leave a loop is the one state this
requirement takes away. And `SEQ-ENC-006`'s Note would lose the ground it stands on, since making
`instr[11]` reserved would then change no control flow and the weaker answer that Note chooses
would have no cost to weigh against. Suppressed, "changes no other state" is literally true and
`SEQ-ENC-006`'s Note is already right as it stands; the whole of what a reserved field does to a
sequencer is one sentence a verifier can hold ("`PC` + 1, side-set, nothing else"), and a host
that recovers by writing a legal `SIDE_WIDTH` finds `PC` at a word it can compute from the number
of tick edges the mis-programming lasted. What it costs is that a program loses its loops as well
as its data at `SIDE_WIDTH` = `3'd6` — `SEQ-JMP-003`'s Acceptance program walks its two words once
and then walks the other 30 — which the Acceptance above names so that no reader meets it as a
surprise.

**Note**: defined rather than undefined because `SEQ-EXE-006` is the block's point. "Undefined"
would mean a program whose waveform is not computable from its source as soon as a single
mis-assembled bit reaches instruction memory, and instruction memory has no defined reset
contents (`PMM-RST-001`).

**Note**: a no-operation and not a trap because a trap is a stall, and `SEQ-EXE-004` enumerates
the stalls. The deadline timer's trap (`SEQ-MAC-006`) is a `PC` load and not a stall, and no
instruction causes it.

**Note**: the override paragraph is what makes "changes no other state" true rather than merely
intended, and it is stated here rather than as a carve-out in each requirement it reaches because
one place is one place to read. Three of the seven carry one anyway — `SEQ-REG-005`,
`SEQ-REG-006` and `SEQ-OUT-004` — and each of those three is a test on an *instruction* field, so
none of them reaches the `SIDE_WIDTH` route: at `SIDE_WIDTH` = `3'd6` with `dst` = `3'd0`,
`SEQ-OUT-004`'s own carve-out does not exempt the `OUT` that the Acceptance above requires applied
with `stall` = 0. It is this paragraph that exempts it, on both routes and for all seven, and a
carve-out narrower than the rule it quotes never decides a case the rule does not.
Without the rule those seven disagree with this requirement for words that
are perfectly reachable: an `OUT` with `dst` = `3'd6` satisfies both this requirement (applied,
`PC` + 1, no stall) and `SEQ-OUT-004` (not applied, `PC` holds, `stall[3]` = 1) whenever
autopull is due and the TX FIFO is dry, and the two give opposite values for `pc`, `stall` and
`tx_pop` — and `SEQ-ENC-001` has the reference model decode all 65 536 words against the RTL,
so a word on which two requirements disagree is a check that cannot pass. A reserved field is a
mis-assembled instruction reaching a sequencer, and a mis-assembled instruction must not be able
to consume a FIFO word or to hang a program.

**Note**: the test is on the field and never on the behaviour, which is the other half of the
same closure. "Unless the instruction is itself a load of `OSR`" and "unless `dst` is `osr`"
pick out different sets of words — a `MOV osr, …` with a reserved `op` is the second and, by the
paragraph above, not the first — and a reader who had both would get two answers for `tx_pop`.
`SEQ-REG-005`'s carve-out is therefore written as a field test too.

### SEQ-ENC-008 — Don't-care bits

**Statement**: these bits of the presented instruction and of the configuration are don't-care:
both of their values decode identically and neither is reserved. No requirement in this file
reads them.

| Position | Condition | Why |
|----------|-----------|-----|
| `instr[4:0]` | opcode `3'd4` (`PUSH`/`PULL`) | The operand needs three bits. |
| `instr[2:0]` | opcode `3'd6` (`IRQ`) | The operand needs five bits. |
| `instr[11]` | opcode `3'd0`, `cond` = `pin` or `macflag` | `SEQ-ENC-006`: the field holds `{pol, —, i[2:0]}` in five bits. |
| `idx[4]` | `WAIT`, `src` = `pin` | The input pin space has 16 entries. |
| `idx[4:3]` | `WAIT`, `src` = `irq` or `macflag` | There are 8 flags of each kind. |
| `SIDE_WIDTH[2:0]` = `3'd6`, `3'd7` | — | **Not** don't-care: reserved, and `SEQ-ENC-007` makes every instruction a no-operation while one is selected. |

**Acceptance**: for each row but the last, the two values of the named bit produce identical
traces of `pin_out`, `pin_oe`, `pc`, `stall`, `tx_pop`, `rx_push`, `rx_data`, `irq_flags` and
`maccfg_we`; for the last, every instruction behaves as `SEQ-ENC-007` requires while
`SIDE_WIDTH` holds 6 or 7.

**Note**: `SIDE_WIDTH` is the one reserved *configuration* value rather than instruction field,
and its effect is file-wide rather than per instruction, which is why it is called out in both
tables. Six side-set bits do not exist in a five-bit field, so there is no reading of it that
splits the field at all.

### SEQ-REG-001 — `PC`

**Statement**: each sequencer has a 5-bit program counter `PC`, driven to `PMM-*` on `pc`. It
addresses the sequencer's own 32 instruction words and no other sequencer's. It is written only
by `SEQ-EXE-002`, by `SEQ-JMP-001`, by reset (`SEQ-RST-001`, `SEQ-RST-007`) and by the deadline
timer's trap (`SEQ-MAC-006`); no instruction in this file reads it as data and none
computes a target from it.

**Acceptance**: `pc` is 5 bits wide in the generated Verilog, each sequencer's `pc` addresses
its own instruction memory, and no `SEQ-*` instruction writes `PC` with a value that is not the
increment of `SEQ-EXE-002` or the `addr` field of `SEQ-JMP-001`.

### SEQ-REG-002 — `X` and `Y`

**Statement**: each sequencer has two 32-bit scratch registers `X` and `Y`. They are written by
`SET` (`SEQ-SET-001`), by `OUT` (`SEQ-OUT-003`), by `MOV` (`SEQ-MOV-003`), by the post-decrement
of `JMP x--` (`SEQ-JMP-003`) and by reset (`SEQ-RST-002`, `SEQ-RST-007`), and by nothing else. They are read by
`IN` (`SEQ-IN-002`), by `MOV` (`SEQ-MOV-002`) and by the four `JMP` conditions that name them
(`SEQ-JMP-002`). There is no third scratch register, no stack and no data memory.

**Acceptance**: `X` and `Y` are 32 bits wide in the generated Verilog, and a cocotb test writes
each by every route above and reads it back by every route above with no truncation; the
reference model of `SEQ-EXE-006` agrees on both at every edge.

**Note**: two is what all five workloads need. `usb_ls.md` wanted a third only in the
software-only variant the MAC units replace.

### SEQ-REG-003 — `OSR` and its shift counter

**Statement**: each sequencer has a 32-bit output shift register `OSR` and a 6-bit output shift
counter `osc` holding 0 to 32. `osc` counts the bits shifted out of `OSR` since it was last
loaded: a load (`SEQ-FIO-003`, `SEQ-REG-005`, `SEQ-MOV-003`) sets it to 0, and an `OUT …, n`
sets it to `min(osc + n, 32)`. `OSR` shifts in the direction `OSR_DIR` selects, zeros entering
the vacated bits.

**Acceptance**: after a `PULL` and a sequence of `OUT null, n` instructions, `osc` is the
saturating sum of the `n` values and `OSR` holds the un-shifted remainder with zeros in the
shifted-out positions, at both `OSR_DIR` values; `osc` never exceeds 32.

**Note**: zeros entering is what makes `OUT` past the end of the data well defined rather than a
stall: with autopull off, an `OUT pins, 1` beyond the 32nd bit drives 0. `swd.md`'s line-reset
sequence wants all-ones instead and gets them from the inverse — `MOV osr, ~osr` on a
shifted-out `OSR`, or `MOV osr, ~null` — rather than from a host that pushes eight identical
words.

### SEQ-REG-004 — `ISR` and its shift counter

**Statement**: each sequencer has a 32-bit input shift register `ISR` and a 6-bit input shift
counter `isc` holding 0 to 32. `isc` counts the bits shifted into `ISR` since it was last
emptied: a `PUSH` that is not suppressed by `iffull` (`SEQ-FIO-002`, `SEQ-FIO-004`), an autopush
(`SEQ-REG-006`) and a `MOV isr, …` (`SEQ-MOV-003`) set it to 0, and an `IN …, n` sets it to
`min(isc + n, 32)`. `ISR` shifts in the direction `ISR_DIR` selects, bit for bit as
`SEQ-IN-001` states.

**Acceptance**: after a sequence of `IN null, n` and a `PUSH`, `rx_data` holds the shifted
value at both `ISR_DIR` values and `isc` is 0 again; `isc` never exceeds 32.

### SEQ-REG-005 — Autopull

**Statement**: at a tick edge at which the sequencer applies an instruction, and **before** that
instruction's own effect, a sequencer with `AUTOPULL` = 1 whose `osc` is at or above
`PULL_THRESH` and whose `tx_empty` is 0 loads `OSR` from `tx_data`, sets `osc` to 0 and asserts
`tx_pop` — unless the applied instruction is a `PULL` (`SEQ-FIO-003`) or a `MOV` whose `dst` is
`osr` (`SEQ-MOV-003`), in which case no autopull happens at that edge, and unless the applied
instruction has a reserved field, in which case `SEQ-ENC-007` has already made it a
no-operation. Both carve-outs are tests on the instruction's fields and on nothing else: which
words they exempt is decided by `instr` alone, never by what the instruction turns out to do.
No autopull happens at an edge at which no instruction is applied, and at
most one happens at any edge, so `tx_pop` is asserted at most once per edge. With `AUTOPULL` = 0
no autopull occurs at all. Autopull is the only automatic write to `OSR`.

**Acceptance**: with `AUTOPULL` = 1 and `PULL_THRESH` = 8, a loop of `OUT pins, 1` consumes one
TX FIFO word per eight iterations with `tx_pop` high at exactly one edge per word, and the ninth
`OUT` drives the first bit of the next word; with `AUTOPULL` = 0 and the same program the ninth
`OUT` drives 0 (`SEQ-REG-003`). `tx_pop` is never high at two edges for one word and never high
at an edge at which no instruction is applied; a `PULL` and a `MOV osr, …` pop at most the one
word the instruction itself asks for.

**Note**: before the instruction and not after it, which is what keeps one word to one `tx_pop`.
After the instruction, the ninth `OUT` of a byte — the one that finds `osc` at the threshold
because the eighth could not refill, the TX FIFO having been empty — would have to load a word
*and* then shift `n` bits, taking `osc` back to the threshold and owing a second load at the same
edge. One `tx_pop` wire cannot carry two pops, and a second word popped at one edge is a word
lost. Refilling first makes the ninth `OUT` drive the new word's first bit with one pop, which is
also the continuous bit stream `usb_ls.md`'s transmit loop needs.

**Note**: the carve-out for `PULL` and `MOV`-to-`osr` is the other half of the same arithmetic:
without it, a `PULL` would pop a word into `OSR` and then pop another, and `mov osr, ~crc` would
pop a word and immediately discard it. The *reason* is that those are the instructions that load
`OSR` themselves — but the carve-out is written as the two `instr` patterns rather than as "an
instruction that loads `OSR`", because the two readings differ on a `MOV` to `osr` with a
reserved `op` or `src` and would then owe two answers for `tx_pop` (`SEQ-ENC-007`).

**Note**: refilling before the instruction is what makes `usb_ls.md`'s `jmp !osre, tx_data` loop
work. At the branch's own edge the refill, if due and possible, has already happened, so `osre`
is false and the loop continues (`SEQ-REG-007`); it goes true, and the loop exits, exactly when
the TX FIFO is empty (`SEQ-JMP-002`).

**Note**: autopull is evaluated before the instruction and autopush after it (`SEQ-REG-006`), and
the asymmetry is the direction of travel rather than an inconsistency: an output register has to
be full before the instruction that reads it, and an input register has to be emptied after the
instruction that fills it. Each ordering is also the one that keeps its FIFO handshake to one
transfer per edge.

**Note**: a threshold is required and not an optimisation. USB packets are longer than one FIFO
word and the inner loop has no room for an explicit `PULL` (issue #10).

### SEQ-REG-006 — Autopush

**Statement**: autopush is **due** for the presented instruction at a tick edge at which
`AUTOPUSH` = 1 and the value that instruction's own effect would leave in `isc` is at or above
`PUSH_THRESH`. That value is `min(isc + n, 32)` for an `IN …, n`; 0 for a `MOV` whose `dst` is
`isr` and for a `PUSH` that `SEQ-FIO-004` does not suppress; and `isc` as it stands for every other
instruction. So autopush can be due for an instruction that shifts nothing into `ISR`, where a
configuration write has lowered `PUSH_THRESH` or set `AUTOPUSH` with `isc` already that high.

- **`rx_full` = 0**: at the tick edge at which an instruction for which autopush is due is applied,
  the sequencer drives `rx_data` from `ISR` as that instruction's own effect leaves it, asserts
  `rx_push`, and sets `ISR` and `isc` to 0.
- **`rx_full` = 1**: the presented instruction for which autopush is due is **blocked** at that tick
  edge, **whatever its opcode** and whether or not it changes `isc`. It is not applied at all, and
  its stall cause is `stall[3]` unless an earlier row of `SEQ-EXE-004`'s table holds.

Both the due test and `rx_full` are read afresh at every tick edge. The block adds to every other
block in this file: where another requirement says that an instruction is applied at some tick edge,
or that it does not block (`SEQ-WAI-001`, `SEQ-WAI-002`, `SEQ-OUT-004`, `SEQ-FIO-003`,
`SEQ-FIO-004`, `SEQ-IRQ-003`), that instruction is still not applied at a tick edge at which this
requirement blocks it. The one exception is an instruction with a reserved field: neither the push
nor the block reaches it at any `AUTOPUSH`, that instruction being a no-operation already
(`SEQ-ENC-007`). With `AUTOPUSH` = 0 no autopush is due.

**Acceptance**: with `AUTOPUSH` = 1 and `PUSH_THRESH` = 8, a loop of `IN pins, 1` pushes one
word per eight iterations with `rx_push` at the eighth; with the RX FIFO full the eighth `IN` is
not applied, `pc` holds, `stall[3]` is 1, and the same `IN` is applied and pushes at the first
tick edge after `rx_full` falls, having shifted its bit exactly once.

With `isc` = 8 reached at `AUTOPUSH` = 0, `AUTOPUSH` = 1 and `PUSH_THRESH` = 8 then written, and
`rx_full` = 1, each of these is presented in turn from that same state:

- a `SET x, 1` at `X` = 0, a `WAIT` whose condition is true and a `pull ifempty block` with `osc` below
  `PULL_THRESH` each hold `pc` with `stall[3]` = 1, `rx_push` = 0 and `X`, `ISR` and `isc`
  unchanged; at the first tick edge at which `rx_full` is 0 each is applied, with `rx_push` = 1 at
  that edge and `rx_data` = the `ISR` held over the stall, and `ISR` and `isc` are 0 after it;
- a `WAIT` whose condition is false holds `pc` with `stall[2]` = 1 and `stall[3]` = 0;
- a `MOV isr, null` is applied at its first tick edge with `rx_push` = 0, and a `push noblock` at
  its first tick edge with the one `rx_push` that is its own (`SEQ-FIO-002`).

**Note**: "not applied at all" rather than "applied, then the push blocks" is the whole of what
makes a blocked autopush safe. An `IN` that shifted its bit and then waited would shift it twice
if the stall were resolved by re-presenting the instruction, and `SEQ-EXE-001` allows an
instruction to be applied at exactly one tick edge.

**Note**: the block is on the presented instruction and not only on an `IN`, because the push is:
an applied instruction for which autopush is due always pushes. Letting a `SET` through on a full
RX FIFO would apply it without the push it owes. A program whose `AUTOPUSH` and `PUSH_THRESH` are
written once, while `isc` is 0, never meets the case: the `IN` that takes `isc` to the threshold
also empties it.

**Note**: backpressure stalls and never drops, which is `FIF-*`'s decision (issue #12) read from
this side.

### SEQ-REG-007 — `osre`

**Statement**: `osre`, the predicate the `JMP !osre` condition tests (`SEQ-JMP-002`), is true at
a tick edge when `osc` is at or above `PULL_THRESH` at that edge. Because an autopull due at an
applied instruction's edge happens before that instruction (`SEQ-REG-005`), the `osc` this
predicate reads is the one the refill left. `osre` is a predicate over `osc` and `PULL_THRESH`
and is not state of its own.

**Acceptance**: `JMP !osre` branches at exactly the edges at which `osc < PULL_THRESH`, with and
without `AUTOPULL`; at a `JMP !osre` whose edge carries an autopull, it branches, because the
refill has already set `osc` to 0.

### SEQ-JMP-001 — `JMP cond, addr`

**Statement**: opcode `3'd0`. `cond` = `instr[7:5]` selects a condition (`SEQ-JMP-002`) and
`addr` = `instr[4:0]` is the target. At the tick edge at which the instruction is applied, `PC`
becomes `addr` where the condition is true and `(PC + 1) mod 32` where it is false. `addr` is an
absolute word address in this sequencer's own instruction memory; there is no relative, indirect
or computed branch, and no call and no return.

**Acceptance**: for each of the eight conditions, a program in which the condition is true
branches to `addr` at the tick edge the instruction is applied and one in which it is false
advances to `PC + 1` at that same edge, with `addr` = 0 and `addr` = 31 both reached.

**Note**: `cond[2:0]` plus `addr[4:0]` is the whole operand field, which is why 32 words is a
ceiling and not a parameter (`Parameters and named constants`).

### SEQ-JMP-002 — The eight `JMP` conditions

**Statement**: `cond` = `instr[7:5]` selects the predicate the branch tests:

| `cond` | Mnemonic | Branch is taken when | First asked for by |
|--------|----------|----------------------|---------------------|
| `3'd0` | `always` | always | B0 |
| `3'd1` | `!x` | `X` = 0 | — |
| `3'd2` | `x--` | `X` ≠ 0, read before the post-decrement of `SEQ-JMP-003` | `GAP-UART-002` |
| `3'd3` | `!y` | `Y` = 0 | `usb_ls.md` |
| `3'd4` | `x!=y` | `X` ≠ `Y` | `GAP-SWD-002`, `GAP-USB-007` |
| `3'd5` | `!osre` | `osre` is false (`SEQ-REG-007`) | `spi.md`, `usb_ls.md` |
| `3'd6` | `pin` | Input pin `i` reads `pol` (`SEQ-JMP-004`) | `GAP-UART-004`, `GAP-I2C-003` |
| `3'd7` | `macflag` | MAC flag `i`, as that sequencer reads it, is `pol` (`SEQ-JMP-005`) | `GAP-SWD-003`, `GAP-USB-004` |

Every predicate is evaluated at the tick edge at which the instruction is applied, from the
values of `X`, `Y`, `osc`, the input pins and the MAC flags at that edge — `osre` as
`SEQ-REG-007` defines it, which is after any autopull due at that same edge. No condition reads
`ISR`, `OSR`, a FIFO level or another sequencer's state.

**Acceptance**: for each row, a directed test drives the named state to both sides of the
predicate and observes the branch taken and not taken; the reference model of `SEQ-EXE-006`
agrees on all eight at every edge.

**Note**: `!x` fills the eighth encoding for symmetry with `!y`. No program in the study needs
it and it costs nothing, the register comparison being there for `!y` already. `y--` did not make
the cut: `Y` is only ever a compare operand, a zero test and a holding register.

### SEQ-JMP-003 — `JMP x--` post-decrements `X` whether or not it branches

**Statement**: at the tick edge at which a `JMP x--` is applied, `X` becomes `(X - 1) mod 2³²`.
The decrement happens whether or not the branch is taken, and the branch condition reads `X`
before it. A `JMP x--` applied with `X` = 0 therefore does not branch and leaves `X` =
`32'hFFFFFFFF`.

**Acceptance**: `SET x, 7` followed by a one-instruction loop closed by `JMP x--` executes the
loop body exactly eight times and leaves `X` = `32'hFFFFFFFF`; the eighth iteration occupies the
same number of tick edges as the first.

**Note**: eight iterations from `SET x, 7` is what every counted loop in `spec/workloads/`
assumes, and the wrap is what makes the fall-through iteration cost the same as a taken one —
"the eighth iteration costs the same 8 because the not-taken `jmp x--` still occupies its tick"
(`uart.md`). A conditional decrement would make the loop's last iteration a different length,
which `SEQ-EXE-006` forbids.

### SEQ-JMP-004 — `JMP pin i` reads an absolute input pin index, 0 to 7

**Statement**: with `cond` = `3'd6` the branch is taken where input pin `i` = `instr[10:8]`
reads `pol` = `instr[12]` (`SEQ-ENC-006`). `i` is an **absolute** index into the input pin space
and is not rotated by `IN_BASE`, not masked by `IN_WIDTH` and not relative to any group. Because
`i` is three bits, `JMP pin` reaches input pin indices 0 to 7 — the eight `uio` pins — and no
other pin.

**Acceptance**: with `IN_BASE` and `IN_WIDTH` set to every value, `JMP pin i` branches on the
value of `uio_in[i]` after that pin's synchroniser and input invert (`SEQ-PIN-009`) and on
nothing else; `ui_in[7:3]` cannot be reached by any value of `i`.

**Note**: absolute, not group-relative, is `GAP-I2C-003`: the point of the index being in the
instruction is that `WAIT` on one pin and `JMP` on another are live at the same instant, and a
group-relative index would reintroduce the configured register that cannot serve both.

**Note**: the eight-pin reach is the cost of the three-bit field issue #10 fixes, and it is
stated rather than worked around. A protocol whose branch pin is one of `ui_in[7:3]` uses
`WAIT pol, pin idx`, whose `idx` is a five-bit field — four of its bits live, `idx[4]` being
don't-care for `src` = `pin` (`SEQ-ENC-008`) — and reaches all sixteen entries of the input pin
space (`SEQ-WAI-001`), or
puts that signal on a `uio` pin. `uart.md`'s RX stop-bit check is the case in point: it is
written `jmp pin RX`, so `RX` must be a `uio` pin, which the pin budget allows
(`TOP-PIN-004`'s Note: eight is not the binding resource for any protocol Golem targets).

### SEQ-JMP-005 — `JMP macflag i`

**Statement**: *MAC flag `i`* as sequencer `s` reads it is `mac_flags[i]` for `i` from 0 to 6, and
sequencer `s`'s own `claim_ref` for `i` = 7. With `cond` = `3'd7` the branch is taken where MAC flag
`i` = `pol`, with `i` = `instr[10:8]` and `pol` = `instr[12]` (`SEQ-ENC-006`). The flags are
read-only to every sequencer. Flags 0 to 6 are the same for all `N` of them; flag 7 is each one's
own, and no sequencer reads `mac_flags[7]`. Which flag carries which condition is `MAC-FLG-001`'s;
this file fixes only that there are eight, that they are indexed 0 to 7, and that both polarities
branch.

**Acceptance**: with `mac_flags` and every `claim_ref` driven directly, `JMP macflag i` branches at
both polarities, in every sequencer, on `mac_flags[i]` for each `i` from 0 to 6 and on that
sequencer's own `claim_ref` for `i` = 7, and reads no other bit: at `i` = 7 neither `mac_flags[7]`
nor another sequencer's `claim_ref` moves the branch.

**Note**: flag 7 is private because the question it answers is. A program that claims a shared unit
asks whether *its* claim was refused, and a bit that also shows other sequencers' refusals cannot
tell it (`MAC-CLM-003`'s Note).

**Note**: both polarities are needed and cost a bit of the field each way. `usb_ls.md`'s receive
loop is `in pins, 1 [6]` then `jmp !macflag EOP, rx_bit`, in a loop with no spare tick for a
second branch to invert the sense.

### SEQ-WAI-001 — `WAIT pol, src, idx`

**Statement**: opcode `3'd1`. `pol` = `instr[7]`, `src` = `instr[6:5]` and `idx` = `instr[4:0]`
select the bit the instruction waits on:

| `src` | Source | Bit selected |
|-------|--------|--------------|
| `2'd0` | `pin` | Input pin `idx[3:0]` of the input pin space, absolute, after its synchroniser and input invert. |
| `2'd1` | `irq` | `irq_flags[idx[2:0]]`. |
| `2'd2` | `macflag` | MAC flag `idx[2:0]` as that sequencer reads it (`SEQ-JMP-005`): `mac_flags[idx[2:0]]` for 0 to 6, its own `claim_ref` for 7. |
| `2'd3` | reserved | — (`SEQ-ENC-007`). |

**Acceptance**: for each of the three live sources and both polarities, the instruction is
applied at the first tick edge at which the selected bit equals `pol` and at no earlier one; a
`WAIT` whose bit already equals `pol` at its first tick edge is applied there and occupies
`d + 1` tick edges like any other instruction. A `WAIT …, macflag 7` follows that sequencer's own
`claim_ref` and neither `mac_flags[7]` nor another sequencer's `claim_ref`.

**Note**: `WAIT`'s index is five bits where `JMP pin`'s is three, because `WAIT` uses the
operand field and `JMP pin` borrows the delay/side-set field (`SEQ-ENC-006`). So `WAIT` reaches
all sixteen entries of the input pin space and `JMP pin` the first eight.

**Note**: `WAIT …, pin 13`, `14` and `15` name the three entries of the input pin space that are
**no pin**, and read a bit that is always 0 (`SEQ-PIN-001`), so the polarity decides between
"applied at the first tick edge" and "blocked for ever". Both are well defined and neither is a
trap.

### SEQ-WAI-002 — A `WAIT` blocks until its condition holds

**Statement**: a `WAIT` whose selected bit does not equal `pol` is blocked: it is not applied,
`PC` holds, `stall[2]` is 1 (`SEQ-EXE-004`), and no state effect of the instruction takes place
other than the side-set write its first tick edge already made (`SEQ-ENC-005`). The condition is
re-evaluated at every tick edge. The instruction is applied at the first tick edge at which the
bit equals `pol`, and its delay runs from there (`SEQ-EXE-003`).

**Acceptance**: a `wait 1, pin SCL [1]` held false for an arbitrary number of tick edges and
then released is applied at the first tick edge after the release and delays by one tick edge
after that, whatever the stall's length; `pc` is unchanged throughout the stall and changes once
at the release.

**Note**: the delay runs after the wait and not during it, which is what lets a program place a
fixed number of ticks after an event of unknown time. `i2c.md`'s `wait 1, pin SCL [1]` spends
its two ticks on the rise time *after* the slave releases SCL, however long the stretch was —
and "every later delay is relative to the `WAIT`, not to an absolute tick count" is the whole
reason clock stretching costs the program nothing.

**Note**: the condition is evaluated at tick edges, so the detected event is up to one tick late
on top of `L_in`. `uart.md` sizes its RX against exactly that: "`WAIT` resolves on a tick
boundary, so the detected edge is up to one tick (1/8 bit) late", which is why the tick must be a
fraction of a bit rather than a whole one.

**Note**: "at every tick edge" is tick edges and not clock edges even while the stuffer is
stalling `tick_en`, so a `WAIT` released during a stuffer stall waits out the stall. That is
`SEQ-EXE-004`'s last paragraph; the reasoning is there and is not repeated here.

**Note**: an unbounded `WAIT` is the only instruction in the five workloads whose duration has no
upper bound, and breaking one out is the deadline timer's job (`GAP-I2C-004`, `MAC-TMR-001`,
`SEQ-MAC-006`), not this instruction's. Nothing here times out.

### SEQ-IN-001 — `IN src, n`

**Statement**: opcode `3'd2`. `src` = `instr[7:5]` selects the source (`SEQ-IN-002`) and `n` =
`instr[4:0]` is the bit count, encoded 1 to 32 with `5'd0` meaning 32. At the tick edge at which
the instruction is applied, the low `n` bits of the 32-bit source value `S` form the field
`F` = `S[n-1:0]`, and `ISR` takes `F` in the direction `ISR_DIR` selects:

- with `ISR_DIR` = 0 (right), `ISR` becomes `(ISR >> n) | (F << (32 - n))`;
- with `ISR_DIR` = 1 (left), `ISR` becomes `(ISR << n) | F`;

both shifts being over 32 bits, with the bits pushed off the end of `ISR` discarded. `isc`
becomes `min(isc + n, 32)` (`SEQ-REG-004`), followed by any autopush due (`SEQ-REG-006`). For an
`IN pins, 1` and for no other `IN`, `F` is `chn_in_bit` and not `S[0]` (`SEQ-MAC-003`).

**Acceptance**: for every `n` from 1 to 32 and both `ISR_DIR` values, an `IN y, n` applied with a
known `ISR` and a known `Y` leaves `ISR` holding exactly the value the expression above for that
`ISR_DIR` gives — at every `n` above 1 with a `Y` whose low `n` bits differ from their own
reversal, so that a field entering `ISR` end-for-end fails the check; sixteen `in pins, 1`
instructions against a pin whose value changes every tick leave `ISR` holding those sixteen
values, in the order the ticks sampled them and at the end `ISR_DIR` puts them.

**Note**: `F` keeps its own bit order whichever direction the shift took, which is what the two
expressions say bit by bit: source bit `k`, for `k` from 0 to `n-1`, lands at `ISR` bit
`32 - n + k` for `ISR_DIR` = 0 and at `ISR` bit `k` for `ISR_DIR` = 1. The field therefore enters
as a unit: an `IN src, n` is **not** `n` single-bit shifts fed from one end of `F`, which would
put source bit `n-1` at `ISR` bit 0 for `ISR_DIR` = 1. The two readings disagree for every `n`
above 1 and none of the five workload programs chooses between them — each uses `IN …, 1`, where
they coincide — so the expressions above are the whole of the answer. They are the mirror of
`SEQ-OUT-001`'s "`V` is `n` bits wide and right-aligned whichever direction the shift took": the
direction moves the register, never the bits of the field relative to one another. A program that
wants the other order asks for it, with `MOV`'s bit-reverse (`SEQ-MOV-004`), which is this file's
one reversal and is visible in the listing.

**Note**: shifting into `ISR` in the direction `ISR_DIR` selects means, for `ISR_DIR` = 0
(right), that the `n` bits enter at the top and the previous contents move down, and for
`ISR_DIR` = 1 (left) that they enter at the bottom. This is where `swd.md`'s reversed ACK comes
from, and the reason `MOV` has a bit-reverse operation (`SEQ-MOV-004`).

### SEQ-IN-002 — `IN` sources

**Statement**: `src` = `instr[7:5]` selects the 32-bit value the low `n` bits are taken from:

| `src` | Source | Value |
|-------|--------|-------|
| `3'd0` | `pins` | The input pin value of `SEQ-PIN-003`: the input pin space rotated right by `IN_BASE` and masked to `IN_WIDTH` bits, zero-extended to 32. With `n` = 1 the bit shifted is `SEQ-MAC-003`'s. |
| `3'd1` | `x` | `X`. |
| `3'd2` | `y` | `Y`. |
| `3'd3` | `null` | 32 zeros. |
| `3'd4` … `3'd7` | reserved | — (`SEQ-ENC-007`). |

**Acceptance**: each live source shifts the value named and no other; `IN null, n` advances
`isc` by `n` and shifts in zeros, which is how a program pads a field it does not use.

### SEQ-IN-003 — An `IN` adds no latency of its own

**Statement**: the input pin value an instruction applied at edge `e` reads is the value
available to the core during cycle `e-1`: the output of each pin's synchroniser chain at the
depth `SDEPTH` selects, through its input invert (`TOP-SYN-005`), through the rotate and mask of
`SEQ-PIN-003`, with no flip-flop of the sequencer's own in between. The same holds for
`MOV …, pins`, `JMP pin` and `WAIT …, pin`.

**Acceptance**: in the generated Verilog no flip-flop sits between a synchroniser chain output
and the instruction decode that reads it; and a cocotb test that changes a pad at a known cycle
boundary sees the first `IN` able to read the new value applied at edge `c + d + 1`, for a pad
value carried during cycle `c` and the depth `d` that pin's `SDEPTH` selects.

**Note**: the pad-relative count follows from `TOP-LAT-002` and is not restated as a requirement
here: a pad value carried during cycle `c` is readable by the core during cycle `c+d`, and an
instruction applied at edge `e` reads what the core could read during cycle `e-1`, so the
earliest instruction that can read it is applied at edge `c+d+1`. `spi.md`'s "`IN` at cycle 4
reads the pad as it was at cycle 2" is that arithmetic at `d` = 2: the instruction occupying
cycle 4 is applied at edge 5 = 2 + 2 + 1.

### SEQ-OUT-001 — `OUT dst, n`

**Statement**: opcode `3'd3`. `dst` = `instr[7:5]` selects the destination (`SEQ-OUT-003`) and
`n` = `instr[4:0]` is the bit count, encoded 1 to 32 with `5'd0` meaning 32. At the tick edge at
which the instruction is applied, `n` bits leave `OSR` and form the value `V`:

- with `OSR_DIR` = 0 (right), `V` = `OSR[n-1:0]` and `OSR` becomes `OSR >> n`;
- with `OSR_DIR` = 1 (left), `V` = `OSR[31 : 32-n]` and `OSR` becomes `OSR << n`;

zeros entering the vacated bits in both cases. `V` is `n` bits wide and right-aligned whichever
direction the shift took. `osc` becomes `min(osc + n, 32)` (`SEQ-REG-003`). Any autopull due at
this edge has already happened, before the shift (`SEQ-REG-005`), so `V` is taken from the
refilled `OSR` where one was refilled.

**Acceptance**: for every `n` from 1 to 32 and both `OSR_DIR` values, `OUT x, n` leaves `X`
holding the `n` bits named above, zero-extended to 32, and `OSR` holding the remainder with
zeros shifted in; `out pins, 1` eight times after a `PULL` drives the eight bits of the pulled
byte in the order `OSR_DIR` gives.

### SEQ-OUT-002 — `OUT` past the end of the data

**Statement**: with `AUTOPULL` = 0, an `OUT …, n` applied while `osc` is at or above
`PULL_THRESH` is applied like any other: it shifts `n` bits out of `OSR`, which by `SEQ-REG-003`
are zeros once the data is exhausted, and it does not block. With `AUTOPULL` = 1 the same
instruction is governed by `SEQ-OUT-004` instead.

**Acceptance**: with `AUTOPULL` = 0, `PULL_THRESH` = 8 and a pulled byte, nine `OUT pins, 1`
instructions drive the eight data bits and then a 0, each occupying `d + 1` tick edges, with
`stall` = 0 at each.

### SEQ-OUT-003 — `OUT` and `SET` destinations

**Statement**: `dst` = `instr[7:5]` selects the destination, and the same table applies to
`SET dst, imm` (`SEQ-SET-001`). `W` is the value the instruction produces — `V` for `OUT`
(`SEQ-OUT-001`), `imm` zero-extended to 32 for `SET`:

| `dst` | Destination | Effect |
|-------|-------------|--------|
| `3'd0` | `pins` | The `OUT` group's pins take `W`: group pin `k` takes `W[k]` for `k` below `OUT_WIDTH`, with `W` zero-extended where it is narrower (`SEQ-PIN-003`). |
| `3'd1` | `pindirs` | The `OUT` group's **directions** take `W`, bit for bit as above. |
| `3'd2` | `x` | `X` = `W` zero-extended to 32. |
| `3'd3` | `y` | `Y` = `W` zero-extended to 32. |
| `3'd4` | `null` | Discarded. The shift and `osc` still happen for `OUT`; nothing happens for `SET`. |
| `3'd5` | `maccfg` | `maccfg_data` = `W[4:0]`, `maccfg_we` asserted at this edge. |
| `3'd6`, `3'd7` | reserved | — (`SEQ-ENC-007`). |

For `SET dst, imm` with `dst` = `pins` or `pindirs`, the group written is the **`SET`** group —
`SET_BASE` and `SET_WIDTH` — and not the `OUT` group. For an `OUT pins, 1`, and for no other `OUT`
and no `SET`, group pins 0 and 1 take `chn_out_pins` in place of `W[1:0]` (`SEQ-MAC-002`).

**Acceptance**: each live destination receives the value named and no other register, pin or
direction changes; `out null, n` advances `osc` by `n` and changes nothing else; `set pins, imm`
reaches only the `SET` group and `out pins, n` only the `OUT` group, with the two groups
configured to disjoint pins and to overlapping pins in turn.

**Note**: separate `OUT` and `SET` groups are `GAP-SPI-004`: `SET pins` writes a whole group, so
chip select and MOSI cannot share one. The destination encoding is shared between the two
instructions and the *group* is not, which is the smallest arrangement that gives `spi.md` what
it needs.

**Note**: `maccfg`'s five bits are `{reset, crc_en, stuff_en, coder_en, dir}` in the study's
derivation. What each one means, and the reset value of the register behind
`maccfg_data`, is `mac.md`'s (`MAC-CFG-001`, `MAC-RST-001`); this file carries only the write path
and its width.

### SEQ-OUT-004 — `OUT` with autopull and an empty `OSR`

**Statement**: with `AUTOPULL` = 1, an `OUT …, n` whose `dst` is not reserved (`SEQ-ENC-007`) and
whose `osc` is at or above `PULL_THRESH` at its tick edge is **blocked** while `tx_empty` is 1:
it is not applied, `PC` holds and `stall[3]`
is 1 (`SEQ-EXE-004`). It is applied at the first tick edge at which `tx_empty` is 0, where the
autopull of `SEQ-REG-005` loads `OSR` from `tx_data`, sets `osc` to 0 and asserts `tx_pop` before
the instruction's own shift takes place.

**Acceptance**: with `AUTOPULL` = 1, `PULL_THRESH` = 8 and an empty TX FIFO, the ninth
`OUT pins, 1` of a byte holds `pc`, raises `stall[3]`, and is applied at the first tick edge
after a word reaches the FIFO, driving the first bit of that word and not a 0.

**Note**: the refill happening before the shift, at one edge, is what keeps `SEQ-EXE-001` true
of an `OUT` that has to wait: the instruction is applied once, with its full effect, and never
half-applied. It is not a second mechanism — `SEQ-REG-005` is the only loader, and this
requirement says only when the `OUT` whose refill it is waiting for may be applied.

**Note**: this is the only stall autopull can cause, and it is the one the program can see
coming: the TX FIFO ran dry. With the FIFO kept fed, `SEQ-REG-005`'s refill happens at the edge
of whichever instruction next needs it and costs no tick at all.

### SEQ-SET-001 — `SET dst, imm`

**Statement**: opcode `3'd7`. `dst` = `instr[7:5]` selects the destination by the table of
`SEQ-OUT-003` and `imm` = `instr[4:0]` is a 5-bit unsigned immediate, zero-extended to 32. `SET`
reads no register and touches neither `OSR` nor `osc`.

**Acceptance**: `set x, 31` leaves `X` = 31 and `set y, 0` leaves `Y` = 0, with `OSR`, `osc`,
`ISR` and `isc` unchanged across both; `set pins, imm` drives the `SET` group's pins with
`imm[SET_WIDTH-1:0]`.

**Note**: a 5-bit immediate is what the field holds, and it is enough for every counted loop in
the study — `set x, 31` for SWD's 32 data bits is the largest. A program that needs a wider
constant loads it from the TX FIFO with `OUT x, n` (`GAP-SPI-003`).

### SEQ-FIO-001 — `PUSH` / `PULL`

**Statement**: opcode `3'd4`. `dir` = `instr[7]` selects the direction — 0 = `PUSH`, 1 = `PULL`
— `ifx` = `instr[6]` is `iffull` for a `PUSH` and `ifempty` for a `PULL` (`SEQ-FIO-004`),
`block` = `instr[5]` selects blocking, and `instr[4:0]` is don't-care (`SEQ-ENC-008`).

**Acceptance**: the four combinations of `dir` and `block` behave as `SEQ-FIO-002` and
`SEQ-FIO-003` require, and `instr[4:0]` changes nothing.

### SEQ-FIO-002 — `PUSH`

**Statement**: at the tick edge at which a `PUSH` is applied, `rx_data` is driven from `ISR`,
`rx_push` is asserted, and `ISR` and `isc` are set to 0. Where `rx_full` is 1:

- with `block` = 1 the instruction is **blocked** — not applied, `PC` holds, `stall[3]` is 1 —
  until `rx_full` falls;
- with `block` = 0 the instruction is applied, `rx_push` **is** asserted — it marks the attempt,
  not the acceptance — the word is discarded by the FIFO and not by this block, and `ISR` and
  `isc` are still set to 0. What becomes of the word, and the sticky overflow bit that records
  the loss, are `FIF-*`'s (`FIF-RXQ-001`, `FIF-ERR-003`).

A `PUSH` with `ifx` = 1 whose `isc` is below `PUSH_THRESH` is governed by `SEQ-FIO-004` instead,
and no clause above reaches it, so that instruction asserts no `rx_push` at all; neither does a
`PUSH` any of whose fields holds a reserved value, which is a no-operation (`SEQ-ENC-007`).

**Acceptance**: `push block` on a full RX FIFO holds `pc` and raises `stall[3]` until a word is
read out, then pushes; `push noblock` on a full RX FIFO advances `pc` in its own tick edge,
asserts `rx_push` at that edge with `rx_data` driven from `ISR`, and leaves `ISR` = 0 and
`isc` = 0, the FIFO's own contents being unchanged across it (`FIF-RXQ-001`).

**Note**: the strobe marks the attempt and not the acceptance, which is the reading `hst.md`
already gives the host's own push and pop — "a push to a full FIFO and a pop of an empty one are
attempts this block still makes" (`HST-FIO-001`, `HST-FIO-002`) — and the sequencer side is read
the same way so that one block sees every access to a FIFO. It is also the only way the loss can
be reported at all: nothing else about a discarded `PUSH` reaches a `FIF-*` port, so a strobe
withheld here would leave `HST-STA-003`'s sticky RX overflow bit with no event to set it and a
word dropped with no trace, which is what the owner's decision for issue #12 forbids. Nothing a
program can observe changes — `PC`, `ISR`, `isc` and `stall` are as they were — so no encoding and
no program timing moves with it.

### SEQ-FIO-003 — `PULL`

**Statement**: at the tick edge at which a `PULL` is applied, `OSR` is loaded from `tx_data`,
`tx_pop` is asserted, and `osc` is set to 0. Where `tx_empty` is 1:

- with `block` = 1 the instruction is **blocked** — not applied, `PC` holds, `stall[3]` is 1 —
  until `tx_empty` falls;
- with `block` = 0 the instruction is applied and **nothing happens to this block's state**:
  `OSR` and `osc` hold, so the all-zero word an empty TX FIFO presents (`FIF-TXQ-003`) is never
  loaded. `tx_pop` **is** asserted — it marks the attempt, not the transfer — and the sticky
  underflow bit that records the attempt is `FIF-*`'s (`FIF-TXQ-001`, `FIF-ERR-002`).

A `PULL` with `ifx` = 1 whose `osc` is below `PULL_THRESH` is governed by `SEQ-FIO-004` instead,
and no clause above reaches it, so that instruction asserts no `tx_pop` at all; neither does a
`PULL` any of whose fields holds a reserved value, which is a no-operation (`SEQ-ENC-007`).

**Acceptance**: `pull block` on an empty TX FIFO holds `pc` and raises `stall[3]` until a word
arrives, then loads it; `pull noblock` on an empty TX FIFO advances `pc` in its own tick edge,
asserts `tx_pop` at that edge, and leaves `OSR` and `osc` exactly as they were.

**Note**: the strobe marks the attempt here for the reason `SEQ-FIO-002`'s last Note gives, and
the two are the same decision: a `PULL` that found the FIFO dry is the event `HST-STA-003`'s
sticky TX underflow bit exists to report, and `tx_pop` is the only port of this block at which it
is visible. `OSR` is still left alone, so nothing a program can observe changes.

**Note**: a non-blocking `PULL` on an empty FIFO leaving `OSR` alone is a deliberate departure
from the RP2040 PIO, which copies `X` into `OSR` there. No workload in the study wants the copy,
and `SEQ-EXE-006` is better served by an instruction that does nothing than by one whose effect
depends on a register the program was using for something else.

### SEQ-FIO-004 — `iffull` and `ifempty`

**Statement**: a `PUSH` with `ifx` = 1 whose `isc` is **below** `PUSH_THRESH` is applied and
does nothing: no `rx_push`, no change to `ISR` or `isc`. A `PULL` with `ifx` = 1 whose `osc` is
**below** `PULL_THRESH` is applied and does nothing: no `tx_pop`, no change to `OSR` or `osc`.
Below its threshold neither instruction blocks on its own FIFO access, whatever `block` holds: that
access is not attempted, so neither `rx_full` nor `tx_empty` is read for it. An autopush due at the
edge of such a `PULL` still blocks it on a full RX FIFO (`SEQ-REG-006`). At or above its threshold
each behaves exactly as `SEQ-FIO-002` or `SEQ-FIO-003` requires, `block` included.

**Acceptance**: `push iffull block` with `isc` below the threshold advances `pc` in its own tick
edge with `stall` = 0 and `rx_push` low even with the RX FIFO full; with the threshold met it
behaves as `push block`.

### SEQ-MOV-001 — `MOV dst, op src`

**Statement**: opcode `3'd5`. `dst` = `instr[7:5]` (`SEQ-MOV-003`), `op` = `instr[4:3]`
(`SEQ-MOV-004`) and `src` = `instr[2:0]` (`SEQ-MOV-002`). At the tick edge at which the
instruction is applied, the 32-bit source value has the operation applied to it and the result
is written to the destination. `MOV` itself reads no FIFO and touches no shift counter except as
`SEQ-MOV-003` requires of its destinations; an autopull due at a `MOV`'s edge is `SEQ-REG-005`'s
and not the instruction's, and `SEQ-REG-005` does not fire at all at the edge of a `MOV` whose
destination is `osr`.

**Acceptance**: every live combination of `dst`, `op` and `src` writes the value the three
tables give and changes nothing else.

### SEQ-MOV-002 — `MOV` sources

**Statement**: `src` = `instr[2:0]` selects the 32-bit source value:

| `src` | Source | Value |
|-------|--------|-------|
| `3'd0` | `pins` | The input pin value of `SEQ-PIN-003`, zero-extended to 32 — the same value `IN pins` reads. |
| `3'd1` | `x` | `X`. |
| `3'd2` | `y` | `Y`. |
| `3'd3` | `isr` | `ISR`. Reading it does not clear it and does not change `isc`. |
| `3'd4` | `osr` | `OSR`. Reading it does not change `osc`. |
| `3'd5` | `crc` | `mac_crc` (`MAC-CRC-003`). |
| `3'd6` | `null` | 32 zeros. |
| `3'd7` | reserved | — (`SEQ-ENC-007`). |

**Acceptance**: each live source is read and no other; `mov y, isr` leaves `ISR` and `isc`
unchanged, and `mov osr, ~crc` leaves `mac_crc` unchanged.

### SEQ-MOV-003 — `MOV` destinations

**Statement**: `dst` = `instr[7:5]` selects the destination of the operated-on value `R`:

| `dst` | Destination | Effect |
|-------|-------------|--------|
| `3'd0` | `pins` | The **`OUT`** group's pins take `R`: group pin `k` takes `R[k]` for `k` below `OUT_WIDTH`. |
| `3'd1` | `pindirs` | The **`OUT`** group's directions take `R`, bit for bit as above. |
| `3'd2` | `x` | `X` = `R`. |
| `3'd3` | `y` | `Y` = `R`. |
| `3'd4` | `isr` | `ISR` = `R`, and `isc` = 0. |
| `3'd5` | `osr` | `OSR` = `R`, and `osc` = 0. |
| `3'd6`, `3'd7` | reserved | — (`SEQ-ENC-007`). |

**Acceptance**: each live destination receives `R`; `mov isr, null` leaves `isc` = 0 and
`mov osr, x` leaves `osc` = 0, so that an `OUT` applied after it shifts the moved word and not a
refill; `mov pins, …` reaches the `OUT` group and not the `SET` group.

**Note**: `MOV` to `pins` and `pindirs` uses the `OUT` group where `SET` uses the `SET` group
(`SEQ-OUT-003`). That asymmetry is the RP2040 PIO's and it is kept because the study's programs
are written against it; `SET` is the instruction with a group of its own because `GAP-SPI-004`
asked for one.

**Note**: `MOV osr` setting `osc` = 0 and `MOV isr` setting `isc` = 0 is what makes
`mov osr, ~crc` usable: the 16 `out pins, 1` instructions that follow it in `usb_ls.md` shift the
CRC and not whatever the previous pull left behind. A program doing that with `AUTOPULL` = 1 must
set `PULL_THRESH` wide enough, or the autopull of `SEQ-REG-005` overwrites the CRC mid-field;
`spec/workloads/` is a proposal and this file does not certify its listings.

### SEQ-MOV-004 — `MOV` operations

**Statement**: `op` = `instr[4:3]` selects the operation applied to the 32-bit source value `S`
to give `R`:

| `op` | Mnemonic | `R` |
|------|----------|-----|
| `2'd0` | none | `S` |
| `2'd1` | invert | `~S`, bitwise |
| `2'd2` | bit-reverse | `S` with bit `k` of `R` taken from bit `31-k` of `S`, for every `k` |
| `2'd3` | reserved | — (`SEQ-ENC-007`) |

**Acceptance**: a `MOV` with `dst` = `x`, `src` = `y` and `op` = invert leaves `X` = `~Y` for a
known `Y`, and the same `MOV` with `op` = bit-reverse leaves `X` the 32-bit reversal of `Y`;
neither changes `Y`, and `op` = none leaves `X` = `Y`.

**Note**: invert is `GAP-I2C-002` — I2C's open-drain direction is the complement of the data
word, and `mov osr, ~osr` once per byte is cheaper than inverting per bit in a loop with no
slack — and it is also USB's complemented CRC. Bit-reverse is the LSB-first/MSB-first mismatch
between SWD and USB on one side and I2C and SPI on the other (`GAP-SWD-002`): it is what lets
`swd.md` compare an ACK against the value in the Arm document rather than against the reversal
the `ISR` shift direction produced.

**Note**: the reversal is over all 32 bits and not over `isc` bits or the group width, because a
width-dependent reversal would make the operation's meaning depend on a configuration register
that no other `MOV` field reads.

### SEQ-IRQ-001 — `IRQ`

**Statement**: opcode `3'd6`. `clear` = `instr[7]`, `wait` = `instr[6]`, `i` = `instr[5:3]` and
`instr[2:0]` is don't-care (`SEQ-ENC-008`). There are eight IRQ flags, `irq_flags[7:0]`, shared
by all `N` sequencers and visible to the host. Every sequencer can set, clear and wait on every
one of the eight; there is no per-sequencer flag and no relative indexing.

**Acceptance**: each of the `N` sequencers sets and clears each of the eight flags, and each one
observes a flag another sequencer set, with no flag reachable by one sequencer only.

**Note**: shared flags across sequencers are `GAP-USB-008`, and they are what makes `N` a
correctness parameter rather than a throughput one: USB's RX and TX cannot be one program, and
the handoff has a one-bit-time budget that the host's SPI link misses by orders of magnitude.

### SEQ-IRQ-002 — `IRQ set` and `IRQ clear`

**Statement**: at the tick edge at which an `IRQ` is applied, `irq_flags[i]` becomes 0 where
`clear` = 1 and 1 where `clear` = 0. No other flag changes. Setting a flag that is already 1 and
clearing one that is already 0 are both applied and change nothing. The one `IRQ` whose flag
write is at a different edge is the `wait` form, which `SEQ-IRQ-003` places.

**Acceptance**: with an `irq set i` applied at edge `e` and no other writer of `irq_flags[i]`
(`SEQ-IRQ-004`) at that edge, from a state with `irq_flags[i]` = 0: `irq_flags[i]` = 0 at edge `e`
and 1 at edge `e+1`. With an `irq clear i` applied at edge `e` and no other writer of
`irq_flags[i]` at that edge, from a state with `irq_flags[i]` = 1: `irq_flags[i]` = 1 at edge `e`
and 0 at edge `e+1`. An `irq set i` applied at edge `e` from `irq_flags[i]` = 1, and an
`irq clear i` applied at edge `e` from `irq_flags[i]` = 0, each leave the flag at that same value
at edge `e+1` with no other writer at that edge either, the instruction applied at edge `e` in
both cases. In every clause, with no writer of any flag other than this instruction's at edge `e`,
each of the other seven flags has the same value at edge `e+1` as at edge `e`; and each clause
holds for every `i`.

**Note**: edge `e+1` and not edge `e`, because the Statement's "becomes" is a write *at* the tick
edge and `SEQ-IRQ-004`'s Statement reads every writer of a flag from the edge after its write;
`irq_flags[i]` at edge `e` is the value the flag held before this instruction. The
"0 at edge `e`" and "1 at edge `e`" halves above are what make that edge checkable rather than
merely stated, and they are why each clause names the value the flag starts from.

**Note**: the values above are one sequencer's write. Where that write falls at the same edge as
another write of the same flag and the two disagree, the value the flag takes is that
requirement's: `SEQ-IRQ-004` against `irq_host_clr[i]`, which keeps the 1 above for an
`IRQ set i` rather than overriding anything — an `IRQ clear i` writes the 0 the host clear does
and the two never disagree — and `SEQ-IRQ-005` against another sequencer or `irq_set[i]`, which does
override the 0 above for a losing `IRQ clear i`. The instruction is applied at its tick edge either
way.

### SEQ-IRQ-003 — The `wait` modifier

**Statement**: an `IRQ` with `clear` = 0 and `wait` = 1 writes `irq_flags[i]` = 1 at its **first
tick edge** — the edge `SEQ-ENC-005` names for the side-set, whether or not the instruction is
blocked there — and it is **blocked at that edge whatever the flag held**, and blocked again at
every later tick edge at which `irq_flags[i]` reads 1. Blocked means: it is not applied, `PC`
holds and `stall[2]` is 1 (`SEQ-EXE-004`). It is applied at the first tick edge **after** its
first at which `irq_flags[i]` reads 0 — which takes a clear by another sequencer
(`SEQ-IRQ-002`) or by the host (`SEQ-IRQ-004`) — where `PC` advances and its delay begins; the
flag write is not repeated at any later edge of the stall. An `IRQ` with `clear` = 1 ignores
`wait` and is applied as `SEQ-IRQ-002` requires.

**Acceptance**: with an `irq set i wait` whose first tick edge is `e`, reached from a state with
`irq_flags[i]` = 0 and with no other writer of `irq_flags[i]` at edge `e`: `irq_flags[i]` = 0 at
edge `e` and 1 at edge `e+1`; it holds `pc` with `stall[2]` = 1 from edge `e` until another
sequencer or the host clears the flag; it writes the flag at no later edge of the stall, so a
clear written at a later edge `c` of the stall, with no other writer of `irq_flags[i]` there,
leaves `irq_flags[i]` = 0 at edge `c+1` and not 1; and it advances at the first tick edge after
edge `e` at which the flag reads 0, its delay running from there. In particular, an
`irq set i wait` reached with `irq_flags[i]` = 0 and with nothing ever clearing it holds `pc` for
ever with `stall[2]` = 1 — it is not applied at edge `e`, its own first tick edge, where the flag
still reads 0 — which is what distinguishes it from `irq set i` in a trace; and one whose flag is
cleared by a write at edge `e+1`, so that `irq_flags[i]` = 0 at edge `e+2`, is applied at the
first tick edge at or after edge `e+2` and at no tick edge before it.

**Note**: this is a `WAIT` on an IRQ flag fused into the instruction that sets it, which is why
`SEQ-EXE-004` reports it as a wait and the owner's list of three stalls (issue #10) is not
extended by it. `WAIT 0, irq i` immediately after `IRQ set i` is the same behaviour in two
instructions and two tick edges.

**Note**: "blocked at that edge whatever the flag held" is stated as a rule about the
instruction rather than left to the flag test, because the flag test gives the wrong answer at
that one edge. `SEQ-IRQ-004` fixes the convention that a flag takes a writer's value at the edge
*after* the write, so a read at the write's own edge is the value the flag held before it — and at
this instruction's own first tick edge that is whatever the flag held *before* the instruction set
it, 0 in the ordinary case. Read that way the instruction is applied at its own first tick edge
and `irq set i wait` becomes indistinguishable from `irq set i`, contradicting this requirement's
Acceptance, the *Blocked* definition under **Definitions** and the handoff the instruction exists
for. Hence the rule: the first tick edge is the write's, the test governs the edges after it, and
the earliest edge at which the instruction can be applied is the second tick edge it occupies.

**Note**: the flag write is at the first tick edge and not at the applied edge, so the flag a
second sequencer is waiting on is set at the first instant the first sequencer reaches the
instruction, not at the instant it leaves it. A handoff that set the flag only on being applied
would deadlock: the flag would be set only once it had already been cleared. This is the one
instruction whose own effect falls where the side-set does rather than where `SEQ-EXE-001` puts
it, and `SEQ-EXE-001`'s first Note names both exceptions.

### SEQ-IRQ-004 — The host clears IRQ flags too

**Statement**: where `irq_host_clr[k]` = 1 is sampled at edge `e`, `irq_flags[k]` = 0 at edge
`e+1`; at edge `e` itself the flag still carries whatever it held before, so no read at edge `e`
sees that clear. Where a sequencer's write of 1 to `irq_flags[k]` — an applied `IRQ set k`
(`SEQ-IRQ-002`) or the first-tick-edge write of an `IRQ set k wait` (`SEQ-IRQ-003`) — and
`irq_host_clr[k]` = 1 fall at one edge `e`, `irq_flags[k]` = 1 at edge `e+1`: the sequencer's set
wins. `irq_set[k]` = 1 sampled at edge `e` is a write of 1 at that edge too, made by the deadline
timer (`MAC-TMR-005`), and it wins against `irq_host_clr[k]` = 1 in the same way: `irq_flags[k]` = 1
at edge `e+1`. The writers of `irq_flags[k]` are exactly these six: `irq_host_clr[k]` and
`irq_set[k]` here, `SEQ-IRQ-002`'s `IRQ set k` and its `IRQ clear k`, the first-tick-edge write of an
`IRQ set k wait` (`SEQ-IRQ-003`), and reset (`SEQ-RST-005`), which decides the flag against all of
the others at an edge at which `clear = 1` is sampled. Each of the six writes *at* an edge and is
read from the edge after it: a writer at edge `e` is what makes `irq_flags[k]` the value it writes
at edge `e+1`, and `irq_flags[k]` at edge `e` is the value the flag held before that write. No other
writer exists, and in particular no instruction clears a flag as a side effect of having waited on
it.

**Acceptance**: with `irq_host_clr[k]` = 1 sampled at edge `e` and no sequencer writing
`irq_flags[k]` at that edge, from a state with `irq_flags[k]` = 1: `irq_flags[k]` = 1 at edge `e`
and 0 at edge `e+1`. With that same host clear and an `irq set k` applied at edge `e` as well, or
with edge `e` the first tick edge of an `irq set k wait`, from a state with `irq_flags[k]` = 0:
`irq_flags[k]` = 0 at edge `e` and 1 at edge `e+1`. With `irq_set[k]` = 1 sampled at edge `e` and
`clear` = 0 there, from a state with `irq_flags[k]` = 0: `irq_flags[k]` = 0 at edge `e` and 1 at edge
`e+1`, with `irq_host_clr[k]` = 0 and with `irq_host_clr[k]` = 1 at that edge, and no other flag is
changed by it; with `clear` = 1 there, `irq_flags[k]` = 0 at edge `e+1`. Each clause holds for every
`k`, in the RTL and in the reference model of `SEQ-EXE-006`.

**Note**: edge `e+1` and not edge `e`, for the reason `README.md`'s **Reset** convention and
`SEQ-RST-001`'s first Note give for reset: `irq_flags` is driven out of this block
(**Interface**) and the six writers above are all of its writers, so the register is this
block's flip-flop (`HST-CTL-003` reads it as one); it captures the host's clear *at* edge `e`, and
the value a flip-flop captures at edge `e` is its value at edge `e+1` — "value at edge `e`" being
the value a flip-flop *reading* the signal captures there (`README.md`, **Timing**). A
requirement putting the flag at 0 *at* the edge at which `irq_host_clr[k]` is sampled would be met
by no synchronous design at all, which is the reading issue #142 carried across this file's reset
requirements, and the sentence above carries it across the other five writers of `irq_flags[k]`
too: the edge `SEQ-IRQ-002`, `SEQ-IRQ-003` and `SEQ-IRQ-005` each name for a write of a flag is
that write's edge, not the first edge the written value reads at. Those three Statements are all
this sentence has to reach: each of the three now carries the arithmetic in its own Acceptance line
as well — the write at edge `e`, the flag's value at edge `e+1`, and the value the flag starts
from, which is what makes the edge-`e` half of each falsifiable (issue #238) — so no check of their
arithmetic depends on being read together with this requirement. Two Notes elsewhere already read
it that way and need no correction — `SEQ-RST-005`'s last ("a writer at edge `e` is what makes the
flags 0 at edge `e+1`") and `SEQ-IRQ-005`'s last ("`irq_flags[k]` reads 1 at the next edge").
`SEQ-IRQ-003`'s second Note is the same arithmetic read at a flag test, and what it draws from it
is the opposite: a read at the write's own edge is the pre-write value, so the flag test *alone*
would apply an `IRQ set k wait` at its own first tick edge, which is why `SEQ-IRQ-003` states the
blocking at that edge as a rule about the instruction rather than leaving it to the test.

**Note**: set-wins rather than clear-wins because a lost *set* is a lost handoff and a lost
*clear* is one more poll. The register map that drives `irq_host_clr`, and whether a host read
clears, is `HST-*` (issue #9).

**Note**: the set that wins is either kind of write of 1, because the wait form's write is a
write of 1 at an edge like any other and the reason above does not distinguish them: a host clear
that lands on the first tick edge of an `IRQ set k wait` leaves the flag 1 and leaves no trace,
so it does not release that instruction — which `SEQ-IRQ-003` requires to be blocked at that edge
whatever the flag held in any case — and the host clears again. The whole of this clause is what
`SEQ-IRQ-005` restates with a second sequencer in the host's place.

**Note**: "no other writer exists" settles a question the RP2040 PIO answers the other way, and
it is a fifth departure from it on top of the four the study's `summary.md` names: `WAIT 1, irq i`
there clears the flag it waited on, and here it does not. Nothing is missing — the two writers
that *clear* a flag, reset aside, are `SEQ-IRQ-002`'s `IRQ clear i` and this requirement's
`irq_host_clr` — but a reader
who knows PIO would otherwise look for a clear that is not there, and a handoff written in the
PIO idiom would never release its flag. A two-sequencer handoff written against this file ends
the waiting side with an explicit `irq clear i`.

**Note**: the conflict this requirement resolves is the host's against a sequencer's.
`SEQ-IRQ-005` resolves the other one the writer list above admits — two sequencers writing one
flag at one edge — and reaches the same answer.

**Note**: `irq_set` is a writer of its own and not an `IRQ` instruction, because at a trap edge no
instruction is applied (`SEQ-MAC-006`). It sets the flag at the same edge as the trap loads `PC`, so
the first instruction at the trap address already reads the flag as 1. With `irq_set` tied to 0 the
other five writers behave as if it were not there.

### SEQ-IRQ-005 — Set beats clear where two writes of one flag fall at one edge

**Statement**: where two or more writes of `irq_flags[k]` by the `N` sequencers or by `irq_set[k]`
fall at one edge and disagree — at least one writes 1 and at least one writes 0 — `irq_flags[k]`
becomes 1 at that edge: the set wins, overriding the 0 that `SEQ-IRQ-002` gives the clearing
sequencer's `IRQ clear k` at that edge. A write of 1 is an applied `IRQ set k` (`SEQ-IRQ-002`), the
first-tick-edge write of an `IRQ set k wait` (`SEQ-IRQ-003`) or `irq_set[k]` = 1 (`SEQ-IRQ-004`); a
write of 0 is an applied `IRQ clear k` (`SEQ-IRQ-002`). The outcome is by write value alone: it
depends neither on which sequencer indices wrote, nor on how many wrote each value, nor on any order
among them; a sequencer that does not write `irq_flags[k]` at that edge does not take part. This
requirement decides the flag's value at that edge and nothing else: every instruction that writes it
is applied, or blocked, exactly as its own requirement requires — an applied `IRQ` advances `PC` and
begins its delay (`SEQ-EXE-002`, `SEQ-EXE-003`), and an `IRQ set k wait` is still blocked at its own
first tick edge whatever the flag held and whatever value this requirement gives it (`SEQ-IRQ-003`).

**Acceptance**: with two sequencers reaching an `irq set k` and an `irq clear k` at the same tick
edge `e`, from a state with `irq_flags[k]` = 0: `irq_flags[k]` = 0 at edge `e` and 1 at edge
`e+1`, with the clearing sequencer both the lower- and the higher-numbered of the two, and with
the clearing sequencer's `PC` advancing at edge `e` as it would have with no conflict. The same
two flag values hold with an `irq set k wait` whose first tick edge is `e` in place of the
`irq set k`, where that sequencer's `pc` instead holds with `stall[2]` = 1 at edge `e`, and hold
again with a third sequencer clearing `k` at edge `e` as well. They hold too with `irq_set[k]` = 1
sampled at edge `e` in place of any sequencer's set, the clearing sequencer's `PC` advancing. Each
clause holds for every `k`, in
the RTL and in the reference model of `SEQ-EXE-006`, which agrees on every interleaving.

**Note**: edge `e+1` and not edge `e`, and from `irq_flags[k]` = 0 and not from 1, for
`SEQ-IRQ-004`'s two reasons read here: its Statement reads every writer of `irq_flags[k]` from the
edge after the write, so the edge the Statement above names is the writes' edge; and a flag that
starts at 1 takes the value 1 under set-wins, under clear-wins and under a design that merely
holds it, so only the cleared starting state tells this requirement's rule from the other two.

**Note**: this is `SEQ-IRQ-004`'s host-clear-versus-set rule with the host replaced by a second
sequencer, and it is settled the same way for the reason that requirement's Note gives — a lost
*set* is a lost handoff and a lost *clear* is one more poll. Where a host clear falls at the same
edge as both, that requirement and this one give the same answer, 1, so the three-way case needs
no third rule. Reset cannot join them: a tick edge samples `clear` = 0 (**Definitions**), so no
write this requirement decides between falls at an edge at which `clear` = 1 was sampled, which
is where `SEQ-RST-005` writes. `irq_set[k]` is not tied to a tick edge, and against reset it loses
(`SEQ-IRQ-004`).

**Note**: by write value and not by sequencer index, which is where this parts company with
`SEQ-PIN-006`. Two sequencers writing one pin offer two values neither of which dominates, so
the only deterministic rule there is a fixed index order; two writing one flag offer a handoff
and its acknowledgement, and that asymmetry decides the value without reference to who wrote it.

**Note**: specified rather than forbidden, for `SEQ-PIN-006`'s reason — `SEQ-EXE-006` admits no
undefined case, and two programs that reach one flag are loaded independently, so a prohibition
would not be checkable at run time. What a program sees is that a clear which loses leaves no
trace: `irq_flags[k]` reads 1 at the next edge, so a sequencer blocked in an `IRQ set k wait`
(`SEQ-IRQ-003`) or in a `WAIT 0, irq k` (`SEQ-WAI-002`) stays blocked, and the clearing side has
to clear again. A handoff that cannot tolerate that puts the clear and the set on flags of
their own, of which there are eight (`SEQ-IRQ-001`).

### SEQ-PIN-001 — The two pin index spaces

**Statement**: every base in the configuration registers and every pin index in an instruction
addresses the input pin space or the output pin space of **Pin index spaces** above, each of 16
entries. Indices 13, 14 and 15 of the input space and 14 and 15 of the output space are **no
pin**: a read of one yields 0 and a write to one is discarded. No index reaches `uo_out[0]`
(`ATTN`), `uo_out[3]` (MISO) or any host link pin.

**Acceptance**: with every base and width set to every value, no sequencer drives `uo_out[0]`
or `uo_out[3]` and none reads `ui_in[2:0]`; a group that covers a *no pin* index drives nothing
for that index and reads 0 for it, and the rest of the group is unaffected.

**Note**: 16 entries — three empty in the input space and two in the output one — rather than 13
and 14 exactly, so that a base and a width are four bits each and every one of their 256
combinations is defined. A space sized to the pins that exist would make `(base + k) mod 14` the
group rule and leave the designer to implement a modulo by a non-power of two.

### SEQ-PIN-002 — Group base and width

**Statement**: each of the four groups covers the pins `(base + k) mod 16` for `k` from 0 to
`width - 1`, at the base and width its configuration fields give it. A group of width 0 has no
pins: a write through it changes no pin and a read through it yields 0. The groups may overlap
each other and may overlap the groups of another sequencer; nothing reserves a pin to a group or
to a sequencer.

**Acceptance**: for each group, a write with every base from 0 to 15 and every width from 0 to
15 reaches exactly the pins named and no others, wrapping from index 15 to index 0; and width 0
changes nothing.

**Note**: a programmable base plus a width is a barrel shifter and not an 8×8 crossbar, which is
the owner's decision (issue #10) and is what the five workloads need: the widest group any of
them asks for is two pins — JTAG's `out pins, 2` and USB's `{DP, DM}` — and none needs an
arbitrary permutation.

### SEQ-PIN-003 — The input pin value

**Statement**: the input pin value a sequencer reads through `IN pins` and `MOV …, pins` is the
16-bit input pin space, each entry taken after that pin's synchroniser chain at the depth
`SDEPTH` selects and after its input invert (`SEQ-PIN-009`), rotated right by `IN_BASE` so that
input pin `IN_BASE` becomes bit 0, with bits `IN_WIDTH` and above forced to 0. Entries that are
*no pin* contribute 0.

**Acceptance**: with a known pattern on the thirteen input pads, `MOV x, pins` reads the
rotation and mask named for every `IN_BASE` and every `IN_WIDTH`, and reads 0 in every bit at or
above `IN_WIDTH`.

**Note**: *reading is shared* (issue #10) is the absence of exclusivity and not the absence of a
window: all `N` sequencers may have their `IN` groups over the same pins at once, concurrently,
with no arbitration and no cost — which is what lets one sequencer drive a clock while another
samples against it (`spi.md`'s 24 MHz split variant, `swd.md`). A sequencer that wants all eight
`uio` sets `IN_BASE` = 0 and `IN_WIDTH` = 8. Driving is the half that is windowed, and
`SEQ-PIN-006` says what happens when two sequencers drive one pin anyway.

### SEQ-PIN-004 — The side-set write

**Statement**: at the tick edge `SEQ-ENC-005` names, an instruction with `SIDE_WIDTH` = `w` ≥ 1
writes the side-set group: group pin `k` takes `instr[13-w+k]` for `k` from 0 to `w-1`, so the
field's least significant bit reaches the group's lowest pin. With `SIDE_PINDIRS` = 0 the write
is to those pins' values and with `SIDE_PINDIRS` = 1 to their directions. The write reaches no
pin outside the side-set group.

**Acceptance**: at each `SIDE_WIDTH` from 1 to 5 and each `SIDE_BASE`, an instruction whose
field holds a known value drives exactly those pins with exactly those bits, values at
`SIDE_PINDIRS` = 0 and directions at `SIDE_PINDIRS` = 1.

**Note**: side-set exists because of `GAP-SPI-001` — a clock that must change in the same tick as
the data cannot be driven by a separate instruction — and it is the field the delay shares, so
every side-set bit costs a delay bit (`SEQ-ENC-003`).

### SEQ-PIN-005 — Side-set takes precedence within one sequencer

**Statement**: where a pin is in the side-set group and also in the group the instruction's own
destination writes, and both writes fall at the same tick edge, the **side-set** value is the
one the pin takes, for the value and for the direction alike. Where a pin is in neither group's
reach at that edge, it holds (`SEQ-PIN-012`).

**Acceptance**: with the `OUT` group and the side-set group over the same pin, an
`out pins, 1 side 0` leaves that pin at the side-set's 0 whatever the `OSR` bit was, and the
other pins of each group take their own group's value.

**Note**: a precedence rule is needed rather than a prohibition because the groups are free
windows into one space (`SEQ-PIN-002`) and nothing stops a program overlapping them. Side-set
wins because it is the field that carries a clock, and a clock edge that could be cancelled by
the data it clocks would make `spi.md`'s mode-0 timing unwritable.

### SEQ-PIN-006 — Two sequencers driving one pin

**Statement**: where more than one sequencer writes a pin's value at one edge, the pin takes the
value written by the **lowest-numbered** of them; the same rule applies independently to the
pin's direction. A sequencer that writes neither at that edge does not take part. The rule is
by sequencer index and never by the order in which the programs were started. The stuffer's write of
`SEQ-MAC-005` counts as a write by the sequencer it is made for.

**Acceptance**: two sequencers whose `OUT` groups cover one pin and which write it at the same
edge leave that pin carrying sequencer 0's value; with sequencer 0's instruction not writing it
that edge, it carries sequencer 1's; and the reference model of `SEQ-EXE-006` agrees on every
interleaving.

**Note**: specified rather than forbidden because `SEQ-EXE-006` admits no undefined case, and
because a prohibition is not checkable at run time — two programs may be loaded independently
and the overlap is a property of two configuration registers, not of either program. No workload
in the study wants it: `spi.md`'s split variant has sequencer A drive SCK and MOSI and sequencer
B drive nothing.

### SEQ-PIN-007 — Open drain

**Statement**: a `uio` pin with `OD` = 1 has its output **value** forced to 0 whatever any
sequencer wrote to it, and its direction is unaffected: direction 1 drives the line low,
direction 0 releases it and an external pull-up gives the 1. `OD` has no effect on the six
output-only pins of the output pin space, which have no direction (`SEQ-PIN-014`). The forcing
is computed before `TOP-LAT-001`'s output register, so open drain costs no cycle.

**Acceptance**: with `OD` = 1 on a pin, `uio_out` for that pin is 0 at every edge whatever is
written to it, and `uio_oe` for it follows the directions written through `pindirs` and the
side-set; `TOP-LAT-001`'s one-cycle count is the same with `OD` = 1 and `OD` = 0.

**Note**: this is `GAP-I2C-001`, and it is mandatory rather than a convenience — driving SDA or
SCL high fights the slave's stretch and, on a bus with 3.3 V pull-ups, is electrically wrong.
The encoding means the program drives the line through `pindirs`, with 1 = low and 0 =
released, which is the complement of the data bit and the reason `i2c.md` spends one
`mov osr, ~osr` per byte (`SEQ-MOV-004`).

### SEQ-PIN-008 — Output invert

**Statement**: a pin of the output pin space with `OINV` = 1 has its output value inverted after
every other stage — the group write, the side-set precedence of `SEQ-PIN-005` and the open-drain
forcing of `SEQ-PIN-007` — and before `TOP-LAT-001`'s output register. The direction is not
inverted. Output invert costs no cycle.

**Acceptance**: with `OINV` = 1 on a pin, the pad carries the complement of what a program
without it would drive, at the same edge; `TOP-LAT-001`'s count is the same with `OINV` = 1 and
`OINV` = 0.

**Note**: after open drain, not before, so that an open-drain pin whose value is forced to 0 and
whose `OINV` is 1 drives a constant 1 — which is useless but defined. Ordering it the other way
would make `OINV` silently ineffective on every open-drain pin, which is the same behaviour
wearing the face of a configuration bit that does something.

### SEQ-PIN-009 — Input invert

**Statement**: a pin of the input pin space with `IINV` = 1 has the output of its synchroniser
chain inverted, after the last stage the depth selection chose and before every reader — `IN
pins`, `MOV …, pins`, `JMP pin`, `WAIT …, pin` and the `pin_in` port alike (`TOP-SYN-005`). It is
combinational and no flip-flop sits between it and the instruction that reads it, so `L_in` = `d`
with input invert enabled exactly as with it disabled. No invert stage sits between a port and its
chain's first flip-flop.

**Acceptance**: with `IINV` = 1 on a pin, every reader named reads the complement of the pad
value the depth selects, and `TOP-LAT-002`'s pad-to-pad count is unchanged; in the generated
Verilog the invert cell sits between a chain output and its readers and on no path between
`prot_in` and a chain's first flip-flop (`TOP-SYN-001`).

**Note**: the placement is `TOP-SYN-005`'s and is forced: at the pad an inverter is a cell
between port and synchroniser, which `TOP-SYN-001` forbids, and inside the chain it would be
unpriced. This requirement is the configuration field, its encoding and its reset value, which
`TOP-SYN-005` leaves to this file.

**Note**: USB low speed's J/K swap is the workload that asks for it — the two line states are
inverted with respect to full speed, which a polarity bit covers and a separate line coder would
not.

### SEQ-PIN-010 — Synchroniser depth, and the cycle a depth write takes effect

**Statement**: each of the thirteen protocol input bits has a two-flip-flop synchroniser chain
whose first stage takes `prot_in` directly (`TOP-SYN-001`). `SDEPTH` selects which stage the
readers see: 0 selects the second stage (depth 2) and 1 selects the first (depth 1). A write to
`SDEPTH` for a pin that the configuration register captures at edge `e` selects the new stage
from cycle `e` onwards: the first reader to see the new depth is an instruction applied at edge
`e + 1`.

**Acceptance**: with that pin's `IINV` = 0, so the value a sequencer reads is the synchronised
value, and its pad toggled at every cycle boundary over cycles `e-3` … `e` — so the two chain
stages carry opposite values during cycle `e-1` and during cycle `e` — `SDEPTH` is written at a
known edge `e` and an `IN pins, 1` is applied at edge `e + 1`. It reads the pad's value during
cycle `e-1` where the write selected depth 1 and during cycle `e-2` where it selected depth 2:
the complement, on this stimulus, of what the other selection reads. An `IN` applied at edge `e`
instead reads under the **old** selection — the pad's value during cycle `e-2` where the old
depth was 1, during cycle `e-3` where it was 2. Both legs are checked, 2 → 1 and 1 → 2, and the
`d` = 1 leg is what makes `TOP-SYN-003`'s depth-1 selection and `TOP-LAT-002`'s `d` = 1 form
checkable at all.

**Note**: this is the first of the two obligations `TOP-SYN-004` hands this file — "the cycle at
which a depth write takes effect relative to the write". The second is `SEQ-PIN-011`.

**Note**: the stimulus has to toggle the pad, for the reason `SEQ-PIN-011`'s Note and
`TOP-SYN-004`'s Note both give: across a pad held constant the two stages hold the same value, so
"the newly selected stage" and "the old stage" are the same number and every implementation
passes — including one whose depth write takes effect a cycle early or a cycle late, which is the
only thing this Statement asserts. A pad toggling every cycle makes the stages differ during both
cycle `e-1` and cycle `e`, which is what makes each of the two clauses able to fail: a design that
switches a cycle late fails the first, one that switches a cycle early fails the second.
`SEQ-PIN-011` does not cover this gap, because its window `j + 1 ≤ k ≤ j + 2` admits `d` = 1 and
`d` = 2 alike and so is satisfied by a depth write landing at either cycle.

### SEQ-PIN-011 — A depth change shows the core no value the pad never carried

**Statement**: the *synchronised value* of an input pin during a cycle is the output of the
chain stage that pin's `SDEPTH` selects during that cycle (`SEQ-PIN-010`), taken **before** the
input invert of `SEQ-PIN-009`. For every cycle `k` in which a pin's synchronised value differs
from its synchronised value during cycle `k-1`, and where **neither cycle `k` nor cycle `k-1` is
one of the first `d` cycles after an edge at which `clear = 1` was sampled**, there is a cycle `j`
with `j + 1 ≤ k ≤ j + 2` such that the pad's value during cycle `j` differs from its value during
cycle `j-1` and the synchronised value during cycle `k` equals the pad's value during cycle `j`.
This holds across a cycle in which that pin's `SDEPTH` changes as well as away from one. The
excluded window is the one `TOP-RST-006` leaves unconstrained — cycles `e` to `e + d - 1` for
such an edge `e`, with `d` = 2: the deepest chain this file configures (`SEQ-PIN-010`), which is
also the depth `SEQ-RST-003` leaves selected after a `clear` edge — so the condition reaches every
cycle after `e + 2` and none of `e`, `e + 1` and `e + 2`. Neither flip-flop of a chain is loaded,
cleared, held or otherwise disturbed by a write to `SDEPTH`: both are clocked at every edge, the
first from `prot_in` and the second from the first, whatever `SDEPTH` holds.

**Acceptance**: over a cocotb test that toggles a pad on an arbitrary schedule while writing
that pin's `SDEPTH` on an arbitrary schedule, with that pin's `IINV` held constant for the
length of the run and the run repeated at `IINV` = 0 and `IINV` = 1, every transition in the
value a sequencer reads from that pin, at a cycle the Statement requires the condition of,
satisfies it: against the pad value where `IINV` = 0 and against its complement where
`IINV` = 1. Those cycles are every cycle after `e + 2` for a `clear` edge `e`, so, where the
harness holds `clear` for `SEQ-RST-006`'s three edges and no longer, the **Statement** requires
the condition of every cycle from cycle 6 on. The **observable** window opens later, and the two
are not the same number: nothing of the read value reaches an output until the host has written
`run` = 1 and a non-zero `IN_WIDTH` and `OUT_WIDTH`, every one of which is 0 at every edge after a
`clear` edge (`SEQ-RST-001`, `SEQ-RST-003`), so the earliest cycle at which this test can see a
transition is the one after the loop's first applied `MOV pins, pins` has reached `pin_out`.
Cycles 6 up to that one are in the Statement's scope and pass vacuously here, nothing observed
contradicting the condition over them; a verifier sizing this run counts the transitions it needs
from the first observable cycle and not from cycle 6.
The read value is observed through
a `MOV pins, pins` loop with the pin under test at `IN_BASE`, so that it lands in bit 0 of the
read value (`SEQ-PIN-003`), and with the `OUT` group placed over a pin the harness can observe —
`MOV pins, pins` writes through the `OUT` group, not the `IN` window (`SEQ-MOV-003`), so a
verifier building this loop configures both — and with `L_out` = 1 accounted for
(`SEQ-PIN-013`), or equivalently against the reference model of `SEQ-EXE-006`. And in the
generated Verilog no path from `SDEPTH` reaches either chain flip-flop's data, enable, set or
reset input. A design that reloads or clears a stage on a depth write fails the first clause;
one that stops clocking a stage fails both.

**Note**: this is `TOP-SYN-004`'s second obligation, quoted from its Acceptance so that the two
cannot drift. The property must be the general one: a pad *held constant* across a depth change
is the one case that cannot fail — both stages hold the same value — so every implementation
passes it, including one that ships exactly the phantom edge this requirement exists to forbid.

**Note**: the subject is the **synchronised value** and not the value a sequencer reads,
because `TOP-SYN-004`'s Acceptance says synchronised value and the two are not the same signal
here: `SEQ-PIN-009` puts the input invert after the last stage, so the read value is the
synchronised value complemented where `IINV` = 1 (`SEQ-PIN-003`). Stated on the read value the
condition would be unsatisfiable at `IINV` = 1 — a pad rising during cycle `j` is read as 0
during cycle `k`, so no witness `j` exists for any transition at all — and an `IINV` write on a
constant pad would break it as well, the read value changing with no pad transition anywhere to
witness it. What carries over to the read value is this: the invert is combinational and has no
state, so across any run in which a pin's `IINV` does not change, the read value transitions at
exactly the cycles the synchronised value does and the same `j + 1 ≤ k ≤ j + 2` window holds of
it, against the pad value where `IINV` = 0 and against its complement where `IINV` = 1. That is
the form the Acceptance checks, because the synchronised value is not observable at the chip
boundary. A write to `IINV` itself may change the read value with the pad constant, and that is
`SEQ-PIN-009`'s business, not a depth change's: it is a configuration write doing exactly what
its encoding says.

**Note**: the carve-out is `TOP-RST-006`'s own, quoted into this file because `SEQ-RST-006`'s
anchor makes that window part of every presented trace, so the question is one a verifier meets
rather than one a harness can avoid. Without the carve-out this requirement is false of a legal
design on every trace the anchor admits. Take a design whose chain stages `clear` does reach —
`TOP-RST-006` permits it and `SEQ-RST-003`'s second Note confirms this file does not forbid it —
with `SDEPTH` at depth 2, `IINV` = 0 and the pad held at 1 for the whole run, so the pad never
transitions and no witness `j` exists anywhere. The anchor's last `clear` edge is edge 3, so both
stages read 0 during cycles 1 to 3. At edge 4 the first stage captures `prot_in` during cycle 3
(= 1) while the second captures the first stage's cycle-3 output (= 0), so the synchronised value
is still 0 during cycle 4 and is 1 during cycle 5: a transition at `k` = 5 = `e + d` with `e` = 3,
with no pad edge to witness it. The carve-out excludes cycles 3, 4 and 5 and the condition starts
at cycle 6, whose value is `prot_in` during cycle 4 and whose predecessor's is `prot_in` during
cycle 3 — both values the trace supplied.

**Note**: the carve-out is stated over the **pair** of cycles the condition compares, `k` and
`k-1`, and not over the window alone, because each end of the window needs one of the two. The
transition the window's own cycles produce is the one *out of* it, at `k` = `e + d`, whose
predecessor `e + d - 1` is the window's last cycle and whose own value is the first the trace
determined — a carve-out reading only "`k` is not in the window" would leave exactly the
counterexample above in contract. `d` is fixed at 2 over the window rather than read per cycle,
which costs one cycle at depth 1 and is deliberate. Only a stage still holding the value reset
loaded is unwitnessed: the first stage holds it during cycle `e` alone and the second during
cycles `e` and `e + 1`, so at depth 1 the window is cycle `e` by itself and cycle `e + 2` would
be checkable. Depth 2 is taken for both because `SEQ-RST-003` leaves depth 2 selected over the
window's cycles — the 0 it puts on `SDEPTH` at edge `e + 1` is the depth that pin carries during
cycle `e` (`README.md`, **Timing**; `top.md`, **Definitions**, *Cycle c*) — so depth 1 inside the
window needs a host write landing there, and because a `d` read per cycle would give the window a
length that a selection changing inside it could move — one cycle is the cheaper of the two.
Nothing this requirement forbids escapes the check by it: the cycle given up is `e + 2` for a
`clear` edge `e` and only at depth 1, and a design that reloads, clears or stops clocking a stage
on a depth write does the same thing at every later cycle, where the Acceptance's arbitrary
`SDEPTH` schedule on an arbitrarily toggling pad reaches it. The other end of the window is an
interior `clear` edge: with `clear` wired to the stages the synchronised value transitions *into*
the loaded value at `k` = `e`, out of a pre-`clear` pad value, which is equally unwitnessed, and
only "`k` is not in the window" excludes it. Cycles wholly before a `clear` edge stay in contract:
both ends of such a pair are pad-derived and the witness lies inside the trace, which is why the
carve-out is the pair and not everything up to the last `clear` edge. Issue **#109** reported this
defect and is closed by the clause (its trace mis-stated the second stage's cycle-4 value as 1,
which puts the transition at `k` = 5 and not `k` = 4; the defect it reported is the one fixed
here).

**Note**: what a depth write may do is cost the core a pad value (2 → 1 skips one cycle of
history) or repeat one (1 → 2 stalls for one cycle). What it may not do is show the core a value,
or an order, the pad never carried: a corrupted bit on a sampled data line, or a phantom edge on
a pin a sequencer branches on. The window `j + 1 ≤ k ≤ j + 2` is `L_in` at its two legal values
(`TOP-LAT-002`), so the natural implementation — two chained flip-flops with `SDEPTH` selecting
which one is read — satisfies it under every schedule of depth writes.

### SEQ-PIN-012 — A pin holds its value between writes

**Statement**: the value a sequencer last wrote to a pin of the output pin space, and the
direction it last wrote to a `uio` pin, are held until another write reaches that pin: no
instruction whose groups exclude it, no delay tick, no stall and no change to a group's base or
width writes a pin. A pin that leaves a group because its base or width changed keeps whatever
it was last written. A sequencer's writes are its instructions' and the one the stuffer makes for it,
which falls inside a stall (`SEQ-MAC-005`), and there are no others.

**Acceptance**: a program that drives a pin and then runs instructions whose groups exclude it
leaves the pad carrying the driven value for as long as the program runs; narrowing `OUT_WIDTH`
so that the pin leaves the group does not change the pad.

**Note**: what is held is the written value and direction. The *pad* is the composition of that
value with `OD` (`SEQ-PIN-007`) and `OINV` (`SEQ-PIN-008`), so a configuration write to either of
those for a pin does change what the pad carries without any sequencer writing the pin — which is,
the stuffer's write (`SEQ-MAC-005`) and reset aside, the only way a pad moves without an
instruction, and the reason this requirement is stated on the
written value rather than on the pad.

**Note**: `TOP-LAT-001` requires its output register to hold the *final* value, the composition
included, so that register is re-captured at any edge at which either input of the composition
changes — a write to the pin, or a write to that pin's `OD` or `OINV`. There is no second
register and `L_out` stays 1 (`SEQ-PIN-013`). `TOP-RST-002`, `TOP-RST-003` and `TOP-RST-007` pin
what it holds out of reset.

### SEQ-PIN-013 — A pin write adds no latency of its own, and `MOV pins, pins` is a path of `N` = 0

**Statement**: the value an instruction applied at edge `e` writes to a pin is composed — group
mapping, side-set precedence, open drain, output invert — combinationally and captured by
`TOP-LAT-001`'s output register at edge `e`, so the pad carries it during cycle `e`. The
sequencer adds no register of its own before that one. Consequently `MOV pins, pins` is a core
path from a synchronised input pin to an output pin whose own cost is `N` = **0** cycles, in the
sense `TOP-LAT-002` and `TOP-LAT-004` require the providing block to state: a pad value carried
during cycle `c` on a pin of depth `d`, read by a `MOV pins, pins` applied at edge `c + d + 1`,
is on the destination pad during cycle `c + d + 1`.

**Acceptance**: in the generated Verilog no flip-flop sits between the instruction decode and
`TOP-LAT-001`'s output register on any pin path; and a cocotb test running `MOV pins, pins` in a
loop with `tick_en` held at 1 observes the destination pad change exactly `d + 1` cycles after
the source pad, at `d` = 2 and at `d` = 1.

**Note**: `TOP-LAT-002`'s Acceptance asks a check to "name the path it used and the `N` that
path's own block states", and says "no requirement in this file provides a path, so no check may
assume `N` = 0". This requirement provides one and states its `N`, so a check that names it is
not assuming anything. `TOP-LAT-002`'s Note reasons that "a sequencer program that samples a pin
and drives a pin spends at least one cycle doing it" — true of the three-instruction route
(`IN pins, 1`, `MOV osr, isr`, `OUT pins, 1`, which spends 2 ticks on it) and not of
`MOV pins, pins`, which is one instruction and reads and writes within its own tick. A Note is
explanatory and never a check (`README.md`), so nothing normative moves and that route's 2 ticks
are this Note's arithmetic rather than a stated `N`: `MOV pins, pins` is the one path this
requirement states an `N` for, and it is the one a check may name under `TOP-LAT-002`, whose
Acceptance asks for "the `N` that path's own block **states**". A check wanting the
three-instruction route needs `TOP-LAT-002`'s `N`-free form, or an issue against this file asking
it to state that route's cost in cycles — the 2 above is in ticks, which are cycles only while
`tick_en` is 1 at every edge (**Definitions**, *Tick edge*; `SEQ-EXE-001`).

**Note**: this is the longest combinational path in the block by construction — pad to chain
output to invert to rotate to `MOV` to group mux to open drain to output invert to register —
and the designer owns whether it closes timing at 20.833 ns (`TOP-CLK-002`). A design that
cannot close it has to say so against this requirement rather than add a register quietly, which
would move every number in `top.md`'s **Named constants** table.

### SEQ-PIN-014 — The six output-only pins have no direction

**Statement**: indices 8 to 13 of the output pin space — `uo_out[1]`, `uo_out[2]` and
`uo_out[4:7]` — have no output enable, because `uo_out` has none (`TOP-RST-007`). A write to
their directions, through `SET pindirs`, `OUT pindirs`, `MOV pindirs` or a side-set with
`SIDE_PINDIRS` = 1, is discarded for those indices and changes nothing; their `OD` bit does not
exist and `SEQ-PIN-007` does not reach them. Their values and their `OINV` behave exactly as a
`uio` pin's.

**Acceptance**: a `pindirs` write through a group covering those indices changes no pad and no
other pin's direction; a value write through a group covering them drives them, inverted where
`OINV` = 1.

### SEQ-PIN-015 — No trace output is specified

**Statement**: `TOP-PIN-006` admits "the pin array and the trace outputs of `SEQ-*`" as drivers
of `uo_out[7:4]` and `uo_out[2:1]`. This file specifies the pin array and **no trace output**:
no `SEQ-*` requirement here drives any pin by any route other than the output pin space of
`SEQ-PIN-001`.

**Acceptance**: `uo_out[7:4]` and `uo_out[2:1]` are driven by the output pin space of
`SEQ-PIN-001` and by nothing else, which is also what makes `TOP-RST-007`'s Acceptance — those
six pins low until `SEQ-*` changes one of them — checkable against a design built from this file.

**Note**: a trace output would be a second driver of those six pins and would need its own
precedence rule against `SEQ-PIN-006`'s. Nothing in `spec/workloads/` asks for one, and adding it
later is a behaviour change to this file rather than a gap in it.

### SEQ-MAC-001 — What this block may assume of the MAC inputs

**Statement**: in every trace presented to a checker of this block, at every edge and for every
sequencer `s`: where its `trap` = 1 or its `stf_we` = 1 is sampled, its `tick_en` = 0 is sampled too;
and its `stf_we` = 1 is sampled only at edges at which `clear = 0`, its `srst = 0` and its `run = 1`
are sampled. The MAC inputs carry no other constraint.

The **bypass values** of the MAC inputs are `chn_out_pins` = `{0, chn_out_bit}`, `chn_in_bit` =
`chn_in_pin`, and 0 on `stf_we`, `trap`, `trap_pc`, `irq_set` and `claim_ref`.

**Acceptance**: every harness for this block drives its MAC inputs within the two bounds, and cites
`SEQ-MAC-001` in a comment where it does. In the chip the bounds are `MAC-CLK-006`'s and
`MAC-STF-003`'s to keep, and their checks live there. An Acceptance line of this file that does not
name one of the seven inputs above is run with that input at its bypass value; `SEQ-EXE-006`'s,
which drives them all, is the exception.

**Note**: the bounds are what keep a trap and a stuffed bit from meeting an instruction. No
instruction is applied and no side-set is written at an edge with `tick_en` = 0, so neither needs a
precedence rule against them. A trap and a stuffed bit may fall at one edge, and each then does what
its own requirement says.

**Note**: at the bypass values every requirement of this file reads as it would with no `SEQ-MAC-*`
requirement in it: `{0, chn_out_bit}` is what `W[1:0]` holds for an `OUT pins, 1`, and `chn_in_pin`
is `S[0]` for an `IN pins, 1`. They are also what `MAC-*` drives out of reset (`MAC-CHN-003`,
`MAC-RST-001`), so a program that uses no MAC unit runs the same whether the units are wired to
these ports or the ports are tied to these values.

**Note**: a bit goes out to the chain and comes back within one cycle. `chn_out_pins` depends on
`chn_out_bit`, and `chn_in_bit` on `chn_in_pin`, in the same cycle and through no flip-flop
(`MAC-CHN-004`), so a harness that models the units answers within the cycle. There is no
combinational loop: nothing this block drives on `chn_out`, `chn_out_bit`, `chn_in` or `chn_in_pin`
depends on `chn_out_pins` or `chn_in_bit`.

### SEQ-MAC-002 — An `OUT pins, 1` goes through the chain

**Statement**: at the tick edge at which an `OUT` with `dst` = `3'd0` (`pins`) and `n` = 1 is
applied, `chn_out` = 1 and `chn_out_bit` = `V`, the bit `SEQ-OUT-001` takes from `OSR` after any
autopull due at that edge. At that same edge `OUT` group pin 0 takes `chn_out_pins[0]` and group pin
1 takes `chn_out_pins[1]`, each where it is below `OUT_WIDTH`; every other pin of the group takes 0,
as `SEQ-OUT-003` gives it. The shift of `OSR` and the count in `osc` are `SEQ-OUT-001`'s, unchanged.

`chn_out` = 0 at every other edge: among them an edge at which such an `OUT` is blocked
(`SEQ-OUT-004`), and the edges of an `OUT` with another `n` or another `dst`, of a `SET pins` and of
a `MOV pins`, none of which reads `chn_out_pins`. `chn_out` does not depend on `OUT_WIDTH`: with an
empty group the bit is still presented. The value of `chn_out_bit` where `chn_out` = 0 is not
constrained.

**Acceptance**: with `OUT_WIDTH` = 3 and `chn_out_pins` driven to each of its four values for each
value of `V`, an `OUT pins, 1` applied at edge `e` gives `chn_out` = 1 and `chn_out_bit` = `V` at
edge `e`, and the group's three pins read `chn_out_pins[0]`, `chn_out_pins[1]` and 0 at edge `e+1`;
at `OUT_WIDTH` = 1 only group pin 0 changes, and at 0 no pin does while `chn_out` still reads 1.
With `AUTOPULL` = 1 and an empty TX FIFO, an `OUT pins, 1` that has to refill gives `chn_out` = 1 at
one edge only, the one at which it is applied, with the first bit of the refilled word. An `OUT
pins, 2`, an `OUT x, 1`, a `SET pins` and a `MOV pins` each leave `chn_out` at 0 and ignore
`chn_out_pins`.

**Note**: a chain bit is one bit because the units are bit-serial. An `OUT pins, 2` is a parallel
write and passes them by, which is how JTAG and a program that drives `{D+, D−}` itself use it.

### SEQ-MAC-003 — An `IN pins, 1` takes its bit from the chain

**Statement**: `chn_in_pin` is, at every edge and whether or not an instruction is applied there,
bit 0 of the input pin value of `SEQ-PIN-003`. At the tick edge at which an `IN` with `src` = `3'd0`
(`pins`) and `n` = 1 is applied, `chn_in` = 1 and the bit that enters `ISR` is `chn_in_bit`; the
direction of the shift, the count in `isc` and any autopush are `SEQ-IN-001`'s, unchanged. `chn_in`
= 0 at every other edge: among them an edge at which such an `IN` is blocked by an autopush
(`SEQ-REG-006`), and the edges of an `IN` with another `n` or another `src` and of a `MOV …, pins`,
none of which reads `chn_in_bit`.

**Acceptance**: with `chn_in_bit` driven to both values against each value of the pin at `IN_BASE`,
an `IN pins, 1` applied at edge `e` gives `chn_in` = 1 at edge `e`, and `ISR` at edge `e+1` holds
`chn_in_bit` at the end `ISR_DIR` puts it; the word an autopush drives on `rx_data` at that edge
holds it too. An `IN pins, 1` blocked on a full RX FIFO gives `chn_in` = 1 at one edge only, the one
at which it is applied. An `IN pins, 2`, an `IN y, 1` and a `MOV x, pins` leave `chn_in` at 0 and
read the pins and registers themselves. `chn_in_pin` follows the pin at `IN_BASE` at every edge,
with the sequencer running, stalled and parked, and is 0 at `IN_WIDTH` = 0.

**Note**: `chn_in_pin` is driven at every edge because the stuffer samples a stuffed bit at an edge
at which no `IN` is applied (`MAC-STF-004`).

### SEQ-MAC-004 — `pin_in`, the input pins as the MAC units see them

**Statement**: `pin_in[i]` at edge `e`, for `i` from 0 to 12, is the value a `WAIT 1, pin i` applied
or blocked at edge `e` tests: input pin `i` after its synchroniser chain at the depth `SDEPTH`
selects and after its input invert. `pin_in[15:13]` = 0. No `IN_BASE`, no `IN_WIDTH` and no
sequencer's state affects it.

**Acceptance**: with each pad toggled in turn, a pad value carried during cycle `c` reads on `pin_in`
at edge `c + d + 1`, `d` being the depth that pin's `SDEPTH` selects, at that pin's own index and at
no other, complemented where `IINV` = 1; and `pin_in` is the same for every `IN_BASE` and `IN_WIDTH`
of every sequencer.

### SEQ-MAC-005 — The stuffer writes the `OUT` group

**Statement**: at an edge at which sequencer `s`'s `stf_we` = 1 is sampled, `OUT` group pin 0 of `s`
takes `chn_out_pins[0]`, group pin 1 takes `chn_out_pins[1]`, each where it is below `OUT_WIDTH`,
and every other pin of the group takes 0: the write an `OUT pins, 1` of `s` would make at that edge
(`SEQ-MAC-002`). It is a write by sequencer `s`, so `SEQ-PIN-006` ranks it by `s`'s index and
`SEQ-PIN-012` holds it, and it reaches the pad with the latency of any other pin write
(`SEQ-PIN-013`). It changes nothing else: no `PC`, no `X`, `Y`, `OSR`, `ISR` or shift counter, no
pin direction and no outstanding delay, and `chn_out` = 0 at that edge. It is not an instruction, so
`SEQ-ENC-007` does not suppress it: it is made at a reserved `SIDE_WIDTH` as at any other.

**Acceptance**: with `stf_we` = 1 for sequencer 1 at edge `e` alone and `tick_en` = 0 there,
`OUT_WIDTH` = 3 and each value of `chn_out_pins`, that group's three pins read `chn_out_pins[0]`,
`chn_out_pins[1]` and 0 from edge `e+1` on, while the sequencer's `pc` and `stall` run as they would
with `stf_we` = 0 and `chn_out` = 0 at edge `e`; a 32-bit word being shifted out loses no bit to it.
Where sequencer 0 or sequencer 2 applies a `SET pins` over the same pin at edge `e`, the pin takes
sequencer 0's value in the first case and the stuffer's in the second. The same write is made at
`SIDE_WIDTH` = `3'd6`.

### SEQ-MAC-006 — The deadline timer's trap

**Statement**: a **trap edge** of sequencer `s` is an edge at which `clear = 0`, its `srst = 0`, its
`run = 1` and its `trap = 1` are sampled. At a trap edge at edge `e`:

- `PC` takes `trap_pc`: `pc` = the value `trap_pc` carried at edge `e`, at edge `e+1`;
- the presented instruction is **abandoned**: whatever blocked it, it is never applied, and any delay
  tick outstanding does not elapse;
- from edge `e+1` the sequencer is at the start of the instruction at `trap_pc`. That instruction has
  had no tick edge, even where `trap_pc` is the address `PC` already held, so the first tick edge
  after edge `e` is its first tick edge in the sense of `SEQ-ENC-005` and `SEQ-IRQ-003`.

Nothing else changes on account of the trap: `X`, `Y`, `OSR`, `ISR`, `osc`, `isc`, every pin and
direction, every configuration field and the FIFOs stand, and so does what the abandoned instruction
had already written, its side-set and the flag write of an `IRQ set k wait` among it. This
requirement overrides every requirement of this file that holds `PC`, a delay or a blocked
instruction until a tick edge or a condition.

An edge at which `trap` = 1 is sampled and which is not a trap edge changes nothing on account of
`trap`: while `run` = 0, `PC` holds (`SEQ-EXE-005`), and where `clear` = 1 or `srst` = 1 the reset
decides (`SEQ-RST-001`, `SEQ-RST-007`).

**Acceptance**: with `trap` = 1 and `tick_en` = 0 at edge `e` alone, `pc` = `trap_pc` at edge `e+1`,
`stall` = `4'b0001` at edge `e`, `tx_pop`, `rx_push`, `maccfg_we`, `chn_out` and `chn_in` are 0 at
edge `e`, and the instruction at `trap_pc` is applied at the first tick edge after edge `e` with its
side-set written there. This is run from each of these states: blocked in a `WAIT`, a `PUSH`, a
`PULL`, an `OUT` waiting on autopull, an `IN` waiting on autopush and an `IRQ set k wait`, each on a
condition that never comes true; mid-delay; and between two ticks with an instruction about to be
applied. In each, `X`, `Y`, `OSR`, `ISR` and both counters are unchanged at edge `e+1`. With
`trap_pc` = the address of the blocked `IRQ set k wait` itself, the flag it set cleared by the host
at edge `e`, the instruction writes `irq_flags[k]` = 1 again at the first tick edge after `e`. With
`run` = 0 at edge `e` and `trap` held at 1, `pc` holds until the first edge at which `run` = 1 is
sampled, which is the trap edge. With `srst` = 1 at edge `e`, `pc` = 0 at edge `e+1`.

**Note**: there is no ranking of the trap against an instruction's own `PC` write, because no
instruction is applied at a trap edge (`SEQ-MAC-001`). The timer, the edge at which it expires and
the IRQ flag it raises beside the `PC` load are `MAC-TMR-001` to `MAC-TMR-007`; the flag reaches
this block on `irq_set` (`SEQ-IRQ-004`).

### SEQ-RST-001 — Reset: `PC`, and the `run` input this block requires to reset to 0

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `PC` = `5'd0` for
every sequencer, and it stays so until an instruction is applied, which takes `run` = 1
(`SEQ-EXE-005`), or until the deadline timer's trap loads it (`SEQ-MAC-006`). Those
are every writer of `PC` that `SEQ-REG-001` names, reset itself aside. No instruction is applied
at any edge at which `clear = 1` was sampled or while `run` = 0. `run` is an **input** of this
block and its register is `HST-*`'s (issue #9); this
requirement states the value this block requires of it — `run` = 0 at every edge after an edge
at which `clear = 1` was sampled, until the host writes it — and `HST-*` carries the check,
the way `SEQ-RST-004` leaves its pad-side half to `TOP-RST-002`.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, `pc` = 0 at edge `e+1` and
at every edge after it at which the host has not set `run`; and the first instruction applied
after `run` rises is the one at address 0. That `run` itself is 0 at edge `e+1` is `HST-*`'s
check and lives there, since `HST-*` owns the register that drives it.

**Note**: the window starts at the edge **after** an edge at which `clear = 1` was sampled and
excludes the asserting edge itself, here and in `SEQ-RST-002`, `SEQ-RST-003`, `SEQ-RST-004`,
`SEQ-RST-005` and `SEQ-RST-007`. That is what a synchronous reset does, and not a cycle of
latency this file allows itself: `clear` is synchronous and active high (**Interface**,
`TOP-RST-001`), so the flip-flops holding `PC` capture `5'd0` *at* the edge at which `clear = 1`
is sampled, and the value a flip-flop captures at edge `e` is its value at edge `e+1` — "value at
edge `e`" being the value a flip-flop *reading* the signal captures there (`README.md`,
**Timing**; `top.md`, **Definitions**, *Cycle c*, where "carries during cycle `e`" and "value at
edge `e+1`" are the same statement). At edge `e` itself `PC` still carries whatever it carried
when the reset arrived, and no design does better, which is why `README.md`'s **Reset**
convention states this window for the whole directory.

**Note**: so at the asserting edge this requirement pins no value, and that silence is stated
here rather than left to inference. It is this requirement's silence and not the file's: at an
interior `clear` edge `PC` carries whatever that trace's own execution produced, which the
preceding edges' instruction semantics determine (`SEQ-EXE-002`, `SEQ-EXE-005`) and which
`SEQ-EXE-006`'s Acceptance compares against the reference model at that edge like any other, so
nothing here carves the asserting edge out of a check that reaches it. Only at edge 1 of a
presented trace is there no such history, and there what keeps a checker away from `PC` is a trace
anchor (`SEQ-RST-006`) rather than a value requirement. Two requirements reach the asserting edge
with a claim and neither contradicts this one: `SEQ-EXE-002`'s "`PC` changes at no other edge and
by no other amount" is disposed of by this Statement's own "reset itself aside", and
`SEQ-EXE-005`'s register hold is carved out for reset — uncarved it would have `PC` carry at edge
`e+1` what it carried at edge `e`, where this Statement has it carry `5'd0`. What this requirement
itself says at the asserting edge is of that kind rather than of the value kind: no instruction is
applied at an edge at which `clear = 1` was sampled, which is a claim about what reads the state
and not about what the state reads. A requirement asserting `PC` = `5'd0` *at* the asserting edge
would be met by no synchronous reset at all; issue #142 carries that reading across the rest of
the directory.

**Note**: naming the obligation rather than asserting it is the difference between a requirement
a designer can satisfy and one it cannot: nothing this block builds can reset a signal it only
reads. The obligation matters — `SEQ-EXE-005`'s last Note rests `TOP-RST-002` and `TOP-RST-003` on
`run` = 0 out of reset, because a sequencer that ran out of reset would execute whatever
instruction memory powered up holding (`PMM-RST-001`) and could drive a pad before any
configuration write. It is handed to issue #9 on the record there.

### SEQ-RST-002 — Reset: the architectural state and the instruction boundary

**Statement**: at every edge after an edge at which `clear = 1` was sampled, every sequencer has
`X` = 0, `Y` = 0, `OSR` = 0, `ISR` = 0, `isc` = 0 and `osc` = 32, and is **at the start of** the
instruction its `PC` addresses: no delay tick of `SEQ-EXE-003` is outstanding, so `stall[1]` is 0
until that sequencer applies an instruction with a non-zero delay; and that instruction has had
no tick edge, so the first tick edge at which that sequencer is running is its **first tick
edge** in the sense of `SEQ-ENC-005` and `SEQ-IRQ-003`.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, each of the six holds the
value above at edge `e+1`, whatever the sequencer was doing, mid-instruction and mid-stall
included. From a state mid-delay, `stall[1]` is 0 at edge `e+1` and at every edge after it until
the sequencer applies an instruction with a non-zero delay; and from a state in which the
instruction at address 0 had already reached a tick edge before `clear`, an `irq set i wait` at
address 0 is blocked at the first tick edge at which that sequencer is running and writes
`irq_flags[i]` there (`SEQ-IRQ-003`), rather than treating that edge as a later one at which the
flag test alone governs and being applied at it.

**Note**: the outstanding delay and the instruction boundary are in the reset list because both
are observable and neither is one of the six registers above. The delay shows on `stall[1]` and
in the edge at which the next instruction lands; the boundary decides where `SEQ-ENC-005`'s
side-set write and `SEQ-IRQ-003`'s flag write fall, both of which reach `pin_out` and
`irq_flags`. `SEQ-EXE-004` puts `stall` at 0 only *at* the edges at which `clear = 1`,
`srst = 1` or `run = 0` is sampled, which says nothing about the edges after them, and
`SEQ-ENC-005`'s "an instruction that has no predecessor at this `PC`" is a statement about the
trace and not about the state the block powered up in. `SEQ-EXE-006` needs every determinant of `pin_out` pinned from
the anchor of `SEQ-RST-006` onwards, and these two are determinants.

**Note**: `osc` = 32 and not 0 so that the `OSR` is **empty** out of reset rather than holding a
word of zeros that looks full. With `AUTOPULL` = 1 the first `OUT` then blocks until the host
supplies a word (`SEQ-OUT-004`) instead of shifting 32 zeros onto a protocol line. `isc` = 0 is
the mirror image: the `ISR` is empty, and empty for an input register means the counter is 0.

**Note**: the window is `SEQ-RST-001`'s, the asserting edge excluded and for the reason its first
Note gives. `stall[1]` is the one signal here that is pinned at the asserting edge as well, and by
another requirement: `SEQ-EXE-004` puts the whole of `stall` at 0 *at* every edge at which
`clear = 1` is sampled, which is a claim about an output the block drives at that edge and not
about a flip-flop's value, so it is satisfiable there where this requirement's six values are not.
The two compose and no edge from the asserting one onwards is silent about `stall[1]`.

### SEQ-RST-003 — Reset: the configuration registers

**Statement**: at every edge after an edge at which `clear = 1` was sampled, every field of both
**Configuration registers** tables holds 0, and it stays so until the host writes it. By the
encodings there: no group has any pin, no side-set bit is taken from the instruction word, both
shift registers are LSB-first, both thresholds are 32, autopull and autopush are off, no pin is
open drain, no pin is inverted on either side, and every one of the thirteen protocol input bits
synchronises at depth 2 (`TOP-SYN-003`).

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, every field reads 0 at
edge `e+1`; in particular each of the thirteen input bits behaves as depth 2 before any
configuration write, which is `TOP-SYN-003`'s reset default, and no group drives a pin, which is
what `TOP-RST-002` and `TOP-RST-003` require of `uio_oe` and `uio_out` "until a `SEQ-*`
pin-configuration write enables an output".

**Note**: one requirement for both tables and one value for every field, because the encodings
were chosen for it: `SDEPTH` is the one field whose safe default is not its natural zero, and it
is encoded 0 = depth 2 for exactly that reason (`SEQ-PIN-010`). A reader checking reset
behaviour has one number to remember.

**Note**: the synchroniser chains themselves have no required reset value — `TOP-RST-006` — and
this requirement does not give them one. It resets the register that *selects* a stage, not the
stages.

**Note**: the window is `SEQ-RST-001`'s, the asserting edge excluded and for the reason its first
Note gives. What the asserting edge's `SDEPTH` governs is the cycle before that edge, since the
value a field carries during cycle `c` is its value at edge `c + 1` (`README.md`, **Timing**;
`top.md`, **Definitions**, *Cycle c*), and that cycle is outside `SEQ-PIN-011`'s excluded window
and deliberately in contract there. The window itself is this requirement's: the 0 on `SDEPTH` at
edge `e + 1` is the depth a pin synchronises at during cycle `e`, so reset leaves depth 2 selected
over both cycles `SEQ-PIN-011` excludes (`e` and `e + 1`) and its `d` = 2 needs no further ground
— `SEQ-PIN-011`'s **fourth** Note, the one that states the carve-out over the pair of cycles,
gives the same arithmetic. This Note is deliberately the last of the three: three requirements name
"`SEQ-RST-003`'s second Note" and mean the one above it.

### SEQ-RST-004 — Reset: the pins

**Statement**: at every edge after an edge at which `clear = 1` was sampled, every pin of the
output pin space carries 0 and every `uio` pin's direction is 0 — an input — and each stays so
**until** a sequencer writes that pin or that direction (`SEQ-PIN-012`) or the host writes that
pin's `OINV` (`SEQ-PIN-008`), those being the only two writes that can raise either from 0: `OD`
forces a value to 0 and never off it, and neither configuration bit reaches a direction
(`SEQ-PIN-007`). This is
`TOP-RST-002`, `TOP-RST-003` and `TOP-RST-007` read at `pin_out` and `pin_oe` — the outputs of
`TOP-LAT-001`'s register, which is this block's (**Interface**) — rather than at the pads they
reach, and it holds whatever a sequencer was driving when `clear`
arrived.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, `pin_out` = 0 and
`pin_oe` = 0 at edge `e+1`; the pad-side check is `TOP-RST-002`, `TOP-RST-003` and `TOP-RST-007`
and lives there, since those are the ports it constrains.

**Note**: stated here as well as in `top.md` because the register is this block's to clear and
the top level's to observe, and because `TOP-RST-007`'s Note defers to this file for "whatever
configuration `SEQ-*` places before it". `SEQ-RST-003` is what makes that composition 0: with no
invert and no open drain configured, a cleared value register reaches the pads as 0.

**Note**: the window is `SEQ-RST-001`'s, the asserting edge excluded and for the reason its first
Note gives, and it is the same window as the three requirements this one is read from:
`TOP-RST-002`, `TOP-RST-003` and `TOP-RST-007` each pin their port "at every edge after an edge at
which `clear = 1` was sampled" too, so the two files agree edge for edge and the composition needs
no slack. `TOP-LAT-001`'s register is this block's (**Interface**), so the asserting edge is the
same edge at `pin_out` and `pin_oe` as it is at the pads, and it is outside the window at both.

### SEQ-RST-005 — Reset: the IRQ flags

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `irq_flags` =
`8'h00`, and `irq_flags[i]` stays 0 **until** a sequencer applies an `IRQ` with `clear` = 0 and
`i` selecting it (`SEQ-IRQ-002`) or reaches the first tick edge of an `IRQ set i wait`
(`SEQ-IRQ-003`), or `irq_set[i]` = 1 is sampled at an edge at which `clear` = 0
(`SEQ-IRQ-004`). Reset raises no interrupt and completes no handoff.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, `irq_flags` = 0 at edge
`e+1` and at every edge after it until one of the three named writes, including from a state in
which a sequencer was blocked in an `IRQ set i wait`.

**Note**: the window is `SEQ-RST-001`'s, the asserting edge excluded and for the reason its first
Note gives. At the asserting edge `irq_flags` carries the flags a sequencer or the host last set,
and nothing here clears them there: reset is one of the six writers of `irq_flags[k]`
`SEQ-IRQ-004` names, and a writer at edge `e` is what makes the flags 0 at edge `e+1`.

### SEQ-RST-006 — Traces begin in reset

**Statement**: in every trace presented to a checker of this block, `clear = 1` is sampled at
edge 1, at edge 2 and at edge 3 of that trace. A harness *presents* a trace to a checker from a
chosen edge of its run onwards: that edge is edge 1 of the presented trace, and at no earlier
edge of the run does that checker read a `SEQ-*` check. A harness may hold `clear` for longer;
the anchor is those three edges.

**Acceptance**: every harness for this block establishes the anchor — a simulation harness as the
reset it drives before it reads any check, a formal harness as an assumption its proofs take, and
the executable reference model (PLAN.md) as the state it starts from — and cites `SEQ-RST-006` in
a comment where it does, as PLAN.md's definition of done asks of a trace anchor. The check that
takes it as an assumption is `SEQ-EXE-006`, whose two runs are traces this requirement admits and
whose model-against-RTL comparison runs from edge 2. A harness that presents a trace this
requirement does not admit reports a correct design as failing rather than letting a wrong one
pass: with `clear` sampled at edge 1 alone, and on a design whose chain stages `clear` does not
reach — which `TOP-RST-006` permits and `SEQ-RST-003`'s second Note confirms this file does not
forbid — an instruction applied at edge 2 reads a second stage whose value came from before
edge 1, so two runs agreeing on every input of `SEQ-EXE-006` still differ on `pin_out`. The check
is therefore on the harness and
is read there: a harness whose initial `clear` run is shorter than three edges, or which reads a
`SEQ-*` check at an edge before that run has ended, fails this requirement whatever the design
does.

**This requirement has no emet block, and must not be given one** — beyond the two file-wide
reasons of `README.md`, "Why `seq.md` is prose", which reach it as they reach every requirement
here. Its check *is* the constraint rather than a property the block owes, which is test 2 of
`README.md`, "Which check a requirement gets": emet has no `assume` (`emet.md`, "What emet is,
and what it is not"), and the Statement quantifies over the traces a harness presents rather than
describing one trace, which no property inside a trace can see — test 1 as well.
`uart_tx.md`'s `UTX-RST-002` is the same shape and says the same of itself.

**Note**: three edges, and the third is the one that is not obvious. One `clear` edge is enough
for every register this file resets: `SEQ-RST-001` to `SEQ-RST-005` hold "at every edge after an
edge at which `clear = 1` was sampled", so after a single asserted edge the architectural state,
the configuration, the pins, the IRQ flags, the outstanding delay and the instruction boundary
all read their reset values. The other two edges are for the synchroniser chains, which that
reset does not reach. A chain's stages are clocked at every edge, the first from `prot_in` and
the second from the first (`SEQ-PIN-011`), so the second stage's output during cycle `c` is
`prot_in`'s value during cycle `c-2` and is a function of the trace only from cycle 3 on. No
instruction is applied at an edge at which `clear = 1` was sampled (`SEQ-RST-001`), so with the
anchor at three edges the earliest applied instruction is at edge 4, and an instruction applied at
edge `e` reads the synchronised value during cycle `e-1` (`SEQ-IN-003`) — cycle 3, the first
cycle at which both stages carry a value the trace supplied. Two edges would not do: the earliest
applied instruction would be at edge 3, reading cycle 2, where the second stage still carries
`prot_in` from cycle 0 — before the trace. Depth 2 is the deepest chain this file configures
(`SEQ-PIN-010`) and the reset default (`SEQ-RST-003`, `TOP-SYN-003`), so three is also the floor
for every `SDEPTH`.

**Note**: three edges is the floor under **both** wirings `TOP-RST-006` leaves open, and this
requirement depends on neither, as that one requires of every requirement in this directory. The
one requirement here that the anchor would otherwise have made depend on the wiring is
`SEQ-PIN-011`, whose witness condition has no witness inside the trace over the window
`TOP-RST-006` leaves unconstrained; it carries that requirement's carve-out for exactly this
reason, so no requirement in this file reads a synchronised value that wiring decides. Where
`clear` does not reach the stages, the arithmetic above applies and the chain outputs are a
function of `prot_in` within the trace from cycle 3. Where `clear` does reach them, both stages
read 0 during cycles 1 to 3 and are a function of the trace from cycle 1 — the anchor is longer
than that wiring needs and costs it nothing. Either way, the first applied instruction, at edge 4,
reads a synchronised value the trace determined, which is all `SEQ-EXE-006` asks and all a harness
has to establish; which of the two values it reads is a property of the design and is not
constrained here.

**Note**: the floor of three edges is not a claim about how long this block takes to reset, and
the numbers are not to be reconciled. One asserted edge reaches the reset state, which is what
`SEQ-RST-001` to `SEQ-RST-005` each assert at edge `e+1`; the other two edges buy a trace in
which the chain outputs are a function of `prot_in` within it. Giving the stages a reset value
instead is not this file's to choose: `TOP-RST-006` has already decided that no property
constrains a synchroniser stage, and `SEQ-RST-003`'s second Note records that this file does not
give them one.

**Note**: the anchor does not weaken `SEQ-RST-001` to `SEQ-RST-005`, or `SEQ-RST-007`. Each of
those is about an *interior* edge `e` — a `clear` edge for the first five, an `srst` edge for
`SEQ-RST-007` — and each Acceptance line says "from any state": the state the trace builds for
itself between edge 4 and edge `e`, which is every state those requirements need and is reachable
under this anchor. `SEQ-RST-007`'s `clear` = 0 is likewise scoped to the window it observes, which
begins at that interior edge and not at edge 1. `SEQ-PIN-010`'s and `SEQ-PIN-011`'s stimuli are
interior for the same reason: the cycles they name are relative to a depth write the harness
places, not to edge 1.

### SEQ-RST-007 — `srst`: one sequencer held in reset

**Statement**: each **run** of sequencer `s`'s `srst` — a maximal set of consecutive edges at which
its `srst = 1` is sampled — opens a **value window** of its own, and a trace with more than one run
has one window per run: the window's first edge is the edge after the run's first edge, and its last
edge is the first edge after that run at which that sequencer's `srst = 0` is sampled, so a run of
`n` edges opens a window of `n` edges — every edge of the run but its first, plus the edge after the
run. In a trace whose `srst` does not fall again that window has no last edge and runs to the end of
the trace. At every edge of such a value window, sequencer `s` holds the state `SEQ-RST-001` and
`SEQ-RST-002` give it after `clear`: `PC` = `5'd0`, `X` = 0, `Y` = 0, `OSR` = 0, `ISR` = 0,
`isc` = 0, `osc` = 32, and it is at the start of the instruction its `PC` addresses, with no delay
tick of `SEQ-EXE-003` outstanding and that instruction having had no tick edge — so the first tick
edge at which that sequencer runs after its `srst` falls is that instruction's **first tick edge**
in the sense of `SEQ-ENC-005` and `SEQ-IRQ-003`. A window's last edge is the last edge at which this
requirement constrains that state on account of the run that opened that window: where `clear`, `run`
and `tick_en` make that edge a tick edge and `SEQ-EXE-004` stalls nothing there, the instruction at
address 0 is applied at it and reads the `PC` = `5'd0` the window gives it, and at every edge after
that window and before the window the next run of that sequencer's `srst` opens — the rest of the
trace where that run is the last one — this requirement constrains that state not at all: what it
carries there is whatever this file's instruction semantics produce, held between applied edges by
`SEQ-EXE-001` and `SEQ-EXE-002` where that sequencer's `run` = 1 and `clear` = 0, by `SEQ-EXE-005`
where its `run` = 0 is sampled, and reset by `SEQ-RST-001` and `SEQ-RST-002` where `clear` = 1 is,
which is a change at some edges and `5'd0` still at others. From the first edge of the next run's
window it is this requirement again, and so run by run for as many runs as the trace has: neither end
is ever read over the whole trace, and in the two-run trace of the third Note below this requirement
is the one that puts `PC` = `5'd0` at edge 8, past the window {6} that the first run opened. The
second Note below works the four cases through. Within a window sequencer `s` holds those values
against every writer of them this file names, the deadline timer's trap included
(`SEQ-MAC-006`), that trap being the one writer of `PC` that is not an instruction (`SEQ-REG-001`).
Separately, and at every edge at which that sequencer's `srst = 1` is sampled — each run's first
edge, at which this requirement pins no value, included — such an edge is not a tick edge of
sequencer `s` (**Definitions**), so no instruction of it is applied there whatever its `run`
carries, and its `stall` = `4'b0000` (`SEQ-EXE-004`). `srst` resets that sequencer's architectural
state and **nothing else**: it is a writer of no field of either **Configuration registers** table
(`SEQ-RST-003`), of no pin value and no pin direction (`SEQ-RST-004`, `SEQ-PIN-012`) and of no bit
of `irq_flags` (`SEQ-RST-005`, `SEQ-IRQ-004`), so each of those keeps the value it held, and the
closed writer lists of `SEQ-IRQ-004` and `SEQ-PIN-012` are unchanged by this requirement. `srst` is
an **input** of this block and its register is `HST-*`'s (`HST-CTL-002`, issue #9), which states
this effect as the obligation it places here and leaves the check to this requirement; what that
register itself holds, and that it reads 0 out of `clear`, is `HST-CTL-002`'s own check.

**Acceptance**: from any state, a cocotb test that holds sequencer `s`'s `run` = 1 and
`tick_en` = 1, holds `clear` = 0 over the window it observes, and raises that sequencer's `srst`
mid-instruction and mid-stall observes two things over two windows one edge apart. At every edge of
every value window the Statement defines — each run's first edge excluded, the first edge after each
run at which `srst` = 0 is sampled included: its `pc` = 0, and its `X`, `Y`, `OSR`, `ISR`, `isc` and
`osc` the values of the Statement. At every edge at which its `srst` = 1 is sampled, each run's
first edge included: its `stall` = `4'b0000` and its `tx_pop`, `rx_push`, `maccfg_we`, `chn_out` and
`chn_in` all 0. Over
both windows every configuration field still reads what the host wrote before the reset. For the
three shared ports the check is run two ways, as `SEQ-EXE-005`'s Acceptance runs its: with every
other sequencer's `run` = 0 and `irq_host_clr` = 0, `pin_out`, `pin_oe` and `irq_flags` are
unchanged across the edges at which its `srst` = 1 is sampled, the pins that sequencer's groups were
driving and a flag it had set included; and with another sequencer running and `irq_host_clr`
driven, every change on those three is accounted for by that sequencer's program (`SEQ-PIN-006`,
`SEQ-PIN-012`), by the stuffer's write for it (`SEQ-MAC-005`) or by `SEQ-IRQ-004`, which the
reference model of `SEQ-EXE-006` settles edge by edge. At the first edge after a run at which `srst`
= 0 is sampled, that sequencer applies the instruction at address 0 and writes its side-set there
(`SEQ-ENC-005`), and `X`, `Y`, `OSR`, `ISR`, `isc` and `osc` are the values above until it changes
them. The same test with that sequencer's `run` = 0 throughout — the order a host parks and then
resets in — reads its `pc` = 0 over the same value window and applies nothing until the host sets
`run` (`SEQ-EXE-005`).

**Note**: the value window is open at its start and closed at its end, and both ends are cycle-exact
because a designer and a verifier have to agree on them. It is open at its start because this is a
synchronous reset of that sequencer's state flip-flops: they capture the values above *at* the edge
at which `srst` = 1 is sampled, and what a flip-flop captures at edge `e` is its value at edge `e+1`
(`SEQ-RST-001`'s first Note), so at a run's first edge the state still reads what the sequencer was
doing. It is closed at its end because the capture at a run's last `srst` = 1 edge is read at the
edge after it, which is the first edge after that run at which `srst` = 0 is sampled: the reset
values are owed at that edge, which is why the instruction at address 0 reads the `PC` = `5'd0`
there — a tick edge where `clear`, `run` and `tick_en` allow — rather than one edge later. A single
asserted edge is therefore enough: the window it opens is the one edge after it, which is that same
first `srst` = 0 edge.

**Note**: past a window's last edge, and before the window the next run of that sequencer's `srst`
opens, this requirement requires nothing of that state, neither that it change nor that it hold.
Which it does is settled elsewhere and depends on the trace. Where the window's last edge is a tick
edge and the instruction at address 0 is applied there, the instruction's own semantics give the
state at the edge after it, which for `jmp 0` is `PC` = `5'd0` again. Where that instruction is not
applied at that edge, which requirement holds the state turns on why it was not, and `SEQ-EXE-005`
is the authority for one of the four cases and not for the others. With that sequencer's `run` = 0
and its `clear` = 0 sampled there it is `SEQ-EXE-005`'s hold; an edge sampling `run` = 0 and
`clear` = 1 together falls in this case and in the `clear` = 1 case below both, and "reset aside" is
what sends it to the latter — `SEQ-RST-001` and `SEQ-RST-002` decide such an edge whatever `run`
carries. With its `run` = 1 and `clear` = 0, at an
edge `tick_en` = 0 makes no tick edge of it (**Definitions**) or at which `SEQ-EXE-004` stalls that
instruction, neither of `SEQ-EXE-005`'s triggers is sampled there, so it says nothing about that
edge: what holds the state is `SEQ-EXE-002`'s "`PC` changes at no other edge and by no other amount"
for `PC` and `SEQ-EXE-001`'s "at the applied edge, and at no other edge" for `X`, `Y`, `OSR`, `ISR`
and both shift counters, which between them confine an instruction's state effects to the edge at
which it is applied — and that is not this edge — leaving the deadline timer's trap, a writer of
`PC` alone, as the one writer of any of them this file names besides an instruction and reset
(`SEQ-REG-001`, `SEQ-MAC-006`). With `clear` = 1
sampled there `SEQ-EXE-005`'s hold is the wrong authority for the opposite reason — the edge is in
its trigger, but its register-hold clause is carved out for exactly this case (its first Note) — and
what gives the state at the edge after it is `SEQ-RST-001` and `SEQ-RST-002`, whose own windows open
there and put `PC` = `5'd0` and the other six at their reset values. The Acceptance exercises the
`run` = 0 order deliberately: the `pc` = 0 it reads past the window is `SEQ-EXE-005`'s doing, not
this requirement's.

**Note**: both ends are scoped to the run that opened the window, and never to the trace, because
a trace may reset a sequencer more than once: nothing in this file bounds the number of runs, and
`SEQ-EXE-006`'s Acceptance randomises the input traces its `srst` lives in. Take `srst` sampled 1
at edges 5 and 7 and 0 at edges 6 and 8. There are two runs and two one-edge windows, {6} and
{8}: `PC` = `5'd0` at edges 6 and 8, and nothing is required of it at 5 or 7. Read with a
trace-global end the same sentence would name one edge for both runs and be wrong either way —
ending at edge 6 drops a window the design does meet, and stretching from 6 to 8 as one window
would demand `PC` = `5'd0` at edge 7, where a conforming design has `PC` = 1 because edge 6 was a
tick edge applying the instruction at address 0.

**Note**: the window is `SEQ-RST-001`'s to `SEQ-RST-005`'s and `README.md`'s **Reset** convention,
written for `srst` in place of `clear`, and this requirement is not the stricter of two readings.
It was merged with the asserting edge included (#131) on the ground that a synchronous reset
reaches the state there; it does not, for the reason `SEQ-RST-001`'s first Note gives, and no
design meets the wider shape — issue #142 carries the counterexample and the same narrowing across
the rest of the directory. What `HST-CTL-002` hands this file is the effect `srst` has on this
block's state, not a window one edge wider than a flip-flop can deliver.

**Note**: the two windows of the Statement and of the Acceptance are one edge apart because this
requirement makes claims of two kinds and the kinds carry different windows — a distinction this
requirement draws for itself: `README.md`'s **Reset** convention states the one window and does not
tell a claim about a flip-flop's value from a claim about what the block drives at an edge. The
values are flip-flop contents and are reset *for* a run's first
edge, so they read from the edge after it. "No instruction is applied", `stall` = `4'b0000` and
`tx_pop`, `rx_push` and `maccfg_we` all 0 are claims about what the block does at an edge, which
`srst` = 1 decides at that same edge through *Tick edge* (**Definitions**) — so they hold at a
run's first edge, and they reach no edge at which `srst` = 0 is sampled, the window's last edge
included: there the instruction at address 0 is applied and may pop, push or write `maccfg`. A
sequencer whose `srst` rises therefore retires nothing at that edge or at any later edge of that
run — for as long as its `srst` is held — even though its `PC` still reads where it was: the two
halves together are what keeps a held sequencer from executing out of a stale `PC`.

**Note**: `srst = 0` is a fourth conjunct of *Tick edge* (**Definitions**) rather than a clause
of this Statement, and it is one or the other and never both. Put here, it would have to be read
back into every requirement that reads the term — `SEQ-EXE-001`'s applied edge, `SEQ-EXE-003`'s
delay ticks, `SEQ-EXE-004`'s re-evaluation of a blocked instruction, `SEQ-ENC-005`'s side-set
write and `SEQ-IRQ-003`'s flag write — and the last two are the ones that would be got wrong,
because each lands at an instruction's first tick edge *whether or not it is blocked*, so a held
sequencer would go on driving its side-set pins and setting a handoff flag. In the definition the
exclusion reaches all of them at once, and `clear = 0` is already a conjunct there for the same
reason.

**Note**: so nothing this requirement needs is restated. "No instruction is applied" follows from
the definition of *Applied*, which is a tick edge; the two writes `SEQ-EXE-001`'s last Note
places at an instruction's first tick edge fall at no edge at which that sequencer's `srst` = 1 is
sampled for the same reason; and every other state effect of an instruction is at its applied
edge, so a held sequencer's `tx_pop`, `rx_push` and `maccfg_we` are 0, including the automatic
transfers, which happen only at an edge at which an instruction is applied (`SEQ-REG-005`,
`SEQ-REG-006`). The Acceptance observes those four signals as the visible half of it.

**Note**: what `srst` does not reset is the point of a soft reset rather than an omission. A
sequencer restarts its program without the host re-uploading the configuration that maps its
instructions onto pins (`SEQ-RST-003`), which is the four-write sequence `HST-CTL-002`'s Note
describes. The pins and the IRQ flags are left alone because both are shared between the `N`
sequencers (**Interface**): clearing them would let one sequencer's restart disturb another
sequencer's pin (`SEQ-PIN-006`) or drop a handoff flag the other was waiting on
(`SEQ-IRQ-003`) — a cross-sequencer effect no host writing `SRST` for one sequencer asks for.
A host that wants the pins or the flags cleared has `clear` and the `HST-*` clear path
(`SEQ-IRQ-004`).

**Note**: the "nothing else" half of the Statement is checked two ways for the same reason
`SEQ-EXE-005`'s is, and the two ways are not interchangeable. `pin_out`, `pin_oe` and `irq_flags`
are shared ports of the whole block (**Interface**) with several writers this file specifies, so
"unchanged across the hold" is false of a correct design as soon as another sequencer applies a
`SET pins` (`SEQ-PIN-006`, `SEQ-PIN-012`) or an `IRQ set` (`SEQ-IRQ-002`), or the host clears a
flag through `irq_host_clr` (`SEQ-IRQ-004`), at an edge inside it — all three of which this file
requires at v1's `N` = 4. Quieting the other writers makes the clause literally checkable and is
the run that proves `srst` itself writes none of the three; driving them is the run that covers
the cross-sequencer case this requirement exists for, and there every change has to be accounted
for by a named writer rather than merely absent. Neither run alone discharges the clause.

**Note**: the mirror of `SEQ-RST-001`'s last Note. Nothing this block builds can reset a signal it
only reads, so `run`'s reset value is stated here and checked in `HST-*`; and nothing `HST-*` builds
can reset state it does not hold, so `srst`'s effect on this block's architectural state is stated
there as an obligation and checked here. The two requirements meet at `srst` and `run` and neither
asserts the other's registers.

**Note**: `srst` resets no FIFO and this file specifies none to reset — the FIFOs are `FIF-*`'s
(issue #12, **What this file does not specify**). A sequencer restarted with a word still in its
TX FIFO will `PULL` that word, which `HST-CTL-002`'s last Note records from the host's side.

## Observations

Non-normative. Nothing here is a requirement, nothing here is checked, and a reader who needs a
guarantee should look for an ID above instead.

### Multi-master I2C, with no state and no flag added

Issue #10 settles I2C as **single-master in v1** and forbids a mismatch flag and an
arbitration-loss path, and asks whether the instruction set as specified happens to make
multi-master expressible for free. It does — for three extra instructions, two extra ticks per
bit and no extra state — and `JMP x!=y` is indeed what closes it, though not by the comparison
`Q-006` and `GAP-I2C-005` describe.

**Why the comparison itself does not close.** `GAP-I2C-005` proposes comparing the sampled bit
against the transmitted one. The sampled bit arrives through `in pins, 1`, which accumulates it
into the `ISR` alongside the bits before it, and `mov y, isr` (`SEQ-MOV-002`) yields the whole
accumulation. The instruction set has no mask, no shift by a runtime amount and no single-bit
compare, so a one-bit `X` and an accumulating `Y` cannot be compared. Pushing and clearing the
`ISR` every bit to isolate it would cost more than it saves.

**What closes it** is `JMP pin`, with `JMP x!=y` used as a zero test rather than as the
comparison. Keep the transmitted bit in `X` by splitting `i2c.md`'s
`out pindirs, 1 side 1 [4]` into `out x, 1 side 1` and `mov pindirs, x side 1 [3]`: the same five
ticks, with SDA written one tick later — tick 1 of the bit, inside the three `tVD;DAT` allows —
and the bit now in `X` as well as on the line. Under open drain `X` holds the complement of the
data bit (`SEQ-PIN-007`), so `X` = 0 means the master released SDA, and a low SDA at the sampling
tick then means another master is driving. With `Y` = 0, set once per byte outside the bit loop,
two instructions after the `in pins, 1` test it:

```
    jmp x!=y, no_check          ; X != 0: we drove SDA low, there is nothing to check
    jmp !pin SDA, lost          ; pol = 0: SDA low while we released = arbitration lost
no_check:
```

`JMP pin` carries no delay (`SEQ-ENC-006`), so both are one tick and the bit grows from 10 ticks
to 12. The program has to re-balance `tLOW` and `tHIGH` across the longer bit, which costs
nothing it cannot pay: I2C's timings are minima and maxima rather than a frequency to match, so a
longer bit is a slower legal bus and not a violation — `i2c.md` says as much about 384 kHz. The
same-bit release is a `set pindirs, 0` on the `lost` path. Three extra instructions takes
`i2c_master` from 20 words to 23, inside the 32-word ceiling. SDA has to be one of input pin
indices 0 to 7 for `jmp pin` to reach it (`SEQ-JMP-004`), which it is: both I2C pins are `uio`.

So no hardware is owed, and per issue #10 none is added: no mismatch flag, no arbitration-loss
path, no state. A v2 that wanted multi-master inside 10 ticks per bit would want the flag, and
that is a different instruction set.

### The delay field is wider than any program needs

Issue #10 asks whether any of the five programs uses a delay above 15. None does. Every delay
written in `spec/workloads/` is in this table, with the `SIDE_WIDTH` the program declares:

| Program | `SIDE_WIDTH` | Delay bits available | Largest delay written |
|---------|--------------|----------------------|------------------------|
| `uart_tx` | 0 | 5 | 7 |
| `uart_rx` | 0 | 5 | 10 |
| `spi_master` | 1 | 4 | 2 |
| `i2c_master` | 1 | 4 | 5 |
| `swd_read` | 1 | 4 | 1 |
| `usb_ls_tx` | 0 | 5 | 11 |
| `usb_ls_rx` | 0 | 5 | 6 |

A 4-bit delay/side-set field — `instr[11:8]`, freeing `instr[12]` — carries every row: 11 and 10
fit in four bits at `SIDE_WIDTH` = 0, and 5, 2 and 1 fit in three bits at `SIDE_WIDTH` = 1. The
freed bit would give `JMP` a 6-bit address and 64-word programs, which removes the ceiling that
`Parameters and named constants` calls hard and that SWD's 28 words already touch. It would also
make `SEQ-ENC-006`'s `{pol, —, i[2:0]}` exactly four bits with no don't-care.

Issue #10 reserves the change to the owner and asks for the evidence to be filed rather than
acted on, so this file specifies the 32-word, 5-bit version and the table above is the evidence.
It was filed as issue #103 and the owner decided it there on 2026-12-19: **do not narrow the
field.** The cost is the `PMM-*` area — `WORDS` = 64 doubles `BITS` from 2048 to 4096 flip-flops
(`pmm.md`, **Observations**) — and it would fall due before any program has overflowed 32 words,
while re-encoding would reopen `SEQ-ENC-003`, `SEQ-ENC-006`, `SEQ-ENC-008`, `SEQ-JMP-001`,
`SEQ-REG-001` and `SEQ-EXE-002`. The two escapes from the ceiling are an `IRQ` handoff between
sequencers (`SEQ-IRQ-002`) and park-and-reload (`PMM-PAR-002`, `PMM-PAR-005`). The table above
stays as the evidence for a revisit before the MAS v1 freeze if a concrete program needs more than
32 words; it is not a requirement and nothing is built against it.

## What this file does not specify

Named so that no reader has to infer it from silence:

- **Instruction memory** — its storage, its reset contents, the load path, what a sequencer
  started with an unwritten memory does, and park-and-reload. `PMM-*`, `pmm.md`. This file
  assumes only that the read at `pc` is combinational, which is `PMM-MEM-002` and the reason for
  that block's storage choice.
- **The FIFOs** — geometry, the cycle a pushed word becomes visible to the host, the sticky
  overflow and underflow bits, and the `stalled` and `parked` status bits that report `stall` and
  `run`. `FIF-*`, issue #12.
- **The host register map** — every configuration field's address, the byte order a 16-bit
  instruction word arrives in, the `run` and `srst` controls, including the register each one is a
  bit of and that register's own reset value (`HST-CTL-002`), and `ATTN`: the cause register, the
  mask and the pin's value are `HST-ATN-001` … `HST-ATN-003`, while the conditions behind the
  causes stay with the blocks that own the signals they read — this file's `irq_flags` and
  `FIF-*`'s levels and sticky bits (`TOP-PIN-003`). `HST-*`, issue #9. What `srst` does to this
  block's state is `SEQ-RST-007` and is not deferred.
- **The MAC units** — the tick generator behind `tick_en` and its fractional divider and
  resync, the stuffer's tick stall, the coder, the CRC behind `mac_crc`, which condition each MAC
  flag carries, the five `maccfg` bits, and when the deadline timer expires. `MAC-*`, `mac.md`. What
  this block does with their outputs is `SEQ-MAC-001` … `SEQ-MAC-006`, `SEQ-JMP-005` and
  `SEQ-IRQ-004`, and is not deferred.
- **Sub-tick-aligned sequencer start** — `spi.md`'s 24 MHz split variant needs sequencer B
  released exactly 4 cycles after A, which `IRQ` hands off but does not align. `Q-005`, recorded
  by the study and not proposed; no requirement here provides it.
- **The assembler** — mnemonics, the `.side_set` and `.program` directives, and which encodings
  it must refuse (`SEQ-ENC-006`'s is the one that matters). The listings in `spec/workloads/`
  use a notation this file reads but does not define, apart from how `JMP pin` and `JMP macflag`
  write their polarity (`SEQ-ENC-006`'s Note).
