# MAC-assist units (`MAC`)

Status: **v1, MAS v1.** The six units that do the per-bit work a sequencer has no cycles for — the
tick generator, the deadline timer, the CRC, the bit stuffer, the line coder and the SOP/EOP
detector — and the chain three of them form between the shift registers and the pins.

Five things are the owner's decisions (issue #13) and this file specifies them; it does not
re-derive them: **which six units** there are; **which are per sequencer** (tick generator, timer,
CRC) and **which exist once** (stuffer and coder, claimable; detector); the **16-bit CRC** with the
width a build parameter; the **chain order**; and the **three tick-stall rules** (`MAC-TMR-002`,
`MAC-STF-005`, `MAC-STF-006`).

**This file changes no other block.** Some of its signals have no row in the peer's table yet; they
are marked **†** in **Interface**, and **Open points** lists what each peer has to add before the
unit behind the signal does anything in the chip. Every requirement here is stated over this block's
own ports and registers; where one also says what a sequencer does in response, that half can be
checked only once its open point is applied.

Checks in this file are **prose Acceptance lines throughout**, and that is a decision rather than a
conversion still pending: `README.md`, "Which files carry emet" carries the row, and "Why `mac.md`
is prose" under it works the five tests over the shapes a `MAC-*` Statement takes. There is no
`unit` block, so nothing here compiles to a monitor.

This file states no **Proof bound** (`README.md`, "Proof obligations"), and needs none: an
Acceptance line is not a proof obligation and takes no bound, as that section says.

**Note** paragraphs are explanatory and are never checks, as `README.md` defines them.

## Scope

This file owns:

- `tick_en`, for every sequencer: the fractional divider, the resync on line transitions, and the
  two things that withhold a tick (the stuffer and the trap);
- the five bits of `maccfg`, and the claim and release of the two claimable units;
- the chain: what an `OUT pins, 1` drives and what an `IN pins, 1` shifts in when a unit is on;
- the CRC, stuffer, coder, detector and deadline timer, and the eight `mac_flags`;
- the fields inside the host's MAC configuration region, `0x50` … `0x6F`;
- this block's reset state, and which traces a harness may present to a checker of it.

It does **not** own, and names only across an interface:

| Block   | File     | What it owns that this file reads or writes |
|---------|----------|----------------------------------------------|
| `TOP-*` | `top.md` | The clock and `clear` (`TOP-CLK-001`, `TOP-RST-001`), and the pads. |
| `SEQ-*` | `seq.md` | The instructions and the edge each is applied at (`SEQ-EXE-001`), `PC` (`SEQ-REG-001`), the pin groups (`SEQ-PIN-002`), the synchronisers and input invert (`SEQ-PIN-009`, `SEQ-PIN-010`), and `irq_flags` (`SEQ-IRQ-004`). |
| `HST-*` | `hst.md` | The map and the write strobe behind `cfg_*` (`HST-MAP-004`), `RUN` and `SRST` (`HST-CTL-001`, `HST-CTL-002`), and `ATTN` (`HST-ATN-002`). |
| `PMM-*` | `pmm.md` | Park-and-reload, which writes no state of this block (`PMM-PAR-004`). |
| `FIF-*` | `fif.md` | The FIFOs. No signal joins that block and this one. |

## Parameters and named constants

| Name | v1 value | Kind | Meaning |
|------|----------|------|---------|
| `N` | 4 | Build parameter | Sequencers, as `seq.md` defines it. The map below and `mac_flags` hold `N` ≤ 4; a larger `N` is a change to this file, as it is to `hst.md`'s map. |
| `CRC_W` | 16 | Build parameter, 16 … 32 | Bits in each `CRC<s>` and in its polynomial, initial value and residue (`MAC-CRC-005`). |
| `TMRW` | 24 | **Not** a parameter | Bits in `TMR<s>`. 2^24 − 1 cycles is 349 ms at 48 MHz; I2C's 25 ms is 1 200 000. |

## Interface

**Module name: not fixed by this file**, for the reason `seq.md`'s, `hst.md`'s, `pmm.md`'s and
`fif.md`'s **Interface** sections give: this file declares no `unit` block, so no requirement binds
to a Verilog module's ports. What this table fixes is the **name and width of every signal of this
block's own interface**; how they are partitioned into Hardcaml modules is the designer's lane.

Signals marked *per sequencer* exist once per sequencer and the **Width** column gives one
sequencer's copy; `s` is the sequencer index, `0` to `N-1`. **†** marks a signal the peer's own
table does not carry yet (**Open points**).

| Signal | Dir | Width | Peer | Description |
|--------|-----|-------|------|-------------|
| `clock` | in | 1 | `TOP-*` | The only clock, rising edge (`TOP-CLK-001`). |
| `clear` | in | 1 | `TOP-*` | Synchronous reset, active high (`TOP-RST-001`). |
| `run` | in | 1 | `HST-*` | *Per sequencer.* Bit `s` of `RUN` (`HST-CTL-001`). |
| `srst` | in | 1 | `HST-*` | *Per sequencer.* Bit `s` of `SRST` (`HST-CTL-002`). |
| `cfg_addr` | in | 7 | `HST-*` | The map address a configuration write is to. |
| `cfg_wdata` | in | 8 | `HST-*` | The byte that write carries. |
| `cfg_we` | in | 1 | `HST-*` | 1 at the edge at which that byte is written (`HST-MAP-004`). |
| `maccfg_data` | in | 5 | `SEQ-*` | *Per sequencer.* The value a `SET`/`OUT` to `maccfg` writes (`SEQ-OUT-003`). |
| `maccfg_we` | in | 1 | `SEQ-*` | *Per sequencer.* 1 at the edge at which that instruction is applied. |
| `tick_en` | out | 1 | `SEQ-*` | *Per sequencer.* 1 = this edge is a tick edge of `s` (`SEQ-EXE-001`). |
| `mac_flags` | out | 8 | `SEQ-*` | The eight MAC flags, one bus read by every sequencer (`MAC-FLG-001`). |
| `mac_crc` | out | 32 | `SEQ-*` | The selected CRC value, one bus read by every sequencer (`MAC-CRC-003`). |
| `pin_in` † | in | 16 | `SEQ-*` | The input pin space, each entry after its synchroniser and input invert and before any `IN_BASE` rotation. Entries that are *no pin* carry 0 (`SEQ-PIN-001`). |
| `chn_out` † | in | 1 | `SEQ-*` | *Per sequencer.* 1 at the edge at which an `OUT pins, 1` is applied. |
| `chn_out_bit` † | in | 1 | `SEQ-*` | *Per sequencer.* The bit that `OUT` takes from `OSR`: its `V` (`SEQ-OUT-001`). |
| `chn_out_pins` † | out | 2 | `SEQ-*` | *Per sequencer.* What `OUT` group pins 0 and 1 take in place of `W[1:0]`, for an `OUT pins, 1` and for `stf_we`. |
| `stf_we` † | out | 1 | `SEQ-*` | *Per sequencer.* 1 at the edge at which the stuffer writes `s`'s `OUT` group (`MAC-STF-003`). |
| `chn_in` † | in | 1 | `SEQ-*` | *Per sequencer.* 1 at the edge at which an `IN pins, 1` is applied. |
| `chn_in_pin` † | in | 1 | `SEQ-*` | *Per sequencer.* Bit 0 of the value `IN pins` reads (`SEQ-IN-002`), at every edge, whether or not an `IN` is applied. |
| `chn_in_bit` † | out | 1 | `SEQ-*` | *Per sequencer.* The bit `ISR` takes from an `IN pins, 1` in place of `S[0]`. |
| `claim_ref` † | out | 1 | `SEQ-*` | *Per sequencer.* `REF<s>`: 1 = `s`'s last claim was refused (`MAC-CLM-003`). |
| `trap` † | out | 1 | `SEQ-*` | *Per sequencer.* 1 = the deadline has expired (`MAC-TMR-001`). |
| `trap_pc` † | out | 5 | `SEQ-*` | *Per sequencer.* `TMR_TRAP<s>`, the address `PC` takes at a trap edge. |
| `irq_set` † | out | 8 | `SEQ-*` | 1 in bit `k` at an edge at which this block sets `irq_flags[k]` (`MAC-TMR-005`). |

**Note**: `run` and `srst` are `N`-wide buses in `hst.md`'s table, the value of one register each;
this table gives one sequencer's bit, the convention `seq.md`'s **Interface** states for that case.
Reading them here adds a load and no behaviour to `HST-*`.

### Configuration fields

All are write-only from the host, inside `0x50` … `0x6F`. `MAC-MAP-001` gives each its address.

| Field | Width | Instances | Meaning |
|-------|-------|-----------|---------|
| `MSEL` | 2 | one | The sequencer whose fields `0x51` … `0x66` address. |
| `TDIV_INT` | 16 | per sequencer | Tick period, whole cycles. 0 = divider bypassed. |
| `TDIV_FRAC` | 8 | per sequencer | Tick period, 1/256ths of a cycle. |
| `BT` | 5 | per sequencer | Raw ticks per bit, less one. `B<s>` below is `BT<s>` + 1, so 1 … 32. |
| `RS_EN`, `RS_PIN` | 1, 4 | per sequencer | Resync enable, and the entry of `pin_in` it watches. |
| `TMR_LOAD` | 24 | per sequencer | Deadline in clock cycles. 0 = no deadline. |
| `TMR_TRAP`, `TMR_IRQ` | 5, 3 | per sequencer | The trap's address, and the IRQ flag it sets. |
| `CRC_REFIN`, `CRC_REFOUT`, `CRC_XOROUT` | 1 each | per sequencer | `MAC-CRC-001`, `MAC-CRC-003`. |
| `CRC_POLY`, `CRC_INIT`, `CRC_RES` | `CRC_W` each | per sequencer | Polynomial, initial value, expected residue. |
| `STF_LEN` | 3 | one | Ones in a row after which a 0 is stuffed. 0 = never. |
| `COD_DIFF` | 1 | one | The coder drives a second, complementary pin. |
| `IDLE` | 1 | one | The level of the line's first pin (USB's D+) when the line idles. |
| `DET_DP`, `DET_DM` | 4, 4 | one | The entries of `pin_in` that carry D+ and D−. |
| `DET_EN`, `DET_SRC` | 1, 2 | one | Detector enable, and the sequencer whose raw ticks it counts. |
| `EOP_LEN` | 6 | one | Raw ticks of SE0 that make an end of packet. 0 = never. |
| `CRC_SEL` | 2 | one | The sequencer whose CRC `mac_crc` carries. |

## Definitions

- *Edge e*, *value at edge e*, *cycle c*: as `README.md`, "Timing" defines them. A register that a
  Statement says is loaded, set or cleared **at** edge `e` reads the new value at edge `e+1`.
- *Strobe*: an input read as 1 "at edge `e`" carries 1 during cycle `e-1` and is sampled at edge
  `e`, as in `seq.md`.
- *Running edge of `s`*: an edge at which `clear` = 0, `srst[s]` = 0 and `run[s]` = 1 are sampled.
- *Divider tick*, *raw tick*, *tick*: three successive versions of one sequencer's time base. The
  divider produces divider ticks (`MAC-CLK-001`); the resync adds or removes some, which gives raw
  ticks (`MAC-CLK-004`); the stuffer and the trap withhold some raw ticks from the sequencer, and
  what is left is `tick_en[s]` (`MAC-CLK-006`). *A raw tick of `s`* always means one at a running
  edge of `s`; ticks at other edges are counted by nothing in this file.
- `B<s>`: raw ticks per bit time, `BT<s>` + 1. Written `B` where one sequencer is meant. Every
  requirement reads it at each edge as it stands there, except that `MAC-STF-001` says when it does.
- *Owner*: the sequencer that holds a claimable unit (`MAC-CLM-001`). At any edge each of the
  stuffer and the coder has one owner or none.
- `MACCFG<s>`: `s`'s five control bits, `{reset, crc_en, stuff_en, coder_en, dir}` from bit 4 to
  bit 0. `crc_en<s>` and `dir<s>` are held bits. `stuff_en<s>` is 1 exactly while `s` owns the
  stuffer and `coder_en<s>` exactly while `s` owns the coder. `reset` is not held.
- *`maccfg` write of `s`*: an edge at which `maccfg_we` = 1 for `s`. It is a tick edge of `s`.
- *Unit start*: the state a unit begins from (`MAC-CFG-002`, `MAC-CLM-005`). For the stuffer: run
  count 0, no stall pending, `STFERR` = 0. For the coder: `LV` = `IDLE`.
- *TX chain bit of `s`*: an edge at which `chn_out` = 1 for `s` while `dir<s>` = 0; its bit is
  `chn_out_bit`. *RX chain bit of `s`*: an edge at which `chn_in` = 1 for `s` while `dir<s>` = 1; its
  raw bit is `chn_in_pin`. An `OUT` or `IN` with another count, another operand, or the other
  direction is no chain bit.
- *Line state*: from `dp` = `pin_in[DET_DP]` and `dm` = `pin_in[DET_DM]`: **J** where `dp` = `IDLE`
  and `dm` ≠ `IDLE`; **K** where `dp` ≠ `IDLE` and `dm` = `IDLE`; **SE0** where both are 0; **SE1**
  where both are 1.

## Requirements

### MAC-CHN-001 — The chain order

**Statement**: a chain bit of `s` passes the units in this order and no other:

```
TX:  OSR   ->  CRC tap  ->  stuffer    ->  coder  ->  pins
RX:  pins  ->  coder    ->  unstuffer  ->  CRC    ->  ISR
```

So on TX the CRC takes the bit the program shifted out, and the coder encodes both program bits and
stuffed bits; on RX the coder decodes both, and the CRC and `ISR` take only the bits the unstuffer
passes. No configuration changes the order.

**Acceptance**: with `STF_LEN` = 6, `CRC_REFIN` = 1, `CRC_POLY` = `0xA001`, `CRC_INIT` = `0xFFFF` and
`s` owning both units, the TX bits `1,1,1,1,1,1,0` leave `CRC<s>` at the value the seven-bit sequence
gives and not the eight-bit one with the stuffed 0 in it, while `chn_out_pins[0]` moves through eight
bit times: no transition for six, a transition at the stuffed bit and another at the final 0. The
same eight levels presented on `chn_in_pin` to an RX sequencer give `ISR` seven bits and leave its
CRC at the same value.

**Note**: the order is a protocol fact (issue #13). USB's CRC is computed over unstuffed data and
NRZI is applied after stuffing, so any other order is wrong on the wire.

### MAC-CHN-002 — What the chain hands back

**Statement**: at every edge, for the sequencer `s`:

- `chn_out_pins[0]` is the coder's output for the TX bit being driven where `s` owns the coder and
  `dir<s>` = 0, and that bit itself in every other case. The bit being driven is 0 at an edge at
  which `stf_we` = 1 for `s`, and `chn_out_bit` otherwise.
- `chn_out_pins[1]` is the complement of `chn_out_pins[0]` where `s` owns the coder,
  `dir<s>` = 0 and `COD_DIFF` = 1, and 0 otherwise.
- where `dir<s>` = 1 and `s` owns the coder, `chn_in_bit` is the decoded bit (`MAC-COD-002`), and in
  every other case it is `chn_in_pin`. A sample taken in SE0 (`MAC-CLK-007`) is one of those other
  cases.

So `dir<s>` = 1 leaves an `OUT pins, 1` with the wire: `chn_out_pins` = `{0, chn_out_bit}`.

**Acceptance**: with each unit owned and not, both `dir` values, both `COD_DIFF` values and both bit
values, the outputs carry the values named.

**Note**: `{0, chn_out_bit}` is exactly what `SEQ-OUT-003` drives today for an `OUT pins, 1`: `W` is
the bit zero-extended, so group pin 1 takes 0.

### MAC-CHN-003 — Every unit has a bypass

**Statement**: each unit has a setting in which it changes nothing, and each is that unit's state
after `clear`:

| Unit | Bypassed while | What then holds |
|------|----------------|-----------------|
| Tick generator | `TDIV_INT<s>` = 0 and no earlier period is still running: the edge before this one was not a running edge of `s`, or was a divider tick that read `TDIV_INT<s>` = 0 | This edge is a divider tick and a raw tick, and no resync acts. |
| Deadline timer | `TMR<s>` = 0 | `trap` = 0 for `s`. |
| CRC | `crc_en<s>` = 0 | `CRC<s>` holds through every chain bit. |
| Stuffer | `s` does not own it | No tick of `s` is withheld for it and `stf_we` = 0 for `s`. |
| Coder | `s` does not own it | The bit passes unchanged both ways. |
| Detector | `DET_EN` = 0 | SOP and EOP are never set, and no sample is treated as SE0. |

With every unit bypassed, `tick_en` = 1 for `s` at every edge, `chn_out_pins` = `{0, chn_out_bit}`
and `chn_in_bit` = `chn_in_pin`.

**Acceptance**: from `clear`, with no configuration write and no `maccfg` write, those three values
hold at every edge for every `s`; and with one unit at a time taken out of bypass, only the outputs
its own requirements name change.

**Note**: a `TDIV_INT<s>` written to 0 on a running sequencer does not bypass the divider at once. The
period in progress ends first, and the divider tick that ends it drops any tick still owed
(`MAC-CLK-001`); the bypass begins at the edge after that tick.

**Note**: this is what makes the chain a wire to UART, SPI, I2C and SWD.

### MAC-CHN-004 — The chain adds no cycle

**Statement**: no flip-flop lies between `chn_out`, `chn_out_bit` or `stf_we`'s own source registers
and `chn_out_pins`, nor between `chn_in_pin` or `pin_in` and `chn_in_bit`. An `OUT pins, 1` applied at
edge `e` therefore puts its coded level on the pad during the same cycle as an uncoded one
(`SEQ-PIN-013`), and an `IN pins, 1` applied at edge `e` shifts in the decode of the level it sampled
at edge `e`.

**Acceptance**: in the generated Verilog each of those paths is combinational.

### MAC-CFG-001 — A `maccfg` write

**Statement**: a `maccfg` write of `s` at edge `e` with data `{reset, crc_en, stuff_en, coder_en,
dir}` loads `crc_en<s>` and `dir<s>` at edge `e`, applies the claim rules of `MAC-CLM-001` to
`stuff_en` and `coder_en`, and does what `MAC-CFG-002` says for `reset`. Nothing else writes
`crc_en<s>` or `dir<s>` except reset (`MAC-RST-001`, `MAC-RST-002`). A chain bit of `s` at any edge
after `e` sees the new bits.

**Acceptance**: each of the 32 values written from every prior value of `MACCFG<s>` leaves
`crc_en<s>` and `dir<s>` as written at edge `e+1`, seen through the CRC and the chain outputs, and
changes no other sequencer's.

### MAC-CFG-002 — `reset`

**Statement**: `reset` = 1 in a `maccfg` write of `s` at edge `e` puts the following in their start
state at edge `e`. A write with `reset` = 0 puts none of them there, with two exceptions that have their
own requirements: `5'd0` stops the timer (`MAC-TMR-006`), and a unit `s` newly owns starts clean
(`MAC-CLM-005`).

- `CRC<s>` = `CRC_INIT<s>`;
- `TMR<s>` = `TMR_LOAD<s>` (`MAC-TMR-001`);
- the stuffer and the coder, each to its unit start, where `s` owns that unit at edge `e+1`;
- `SOP` = `EOP` = 0, where `DET_SRC` = `s` (`MAC-CLK-008` has the exception).

`reset` is a strobe: it acts at that one edge, and the held bits written beside it stand.

**Acceptance**: from a state in which every item differs from its start state, a write with `reset` = 1
leaves each at its start value at edge `e+1`; a write other than `5'd0` with `reset` = 0 that keeps the
units `s` owned leaves each unchanged, `TMR<s>` counting on; and a unit another sequencer owns is
untouched by either.

**Note**: because the bit is a strobe, a program can change `crc_en` between a USB PID and its
payload with a `reset` = 0 write and keep the coder's and the stuffer's state across it.

### MAC-CFG-003 — `crc_en`

**Statement**: `CRC<s>` takes a chain bit of `s` (`MAC-CRC-001`) exactly when `crc_en<s>` = 1 at that
edge, a sample in SE0 aside (`MAC-CLK-007`). While `crc_en<s>` = 0, `CRC<s>` holds through every
chain bit.

**Acceptance**: a stream of chain bits with `crc_en<s>` toggled between bits leaves `CRC<s>` at the
value the enabled bits alone give.

### MAC-CFG-004 — `stuff_en`

**Statement**: a `maccfg` write of `s` with `stuff_en` = 1 claims the stuffer and one with
`stuff_en` = 0 releases it (`MAC-CLM-001`, `MAC-CLM-004`). The stuffer acts on the chain bits of its
owner and on no other sequencer's.

**Acceptance**: with `STF_LEN` = 6, six TX ones from the owner cause a stall and six from another
sequencer do not.

### MAC-CFG-005 — `coder_en`

**Statement**: a `maccfg` write of `s` with `coder_en` = 1 claims the coder and one with
`coder_en` = 0 releases it (`MAC-CLM-001`, `MAC-CLM-004`). The coder acts on the chain bits of its
owner and on no other sequencer's.

**Acceptance**: a TX 0 from the owner toggles `chn_out_pins[0]` relative to the last coded level; the
same bit from another sequencer drives 0.

### MAC-CFG-006 — `dir`

**Statement**: `dir<s>` = 0 makes `s`'s `OUT pins, 1` its chain bits and `dir<s>` = 1 makes its
`IN pins, 1` its chain bits. The instruction of the other direction passes as a wire and changes no
state in this block. `dir<s>` = 1 is also a condition of the resync (`MAC-CLK-004`).

**Acceptance**: with `crc_en<s>` = 1, `CRC<s>` moves on `OUT pins, 1` only while `dir<s>` = 0 and on
`IN pins, 1` only while `dir<s>` = 1.

### MAC-CLM-001 — Claiming the stuffer and the coder

**Statement**: a `maccfg` write of `s` at edge `e` **requests** the stuffer where `stuff_en` = 1 and
the coder where `coder_en` = 1. A unit is **available** to `s` where its owner at edge `e` is `s` or
none, and no lower-numbered sequencer is granted it at the same edge (`MAC-CLM-002`). Then:

- where every requested unit is available, the write is **granted**: `s` owns each requested unit
  at edge `e+1`;
- where any requested unit is not available, the write is **refused**: `s` gains no unit by it. A
  requested unit `s` already owned stays `s`'s.

A claim is decided at edge `e` in every case. It never blocks the instruction, withholds a tick or
waits for a release. The other bits of a refused write take effect as `MAC-CFG-001` and
`MAC-CFG-002` say.

**Acceptance**: for each of the four request patterns, against each unit being free, owned by `s` and
owned by another sequencer, the owners at edge `e+1` are those named, and the instruction's `PC`
advance is the same in every case.

**Note**: a write is granted whole or not at all so that two sequencers which each want both units
cannot end up holding one apiece. A program that needs both asks for both in one write.

### MAC-CLM-002 — Two claims at one edge

**Statement**: where several sequencers' `maccfg` writes fall at one edge, they are decided in
ascending order of sequencer index, each against the owners at edge `e` and the grants already made
at that edge. A refused write takes no unit, so it denies nothing to a higher-numbered sequencer. A
release at edge `e` is **not** seen by another sequencer's claim at edge `e`, whatever the indices.

**Acceptance**: with both units free, sequencers 0 and 1 both requesting both units leave 0 the owner
of both and 1 refused; 0 requesting the stuffer, 1 both and 2 the coder leave 0 with the stuffer, 1
refused and 2 with the coder; and with 0 releasing a unit at the edge at which 1 claims it, 1 is
refused and the unit has no owner at edge `e+1`.

**Note**: index order is `SEQ-PIN-006`'s rule for the same reason: a fixed order is the only one that
is computable from the two programs.

### MAC-CLM-003 — A refusal is reported

**Statement**: each sequencer has a bit `REF<s>`. A refused `maccfg` write of `s` sets it, and a
`maccfg` write of `s` that is granted or requests no unit clears it. `claim_ref` for `s` carries
`REF<s>`, and `mac_flags[7]` is the OR of every `REF<s>`.

**Acceptance**: `claim_ref` for `s` and `mac_flags[7]` rise at the edge after a refused write of
`s`, stay 1 through other sequencers' granted writes, and fall at the edge after `s`'s next write
that is not refused; no other sequencer's `claim_ref` moves.

**Note**: flag 7 is on a bus every sequencer sees, so it answers in one direction only. A program that
claims and then reads it 0 has its units; one that reads it 1 may be seeing another's refusal. **A
program must not loop on flag 7 = 1 alone**: with two programs retrying for one unit, the winner sees
the loser's refusal and neither leaves the loop. Until a sequencer sees its own `claim_ref` as flag 7
(**Open points**, 7), programs that share a unit order their claims with an IRQ flag
(`MAC-CLM-004`'s Note) and read flag 7 as a check. After that, `claim: set maccfg, C` /
`jmp macflag 7, claim` is a sound wait for a unit.

### MAC-CLM-004 — Release

**Statement**: a unit loses its owner `s` by exactly these: a `maccfg` write of `s` with that unit's
bit 0, `srst[s]` = 1 sampled, and `clear` = 1 sampled. The unit has no owner at the next edge. In
particular neither `run[s]` = 0 nor a trap releases anything, and no sequencer can release a unit
another one owns. A write that releases one unit and is refused another still releases the first.

**Acceptance**: each of the three releases; parking the owner, trapping it, and every `maccfg` write
by every other sequencer do not.

**Note**: USB is half duplex and its RX and TX programs may be two sequencers. The side that is done
writes `maccfg` = 0 and then signals the other, for example with `irq set`. In that order the claim
always follows the release by at least one edge.

### MAC-CLM-005 — A new owner finds a clean unit

**Statement**: a grant that makes `s` the owner of a unit it did not own at edge `e` puts that unit in
its unit start at edge `e`, whatever `reset` carries. A grant to the sequencer that already owns the
unit does so only where `reset` = 1.

**Acceptance**: a unit released mid-run and claimed by another sequencer with `reset` = 0 behaves as
one claimed after `clear`; a re-claim by its owner with `reset` = 0 leaves its state unchanged.

### MAC-CLM-006 — USB and 10BASE-T do not run at the same time

**Statement**: the chip holds one stuffer, one coder and one detector, whatever `N` is. USB and
10BASE-T each need the coder for every bit, so **the chip cannot run a USB port and a 10BASE-T port
simultaneously**: at no edge do two sequencers own the coder, and while a program of one protocol
owns it every claim by a program of the other is refused.

**Acceptance**: the generated Verilog holds one instance of each of the three; and with a sequencer
owning the coder, a claim by any other is refused at every edge until a release.

**Note**: the owner accepted this for area (issue #13). The v1 coder is NRZI only; 10BASE-T's
Manchester mode is a later addition to `CODCFG`'s reserved bits.

### MAC-CLK-001 — The fractional divider

**Statement**: the divider of `s` divides `clock` by `TDIV_INT<s>` + `TDIV_FRAC<s>`/256. With
`TDIV_INT<s>` = `I` ≥ 1 and `TDIV_FRAC<s>` = `F`, and an 8-bit accumulator `ACC<s>`: where edge `e`
is a divider tick, the next one is at edge `e + I + c`, where `c` is the carry out of the 8-bit sum
`ACC<s> + F`, and `ACC<s>` takes that sum modulo 256. Where edge `e` is a divider tick and `I` = 0,
whatever `F` is: the next one is at edge `e+1`, `ACC<s>` becomes 0, and the owed count `OWE<s>`
(`MAC-CLK-004`) becomes 0. Whether edge `e` itself is a raw tick is still read from `OWE<s>` as it
stood at edge `e`. `I` and `F` are the fields' values at edge `e`, so a write to them, to or from 0
included, takes effect at the divider tick that ends the period in progress. Only `MAC-CLK-003` and
`MAC-CLK-004` restart a period before it ends.

**Acceptance**: with `I` = 4 and `F` = 0 ticks are 4 edges apart; with `I` = 52 and `F` = 21 every gap
is 52 or 53 edges, and any 256 consecutive gaps sum to 13 333 edges; with `I` = 0 every edge is a
tick. On a running sequencer with `F` = 128 and `TDIV_INT<s>` = 0, that 0 having been read by at least
one divider tick, the field written to 4 at that tick's edge or any later one gives gaps of 4, 5, 4, 5, …
from the first divider tick that reads 4; written back to 0, it gives a tick at every edge from the first
divider tick that reads 0. A field that goes from non-zero to 0 and on to 4 with no divider tick reading
the 0 leaves `ACC<s>` uncleared: where the first divider tick that reads 4 finds `ACC<s>` = 128, the gaps
are 5, 4, 5, 4, ….

**Note**: 52 + 21/256 is 115 200 baud at 8 ticks a bit from 48 MHz, 25 parts per million fast. The
accumulator is what keeps the error from growing: a tick is never more than one cycle from its ideal
place.

### MAC-CLK-003 — Where the tick phase starts

**Statement**: at every edge that is not a running edge of `s`, the divider of `s` is put at the start
of its phase: `ACC<s>` = 0, the next edge a divider tick, no tick owed (`MAC-CLK-004`), and the bit
phase `PH<s>` = `B<s>`. So the edge after any such edge is a divider tick, and in particular the first
running edge is one and a raw tick; the next divider tick follows by `MAC-CLK-001` from `ACC<s>` = 0.

**Acceptance**: with `I` = 12 and `F` = 0, a sequencer whose `run[s]` rises so that edge `e` is its
first running edge has ticks at `e`, `e+12`, `e+24`; the same holds after a park of any length begun
at any point of the period.

**Note**: two sequencers started by one write of `RUN` with equal dividers therefore tick at the same
edges for as long as neither resyncs or stalls.

### MAC-CLK-004 — Resync on a line transition

**Statement**: `PH<s>` counts raw ticks since the last sample: at a raw tick of `s` it becomes 0
where that edge is also an RX chain bit of `s` or a stuffed bit it receives (`MAC-STF-004`), and
otherwise the lesser of `PH<s>` + 1 and `B<s>`.

A **line transition** of `s` is a running edge `t` of `s` at which `RS_EN<s>` = 1, `dir<s>` = 1,
`TDIV_INT<s>` ≥ 1, and `pin_in[RS_PIN<s>]` differs from its value at edge `t-1`, `RS_PIN<s>` being
read at each of the two edges as it stands there. At one:

- the divider restarts: `ACC<s>` = 0, and the next divider tick is at edge `t + TDIV_INT<s>`. A
  divider tick due at edge `t` itself still happens;
- with `p` the value of `PH<s>` at edge `t+1`, the owed count `OWE<s>` becomes `floor(B<s>/2) - p`
  where `p` < `B<s>`, and 0 where `p` ≥ `B<s>`. This replaces any count still owed.

At every edge, transitions included, the owed count shapes the raw tick; the last column holds at
running edges, `MAC-CLK-003` giving the others:

| Divider tick at this edge | `OWE<s>` | Raw tick | `OWE<s>` after, unless this edge is a line transition or a divider tick at which `TDIV_INT<s>` = 0 |
|---|---|---|---|
| yes | < 0 | no | `OWE<s>` + 1 |
| yes | ≥ 0 | yes | unchanged |
| no | > 0 | yes | `OWE<s>` − 1 |
| no | ≤ 0 | no | unchanged |

A divider tick at which `TDIV_INT<s>` = 0 leaves `OWE<s>` = 0 (`MAC-CLK-001`). It is never a line
transition, which needs `TDIV_INT<s>` ≥ 1 at the same edge.

**Acceptance**: with `I` = 4, `F` = 0, `B` = 8, resync on, and a program that samples every 8 ticks:
a transition seen at edge `t` with `p` = 2 is followed by raw ticks at `t+1`, `t+2`, `t+4`, `t+8`,
`t+12` and `t+16`, the last of which is the next sample; one with `p` = 6 is followed by its only
two raw ticks at `t+12` and `t+16`; one with `p` = 4 by ticks at `t+4` … `t+16`. In all three the
sample is at `t+16`, half a bit after the transition. With `p` = 8 the ticks are at `t+4`, `t+8`, …
and none is owed. With `p` = 7, and `TDIV_INT<s>` reading 0 from edge `t+2` on, `t+4` is a divider
tick and no raw tick, and every edge from `t+5` on is a raw tick.

**Note**: the rule moves the program's *next sample* to the centre of the bit the transition opened,
whatever the program does between samples, and the program needs no instruction for it. Restarting the
divider alone would not do: it aligns ticks to the transition but leaves the sample on the wrong tick
once the drift passes one tick, and USB's 1.5 % over a seven-bit run is most of one (**Observations**).

**Note**: `p` = `B` means no sample in the last bit time: a UART start bit after an idle line, or a
packet's SYNC. The program is waiting and has no sample to move, so only the divider restarts and the
ticks the program counts from its `WAIT` begin at the transition. Where a UART's start bit follows
directly on a stop bit the program sampled, `p` is near `B/2` and a tick or so may be owed while the
program waits; its first sample is then off centre by that much, and the next transition corrects it.

**Note**: with `TDIV_INT<s>` = 1 almost every edge is already a divider tick, so ticks owed are paid
only in the edges a fractional carry leaves free. The rule still says what happens; a program that
wants resync uses a divider of 2 or more.

### MAC-CLK-006 — `tick_en`

**Statement**: `tick_en` for `s` is 1 at an edge exactly when all three hold: the table of
`MAC-CLK-004` reads a raw tick for `s`, at a running edge or not; the stuffer is not withholding at
that edge, which `MAC-STF-001` also decides at a running edge or not; and `trap` = 0 for `s`. It is
a function of this block's registers alone and of no input of the same cycle.

**Acceptance**: `tick_en` equals that conjunction at every edge of a trace that exercises the
divider, a resync, a stall, a park during a stall and a trap; and in the generated Verilog no input
port reaches `tick_en` combinationally.

### MAC-CLK-002 — SOP

**Statement**: the detector watches the line state (**Definitions**). `LC` is the number of raw ticks of
sequencer `q` = `DET_SRC` since the line state last changed: it becomes 0 at an edge whose line state
differs from the previous edge's, and otherwise increments at each raw tick of `q`, stopping at 63. The
previous edge's line state is held in a register, which reads SE0 after `clear`. `ACT` is 1 from a start
of packet to the end of packet that follows it. While `DET_EN` = 1, the raw tick at which `LC` becomes
`floor(3·B<q>/2)` with the line in **K** and `ACT` = 0 is a **start of packet**. At that edge:

- `SOP` is set, `EOP` is cleared and `ACT` is set;
- where `q` owns the coder at the next edge and `dir<q>` is 1 there, `LV` takes `dp`, the level of
  the line at that edge;
- where `q` owns the stuffer at the next edge and `dir<q>` is 1 there, the run count becomes 1 and
  no stall is pending.

**Acceptance**: with `I` = 4, `F` = 0 and `B` = 8, resync on and watching D+, a USB SYNC (`KJKJKJKK`,
32 cycles a bit) whose last J→K transition is seen at edge `t` gives `SOP` = 0 at edge `t+48` and 1 at
edge `t+49`; no earlier K of the SYNC sets it; no K of the packet sets it again after a `reset`
written mid-packet clears it; and the first bit sampled after it decodes against K.

**Note**: 1.5 bit times is the centre of SYNC's second K, the first point at which `KK` is told from
`KJ`. A receiver writes `wait 1, macflag 4 [6]`: the `WAIT` is applied 13 ticks after `t`, and the
sample 7 ticks later is at `t` + 20 ticks, the centre of the first bit of the PID.

**Note**: the two loads are there because the receiver sampled none of the SYNC. The coder has to know
the line is at K and not at idle, and USB counts SYNC's final 1 as the first of a run of six.

### MAC-CLK-005 — EOP

**Statement**: while `DET_EN` = 1 and `EOP_LEN` ≠ 0, the raw tick of `q` at which `LC` becomes `EOP_LEN`
with the line in **SE0** is an **end of packet**: `EOP` is set, and `SOP` and `ACT` are cleared, at that
edge. One stretch of SE0 gives at most one. A stretch is a run of consecutive edges whose line state is
SE0, except that an edge at which `clear` = 1 or `srst[q]` = 1 is sampled is the last edge of its
stretch: SE0 at the edge after it begins a new one, which can give an end of packet of its own.

**Acceptance**: with `B<q>` = 8 and `EOP_LEN` = 10, an SE0 of 16 raw ticks sets `EOP` once, one of 9
raw ticks does not, and one lasting 1000 ticks sets it once, so a `reset` written during it leaves
`EOP` = 0 to its end. With the line held in SE0, `run[q]` = 1 throughout, `TDIV_INT<q>` = 4,
`TDIV_FRAC<q>` = 0 and `EOP` already 1, `srst[q]` = 1 sampled at edge `e` alone gives `EOP` = 0 at edges
`e+1` to `e+37` and 1 at edge `e+38`; the same `srst` of any other sequencer leaves `EOP` = 1, and after
a `reset` has cleared it, leaves it 0.

**Note**: SE0 is nominally two bit times, 16 ticks here. The host picks a length below that to
tolerate jitter and well above the few cycles both lines are low during an ordinary transition.

**Note**: a reset ends the stretch so that nothing seen before it shows after it. `LC` restarts from 0
there (`MAC-RST-001`, `MAC-RST-002`), and a program restarted by `srst` while the line is still in SE0
gets its `EOP` whether or not the program before it had one. A `maccfg` write, a change of `EOP_LEN`
and `DET_EN` = 0 end no stretch.

### MAC-CLK-007 — A sample taken in SE0 is not data

**Statement**: an RX chain bit or a received stuffed bit of `q` = `DET_SRC` that falls at an edge at
which `DET_EN` = 1 and the line state is SE0 changes no state of the coder, the stuffer's run count,
`STFERR` or `CRC<q>`. For the chain bit `ISR` takes the raw bit; `PH<q>` becomes 0 for either, as for
any sample. This is an exception to `MAC-CFG-003`, `MAC-CRC-001`, `MAC-STF-002`, `MAC-STF-004` and
`MAC-COD-002`, which state the rule for every other sample.

**Acceptance**: a receiver that samples once or twice inside an EOP before its program sees `EOP`
finds `CRC<q>` as the last bit before the SE0 left it.

**Note**: without this rule `CRCOK` would be right for one bit time and wrong by the time the program
could test it.

### MAC-CLK-008 — What clears SOP and EOP

**Statement**: besides `MAC-CLK-002` and `MAC-CLK-005`, `SOP` and `EOP` are cleared by a `maccfg`
write of `DET_SRC` with `reset` = 1, by `DET_EN` = 0, and by the resets of `MAC-RST-001` and
`MAC-RST-002`. Where a `maccfg` write or a chain bit of `DET_SRC` falls at the edge of a start or
end of packet, the event wins: `SOP` and `EOP` take the values the event gives them, and at a start
of packet `LV` and the run count the ones `MAC-CLK-002` gives. `ACT` is cleared by an end of packet,
by `DET_EN` = 0 and by the same two resets, and **not** by a `maccfg` write.

**Acceptance**: each clear at an edge with no event leaves both flags 0; a `reset` write at the very
edge of an SOP leaves `SOP` = 1.

**Note**: event-wins for `SEQ-IRQ-004`'s reason: a lost set is a lost packet.

**Note**: `ACT` outlives a `reset` so that a receiver re-armed mid-packet does not take an ordinary K
for a SYNC. The price is that a receiver whose detector never sees the end of a packet — it was parked
across it, or `EOP_LEN` is 0 — gets no further `SOP` until the next SE0 long enough. On a USB low-speed
port the hub's keep-alive supplies one every millisecond; elsewhere the host writes `DET_EN` 0 and 1.

### MAC-CRC-001 — The CRC step

**Statement**: each sequencer has a `CRC_W`-bit register `CRC<s>`. A chain bit `b` of `s` taken at edge
`e` with `crc_en<s>` = 1 — the program's bit on TX, the decoded bit on RX — steps it once at that
edge. With `R` = `CRC<s>` and `P` = `CRC_POLY<s>`:

- `CRC_REFIN<s>` = 0: `f` = `R[CRC_W-1] ^ b`, and `CRC<s>` becomes `(R << 1) ^ (f ? P : 0)`;
- `CRC_REFIN<s>` = 1: `f` = `R[0] ^ b`, and `CRC<s>` becomes `(R >> 1) ^ (f ? P : 0)`;

both in `CRC_W` bits with a 0 shifted in. A stuffed bit never steps it.

**Acceptance**: over the nine bytes `"123456789"`, each byte's least significant bit first, from
`0xFFFF`: `CRC_REFIN` = 1 with `P` = `0xA001` gives `0x4B37`, and `CRC_REFIN` = 0 with `P` = `0x8005`
gives `0xECD2`, its mirror image. Each byte most significant bit first, from 0, `CRC_REFIN` = 0 with
`P` = `0x1021` gives `0x31C3`. From `0x001F`, least significant bit first, `CRC_REFIN` = 1 with
`P` = `0x0014` gives `0x0006`.

**Note**: *input reflection* here chooses the end of the register the wire's bits enter. The unit is
bit-serial in wire order, so there is no byte to reverse; the reflected form is what software calls
`refin`. A polynomial narrower than `CRC_W` is right-aligned in the reflected form (`x⁵+x²+1` is
`0x0014`) and left-aligned in the other (`0x2800`), so no width field exists.

**Note**: parity is the polynomial `x+1`: `CRC_REFIN` = 1, `P` = `0x0001`, and `CRC<s>` is then the XOR
of the bits taken, over the initial value 0 for even parity or 1 for odd.

### MAC-CRC-002 — The initial value

**Statement**: `CRC<s>` is loaded with `CRC_INIT<s>` by a `maccfg` write of `s` with `reset` = 1 and by
nothing else. A host write to `CRC_INIT<s>` alone changes no `CRC<s>`.

**Acceptance**: the load happens at each such write, with `crc_en` 0 and 1 in the same write, and at
no other edge.

### MAC-CRC-003 — `mac_crc`

**Statement**: `mac_crc` carries, zero-extended to 32 bits, a function of `CRC<c>` for `c` =
`CRC_SEL`: `CRC<c>`, then bit-reversed over `CRC_W` bits where `CRC_REFOUT<c>` = 1, then complemented
over `CRC_W` bits where `CRC_XOROUT<c>` = 1. Where `CRC_SEL` ≥ `N` it carries 0. It is combinational
from those registers, so a `MOV osr, crc` applied at edge `e+1` reads a CRC that includes the chain
bit taken at edge `e`.

**Acceptance**: with `CRC<c>` = `0x4B37` the four settings give `0x4B37`, `0xECD2`, `0xB4C8` and
`0x132D` for (`REFOUT`, `XOROUT`) = (0,0), (1,0), (0,1) and (1,1), and bits 31 to 16 are 0.

**Note**: `0xB4C8` is CRC-16/USB of that message, sent least significant bit first. For a polynomial
narrower than `CRC_W` the complement also sets the unused bits, which the program does not shift out.

**Note**: one bus serves every sequencer because `seq.md`'s `mac_crc` is one port, so one sequencer at
a time can read its CRC as a value. The others still have theirs through `CRCOK<s>`, which is all a
receiver needs and is enough to send a parity bit: with `CRC_RES<s>` = 0, `CRCOK<s>` = 1 says the
parity is 0. **Open points** has the per-sequencer bus.

### MAC-CRC-004 — The residue-match flag

**Statement**: `CRCOK<s>` is 1 at every edge at which `CRC<s>` = `CRC_RES<s>` and 0 at every other. It
reads the register and not `mac_crc`, so `CRC_REFOUT` and `CRC_XOROUT` do not affect it. A chain bit
taken at edge `e` is included at edge `e+1`.

**Acceptance**: `CRC_REFIN` = 1, `P` = `0xA001`, from `0xFFFF`: any payload followed by its
complemented CRC-16, least significant bit first, leaves `CRC<s>` = `0xB001`, and `CRCOK<s>` = 1
with `CRC_RES<s>` = `0xB001`; the same stream with any one bit flipped leaves it 0. The CRC-5 pair
is `P` = `0x0014` and `CRC_RES<s>` = `0x0006`. In the left-shifting form the two residues are
`0x800D` and `0x6000`.

**Note**: this flag is what makes the check a one-tick `jmp macflag`. The study's USB response path
meets its 240-cycle deadline with 4.75 bit times to spare only because of it.

### MAC-CRC-005 — The width is a build parameter

**Statement**: `CRC<s>`, `CRC_POLY<s>`, `CRC_INIT<s>` and `CRC_RES<s>` are `CRC_W` bits wide, and no
other requirement's Statement changes with `CRC_W`. The register values this file gives in the other
requirements' Acceptance lines and Notes, and in **Observations**, are those at `CRC_W` = 16. A
build with `CRC_W` = 32 uses the addresses `0x61` … `0x66`, which are reserved at `CRC_W` = 16
(`MAC-MAP-001`).

**Acceptance**: the design elaborates at `CRC_W` = 16 and at 32 from one source; at 32, `CRC_REFIN` = 1
with `P` = `0xEDB88320` from `0xFFFFFFFF` over `"123456789"` gives a `mac_crc` of `0xCBF43926` with
`CRC_XOROUT` = 1, and the residue after that CRC is appended is `0xDEBB20E3`.

### MAC-STF-001 — A stuffed bit stops the sequencer's ticks for one bit time

**Statement**: let a chain bit of the stuffer's owner `s` at edge `k` complete a run (`MAC-STF-002`),
and let `r1`, `r2`, `r3` … be the edges of the raw ticks of `s` after `k`, in order. Then, with `B` =
`B<s>`:

- at `r1` … `r(B-1)` the stuffer withholds nothing: they are the rest of the completing bit's own
  bit time;
- at `r(B)` … `r(2B-1)`, which is `B` raw ticks and one bit time, `tick_en` = 0 for `s`: **no
  instruction of `s` is applied and no delay tick of `s` elapses**;
- the stuffed bit is driven or sampled at `r(B)` (`MAC-STF-003`, `MAC-STF-004`);
- from `r(2B)` on, `tick_en` follows the raw ticks again.

So everything the program would have done at the `B`-th raw tick after `k` and later, it does `B` raw
ticks later, unchanged. The program spends no instruction, no `OSR` bit and no branch on a stuffed
bit.

The stuffer withholds by the state of this count and not by `run[s]`: at any edge after `k`, a
running edge of `s` or not, it withholds exactly where the next raw tick of `s` to be counted, at
that edge or later, is one of `r(B)` … `r(2B-1)`. The stall is counted in raw ticks, so while `s` is
parked it neither advances nor ends: `tick_en` = 0 at every parked edge that falls between `r(B-1)`
and `r(2B-1)`, or between `k` and `r(1)` where `B` = 1. `B<s>` is read twice, at edge `k` for the
raw ticks up to `r(B)` and at `r(B)` for the length of the stall, so a write to `BT<s>` at any other
time changes no stall already scheduled. Where a second run completes before `r(B)`, the count
restarts from that later edge.

**Acceptance**: with `TDIV_INT` = 1, `TDIV_FRAC` = 0, `B` = 8, `STF_LEN` = 6 and an owner whose
program applies an `OUT pins, 1` every 8 ticks, the first at edge `e` and the bits `1,1,1,1,1,1,0`:
the sixth `OUT` is applied at edge `e+40`, `tick_en` = 1 at edges `e+41` to `e+47` and 0 at edges
`e+48` to `e+55`, `stf_we` = 1 at edge `e+48` alone, and the seventh `OUT` is applied at edge
`e+56`. `OSR` has shifted seven times. With `TDIV_INT` = 4 the same holds counted in raw ticks: of
those after the sixth `OUT`, `tick_en` = 1 at the first 7 and 0 at the next 8, `stf_we` = 1 at the
8th alone, and the seventh `OUT` is applied at the 16th.

With `TDIV_INT` = 1 again and `run[s]` = 0 sampled at edges `e+48` to `e+57`: `tick_en` = 0 and
`stf_we` = 0 at all ten, `stf_we` = 1 at edge `e+58` alone, `tick_en` = 0 at edges `e+58` to `e+65`, and
the seventh `OUT` is applied at edge `e+66`.

**Note**: this is the one place Golem departs from a PIO-shaped machine. A stuffed bit takes a bit time
on the wire and no bit from the `OSR`, and a cycle-exact program can skip an iteration only with a
branch whose longer arm every bit would pay for. Stopping the sequencer's time instead leaves the
program unaware. A design that inserts the bit in the data path while the program runs on is wrong:
the program's next `OUT` would land on top of it.

**Note**: the completing bit's own bit time is not part of the stall. A program whose bits are not `B`
raw ticks apart does not break this rule, but its stuffed bits will not sit on its bit grid; keeping
the two equal is the program author's part. For the same reason a program releases the stuffer no
earlier than one full bit time after its last bit — the instruction after the loop, if the loop is
`B` ticks — or `MAC-STF-007` cancels a stuffed bit still owed.

### MAC-STF-002 — What completes a run

**Statement**: the stuffer keeps a run count, 3 bits, over the chain bits of its owner: the program's
bits on TX, the decoded bits on RX. A bit of 1 completes a run where `STF_LEN` ≠ 0 and the count plus
one is at or above `STF_LEN`; the count then becomes 0. Any other 1 adds one to the count, stopping
at 7, and a 0 makes it 0. A stuffed bit does not change the count.

**Acceptance**: with `STF_LEN` = 6, runs complete at the 6th and the 12th of twelve ones, and
nowhere in `1,1,1,1,1,0` repeated; with 5, at the 5th; with 0, nowhere.

**Note**: a run that completes on the last bit before an end of packet is stuffed like any other, which
is what USB requires.

### MAC-STF-003 — Transmitting a stuffed bit

**Statement**: where `dir<s>` = 0 at `r(B)`, `stf_we` = 1 for `s` at that edge and at no other edge of
the stall, and `chn_out_pins` carries a chain bit of 0 passed through the coder (`MAC-CHN-002`,
`MAC-COD-001`). The write that asks for is the one an `OUT pins, 1` of that bit, applied by `s` at
that edge, would make. The CRC does not take the bit.

**Acceptance**: as `MAC-STF-001`, with `s` owning the coder too: `chn_out_pins[0]` at edge `e+48` is
the complement of the level the sixth 1 drove, and `CRC<s>` is the same at edges `e+41` and `e+56`.

### MAC-STF-004 — Receiving a stuffed bit

**Statement**: where `dir<s>` = 1 at `r(B)`, `chn_in_pin` is sampled at that edge and decoded as a
chain bit would be, the coder's state included (`MAC-COD-002`). The bit is then **dropped**: `ISR` and
the CRC never take it. Where the decoded bit is 1, `STFERR` is set. `STFERR` is `mac_flags[6]`; it is
cleared when the stuffer is put in its unit start and by `srst` of its owner, and a release leaves it
standing. Reception goes on after an error as after a good bit.

**Acceptance**: seven NRZI-coded ones in a row set `STFERR` at the edge after the seventh is sampled;
six ones and a 0 do not, and the bit after that 0 reaches `ISR` next, directly after the sixth 1.

### MAC-STF-005 — The stall gates only the instruction tick

**Statement**: a stall of the owner `s` changes `tick_en` of `s` and nothing else that keeps time. In
particular, during it: `TMR<s>` and every other `TMR` count every edge (`MAC-TMR-002`); the divider
and the raw ticks of `s` go on, and with them the resync and the detector; `tick_en` of every other
sequencer is what it would have been; and configuration writes land.

**Acceptance**: the trace of `MAC-STF-001` and the same trace with `STF_LEN` = 0 agree on every other
sequencer's `tick_en` at every edge and on `TMR<s>` at every edge up to the first `maccfg` write that
the stall delayed.

### MAC-STF-006 — A stall delays a blocked instruction

**Statement**: a `WAIT`, `PUSH` or `PULL` of `s` that is blocked resumes only at a tick edge
(`SEQ-EXE-004`, `SEQ-WAI-002`), and a stall withholds tick edges, so an instruction whose condition
comes true during a stall is applied at the first tick edge after the stall: `r(2B)` at the latest,
at most `B` raw ticks — **one bit time** — after the edge at which it would otherwise have been
applied. There is no path by which a condition releases an instruction at an edge with `tick_en` = 0.

**Acceptance**: with a `PULL` blocked across the whole of a stall and a word arriving at any edge of
it, the `PULL` is applied at `r(2B)`, and at no edge before it.

**Note**: settled in issue #105. The deadline timer is the one thing that ends a blocked instruction
during a stall, and it does so by abandoning the instruction and not by applying it (`MAC-TMR-004`).

### MAC-STF-007 — What cancels a stall

**Statement**: a stall, pending or under way, is cancelled when the stuffer is put in its unit start,
when it is released (`MAC-CLM-004`), and at a start of packet where `MAC-CLK-002` loads the run count.
From the next edge the stuffer withholds nothing, and a stuffed bit not yet driven or sampled never is.
A trap does **not** cancel it: the trapped program's first instruction then waits for `r(2B)` like any
other.

**Acceptance**: a `maccfg` write that drops `stuff_en` at `r1` is followed by no withheld tick and no
`stf_we`; a trap at `r(B)` + 1 loads `PC` and leaves the first tick edge at `r(2B)`.

**Note**: no `maccfg` write of the owner can fall inside `r(B)` … `r(2B-1)`, since none of its
instructions is applied there.

### MAC-COD-001 — NRZI encoding

**Statement**: the coder holds one bit, `LV`, the level it last drove or sampled on the line's first
pin. For a TX chain bit or a transmitted stuffed bit of its owner, of value `b`, the coded level is
`LV` where `b` = 1 and its complement where `b` = 0, and `LV` takes the coded level at that edge.
`chn_out_pins` carries the coded level as `MAC-CHN-002` says.

**Acceptance**: with `IDLE` = 0 and `COD_DIFF` = 1, the byte `0x80` sent least significant bit first
after a `reset` gives `chn_out_pins` = `01, 10, 01, 10, 01, 10, 01, 01`: USB low speed's `KJKJKJKK`.

**Note**: a 0 is a transition and a 1 is none, which is USB's sense. NRZI carries data in transitions,
so no polarity setting is needed; `IDLE` gives the level the first bit is measured from.

### MAC-COD-002 — NRZI decoding

**Statement**: for an RX chain bit or a received stuffed bit of its owner, with raw level `v` =
`chn_in_pin`, the decoded bit is 1 where `v` = `LV` and 0 where it is not, and `LV` takes `v` at that
edge.

**Acceptance**: the eight levels of `chn_out_pins[0]` in `MAC-COD-001`'s Acceptance, sampled after a
`reset` with no detector enabled, decode to `0x80`.

### MAC-FLG-001 — The eight MAC flags

**Statement**: `mac_flags` is one bus that every sequencer reads, and its bits are:

| Bit | Name | Set and cleared by |
|-----|------|--------------------|
| `s`, 0 … 3 | `CRCOK<s>` | `MAC-CRC-004`; 0 for `s` ≥ `N` |
| 4 | `SOP` | `MAC-CLK-002`, `MAC-CLK-005`, `MAC-CLK-008` |
| 5 | `EOP` | `MAC-CLK-005`, `MAC-CLK-002`, `MAC-CLK-008` |
| 6 | `STFERR` | `MAC-STF-004` |
| 7 | claim refused | `MAC-CLM-003` |

Each is a function of this block's registers, and reading a flag changes nothing. A program sees a
change caused at edge `e` from edge `e+1`.

**Acceptance**: each flag is observed at its own bit and at no other, by every sequencer at the same
edge.

**Note**: at the edge after `clear` this bus is `0x0F` for `N` = 4, since each `CRC<s>` and each
`CRC_RES<s>` is then 0.

### MAC-TMR-001 — The deadline timer

**Statement**: each sequencer has a 24-bit down-counter `TMR<s>`. A `maccfg` write of `s` with
`reset` = 1 at edge `e` loads it with `L` = `TMR_LOAD<s>`. `TMR<s>` = 0 means no deadline is running
and it stays 0. A value above 1 decrements by 1 at every edge at which no
write or reset loads or clears it. `trap` for `s` is 1 at exactly the
edges at which `TMR<s>` = 1, and `trap_pc` is always `TMR_TRAP<s>`.

A **trap edge** of `s` is a running edge of `s` at which `trap` = 1. At it `TMR<s>` becomes 0, and
`PC` of `s` takes `TMR_TRAP<s>`. So with `L` ≥ 1, `s` running throughout and no other write or reset,
the trap edge is edge `e+L` and `PC` = `TMR_TRAP<s>` at edge `e+L+1`. With `L` = 0 the write leaves
the timer off.

**Acceptance**: with `L` = 5 loaded at edge `e`, `TMR<s>` reads 5, 4, 3, 2, 1 at edges `e+1` to
`e+5`, `trap` = 1 at edge `e+5` alone, and `TMR<s>` = 0 from edge `e+6`. With `L` = 1 the trap edge
is the edge after the write. With `L` = 1 200 000 it is 1 200 000 edges after it, 25 ms at 48 MHz.

### MAC-TMR-002 — The timer counts clock cycles and never stalls

**Statement**: `TMR<s>` decrements by `MAC-TMR-001` at every edge, whatever `tick_en`, `run[s]`, the
stall causes of `s`, the divider and the stuffer do. The number of edges from the arming write to the
first edge with `trap` = 1 is `TMR_LOAD<s>` and depends on nothing else.

**Acceptance**: with one `TMR_LOAD<s>`, the edge at which `trap` rises is the same for `TDIV_INT<s>`
= 0 and 65 535, with a blocked `WAIT`, with stuffing stalls in the interval and without them, and
with `run[s]` low for part of it.

**Note**: this and `MAC-STF-005` are the two halves of one composition. A stuffed bit stops the
sequencer's time and not the deadline's, so an I2C 25 ms timeout or a USB turnaround is measured in
real time however many bits were stuffed inside it.

### MAC-TMR-003 — What happens at a trap edge

**Statement**: at every edge at which `trap` = 1, `tick_en` = 0 for `s` (`MAC-CLK-006`), so no
instruction of `s` is applied at a trap edge and none has part of its effect there. The instruction
`s` was in — blocked, in its delay, or about to be applied — is **abandoned**: it is not completed
after the trap, and its remaining delay ticks do not elapse. From the next edge `s` is at the start of
the instruction at `TMR_TRAP<s>`. The trap changes no other state: `X`, `Y`, `OSR`, `ISR`, the FIFOs,
the pins, `MACCFG<s>`, `CRC<s>` and the ownership of both units stand.

**Acceptance**: an `OUT pins, 1`, a `PUSH` and a `SET maccfg` whose tick edge would have been the trap
edge each leave no trace; and the instruction at the trap address is applied at the first tick edge
after the trap edge.

**Note**: withholding the tick means the trap never has to be ranked against an instruction's own `PC`
write, or against a `maccfg` write that would re-arm the timer at the same edge. The trap wins
because there is no instruction. A handler normally starts with `set maccfg, 0`, which releases
whatever its program held.

### MAC-TMR-004 — The trap breaks a blocked instruction

**Statement**: a `WAIT`, a `PUSH`, a `PULL`, an `OUT` waiting on autopull or an `IRQ … wait` of `s`,
blocked for any reason and for any length of time, is ended by a trap edge exactly as `MAC-TMR-003`
says. The trap edge does not wait for a tick, for the condition or for the end of a stuffer stall.

**Acceptance**: each of those blocked with a condition that never comes true is left at edge `e+L`; a
`PUSH` against a full RX FIFO pushes nothing and a `PULL` from an empty TX FIFO pops nothing.

### MAC-TMR-005 — The trap raises an IRQ

**Statement**: `irq_set[k]` = 1 at an edge exactly when that edge is a trap edge of some `s` with
`TMR_IRQ<s>` = `k`. It asks for `irq_flags[k]` to be set at that edge, and where a clear of that flag
falls at the same edge the set wins, as `SEQ-IRQ-004` and `SEQ-IRQ-005` settle it for the other
writers. Every trap raises its flag.

**Acceptance**: `irq_set` is one-hot at `TMR_IRQ<s>` at a trap edge of `s` and 0 at every edge that
is no trap edge; two sequencers trapping at one edge with different fields set two bits.

### MAC-TMR-006 — Disarming

**Statement**: `TMR<s>` becomes 0 without a trap by exactly these: a `maccfg` write of `s` whose
data is `5'd0`; one with `reset` = 1 while `TMR_LOAD<s>` = 0; `srst[s]` = 1 sampled; and `clear` = 1
sampled. A `maccfg` write with `reset` = 0 and any other bit set leaves the count running. A
`maccfg` write with `reset` = 1 while a deadline is running restarts it from `TMR_LOAD<s>`.

**Acceptance**: each of the four stops a running count so that no trap follows; a write of `5'b01000`
does not move the trap edge; a second write of `5'b10000` at edge `e'` puts it at `e'+L`.

**Note**: nothing arms the timer on its own. A sequencer blocked in an idle `pull block` until the host
has work is healthy, and a timer that watched for progress would trap it.

### MAC-TMR-007 — A deadline that passes while the sequencer is parked

**Statement**: where `TMR<s>` reaches 1 while `run[s]` = 0, it holds 1 and `trap` stays 1 until the
first running edge of `s`, which is the trap edge. `PC` holds while parked, as `SEQ-EXE-005` requires,
and no `irq_set` bit is raised before that edge.

**Acceptance**: with `L` = 5 and `run[s]` low from edge `e+2` to edge `e+99`, `trap` = 1 at edges
`e+5` to `e+100`, the trap edge is `e+100`, and no instruction of `s` is applied between the park
and it.

**Note**: the count does not pause for a park, by `MAC-TMR-002`; only taking the trap waits. A program
that is about to be parked and reloaded (`PMM-PAR-003`) disarms first, or its next phase starts at the
trap address.

### MAC-MAP-001 — The configuration region

**Statement**: the host's MAC region is laid out as below. A byte whose address is in `0x51` … `0x66`
writes the fields of sequencer `MSEL`; the rest exist once.

| Address | Bits | Field |
|---------|------|-------|
| `0x50` | 1:0 | `MSEL` |
| `0x51` | 7:0 | `TDIV_FRAC` |
| `0x52`, `0x53` | 7:0 each | `TDIV_INT[7:0]`, `TDIV_INT[15:8]` |
| `0x54` | 7; 3:0 | `RS_EN`; `RS_PIN` |
| `0x55` | 4:0 | `BT` |
| `0x56`, `0x57`, `0x58` | 7:0 each | `TMR_LOAD[7:0]`, `[15:8]`, `[23:16]` |
| `0x59` | 7:5; 4:0 | `TMR_IRQ`; `TMR_TRAP` |
| `0x5A` | 2; 1; 0 | `CRC_XOROUT`; `CRC_REFOUT`; `CRC_REFIN` |
| `0x5B`, `0x5C` | 7:0 each | `CRC_POLY[7:0]`, `[15:8]` |
| `0x5D`, `0x5E` | 7:0 each | `CRC_INIT[7:0]`, `[15:8]` |
| `0x5F`, `0x60` | 7:0 each | `CRC_RES[7:0]`, `[15:8]` |
| `0x61`, `0x62` | 7:0 each | `CRC_POLY[23:16]`, `[31:24]`, as far as `CRC_W` reaches |
| `0x63`, `0x64` | 7:0 each | `CRC_INIT[23:16]`, `[31:24]`, as far as `CRC_W` reaches |
| `0x65`, `0x66` | 7:0 each | `CRC_RES[23:16]`, `[31:24]`, as far as `CRC_W` reaches |
| `0x67` | 2:0 | `STF_LEN` |
| `0x68` | 1; 0 | `IDLE`; `COD_DIFF` (`CODCFG`) |
| `0x69` | 7:4; 3:0 | `DET_DM`; `DET_DP` |
| `0x6A` | 7; 1:0 | `DET_EN`; `DET_SRC` |
| `0x6B` | 5:0 | `EOP_LEN` |
| `0x6C` | 1:0 | `CRC_SEL` |
| `0x6D` … `0x6F` | — | reserved |

Every bit not named, and every bit of a field above `CRC_W`, is reserved: a write to it changes
nothing. A write to `0x51` … `0x66` while `MSEL` ≥ `N` changes nothing. Where `DET_SRC` ≥ `N`, no raw
tick reaches the detector and it sets nothing.

**Acceptance**: a write of `0xFF` to each address for each `MSEL`, from reset, changes exactly the
fields named, seen through the behaviour each controls.

**Note**: a bank register and not 8 bytes a sequencer, the split `hst.md` suggests, because one
sequencer's fields are 16 bytes at `CRC_W` = 16 and 22 at 32. A host sets one sequencer up in a single
burst from `0x50`. The region is write-only (`HST-MAP-004`), so the host SDK keeps its own copy.

### MAC-MAP-002 — When a configuration write takes effect

**Statement**: a byte written at edge `e` — `cfg_we` = 1 with `cfg_addr` in the region — is the field's
value from edge `e+1`, and whatever reads the field at edge `e` reads the old value. `MSEL` is read the
same way, so a byte at edge `e+1` or later goes to the sequencer a write at edge `e` selected. Each
byte of a wider field lands on its own edge. A write to a field changes no state register: `CRC<s>`,
`TMR<s>`, `LV` and a divider period already begun are unaffected.

**Acceptance**: a write to each field at the edge at which its consumer reads it — `TMR_LOAD` and
`CRC_INIT` at an arming write, `TDIV_INT` at a divider tick, `STF_LEN` at a chain bit — has no
effect at that edge and has its effect at the next such edge.

**Note**: a multi-byte field is briefly half old and half new. Nothing is undefined, but the period or
deadline taken from the mixture is one nobody asked for, so a host writes `TDIV_*`, `TMR_LOAD` and the
CRC fields while the sequencer that uses them is parked, and the shared fields while neither unit has
an owner.

### MAC-RST-001 — Reset

**Statement**: at every edge after an edge at which `clear = 1` was sampled: every configuration field
is 0; for every `s`, `crc_en<s>`, `dir<s>`, `REF<s>`, `CRC<s>` and `TMR<s>` are 0 and the divider is at
the start of its phase (`MAC-CLK-003`) with `B<s>` = 1; neither claimable unit has an owner; the run
count, `STFERR` and `LV` are 0 and no stall is pending; `SOP`, `EOP`, `ACT` and `LC` are 0; and the
remembered line state (`MAC-CLK-002`) is SE0. `clear` outranks every other event at that edge.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, at edge `e+1`: `tick_en` = 1 for
every `s`, `mac_flags` = `0x0F` (for `N` = 4), `mac_crc` = 0, and `claim_ref`, `trap`,
`stf_we`, `irq_set` and `trap_pc` are all 0.

**Note**: edge `e+1` and not edge `e`, for the reason `README.md`'s **Reset** convention gives.

### MAC-RST-002 — `srst`

**Statement**: at every edge after an edge at which `srst[s]` = 1 was sampled, and before any later
write takes effect: `crc_en<s>`, `dir<s>`, `REF<s>`, `CRC<s>` and `TMR<s>` are 0; the divider of `s` is
at the start of its phase; `s` owns neither unit; `STFERR` = 0 if `s` owned the stuffer; and `SOP`,
`EOP`, `ACT` and `LC` are 0 if `DET_SRC` = `s`. No configuration field changes, and nothing of another
sequencer does. `srst[s]` outranks a start or end of packet and a trap at the same edge.

**Acceptance**: a one-edge `srst[s]` while `s` owns both units mid-stall with a deadline running leaves
every item at the value named at the next edge, another sequencer's claim at that next edge is
granted, no trap follows, and a second run of `srst[s]` does the same again.

**Note**: these are the parts of this block a sequencer's own instructions set up, so they go with its
architectural state; configuration stays, as `SEQ-RST-003` has it for `seq.md`'s fields. Releasing the
units matters most: it is how a host gets a stuffer back from a program that hung holding it.

### MAC-RST-003 — Traces begin in reset

**Statement**: in every trace presented to a checker of this block, `clear = 1` is sampled at edge 1 of
that trace. A harness *presents* a trace from a chosen edge of its run onwards, as `SEQ-RST-006`
defines. A harness may hold `clear` for longer; the anchor is that one edge.

**Acceptance**: every harness for this block establishes the anchor — a simulation harness as the reset
it drives before it reads any check, the executable reference model (PLAN.md) as the state it starts
from — and cites `MAC-RST-003` in a comment where it does. A harness that presents a trace this
requirement does not admit reports a correct design as failing rather than letting a wrong one pass:
every register here is X in an RTL simulation that never reset it, and X reaches `tick_en`.

**This requirement has no emet block, and must not be given one.** Its check *is* the constraint rather
than a property the block owes, and its Statement quantifies over the traces a harness presents
(`README.md`, "Which check a requirement gets", tests 2 and 1), as `FIF-RST-003` says of itself.

**Note**: one edge is enough because every register of this block reads its reset value after a single
asserted edge (`MAC-RST-001`) and the block holds no synchroniser. A harness for the chip needs
`SEQ-RST-006`'s three, and every trace that requirement admits is one this requirement admits.

## Open points

Changes other blocks need before these units work in the chip. Issue #13's dispatch decision keeps
`TOP-*`, `SEQ-*`, `HST-*`, `PMM-*` and `FIF-*` behaviour as it is until chip integration (issue #247)
is done, so they are recorded here and **not** made. Until then the units behind a **†** signal can be
built and checked at this block's ports, and the rest — divider, claims, timer count, `mac_flags`,
`mac_crc` — already meet ports `seq.md` has.

| # | Block | What has to change | For |
|---|-------|--------------------|-----|
| 1 | `SEQ-*` | Ports `pin_in`, `chn_out`, `chn_out_bit`, `chn_out_pins`, `chn_in`, `chn_in_pin`, `chn_in_bit`. An `OUT pins, 1` writes `chn_out_pins` to group pins 0 and 1 in place of `W[1:0]` (`SEQ-OUT-003`), and an `IN pins, 1` shifts in `chn_in_bit` in place of `S[0]` (`SEQ-IN-001`). | The chain, the CRC, the resync and the detector |
| 2 | `SEQ-*` | Port `stf_we`: at such an edge the `OUT` group is written as by an `OUT pins, 1`, at `s`'s place in `SEQ-PIN-006`'s order. `SEQ-PIN-012` says only instructions write a pin; this is a second writer. | `MAC-STF-003` |
| 3 | `SEQ-*` | Ports `trap`, `trap_pc`: at a running edge with `trap` = 1, `PC` takes `trap_pc` and any block or delay outstanding is dropped. `SEQ-REG-001` and `SEQ-ENC-005` already name this writer; the port and the edge are missing, and `SEQ-EXE-002` and `SEQ-EXE-003`, which let `PC` move and a delay end only at tick edges, need the exception. | `MAC-TMR-001`, `MAC-TMR-003` |
| 4 | `SEQ-*` | Port `irq_set`, a sixth writer in the closed list of `SEQ-IRQ-004` and a third write of 1 in `SEQ-IRQ-005`, with set-wins. | `MAC-TMR-005` |
| 5 | `SEQ-*` | The reference model of `SEQ-EXE-006` takes this block's outputs as inputs, or models them. | Every program that uses a unit |
| 6 | `SEQ-*` | Optional: `mac_crc` per sequencer in place of one bus. Until then one sequencer at a time reads its CRC as a value (`MAC-CRC-003`), and `CRC_SEL` becomes unused if it is done. | Two CRC transmitters at once |
| 7 | `SEQ-*` | Port `claim_ref`: `JMP macflag 7` and `WAIT …, macflag 7` read the sequencer's own bit in place of `mac_flags[7]` (`SEQ-JMP-005`, `SEQ-WAI-001`). | Waiting for a unit without an IRQ flag (`MAC-CLM-003`) |
| 8 | `HST-*` | Optional: the trap as `ATTN_CAUSE` bit 4, the candidate `HST-ATN-002`'s Note names. Until then a program's trap handler tells the host, with an `IRQ` flag or a word pushed. | Host sees a deadline without polling |
| 9 | `HST-*` | `HST-CTL-002` says `srst` resets the sequencer's architectural state "and nothing else". This file reads `MACCFG<s>`, `CRC<s>`, `TMR<s>` and the claims as part of that state; that text should name them. | `MAC-RST-002` |
| 10 | All five | The references to "issue #13" and to a `MAC-*` spec "that does not exist yet" become references to this file. | Text only |

## Observations

Filed for the owner. None is a requirement and nothing is built against any.

### What the units cost in flip-flops

Counted from the fields and registers named above, at `N` = 4 and `CRC_W` = 16: 117 configuration bits
and 80 state bits per sequencer, and 55 bits in the shared units with their configuration, which is
**843** in all. The largest items per sequencer are the four 16-bit CRC registers (64) and the
timer's two 24-bit ones (48). If area runs short, the first candidates are `CRC_INIT`, which could be
one bit (all zeros or all ones covers every protocol in the tiers but odd parity, which a flipped
residue covers), and `TMR_LOAD`, which could count in units of 256 cycles.

### Why the resync moves ticks and not only the divider

A scratch model of these rules decoded 300 random low-speed packets of up to 8 payload bytes, heavy in
ones, at transmitter clock errors of 0, ±1.5 % and ±1.75 % and random phase, with `TDIV_INT` = 4 and
`B` = 8: all 300 were received with a matching residue. With the owed ticks removed, so that a
transition only restarted the divider, 6 of 60 such packets failed. The model is not part of this
repository; the verifier's reference model is the check that counts.

### Two worked settings

| Field | UART RX, 115 200, 8 ticks a bit | USB low speed RX |
|-------|--------------------------------|------------------|
| `TDIV_INT`, `TDIV_FRAC` | 52, 21 | 4, 0 |
| `BT` | 7 | 7 |
| `RS_EN`, `RS_PIN` | 1, the RX pin | 1, the D+ pin |
| `CRC_REFIN`, `CRC_POLY`, `CRC_INIT`, `CRC_RES` | 1, `0x0001`, 0, 0 (even parity) | 1, `0xA001`, `0xFFFF`, `0xB001` |
| `STF_LEN`, `COD_DIFF`, `IDLE` | — | 6, 1, 0 |
| `EOP_LEN`, `DET_EN` | — | 10, 1 |
| `maccfg` while receiving | `5'b01001` | `5'b00111` to the end of the PID, then `5'b01111` |

The USB receiver's `IN` group and `DET_DP` name the same pin, since the coder samples the first and
loads its level at SOP from the second. Two things in the study's USB listing change against this file:
a transmitter turns stuffing on from SYNC's first bit, because SYNC's last 1 counts towards the first
run, and a receiver turns the CRC on only after the PID, which the CRC does not cover.

## What this file does not specify

Named so that no reader has to infer it from silence:

- **Manchester coding**, 10BASE-T's 8-byte preamble and its CRC-32: a "Could"-tier build. The CRC is a
  parameter (`MAC-CRC-005`); the coder mode is a later change to this file.
- **CAN's stuffing**, which stuffs after five of *either* value and counts the stuffed bit in the next
  run. `STF_LEN` = 5 covers HDLC and not CAN.
- **Host read-back** of any configuration, claim, count or trap: the region is write-only and `hst.md`
  has no other port here (**Open points**, 8).
- **Which sequencer runs which protocol**, and in what order units are handed over: the programs'.
- **Any fairness between claimants.** A sequencer that never releases keeps its unit until the host
  resets it (`MAC-RST-002`).
