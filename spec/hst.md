# Host SPI link (`HST`)

Status: **v1, MAS v1.** The link between Golem and the host — the RP2040 or RP2350 on the Tiny
Tapeout demo board — and the register map every other block is configured, driven and read
through. `PLAN.md` puts everything without a sub-10 µs deadline on the host, so this link is how
all of it reaches the chip.

The link is an **SPI slave in mode 0** (CPOL = 0, CPHA = 0), **oversampled in the single 48 MHz
core domain** rather than clocked by `SCK` (`TOP-CLK-001`, `TOP-CLK-003`), behind a **flat
register map** of 128 one-byte addresses with an auto-incrementing address, on the four pins
`top.md`'s **Pin map** fixes. Each of those is the owner's decision (issue #9) and this file
specifies it; it does not re-derive it.

Checks in this file are **prose Acceptance lines throughout**, and that is a decision rather than
a conversion still pending: `README.md`, "Which files carry emet" carries the row, and "Why
`hst.md` is prose" under it works the five tests over the shapes an `HST-*` Statement takes. There
is no `unit` block, so nothing here compiles to a monitor.

This file states no **Proof bound** (`README.md`, "Proof obligations"), and needs none: an
Acceptance line is not a proof obligation and takes no bound. Every check here is discharged by
simulation or by reading the generated Verilog.

**Note** paragraphs are explanatory and are never checks, as `README.md` defines them.

## Scope

This file owns:

- the framing: what `CSn` falling and rising mean, bit and byte order, the command byte, and
  what a transfer truncated mid-byte or mid-word leaves behind;
- the register map — every address, its access class, the fields in it and their reset values —
  and what the address does at the top of the map;
- the read turnaround: which `SCK` edge carries the first valid `MISO` bit, cycle-exactly;
- the program-load window and the TX and RX FIFO data windows, including the byte order of a
  16-bit instruction word and a 32-bit FIFO word over an 8-bit link;
- the per-sequencer `run` and `srst` controls and their reset values — `run`'s being the value
  `SEQ-RST-001` requires of this block and leaves the check here;
- the host's clear path into the IRQ flags (`SEQ-IRQ-004`) and into the sticky FIFO error bits;
- `ATTN`: the cause register, the mask, and the pin's value.

It does **not** own, and names only across an interface:

| Block   | File / issue | What it owns that this file reads or writes |
|---------|--------------|----------------------------------------------|
| `TOP-*` | `top.md`     | The pads, the clock, `clear`, the `CSn`/`SCK`/`MOSI` synchronisers, `L_out`, `L_in`, and the bound on the host's `SCK` (`TOP-CLK-004`). |
| `SEQ-*` | `seq.md`     | The configuration fields this map carries — name, width, encoding and reset value — the architectural state `srst` resets, and the IRQ flags this map clears. |
| `PMM-*` | `pmm.md`     | Instruction memory behind the program-load window, and what a running sequencer does when the word at its `PC` is rewritten (park-and-reload). |
| `FIF-*` | `fif.md`     | The FIFOs behind the data windows, the levels, the `parked` and `stalled` status bits, the stall causes it reports and the sticky error bits, and which event sets each of them. |
| `MAC-*` | `mac.md`     | The fields inside the MAC configuration region, and any cause it adds to `ATTN_CAUSE`'s reserved bits. |

## Parameters and named constants

| Name | v1 value | Kind | Meaning |
|------|----------|------|---------|
| `N` | 4 | Build parameter | Sequencers, as `seq.md` defines it. The map's addresses are literals laid out for `N` ≤ 4 (**Observations**). |
| `ADDRS` | 128 | **Not** a parameter | Addresses in the map. Fixed by the 7 address bits of the command byte (`HST-FRM-004`). |
| `REGW` | 8 | **Not** a parameter | Bits in every register of the map (`HST-MAP-001`). |
| `ID_VALUE` | `8'h47` | **Not** a parameter | The value `ID` reads (`HST-MAP-001`). |
| `SCK_MIN` | 4 cycles | **Not** a parameter | The shortest `SCK` level and the shortest `CSn` setup the host may present (`TOP-CLK-004`, `HST-FRM-002`). |

## Interface

**Module name: not fixed by this file**, for the reason `seq.md`'s **Interface** gives: no `unit`
block binds a requirement here to a Verilog module's ports. What this table fixes is
the **name and width of every signal an `HST-*` requirement mentions**. How those signals are
partitioned into Hardcaml modules is the designer's lane.

Signals marked *per sequencer* exist once per sequencer and the **Width** column gives one
sequencer's copy; `s` is the sequencer index, `0` to `N-1`. `run` and `srst` are the two signals
this file states as a single `N`-wide bus instead, one bit per sequencer, because each is the
value of one register of the map (`HST-CTL-001`, `HST-CTL-002`) and `seq.md`'s own table carries
the per-sequencer view of the same wires at width 1.

| Signal | Dir | Width | Peer | Description |
|--------|-----|-------|------|-------------|
| `clock` | in | 1 | `TOP-*` | The only clock, rising edge (`TOP-CLK-001`). |
| `clear` | in | 1 | `TOP-*` | Synchronous reset, active high (`TOP-RST-001`). |
| `csn` | in | 1 | `TOP-*` | Host chip select, active low: the **synchronised** `ui_in[0]` (`TOP-PIN-002`, `TOP-SYN-002`). |
| `sck` | in | 1 | `TOP-*` | Host clock **as data**: the synchronised `ui_in[1]` (`TOP-CLK-003`). |
| `mosi` | in | 1 | `TOP-*` | Host data in: the synchronised `ui_in[2]`. |
| `miso` | out | 1 | `TOP-*` | Host data out → `uo_out[3]`. **The output of `TOP-LAT-001`'s output register, which is this block's** (see the Note). |
| `attn` | out | 1 | `TOP-*` | → `uo_out[0]`, registered as `miso` is (`TOP-PIN-003`). |
| `run` | out | `N` | `SEQ-*`, `FIF-*` | One bus, **not** per sequencer: bit `s` is sequencer `s`'s `SEQ-EXE-005` `run`, driven by `RUN` (`HST-CTL-001`). `FIF-*` reads bit `s` as `parked[s]` inverted (`FIF-STA-001`). |
| `srst` | out | `N` | `SEQ-*` | One bus, **not** per sequencer: bit `s` is sequencer `s`'s per-sequencer reset, driven by `SRST` (`HST-CTL-002`). |
| `cfg_addr` | out | 7 | `SEQ-*`, `MAC-*` | The map address a configuration write is to. |
| `cfg_wdata` | out | 8 | `SEQ-*`, `MAC-*` | The byte that write carries. |
| `cfg_we` | out | 1 | `SEQ-*`, `MAC-*` | 1 at the edge at which that byte is written (`HST-MAP-004`). This is `seq.md`'s `cfg_*` port. |
| `irq_flags` | in | 8 | `SEQ-*` | The eight IRQ flags (`SEQ-IRQ-001`). |
| `irq_host_clr` | out | 8 | `SEQ-*` | Host clears of those flags (`SEQ-IRQ-004`). |
| `parked` | in | 1 | `FIF-*` | *Per sequencer.* The `parked` status bit. |
| `stalled` | in | 1 | `FIF-*` | *Per sequencer.* The `stalled` status bit. |
| `stall_cause` | in | 4 | `FIF-*` | *Per sequencer.* The four stall causes, in `SEQ-EXE-004`'s bit order. |
| `tx_level` | in | 4 | `FIF-*` | *Per sequencer.* Words in the TX FIFO, saturating at 15. |
| `rx_level` | in | 4 | `FIF-*` | *Per sequencer.* Words in the RX FIFO, saturating at 15. |
| `fifo_err` | in | 4 | `FIF-*` | *Per sequencer.* The four sticky error bits (`HST-STA-003`). |
| `fifo_err_clr` | out | 4 | `FIF-*` | *Per sequencer.* 1 at the edge at which the host clears one. |
| `host_tx_data` | out | 32 | `FIF-*` | The word a `TXD<s>` window write presents, shared by every sequencer. |
| `host_tx_push` | out | 1 | `FIF-*` | *Per sequencer.* 1 at the edge at which that word is pushed. |
| `host_rx_data` | in | 32 | `FIF-*` | *Per sequencer.* The word at the head of the RX FIFO. |
| `host_rx_pop` | out | 1 | `FIF-*` | *Per sequencer.* 1 at one edge per word the host reads, the byte-commit edge of that word's byte index 0 (`HST-FIO-002`). |
| `pmem_waddr` | out | 8 | `PMM-*` | `{sequencer[2:0], word[4:0]}` — the instruction word a load write is to. |
| `pmem_wdata` | out | 16 | `PMM-*` | That instruction word. |
| `pmem_we` | out | 1 | `PMM-*` | 1 at the edge at which it is written. |

**Note**: `csn`, `sck` and `mosi` are the **synchronised** pad values, and this is the opposite
reading from `seq.md`'s `prot_in`: the host link's three input chains are fixed at depth 2 and are
not selectable (`TOP-SYN-002`), so they sit in the top level, which is what `TOP-PIN-002`'s
Acceptance means by "connects the synchronised `ui_in[2:0]`". Every cycle count in this file is
therefore counted at this block's ports, and `HST-RDL-001` is the one requirement that also states
the pad-referred count, by adding `L_in` = 2 on the way in (`TOP-LAT-002`).

**Note**: `miso` and `attn` are the output register's outputs and not its inputs, exactly as
`seq.md` reads `pin_out`, and the table says so because the reading decides a cycle. Read the
other way — combinational here, registered in the top level — `HST-RST-001`'s "`miso` = 0 at edge
`e+1`" would put `uo_out[3]` at 0 only at edge `e+2`, a cycle later than `TOP-RST-005` requires,
and `HST-RDL-001`'s turnaround would be one cycle longer than the number this file states.

**Note**: `cfg_addr`, `cfg_wdata` and `cfg_we` are one write bus and not one wire per field:
`seq.md` gives `cfg_*` no width for this file to fill in, and the alternative — a write enable per
field, `N` times fifteen of them plus the per-pin ones — is the wiring the owner's "smallest
decoder in gates" decision (issue #9) exists to avoid. The bus carries the map address, so the
map in this file is still what assigns every field its address; which block's Verilog decodes it
is the designer's lane.

**Note**: no port of this block reaches a protocol pin, and no sequencer reads or drives `csn`,
`sck`, `mosi`, `miso` or `attn`. That is the positive half of `TOP-PIN-002`'s and
`TOP-PIN-003`'s Acceptance lines and the negative half of `SEQ-PIN-001`'s.

## Definitions

- *Edge e*, *value at edge e*, *cycle c*, *pad*: as `README.md` and `top.md`, "Definitions" define
  them for `clk`. `clock` here is that `clk` (`TOP-CLK-001`).
- *Strobe*: an output this file calls 1 "at edge `e`" carries 1 during cycle `e-1` and is sampled
  at edge `e`, which is the convention `seq.md` uses for `tx_pop`, `rx_push` and `maccfg_we`. It is
  1 at that edge and 0 at every other edge unless a requirement says otherwise.
- *Transfer*: the link is **idle** during a cycle in which `csn` carries 1 and is **in a transfer**
  during a cycle in which it carries 0. A transfer begins at the first cycle in which `csn` carries
  0 after a cycle in which it carried 1, and ends with the last cycle before the next cycle in
  which `csn` carries 1 (`HST-FRM-001`).
- *Sample cycle*: a cycle `p` in a transfer in which `sck` carries 1 and carried 0 during cycle
  `p-1`. It is this block's view of an `SCK` rising edge, which the pad carried from cycle `p-2`
  (`TOP-LAT-002`, `d` = 2).
- *Bit n* of a transfer: the `n`-th sample cycle of that transfer, counted from `n` = 1. The
  numbering restarts at 1 in the next transfer.
- *Pad rising edge n*: the `SCK` pad rising edge bit `n`'s sample cycle is this block's view of,
  i.e. the one the pad carried from cycle `p-2` for bit `n`'s sample cycle `p`. The host's own
  numbering of the edges it drives, and the one `HST-RDL-002` is stated in.
- *Commit edge of bit n*: edge `p+1`, where `p` is bit `n`'s sample cycle — the edge at which this
  block captures that bit.
- *Command byte*: bits 1 to 8 of a transfer. *Data byte j*, for `j` ≥ 0: bits `9+8j` to `16+8j`.
- *Byte-commit edge* of a byte: the commit edge of its last bit, i.e. edge `p+1` for the sample
  cycle `p` of its eighth bit.
- *Current address* and *direction*: the 7-bit address and the single `rw` bit the command byte
  loads (`HST-FRM-004`), as the address advances over the transfer (`HST-FRM-006`) and as a `clear`
  resets both (`HST-RST-001`, and `HST-FRM-004`'s reset aside). "The direction the link
  **currently** holds" means this pair's `rw` bit during the cycle under discussion, which in a
  transfer is the command byte's `rw` at every cycle after that byte commits that no `clear` has
  reached, write at every cycle after one has, and nothing at all before it commits — no direction
  being in force until then (`HST-FRM-001`, `HST-FRM-004`).
- *Window*: an address at which the current address does not advance and a word wider than one
  byte is assembled or presented over consecutive data bytes (`HST-WIN-001`).
- *Byte index*: the position of a data byte within a window's word, counted from 0.

## The register map

128 addresses, `0x00` to `0x7F`, every one of them a register of 8 bits (`HST-MAP-001`). The
**Access** column is one of the four classes `HST-MAP-003` defines — **RO** read-only, **RW**
read-write, **W1C** read, and write 1 to clear, **WO** write-only (a read returns `0x00`) — or
`reserved`, which is not one of the four and which `HST-MAP-002` defines instead.
`s` is the sequencer index, `0` to `N-1`, and `N` = 4.

| Address | Name | Access | Contents | Requirement |
|---------|------|--------|----------|-------------|
| `0x00` | `ID` | RO | `8'h47`, at every edge, reset or not. | `HST-MAP-001` |
| `0x01` … `0x07` | — | reserved | Reads `0x00`. | `HST-MAP-002` |
| `0x08 + 2s` | `SSTAT<s>` | RO | Park, stall and stall cause of sequencer `s`. | `HST-STA-001` |
| `0x09 + 2s` | `SLVL<s>` | RO | TX and RX FIFO levels of sequencer `s`. | `HST-STA-002` |
| `0x10` | `RUN` | RW | Bit `s` = `run[s]`; bits `7:N` reserved. | `HST-CTL-001` |
| `0x11` | `SRST` | RW | Bit `s` = `srst[s]`; bits `7:N` reserved. | `HST-CTL-002` |
| `0x12` | `IRQ` | W1C | The eight IRQ flags. | `HST-CTL-003` |
| `0x13` | `ATTN_CAUSE` | W1C | The attention causes; bits `7:4` reserved. | `HST-ATN-001` |
| `0x14` | `ATTN_MASK` | RW | One mask bit per cause. | `HST-ATN-003` |
| `0x15` … `0x17` | — | reserved | Reads `0x00`. | `HST-MAP-002` |
| `0x18 + s` | `SERR<s>` | W1C | Sticky FIFO errors of sequencer `s`; bits `7:4` reserved. | `HST-STA-003` |
| `0x1C` … `0x1F` | — | reserved | Reads `0x00`. | `HST-MAP-002` |
| `0x20 + 8s + 0` | `PMAP_OUT<s>` | WO | `[3:0]` `OUT_BASE`, `[7:4]` `OUT_WIDTH`. | `HST-MAP-004` |
| `0x20 + 8s + 1` | `PMAP_SET<s>` | WO | `[3:0]` `SET_BASE`, `[7:4]` `SET_WIDTH`. | `HST-MAP-004` |
| `0x20 + 8s + 2` | `PMAP_IN<s>` | WO | `[3:0]` `IN_BASE`, `[7:4]` `IN_WIDTH`. | `HST-MAP-004` |
| `0x20 + 8s + 3` | `PMAP_SIDE<s>` | WO | `[3:0]` `SIDE_BASE`, `[6:4]` `SIDE_WIDTH`, `[7]` `SIDE_PINDIRS`. | `HST-MAP-004` |
| `0x20 + 8s + 4` | `OSHIFT<s>` | WO | `[4:0]` `PULL_THRESH`, `[5]` `OSR_DIR`, `[6]` `AUTOPULL`, `[7]` reserved. | `HST-MAP-004` |
| `0x20 + 8s + 5` | `ISHIFT<s>` | WO | `[4:0]` `PUSH_THRESH`, `[5]` `ISR_DIR`, `[6]` `AUTOPUSH`, `[7]` reserved. | `HST-MAP-004` |
| `0x20 + 8s + 6`, `+ 7` | — | reserved | Reads `0x00`. | `HST-MAP-002` |
| `0x40` | `OD` | WO | Bit `n` = `OD` of `uio[n]`, `n` = 0 … 7. | `HST-MAP-004` |
| `0x41` | `OINV0` | WO | Bit `n` = `OINV` of output pin index `n`, `n` = 0 … 7. | `HST-MAP-004` |
| `0x42` | `OINV1` | WO | Bit `n` = `OINV` of output pin index `8+n`, `n` = 0 … 5; `[7:6]` reserved. | `HST-MAP-004` |
| `0x43` | `IINV0` | WO | Bit `n` = `IINV` of input pin index `n`, `n` = 0 … 7. | `HST-MAP-004` |
| `0x44` | `IINV1` | WO | Bit `n` = `IINV` of input pin index `8+n`, `n` = 0 … 4; `[7:5]` reserved. | `HST-MAP-004` |
| `0x45` | `SDEPTH0` | WO | Bit `n` = `SDEPTH` of input pin index `n`, `n` = 0 … 7. | `HST-MAP-004` |
| `0x46` | `SDEPTH1` | WO | Bit `n` = `SDEPTH` of input pin index `8+n`, `n` = 0 … 4; `[7:5]` reserved. | `HST-MAP-004` |
| `0x47` … `0x4F` | — | reserved | Reads `0x00`. | `HST-MAP-002` |
| `0x50` … `0x6F` | MAC configuration | WO | 32 bytes whose fields `MAC-MAP-001` assigns. | `HST-MAP-004` |
| `0x70` | `PMEM_PTR` | RW | `[4:0]` instruction word index, `[7:5]` sequencer index. | `HST-PGM-001` |
| `0x71` | `PMEM_DATA` | WO, window | Instruction words, high byte first, 2 bytes per word. | `HST-PGM-002` |
| `0x72`, `0x73` | — | reserved | Reads `0x00`. | `HST-MAP-002` |
| `0x74 + s` | `TXD<s>` | WO, window | TX FIFO words of sequencer `s`, 4 bytes per word, most significant first. | `HST-FIO-001` |
| `0x78 + s` | `RXD<s>` | RO, window | RX FIFO words of sequencer `s`, 4 bytes per word, most significant first. | `HST-FIO-002` |
| `0x7C` … `0x7F` | — | reserved | Reads `0x00`. | `HST-MAP-002` |

The fields of `seq.md`'s two **Configuration registers** tables are covered exactly once: the
fifteen **per sequencer** configuration fields in `PMAP_*<s>`, `OSHIFT<s>` and `ISHIFT<s>`, and the
four **per pin of the protocol pin array** fields in `OD`, `OINV0`/`OINV1`, `IINV0`/`IINV1` and
`SDEPTH0`/`SDEPTH1`, one bit per instance, at the pin index `seq.md`'s **Pin index spaces** gives
it. The pin indices with
**no pin** — 13, 14 and 15 of the input space and 14 and 15 of the output space — have no
configuration bit and are the reserved bits of `OINV1`, `IINV1` and `SDEPTH1`.

**Note**: the lowest sixteen addresses, `0x00` … `0x0F`, are read-only or reserved, which is what
makes `HST-FRM-006`'s wrap the least destructive of the two answers rather than merely the
cheapest.

## Requirements

### HST-FRM-001 — A transfer is the interval in which `csn` carries 0

**Statement**: the link is in a transfer exactly during the cycles in which `csn` carries 0, as
**Definitions** says. `csn` falling begins a transfer: bit numbering starts at 1, no byte is in
progress, and no current address or direction is in force until the command byte commits
(`HST-FRM-004`). `csn` rising ends it. No sample cycle exists in a cycle in which `csn` carries 1,
so while the link is idle an `sck` transition carries no bit, commits no write, advances no
address, asserts no strobe and does not change `miso`.

**Acceptance**: a cocotb test clocks 32 `SCK` periods with `CSn` held high and then runs one legal
read transfer of `ID`: the read returns `0x47`, so the idle clocking left the bit numbering and the
current address where reset put them, and no register, FIFO, IRQ flag or window pointer changed
during it.

**Note**: because a transfer begins only at a cycle in which `csn` carries 0 *after* a cycle in
which it carried 1, a `clear` in the middle of a transfer leaves the link waiting for `csn` to rise
before any new transfer can begin — which is the whole of `HST-RST-001`'s abandonment rule and
needs no state of its own.

### HST-FRM-002 — What the host owes the link

**Statement**: measured at the pads, a conformant host presents all four of these:

1. each `SCK` level, high and low alike, is held for at least 4 `clk` cycles, and so an `SCK`
   period spans at least 8 (`TOP-CLK-004`);
2. `SCK` carries 0 during the cycle in which `CSn` falls and until the first rising edge of the
   transfer;
3. `CSn` carries 0 for at least 4 cycles before the first `SCK` rising edge of a transfer and for
   at least 4 cycles after the last one;
4. `CSn` carries 1 for at least 4 cycles between two transfers.

A host that violates any of the four violates this requirement, at any frequency and any duty
cycle, and Golem is not required to transfer correctly when it does.

**Acceptance**: an obligation on the host and not on Golem, discharged the way `TOP-CLK-004` is —
by what the checks assume rather than by a property. The `HST-*` checks assume exactly these four
and no more: at least one cocotb test in `test/` drives a transfer with all four at their minimum,
every cocotb test that drives a host transfer at all presents all four, and no property or test
constrains the host's waveform beyond them.

**Note**: the first clause is existential and not universal, because a test is free to present a
clause *wider* than its minimum and one is required to — `HST-RDL-001`'s Acceptance observes the
turnaround at the fastest legal `SCK` **and at a slower one**, and the slower one holds clause 1's
levels for more than 4 cycles. What no test may do is present a waveform narrower than the four, or
assume anything the four do not give; that is the second and third clauses, and the third is the
half `TOP-CLK-004`'s amended Acceptance keeps.

**Note**: clause 1 **is** `TOP-CLK-004`'s Statement, cited rather than re-decided, and the other
three are new here; together they are strictly narrower than clause 1 alone. A waveform clause 1
admits and clause 2 forbids — `SCK` high as `CSn` falls — is therefore legal under `TOP-CLK-004`
and left untested by every check in this file, which is a gap this requirement closes by telling
the host not to present it. `TOP-CLK-004`'s Acceptance is amended to assume these four for that
reason: its earlier wording claimed an assumption admitting "every `SCK` waveform this Statement
declares legal and no other", which no check in this file makes.

**Note**: 4 cycles of `CSn` setup, and not 1, because `csn` and `sck` reach this block through
independent depth-2 synchroniser chains (`TOP-SYN-002`). Two chains fed by edges one cycle apart
can present this block their edges in either order, so a host that drops `CSn` one cycle before the
first `SCK` rising edge can produce a cycle in which `sck` has risen while `csn` still carries 1 —
not a sample cycle (`HST-FRM-001`), and the bit is lost. The same argument is why clause 4 exists:
`CSn` raised and dropped inside 4 cycles may reach this block as no rise at all, and the two
transfers would merge into one.

**Note**: clause 2 is what makes bit 1 of a transfer the first bit of the command byte. `SCK` left
high at `CSn` falling presents its next rising edge after one full period, so the host would be a
bit behind the slave for the whole transfer; the slave cannot detect it, having no view of the
level before `csn` fell.

### HST-FRM-003 — Bit and byte order: most significant first

**Statement**: within every byte, in both directions, the most significant bit is first on the
wire. The value of bit `n` of a transfer is `mosi` during bit `n`'s sample cycle, and the byte
formed by eight consecutive bits has the first of them as its bit 7 and the last as its bit 0.
Bytes follow one another in increasing order: the command byte, then data byte 0, data byte 1, and
so on for as long as the transfer runs.

**Acceptance**: a write of `0x0D` to `ATTN_MASK` reads back `0x0D` and not `0xB0`, its bit
reversal; and the first `MOSI` bit of that data byte is 0, its bit 7.

**Note**: most significant first at every level — within a byte here, across the two bytes of an
instruction word (`HST-PGM-002`) and across the four bytes of a FIFO word (`HST-FIO-001`) — so that
a host SDK has one rule to hold and no field needs a byte-order note of its own.

### HST-FRM-004 — The command byte is `{rw, addr[6:0]}`

**Statement**: the command byte of a transfer is `{rw, addr[6:0]}`: bit 1 of the transfer is `rw`
and bits 2 to 8 are `addr[6]` down to `addr[0]`. `rw` = 1 selects a **read** and `rw` = 0 a
**write**, for the whole of that transfer. At the command byte's byte-commit edge the current
address takes `addr` and the direction takes `rw`; neither changes again before the transfer ends,
except as `HST-FRM-006` advances the address and **reset aside** (`HST-RST-001`). Nothing in the
command byte is a register write and no strobe is asserted for it.

**Acceptance**: a transfer whose command byte is `0x80` reads address `0x00` and returns `0x47`; a
transfer whose command byte is `0x00` writes address `0x00`, which is read-only, and changes
nothing (`HST-MAP-003`); a transfer whose command byte is `0x94` reads `ATTN_MASK` at `0x14`
whatever its later `MOSI` bits are (`HST-FRM-008`).

**Note**: `rw` first rather than last so that the slave knows the direction before it knows the
address, and 1 = read because that is the convention the host's own peripheral libraries use for a
7-bit register address with a direction bit on top.

**Note**: the reset aside is the one way the current address and the direction change under this
Statement before `csn` rises, and `HST-RST-001` is its whole content: `clear` carrying 1 during a
cycle `k` of the transfer is sampled at edge `k+1`, which loads `0x00` into the address register
and write into the direction register, so the link holds those two from cycle `k+1` — the same
cycle `HST-RST-001`'s "the current address is `0x00`, the direction is write" at edge `e+1` names,
read at `e` = `k+1`, and the same cycle `HST-RDL-001`'s third terminator silences `miso` from. The
transfer has **not** ended there: `HST-FRM-001` ends a transfer at `csn` rising and nowhere else,
and `HST-RST-001` abandons this one instead, so without this aside the clause would still fix the
direction at the command byte's `rw` while `HST-RST-001` held it at write, and a read abandoned
mid-byte would be required to go on presenting bits (`HST-RDL-002`) and to carry `miso` = 0 at
once. That is why `HST-RDL-002`'s two direction clauses read the direction the link **currently**
holds rather than this transfer's nominal one; the trace that separates the two readings is the
mid-read `clear` of `HST-RST-001`'s Acceptance, checked at this port by `HST-RDL-002`'s last
Acceptance clause.

### HST-FRM-005 — A write data byte takes effect at its byte-commit edge

**Statement**: in a transfer with `rw` = 0, each complete data byte is written to the register the
current address selects — in so far as that address accepts a write at all, an RO or reserved
address accepting none (`HST-MAP-002`, `HST-MAP-003`) — and the write takes effect
**at that byte's byte-commit edge**, reset aside (`HST-RST-001`, which abandons a transfer a
`clear` reaches: no byte of it commits at any later edge and no strobe is asserted for it): a
register this block holds carries the written value during that cycle, and every strobe this file
names for that write — `cfg_we`, `irq_host_clr`, `fifo_err_clr`, `host_tx_push`, `pmem_we` — is 1
at that edge, unless that address is a window address (`HST-WIN-001`), where the two window
strobes are 1 at the byte-commit edge of the word's **last** byte and at no other: `host_tx_push`
at byte index 3 (`HST-FIO-001`) and `pmem_we` at byte index 1 (`HST-PGM-002`). No earlier bit of
the byte changes any state, so a write is atomic: no register in the map ever holds a partial byte.

**Acceptance**: with the byte's eighth sample cycle at a known cycle `p`, `cfg_we` is 1 at edge
`p+1` and at no other edge of the transfer, `cfg_addr` and `cfg_wdata` carry the address and the
byte during cycle `p`, and a later read transfer of a register this block holds returns the written
value; a transfer stopped after seven bits of the byte changes nothing (`HST-FRM-007`).

**Note**: this edge is the edge `SEQ-PIN-010` calls "the edge `e` at which the configuration
register captures the write", so a `SDEPTH` write whose byte-commit edge is `e` selects the new
stage from cycle `e` onwards and the first instruction to see it is one applied at edge `e+1`. It
is also the edge at which `HST-RDL-003` captures a read byte, which is what makes the first data
bit of a read available in time (`HST-RDL-002`).

### HST-FRM-006 — The current address advances by one per data byte, and wraps

**Statement**: at the byte-commit edge of each complete data byte, the current address becomes
`(current address + 1) mod 128`, unless that address is a window address (`HST-WIN-001`), in which
case it does not change, and reset aside (`HST-RST-001`, which sets the address to `0x00` instead
and abandons the transfer — `HST-FRM-004`). The rule is the same for reads and for writes and does
not depend on whether the addressed register exists, is reserved, or accepted the access. The
address **wraps**; it saturates nowhere, so a burst that runs past address `0x7F` continues at
`0x00`.

**Acceptance**: a four-byte write burst whose command byte addresses `0x14` writes `0x14`, `0x15`,
`0x16` and `0x17` in that order, which is observable as `ATTN_MASK` taking the first byte and the
three reserved addresses taking nothing (`HST-MAP-002`); a three-byte read burst from `0x7E`
returns `0x00`, `0x00` and `0x47`, the last of them `ID` at `0x00` and so the wrap itself.

**Note**: wrap rather than saturate on two grounds. The address register is a 7-bit counter and
wrapping is what it does with no gate added, which is the owner's ground for the flat map at all
(issue #9); and saturation would silently repeat the top register's write for every byte the host
over-clocked, which on a window or a W1C register is worse than a wrap. Either way a host that
bursts past the top of the map is in error — the map's lowest sixteen addresses are read-only or
reserved (**The register map**), so the first bytes a wrapped **write** reaches are discarded.

### HST-FRM-007 — A byte or a word the transfer cuts short has no effect

**Statement**: a byte of which fewer than eight bits have been sampled when the transfer ends
changes nothing: no register is written, no strobe is asserted for it, the current address does not
advance and no window byte index advances. A window word of which fewer than all its bytes have
committed when the transfer ends is discarded the same way: no `host_tx_push` and no `pmem_we`. A
transfer that ends before its command byte is complete does nothing at all, the current address and
the direction being the command byte's to set (`HST-FRM-004`). Two effects of a truncated transfer
are not undone, and they are the only two: the bits a read has already placed on `miso`, and a word
a read of an `RXD<s>` window popped at its byte index 0 and then did not deliver in full
(`HST-FIO-002`).

**Acceptance**: a transfer ending after 4 bits of the command byte, and a write transfer whose
command byte addresses the reserved address `0x1F` ending after its command byte plus 12 bits,
assert no strobe, `cfg_we` included, and leave every register, every IRQ flag and both FIFOs of
every sequencer unchanged, and the following transfer reads `ID` correctly; a write transfer whose
command byte addresses `ATTN_MASK` ending after its command byte plus 12 bits leaves `ATTN_MASK`
holding its first data byte, which is complete (`HST-FRM-005`), and every other register, every IRQ
flag and both FIFOs of every sequencer unchanged; a 6-byte write burst to `TXD0` pushes exactly one
word; a read of `RXD0` ended after two bytes has popped exactly one word, and the following transfer
— presented with all four clauses of `HST-FRM-002` at their minimum, so that its command byte's
byte-commit edge is the tightest the host may make it — returns the word after it.

**Note**: discarding is the only answer that keeps a transfer's effect a function of the bytes that
completed. The alternative — committing the bits received, zero-filled — would make a host's cable
glitch write a register it never named.

**Note**: 12 bits after the command byte are one complete data byte and four bits of a second, and
only the second is cut short. The first commits as any other does (`HST-FRM-005`), so the transfer
as a whole changes nothing only where that byte changes nothing by itself. `0x1F` is such an
address, being reserved (`HST-MAP-002`), and the address the cut byte would reach after it is
`0x20`, `PMAP_OUT<0>` (`HST-FRM-006`), where a design that committed the cut byte asserts `cfg_we`
whatever the four bits were (`HST-MAP-004`).

**Note**: the last Acceptance clause is a check on `FIF-*` as much as on this block. "The following
transfer returns the word after it" holds only if the pop at byte index 0 has advanced the FIFO's
head by that transfer's capture cycle, and this carve-out is what lets that cycle be the *next
transfer's* command byte's byte-commit edge rather than a byte index 3 three bytes later — as
little as 68 `clk` cycles after the pop, the tightest `HST-FRM-002` admits. That is the bound
`HST-FIO-002`'s last Note states, and this clause is the case that sets it — which is why the
clause pins the four clauses at their minimum rather than leaving the gap and the `SCK` period to
the test's choice. `HST-FRM-002`'s own Acceptance guarantees that *some* test drives the four at
their minimum, not that this one does.

### HST-FRM-008 — `mosi` is ignored during a read's data bytes

**Statement**: in a transfer with `rw` = 1, the bits of data byte `j` are sampled and numbered as
`HST-FRM-003` says, and change nothing: no register is written and no strobe asserted. Only the
command byte's `mosi` bits are read in a read transfer.

**Acceptance**: two read bursts of the same four addresses, one with `MOSI` held at 0 for every
data byte and one with it driven to an arbitrary pattern, return the same four bytes and leave
every register equal.

### HST-RDL-001 — `miso` changes once per sample cycle, two cycles after it

**Statement**: let `p` be a sample cycle of a transfer. The `miso` port carries from cycle `p+2`
the bit `HST-RDL-002` assigns to the transfer's next bit position, and holds it until the first of
three cycles: cycle `p'+2` for the next sample cycle `p'`, cycle `c+1` for the first cycle `c`
after `p` in which `csn` carries 1, and cycle `k+1` for the first cycle `k` at or after `p-1` in
which `clear` carries 1. `miso` changes during no other cycle. The third of the three is where this
requirement stops binding altogether rather than merely ending a hold: `clear` abandons the
transfer, and from cycle `k+1` on it is `HST-RST-001` that says what `miso` carries — `miso` = 0 —
whether `k+1` falls inside the hold or before it begins. Referred to the pads: the pad's rising
edge for bit `n` was during cycle
`p-2` (`TOP-LAT-002` at `d` = 2) and `miso` reaches `uo_out[3]` with no further cycle
(**Interface**), so for a pad rising edge during cycle `r` the pad carries the next bit from cycle
`r+4` and from no earlier cycle.

**Acceptance**: with an `SCK` pad rising edge at a known cycle `r` inside a read transfer, a cocotb
test observes `uo_out[3]` carrying the previous bit through cycle `r+3` and the next bit from cycle
`r+4`, at the fastest legal `SCK` — `HST-FRM-002`'s 4-cycle levels — and at a slower one; the
generated Verilog
has exactly one flip-flop between the link state and `uo_out[3]` (`TOP-LAT-001`); and with
`clear` = 1 sampled at an edge `f` inside a read byte, `uo_out[3]` carries 0 during cycle `f`
instead of holding its bit to cycle `p'+2` for that byte's next sample cycle `p'`.

**Note**: the third terminator is the one case this Statement would otherwise contradict, and the
arithmetic behind it is the output register's — `k` rather than `d`, which this file spends on
`TOP-LAT-002`'s synchroniser depth. `clear` carrying 1 during cycle `k` is sampled at edge `k+1`,
which loads 0 into the register `miso` is the output of, so `miso` carries 0 from cycle `k+1` — the
same cycle `HST-RST-001`'s "`miso` = 0 at edge `e+1`" names, read at `e` = `k+1`.
Without that terminator, a `clear` sampled mid-byte of a read would leave this requirement
demanding the bit be held to cycle `p'+2` and `HST-RST-001` demanding 0 from cycle `k+1`, some
cycles earlier, which no design satisfies — and a mid-read `clear` is a trace `HST-RST-001`'s own
Acceptance mandates ("from any state, including … mid-byte of a read").
`HST-RDL-002` carries the matching scope, and it needs one of its own: `HST-RST-001` sets the
direction to write, but the transfer's `rw` does not change and the transfer does not end — so that
requirement's two direction clauses are stated over the direction the link **currently** holds
(`HST-FRM-004`'s reset aside), and its "during every cycle in which the direction the link holds is
write it carries 0" then agrees with `miso` = 0. Read the other way, over the command byte's `rw`,
it would place a read's bit at a pad rising edge after the `clear` and reinstate the same
contradiction one requirement further out: this terminator silences the output register, and
`HST-RDL-002`'s scoping is what stops the bit being demanded back in the host's edge numbering.

**Note**: the four cycles are `L_in` = 2 on the way in, one edge to commit the bit and update the
link state — the commit edge of `HST-FRM-005`, which is also where the address register and the
read byte are captured — and `L_out` = 1 on the way out. None of the three is avoidable: the first
and the third are `top.md`'s constants and the second is what makes the last bit of a byte able to
decide what the next byte presents.

**Note**: the host's margins follow from this count and `HST-FRM-002` alone. The next pad rising
edge is no earlier than cycle `r+8`, so the host has at least 4 cycles — 83 ns at 48 MHz — of setup
before it samples, and the bit it sampled at the rising edge during cycle `r` was stable for the 4
cycles after that edge. Updating `miso` from the **rising** edge rather than the falling one is
what buys that: a falling-edge turnaround has the whole of its budget inside one `SCK` level, which
is 4 cycles at the minimum, and this block needs 4 cycles to turn around — the margin would be zero
and a host at the frequency this file declares legal would sample a bit as it changed.

### HST-RDL-002 — Pad rising edge 9 carries the first valid read bit; `miso` is 0 elsewhere

**Statement**: in a transfer, and for as long as the direction the link holds is **read**, the bit
the host samples at pad rising edge
`8 + 8j + i`, for `j` ≥ 0 and `1 ≤ i ≤ 8`, is bit `8 - i` of data byte `j`. The first valid bit is
therefore at **pad rising edge 9**, the first rising edge after the command byte, and it is bit 7 —
the most significant — of data byte 0. There is no turnaround byte and no turnaround bit. `miso`
carries 0 during every cycle this assigns no bit to, one cycle behind the condition that silences
it, as its output register requires: for every cycle `c` in which `csn` carries 1, `miso` carries 0
during cycle `c+1`, and so during every idle cycle but the first after a transfer; during every
cycle in which the direction the link holds is **write** it carries 0, which in a transfer whose
command byte carried `rw` = 0 is every cycle after that byte commits, the cycles before it falling
to the next clause; and in any transfer it carries 0 up to and including
cycle `p8 + 1`, where `p8` is the sample cycle of the command byte's eighth bit, so the command
byte of a read is silent too — that cycle is the last before the first data bit (`HST-RDL-001`),
and until it no direction is in force at all (`HST-FRM-001`).

Both direction clauses read the direction the link **currently** holds (**Definitions**, *Current
address* and *direction*) and not the `rw` that transfer's command byte carried. The two readings
differ in exactly one case, and `HST-FRM-004`'s reset aside is it: `clear` carrying 1 during a cycle
`k` of the transfer makes the direction write from cycle `k+1` (`HST-RST-001`), so from cycle `k+1`
this requirement assigns no bit and requires `miso` = 0, and the host samples 0 at every pad rising
edge it drives during cycle `k+1` or later — `miso` reaches `uo_out[3]` with no further cycle
(**Interface**) — whatever that transfer's command byte carried and however long `csn` stays 0.

**Acceptance**: at the fastest legal `SCK` (`HST-FRM-002`'s 4-cycle levels), a two-byte read
transfer of `ID`
returns `0x47` as its one data byte, with `uo_out[3]` carrying 0 at every pad rising edge of the
command byte and `0x47`'s bit 7 at pad rising edge 9; a four-byte read burst from `0x00` returns
`0x47`, `0x00`, `0x00`, `0x00`; a write transfer has `uo_out[3]` at 0 throughout; and a read of
`ATTN_MASK` = `0xFF` in which `clear` carries 1 during a cycle `k` inside data byte 0 and no later
than pad rising edge 12's cycle, with `CSn` held low and the host clocking the remaining bits, has
`uo_out[3]` at 0 at every pad rising edge from the first one during cycle `k+1` or later — among
them bit 3 of `0xFF`, the 1 this requirement's own assignment puts at pad rising edge 13 when no
`clear` arrives, pad rising edge 13 being at least 8 cycles after pad rising edge 12's
(`HST-FRM-002`, clause 1) and so during cycle `k+1` or later for any such `k`.

**Note**: no turnaround byte is possible precisely because `HST-RDL-001` updates from the rising
edge. The command byte's eighth bit is committed at edge `p8 + 1`, the addressed register is read
during cycle `p8 + 1` and the first data bit is on the pad during cycle `p8 + 2`, while pad rising
edge 9 is no earlier than cycle `p8 + 6` — 4 cycles of setup (`HST-FRM-002`, clause 1). A slave that
instead turned around on the falling edge after bit 8 would have 4 cycles for 4 cycles of work and
would need the dummy byte this requirement does without.

**Note**: `miso` = 0 and not the previous bit outside a read's data bytes, so that a host sees a
deterministic `0x00` for the command byte of every transfer — including a write transfer, where a
host reading back what it clocked out would otherwise see undefined bits. It is also the value
`TOP-RST-005` requires out of reset, so idle, reset and the command byte agree.

### HST-RDL-003 — A read byte is captured at one edge

**Statement**: data byte `j` of a read carries the value the addressed register held **during cycle
`E`**, where `E` is the byte-commit edge of the byte before it — the command byte's for `j` = 0 and
data byte `j-1`'s otherwise — unless that address is a window address (`HST-WIN-001`), in which
case the window's own requirement gives the capture. The map's nine window addresses are of two
kinds and each kind answers it: the four `RXD<s>` capture one 32-bit word during the cycle `E` that
precedes its byte index 0, and all four of that word's bytes carry that one capture
(`HST-FIO-002`), whose pop sits at a later edge than the capture; the four `TXD<s>` and `PMEM_DATA`
are WO, so every byte of a read of any of them returns `0x00` and the capture cycle decides nothing
(`HST-FIO-001`, `HST-PGM-002`, `HST-MAP-003`).
Every bit `HST-RDL-002` assigns to that byte carries that one value — all eight where the host
clocks the whole byte, and the ones already placed where the transfer cuts the byte short
(`HST-FRM-007`) — **reset aside** (`HST-RST-001`): from the cycle after a `clear`, the direction
the link holds is write (`HST-FRM-004`'s reset aside), so `HST-RDL-002` assigns that byte no
further bit and the host samples 0 rather than this capture at every pad rising edge it drives
during that cycle or later. Changes the register makes while the byte's own bits are being
presented do not reach the host and are not lost: the next read of that address returns the value
at its own capture cycle.

**Acceptance**: a read of `SLVL<s>` during which a sequencer pushes a word, so that the RX level
changes between the byte's second and third bits, returns the level during cycle `E` in all eight
bits, and a second read transfer of `SLVL<s>`, with neither level changing again up to and including
its own cycle `E`, returns the later level; and a two-byte read burst from `SSTAT<s>`, whose data
byte 1 is `SLVL<s>` (`HST-FRM-006`), with the RX level changing once, after data byte 0's cycle `E`
and no later than data byte 1's, returns the later level in data byte 1.

**Note**: stated because the alternative — each bit read live out of the register as it is
presented — would return a status byte assembled from eight different cycles, which is a value the
chip was never in. One capture cycle per byte also makes a burst of status reads a sequence of
snapshots the host can reason about.

**Note**: the later level takes a second transfer because `SLVL<s>` is not a window: the byte after
it in a burst is the register at `0x0A + 2s` (`HST-FRM-006`), which is `SSTAT<s+1>`, or for
`s` = `N-1` the `RUN` register at `0x10`. The burst clause therefore starts one address lower, at
`SSTAT<s>`, and is what a design that captured a whole burst at the command byte's byte-commit edge
fails.

### HST-MAP-001 — 128 addresses, one byte each

**Statement**: the map has the 128 addresses `0x00` to `0x7F` of **The register map**; the register
at each is 8 bits wide; and that table either gives one a name, an access class (`HST-MAP-003`),
the fields in it and their reset values, or marks it `reserved` (`HST-MAP-002`), which is not an
access class and which fixes its read value and its effect on a write instead. No field spans two
addresses: a value wider than 8 bits — an `N`-wide control, a 13- or 14-wide per-pin vector, a
32-bit FIFO word, a 16-bit instruction word — is carried either by two or more named registers,
each written and read independently, or by a window (`HST-WIN-001`). `ID` at `0x00` reads
`8'h47` at every edge, in reset and out of it, and no write changes it.

**Acceptance**: the table covers all 128 addresses, with no address missing and none twice; each of
the nineteen configuration fields of `seq.md`'s two **Configuration registers** tables appears in it
exactly once, with the width that file gives it; and the first transfer after `clear` is released,
with no write of any kind before it, reads `0x47` at `0x00`.

**Note**: `ID` is read-only, constant and at address `0x00` because the three checks that need "a
known register" need one before anything has been configured: `TOP-PIN-002`'s pin map,
`TOP-CLK-004`'s minimum-`SCK` transfer and `HST-RDL-002`'s turnaround all read it. `0x47` is `G`.

### HST-MAP-002 — Reserved addresses and reserved bits

**Statement**: an address **The register map** marks reserved reads `0x00` and ignores writes: the
write changes no state and asserts no strobe, while the current address still advances
(`HST-FRM-006`). A bit position a register's row marks reserved reads 0 and ignores writes, while
the other bits of the same byte are written normally. Nothing but a requirement in this file
assigns a reserved address or bit, and a host writes 0 to them.

**Acceptance**: a write of `0xFF` to every reserved address leaves every register this block holds,
both FIFOs of every sequencer and the IRQ flags unchanged, and every read of those addresses
returns `0x00`; a write of `0xFF` to `OSHIFT<0>` reaches `cfg_wdata` whole, and sequencer 0 then
has `PULL_THRESH` = `5'h1F`, `OSR_DIR` = 1 and `AUTOPULL` = 1 with nothing else changed
(`SEQ-REG-003`, `SEQ-REG-005`).

**Note**: the reserved **bits** of a WO configuration register are enforced where the register is,
which is `SEQ-*`'s or `MAC-*`'s flip-flops and not this block: this block drives `cfg_wdata` whole
and the field decode drops what no field claims. The reserved **addresses** are this block's, since
nothing downstream sees them at all.

### HST-MAP-003 — The four access classes

**Statement**: every register **The register map** gives a **name** is in exactly one of four
classes, which that table's **Access** column names. An address the column marks `reserved` is in
**none** of the four: what a read and a write of one do is `HST-MAP-002`'s, as is a bit position a
named register's row marks reserved. The four:

- **RO** — a read returns the value the register's requirement names; a write changes nothing and
  asserts no strobe.
- **RW** — a write stores the byte in a register this block holds (`HST-FRM-005`); a read returns
  the value that register carries **during** the capture cycle (`HST-RDL-003`), which is what was
  last stored, the reset value if nothing was, or the value the register's own requirement has since
  advanced it to — `PMEM_PTR` being the one RW register of the map that advances itself
  (`HST-PGM-001`).
- **W1C** — a read returns the bits the register's requirement names and **never** clears them; a
  write of 1 to a bit requests that bit's clear at the byte-commit edge and a write of 0 to a bit
  requests nothing.
- **WO** — a write has the effect the register's requirement gives it; a read returns `0x00` and
  has no effect of any kind.

**Acceptance**: one register of each class, each tested with a write of `0xFF` and then a read —
**RO** `ID` returns `0x47` and nothing changed, **RW** `ATTN_MASK` returns `0xFF`, **WO**
`PMAP_OUT<0>` returns `0x00` while the write reached `cfg_wdata` whole (`HST-MAP-004`), and **W1C**
`ATTN_CAUSE` reads `0x00` after the write where no cause's condition still holds, and, with one
cause standing and no write at all, returns the same non-zero byte to two reads in a row.

**Note**: a read never clears, for the reason issue #12 gives in asking for a rule: two readers
exist. The host SDK and a debugger both read status, and a read that cleared would make the second
reader's view depend on whether the first ran. A W1C write also lets the host clear exactly the
bits it has acted on and leave the rest standing, which a clear-on-read cannot express.

**Note**: W1C is written as a *request* because two of the three W1C registers hold no state here:
`IRQ`'s bits are `SEQ-*`'s flip-flops and `SERR<s>`'s are `FIF-*`'s. A clear is a strobe to the
block that owns the bit, and a set arriving at the same edge wins (`HST-CTL-003`, `HST-STA-003`).

### HST-MAP-004 — The configuration addresses are write-only

**Statement**: every address **The register map** names in the per-sequencer configuration block
(`0x20 + 8s + 0` … `0x20 + 8s + 5`, for every `s` below `N`), the pin configuration block
(`0x40` … `0x46`) and the MAC configuration region (`0x50` … `0x6F`) is **WO**. A write to one
asserts `cfg_we` = 1 at the byte-commit edge with `cfg_addr` carrying that address and
`cfg_wdata` the byte (`HST-FRM-005`); a read returns `0x00`. The two addresses each
sequencer's block leaves reserved, `0x20 + 8s + 6` and `+ 7`, are **not** among them, exactly as
`0x47` … `0x4F` are not among the pin block's: they are `HST-MAP-002`'s, and a write to one asserts
no strobe, `cfg_we` included. This block holds none of those registers: they are `SEQ-*`'s and
`MAC-*`'s flip-flops (`seq.md`, **Interface**, `cfg_*`), and their reset values are
`SEQ-RST-003`'s and `MAC-RST-001`'s.

**Acceptance**: a write of `0x21` to `0x20` puts `cfg_we` = 1, `cfg_addr` = `7'h20` and
`cfg_wdata` = `8'h21` at exactly the byte-commit edge and at no other edge, and sequencer 0's `OUT`
group is then two pins wide at base 1 (`SEQ-PIN-002`); a read of `0x20` returns `0x00`, and no
configuration field changes because of it.

**Note**: write-only, and the read-back the host does not get is the price of the owner's "smallest
decoder in gates". A read-back path needs a second 128-way byte mux, built out of the 232
configuration bits `seq.md` defines plus whatever `MAC-*` adds, and spanning three blocks — every
peer decoding `cfg_addr` for reads as well as writes — which is the per-address state the flat map
was chosen to avoid. The host SDK holds the values it wrote, and the fields are observable where
they act: in the pin waveform
and in what an instruction does. It is named under **What this file does not specify** so that no
reader has to infer it from the table.

### HST-CTL-001 — `RUN`, and `run` = 0 out of reset

**Statement**: `RUN` (`0x10`) is RW and this block holds it: bit `s` drives `run[s]` for every
sequencer `s` below `N`, and `run[s]` carries the bit the register holds, during the same cycle and
with no further register. Bits 7 down to `N` are reserved. At every edge after an edge at which
`clear = 1` was sampled, `RUN` = `0x00` and so `run` = 0 for every sequencer, and it stays so until
a write of `RUN` with bit `s` = 1 commits. That is the value `SEQ-RST-001` requires of this block
and leaves the check to it, and this requirement is that check.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, `run[s]` = 0 at edge `e+1`
for every `s` and at every edge after it at which no `RUN` write with bit `s` = 1 has committed; a
write of `0x02` with byte-commit edge `E` puts `run[1]` = 1 during cycle `E`, with `run[0]`,
`run[2]` and `run[3]` still 0, and sequencer 1's first applied instruction is the one at address 0
(`SEQ-RST-001`); a write of `0x00` puts it back to 0 and that sequencer retires nothing from the
cycle of its byte-commit edge onwards (`SEQ-EXE-005`).

**Note**: this is the obligation issue #9's own record names as load-bearing. Instruction memory
has no defined reset contents (`PMM-RST-001`), so a sequencer that ran out of reset would
execute whatever the memory powered up holding and could drive a pad before any configuration
write arrived — which is what `SEQ-EXE-005`'s Note rests `TOP-RST-002` and `TOP-RST-003` on.

**Note**: **park is `run[s]` = 0 and there is no separate park control.** `FIF-*` owns a `parked`
status bit that "reports `run`" (`seq.md`, **What this file does not specify**), so the host parks a
sequencer by clearing its `RUN` bit and reads the result in `SSTAT<s>` (`HST-STA-001`). A second
control that also stopped a sequencer would need a precedence rule against this one and would make
`parked` ambiguous about which stopped it.

### HST-CTL-002 — `SRST`, the per-sequencer reset

**Statement**: `SRST` (`0x11`) is RW and this block holds it: bit `s` drives `srst[s]`, which
carries the bit the register holds during the same cycle, with no further register. Bits 7 down to
`N` are reserved. `srst[s]` is a **level** and not a pulse: it stays 1 until the host writes a 0
there. While it is 1, sequencer `s` applies no instruction and is held in the reset state
`SEQ-RST-001` and `SEQ-RST-002` define, each over its own edge range and the two ranges are not the
same one: the Note below states both exactly. That effect is an obligation this register places on
`SEQ-*` and its check lives there, as `run`'s does. It resets that sequencer's architectural state
and nothing else. That state is in two blocks: what `SEQ-RST-007` resets, and what `MAC-RST-002`
resets in the MAC units: that sequencer's `MACCFG<s>`, `CRC<s>`, `TMR<s>`, `REF<s>`, divider phase
and claims, and the stuffer's and the detector's state where that requirement gives it to that
sequencer. No configuration register (`SEQ-RST-003`, `MAC-RST-002`), no pin (`SEQ-RST-004`), no IRQ flag
(`SEQ-RST-005`) and no FIFO changes because of it. At every edge after an edge at which
`clear = 1` was sampled, `SRST` = `0x00`.

**Acceptance**: a write of `0x02` with byte-commit edge `E` puts `srst[1]` = 1 during cycle `E` and
leaves the other three at 0, a read of `0x11` then returns `0x02`, and a write of `0x00` returns
`srst` to 0; from any state with `clear` = 1 sampled at edge `e`, `SRST` = `0x00` and `srst` = 0 at
edge `e+1`. What sequencer 1 does while `srst[1]` = 1 is checked by `SEQ-RST-007` and `MAC-RST-002`,
since the state it resets is those blocks'.

**Note**: the obligation, stated here so that the `SEQ-*` requirement it asks for is mechanical. It
has two halves and they have **different edge ranges**, on purpose. The **value** half is one window
per *run* of `srst[s]` — a maximal set of consecutive edges at which `srst[s]` = 1 is sampled — and
that window is every edge of the run **but its first**, plus the first edge after that run at which
`srst[s]` = 0 is sampled; a run of `n` edges therefore opens a window of `n` edges, and a one-edge
assertion opens the one-edge window {the edge after it}. In a trace whose `srst[s]` does not fall
again there is no such following edge, so that run's window has no last edge and runs to the end of
the trace — `seq.md` carries that case in the same words. At every edge of such a window sequencer
`s` holds the state `SEQ-RST-001` and `SEQ-RST-002` give it after `clear` — `PC` = `5'd0`,
`X` = `Y` = `OSR` = `ISR` = 0, `isc` = 0, `osc` = 32, at the start of the instruction its `PC`
addresses with no delay tick outstanding. The run's first edge is outside that window because this
is a *synchronous* reset of that sequencer's flip-flops and what a flip-flop captures at an edge is
its value at the edge after it (`README.md`, **Reset**), so at a run's first edge the state still
reads what the sequencer was doing; the window's last edge is inside it because that is the edge at
which the instruction at address 0 reads its `PC` = `5'd0`. The **tick-edge** half is wider: at
every edge at which `srst[s]` = 1 is sampled, each run's first edge **included**, no instruction of
sequencer `s` is applied whatever `run[s]` carries, so such an edge is not a tick edge for that
sequencer. `seq.md` carries both halves as `SEQ-RST-007`, the requirement issue #129 asked of it,
with those same two ranges, so the effect is checked there and this file states only the register
and the port.

**Note**: a level rather than a self-clearing one-shot, because a one-shot needs a width and a
sequencer mid-instruction needs the reset held long enough to be seen at an edge it can be seen at,
which is a second rule this file would have to state and a verifier would have to measure. The
host's sequence is four writes: `SRST[s]` = 1, the program (`HST-PGM-002`), `SRST[s]` = 0,
`RUN[s]` = 1.

**Note**: `srst` resets no FIFO, and this map has no FIFO flush. A program restarted with a stale
word still in its TX FIFO will `PULL` that word; the host drains an RX FIFO by reading it
(`HST-FIO-002`) and has no way to drain a TX FIFO. `FIF-*` adds none either, and says why
(`fif.md`, **What this file does not specify**): a program drains its own TX FIFO in three words
of its prologue, so a host that restarts a program either has it do that or restarts it
mid-stream.

### HST-CTL-003 — `IRQ`, the host's clear path into the IRQ flags

**Statement**: `IRQ` (`0x12`) is W1C over the eight IRQ flags and holds no state of its own: a read
returns `irq_flags` (`SEQ-IRQ-001`) as `HST-RDL-003` captures it, and a write asserts
`irq_host_clr[k]` = 1 at the byte-commit edge for every bit `k` the byte sets and 0 for every bit
it does not. Where a sequencer's `IRQ set k` or the deadline timer's `irq_set[k]` = 1 falls at that
same edge the flag stays 1 — the set wins (`SEQ-IRQ-004`) — so a host that has to know a flag is
clear reads it back. A read clears nothing (`HST-MAP-003`). The flags' reset value is
`SEQ-RST-005`'s.

**Acceptance**: with `irq_flags` = `8'h05`, a read of `0x12` returns `0x05`; a write of `0x01`
puts `irq_host_clr` = `8'h01` at exactly the byte-commit edge and `8'h00` at every other edge of
the transfer, and `irq_flags` = `8'h04` afterwards; a write of `0x00` asserts nothing; and a read
followed by a second read with no write between returns the same byte twice.

**Note**: "at the byte-commit edge" is this *strobe*'s edge (**Definitions**) and not a claim that
`irq_flags[k]` has already changed there — the flag is `SEQ-*`'s flip-flop, and which edge it reads
the clear at is `SEQ-IRQ-004`'s to state, as `HST-ATN-001`'s first Note states it for the one W1C
register this block holds itself. Hence "afterwards" in the Acceptance rather than an edge number
of this file's.

### HST-STA-001 — `SSTAT<s>`, park and stall

**Statement**: `SSTAT<s>` at `0x08 + 2s` is RO and holds no state of its own. Bit 0 is `parked[s]`,
bit 1 is `stalled[s]`, bits 2 up to 5 are `stall_cause[s][0]` to `stall_cause[s][3]` — tick,
delay, wait and fifo, in the bit order `SEQ-EXE-004` fixes, so bit 2 is tick and bit 5 is fifo —
and bits 7 and 6 are reserved. Each bit carries the value of the named input during the cycle
`HST-RDL-003` captures the byte at. What sets each of them is `FIF-*`'s (issue #12).

**Acceptance**: a sequencer blocked on a `WAIT` whose condition is false reads `SSTAT<s>` =
`8'h12`, bits 1 and 4; one with `run[s]` = 0 reads bit 0 set; one retiring an instruction every
tick edge reads `8'h00`; and reading `SSTAT<s>` changes neither the stall nor the park.

**Note**: the stall cause is in the same byte as the stall rather than a register of its own
because a host that polls one always wants the other, and a burst read of `SSTAT<s>` and
`SLVL<s>` — consecutive addresses, which is why they are interleaved per sequencer rather than
grouped by kind — gives it both halves of one sequencer's state in two bytes.

### HST-STA-002 — `SLVL<s>`, the FIFO levels

**Statement**: `SLVL<s>` at `0x09 + 2s` is RO and holds no state of its own: bits 3 down to 0 carry
`tx_level[s]` and bits 7 down to 4 carry `rx_level[s]`, each the number of 32-bit words that FIFO
holds, **saturating at 15** — a level above 15 reads `4'hF`. The levels are `FIF-*`'s, as is the
cycle on which a pushed word becomes visible to the host (issue #12).

**Acceptance**: with `k` words in sequencer `s`'s RX FIFO and none in its TX FIFO, a read of
`0x09 + 2s` returns `k` in its high nibble and 0 in its low one, for every `k` from 0 to the FIFO
depth; and a read changes neither level.

**Note**: four bits and saturating, so that the field stays defined whatever depth `FIF-*`'s build
parameter takes. v1's depth is 4 words (issue #12) and the field never saturates there; a level
that wrapped instead would read "empty" on a full FIFO, which is the one wrong answer a host acts
on.

### HST-STA-003 — `SERR<s>`, the sticky FIFO errors

**Statement**: `SERR<s>` at `0x18 + s` is W1C over the four sticky error bits of sequencer `s` and
holds no state of its own: bits 3 down to 0 carry `fifo_err[s]` — bit 0 TX overflow, bit 1 TX
underflow, bit 2 RX overflow, bit 3 RX underflow — and bits 7 down to 4 are reserved. A write
asserts `fifo_err_clr[s][k]` = 1 at the byte-commit edge for every bit `k` the byte sets; a read
clears nothing. Which event sets each bit, and that a set at the same edge as a host clear wins, is
`FIF-*`'s (issue #12); this file owns the bit positions, the address and the host's clear.

**Acceptance**: with `fifo_err[1]` = `4'b0100`, a read of `0x19` returns `8'h04`; a write of `0x04`
to `0x19` puts `fifo_err_clr[1]` = `4'b0100` at exactly the byte-commit edge and `4'b0000` at every
other edge, and the bit reads 0 afterwards; a write of `0x08` to `0x19` leaves bit 2 standing.

**Note**: set-wins at a coincident edge is asked of `FIF-*` rather than stated here for the reason
`SEQ-IRQ-004` gives for the IRQ flags: the bit is that block's flip-flop, a lost set is a lost
error report and a lost clear is one more read. Sticky bits exist at all because the owner's
decision for issue #12 is that backpressure never drops silently.

**Note**: for the same reason, "at the byte-commit edge" is this *strobe*'s edge (**Definitions**)
and not a claim about `fifo_err[s][k]`, whose own writers and the edge each of them is read from are
`FIF-ERR-005`'s; `HST-ATN-001`'s first Note states that arithmetic for the one W1C register of the
map this block holds itself.

### HST-WIN-001 — What a window is

**Statement**: nine addresses of the map are **windows**: `PMEM_DATA` (`0x71`), `TXD<s>`
(`0x74 + s`) and `RXD<s>` (`0x78 + s`). At a window address the current address does not advance
after a data byte (`HST-FRM-006`); the window's **byte index** advances instead. The byte index
counts the bytes of the window's word: it is 0 at the first data byte at which the current address
is that window's, it advances by one at the byte-commit edge of each data byte at a window address,
and it wraps to 0 after the word's last byte — word length 2 bytes for `PMEM_DATA` and 4 for
`TXD<s>` and `RXD<s>`. It is 0 again at
the start of every transfer and at every byte at which the current address has just changed, so a
burst that walks into a window from a lower address starts that window's word at byte index 0 and
no window word straddles two transfers.

**Acceptance**: an 8-byte write burst whose command byte addresses `TXD0` pushes exactly two words
and leaves the current address at `TXD0`; a 5-byte write burst from `0x73` discards its first byte
at that reserved address, advances to `TXD0` and pushes exactly one word from the remaining four; a
5-byte burst to `TXD0` pushes exactly one word and discards the fifth byte, that byte being byte
index 0 of a second word the transfer does not complete (`HST-FRM-007`); and two successive
transfers of 2 bytes each to `TXD0` push nothing at all.

**Note**: a window is what makes a 64-byte program load and a FIFO burst fit a 128-address map at
all. Program memory is `N` × 32 × 16 bits = 256 bytes for `N` = 4, twice the whole address space,
so the auto-incrementing *address* cannot walk it; the window's own byte index and pointer do
(`HST-PGM-001`). One byte index serves all nine windows, because the current address holds while a
window is being accessed and so at most one window is in use per transfer.

### HST-PGM-001 — `PMEM_PTR`, the program-load pointer

**Statement**: `PMEM_PTR` (`0x70`) is RW and this block holds it: bits 4 down to 0 are the
instruction word index inside one sequencer's memory, 0 to 31 (`WORDS` = 32), and bits 7 down to 5
are the sequencer index. It names the word the next `PMEM_DATA` write reaches, and `pmem_waddr`
carries it **during the cycle before that write's own edge** and at no other cycle this file
constrains (`HST-PGM-002`; see the Note). It becomes `(PMEM_PTR + 1) mod 256` at the byte-commit
edge of every complete `PMEM_DATA` word (`HST-PGM-002`), carrying from the word index into the
sequencer index, and is written directly as a register at any time. At every edge after an edge at
which `clear = 1` was sampled, `PMEM_PTR` = `0x00`.

**Acceptance**: a write of `0x43` to `0x70` followed by a read of `0x70` returns `0x43`; after a
64-byte burst to `PMEM_DATA` started at `PMEM_PTR` = `0x00`, a read of `0x70` returns `0x20`; and
from any state with `clear` = 1 sampled at edge `e`, a read after it returns `0x00`.

**Note**: `pmem_waddr` is **not** required to mirror `PMEM_PTR` continuously. The only cycles at
which this file pins that port are the ones `HST-PGM-002` names — the cycle before each
`pmem_we` = 1 edge, one per complete `PMEM_DATA` word — and between those a design may hold the last
value, drive `PMEM_PTR` combinationally, or carry anything at all, because `pmem_we` = 0 at every
other edge and what the memory does with `pmem_waddr` there is `PMM-*`'s (`PMM-LD-001`), which
takes it only at a write edge. A continuous mirror satisfies the requirement and is the obvious
implementation; what the requirement does not do is let anyone *read* `PMEM_PTR` off that port
between writes, which is why `README.md`'s "Why `hst.md` is prose" counts this register as state no
port exposes at an arbitrary edge, and why this requirement's own Acceptance reads the pointer back
over a transfer rather than at a port.

**Note**: one 8-bit counter over `{sequencer, word}` rather than two registers, so that the carry
out of the word index walks on to the next sequencer and one transfer loads every program: with
`N` = 4 that is a command byte, one pointer byte and 256 data bytes. Three bits of sequencer index
rather than two so the register's shape does not change if `N` grows, though the map's addresses
would (**Observations**).

**Note**: writes to a sequencer index at or above `N` reach no memory (`HST-PGM-002`) rather than
aliasing onto a real one, because an SDK that computed an index wrongly would otherwise overwrite a
running program with no symptom at the link.

### HST-PGM-002 — `PMEM_DATA`, the program-load window

**Statement**: `PMEM_DATA` (`0x71`) is a WO window of word length 2 (`HST-WIN-001`). A 16-bit
instruction word arrives **high byte first**: byte index 0 carries `instr[15:8]` and byte index 1
carries `instr[7:0]`. At the byte-commit edge of byte index 1, `pmem_wdata` carries that word,
`pmem_waddr` carries `PMEM_PTR`, and `pmem_we` = 1 at that edge unless `PMEM_PTR[7:5]` is at or
above `N`, in which case the word is discarded and `pmem_we` stays 0; `PMEM_PTR` advances at that
same edge either way. A read of `0x71` returns `0x00`, asserts no `pmem_we` and advances no
pointer — its byte index advances as `HST-WIN-001` says, that rule being the same for reads and
writes — and this file provides no read-back of instruction memory. What the memory then does with
the word, and what a sequencer whose `PC` addresses a word being rewritten does, is `PMM-*`'s
(`PMM-LD-001`, `PMM-LD-003`); this file requires neither `run[s]` = 0 nor `srst[s]` = 1 during a
load.

**Acceptance**: one write transfer with command byte `0x70`, then `0x00`, then 64 bytes — the
address advancing from `PMEM_PTR` to `PMEM_DATA` after the pointer byte (`HST-FRM-006`) and
holding there — asserts `pmem_we` at exactly 32 edges, each the byte-commit edge of an
even-numbered data byte of the burst, data byte 0 being the pointer byte, with `pmem_waddr` carrying
`0x00` … `0x1F` in that order and `pmem_wdata` each pair of bytes high byte first, both of them
**during the cycle before the edge they belong to** — so a design that presented the pointer after
its advance, rather than before, fails this check; sequencer 0 then executes that program from
address 0 when `run[0]` rises
(`SEQ-RST-001`); and the same burst with `PMEM_PTR` = `0x80` asserts `pmem_we` at no edge.

**Note**: one transfer of 66 bytes loads one sequencer, which is why the pointer sits at `0x70` and
the window immediately after it at `0x71`: the command byte addresses the pointer, the pointer byte
sets it, the address advances once into the window and then holds there for the program. At the
6 MHz ceiling `TOP-CLK-004` sets, that is 88 µs for one program and 344 µs for four — a
configuration cost, outside every deadline window, and the reason park-and-reload exists at all
(`PMM-PAR-005`).

**Note**: high byte first is `HST-FRM-003`'s rule applied one level up, and the order matters here
more than elsewhere: the two bytes of an instruction word are not interchangeable, and an assembler
emitting them the other way round would load `JMP`s as `SET`s (`SEQ-ENC-002`'s opcode is
`instr[15:13]`, which is in the **first** byte on the wire).

### HST-FIO-001 — `TXD<s>`, the TX FIFO data window

**Statement**: `TXD<s>` (`0x74 + s`) is a WO window of word length 4 (`HST-WIN-001`). A 32-bit word
arrives **most significant byte first**: byte index `k` carries bits `31-8k` down to `24-8k`. At
the byte-commit edge of byte index 3, `host_tx_data` carries the assembled word and
`host_tx_push[s]` = 1 at that edge. A push while that FIFO is full is an attempt this block still
makes: what becomes of the word and which sticky bit it sets is `FIF-*`'s (issue #12,
`HST-STA-003`). A read of `TXD<s>` returns `0x00` and pushes nothing; its byte index advances as
`HST-WIN-001` says, that rule being the same for reads and writes.

**Acceptance**: a four-byte burst `0x12 0x34 0x56 0x78` to `TXD2` asserts `host_tx_push[2]` = 1 at
exactly one edge, with `host_tx_data` = `32'h12345678` during the cycle before it and
`host_tx_push` = 0 for every other sequencer; a `PULL` by sequencer 2 then reads that word
(`SEQ-FIO-003`); a read transfer of `TXD2` asserts no push.

### HST-FIO-002 — `RXD<s>`, the RX FIFO data window

**Statement**: `RXD<s>` (`0x78 + s`) is an RO window of word length 4 (`HST-WIN-001`). In a
transfer with `rw` = 1 two distinct edges govern it:

1. **Capture.** `E` is a byte-commit edge after which the window's byte index is 0: the command
   byte's byte-commit edge when the command byte addresses `RXD<s>`, the byte-commit edge at which
   the current address becomes `RXD<s>` (`HST-FRM-006`), or the byte-commit edge of a byte index 3.
   The word the window presents is `host_rx_data[s]` during cycle `E`; it is held from cycle `E+1`
   until the next capture, and all four of its bytes carry that one value, most significant byte
   first — byte index `k` carries bits `31-8k` down to `24-8k`, sampled by the host under
   `HST-RDL-002`.
2. **Pop.** `host_rx_pop[s]` = 1 at `C`, the byte-commit edge of that word's **byte index 0**, and
   at no other edge — reset aside (`HST-RST-001`): a `clear` the transfer meets before `C` abandons
   it, and no pop is asserted for it.

The capture asserts no strobe and changes no FIFO, so a capture at an `E` that no data byte
follows pops nothing and loses nothing. A pop of an empty FIFO is an attempt this block still
makes: what the four bytes then carry and which sticky bit it sets is `FIF-*`'s (issue #12). In a
transfer with `rw` = 0 the window pops nothing and the write is discarded (`HST-MAP-003`).

**Acceptance**: with two words in sequencer 3's RX FIFO, a read burst of 8 data bytes from `RXD3`
returns both words in order, most significant byte first, and asserts `host_rx_pop[3]` = 1 at
exactly two edges and `host_rx_pop` = 0 for every other sequencer; reads of `SLVL<3>` before and
after that transfer differ by two in their high nibble; a read burst of 4 data bytes from `RXD3`
asserts `host_rx_pop[3]` = 1 at exactly one edge and a following read burst returns the second
word, so a host reading whole words loses none; a read transfer whose command byte addresses
`RXD3` and which ends with no data byte at all asserts no pop; and a write transfer to `RXD3`
asserts no pop.

**Note**: the capture and the pop are one byte apart, the next capture — in a burst that runs on to
a second word — three bytes after the pop, and no one of the three edges can move. The capture is
at cycle `E` because the first of the four bytes has to be on `miso` two cycles after the preceding
byte's last sample cycle (`HST-RDL-001`), which is cycle `E+1`. The pop cannot be at edge `E+1`,
where an earlier draft of this requirement put it: a strobe at edge `E+1` carries 1 during cycle `E`
(**Definitions**), and during cycle `E` this block cannot yet know whether a byte index 0 follows
at all — `csn` still carries 0 (`HST-FRM-002`, clause 3) and the next sample cycle is at least 8
cycles away (clause 1), so the end of the transfer and a further word are indistinguishable then.
Byte index 0's own byte-commit edge is the earliest edge at which the question is settled, and it
is settled by then because all eight of that byte's bits have been sampled. Margin is not the
constraint either way: the two candidate edges are one byte apart, so each leaves `FIF-*` the same
time to answer a pop to within one byte time, whichever edge the next capture falls on. How much
time that is is the bound the last Note below states, and it is not the 24 bit times a burst that
runs on to byte index 3 leaves, because a burst need not run on.

**Note**: the price of popping at `C` rather than at the word's end is the one exception
`HST-FRM-007` records: a read transfer that ends after byte index 0's byte-commit edge and before
byte index 3's has popped a word it did not deliver in full, and the host loses it. Popping at edge
`E+1` would have cost strictly more — one undelivered word at the end of *every* read burst that ended on a word
boundary, the common case — and popping at byte index 3's edge instead would put the pop at the
very edge of the next word's capture, making the captured value turn on a pop answered at no
notice at all, which is a latency no bound stated here could buy and which is `FIF-*`'s to decide
(**What this file does not specify**). The bound the edges as placed do ask for is the last Note's.

**Note**: what the three edges ask of `FIF-*` is one bound and no more — that a pop sampled at edge
`C` has brought the next word to `host_rx_data[s]` by the **next capture cycle, whichever of
clause 1's three edges that cycle belongs to**, and that cycle is never earlier than **cycle
`C`+68**. The tightest case is not the byte index 3 one, which leaves 24 bit times and so
at least 192 cycles (`HST-FRM-002`, clause 1): a read transfer that ends just after byte index 0's
byte-commit edge is exactly the case `HST-FRM-007`'s carve-out admits, and there the next capture
is the *next transfer's* command byte's byte-commit edge. The four clauses of `HST-FRM-002` put
that edge at least 68 cycles after `C` — 4 cycles of `CSn` held low after the last `SCK`
rising edge (clause 3), 4 cycles of `CSn` high between the transfers (clause 4), 4 cycles of `CSn`
setup before the next transfer's first `SCK` rising edge (clause 3), then 7 `SCK` periods of 8
cycles each from bit 1 to bit 8 of the command byte (clause 1) — the two synchroniser delays
cancelling, since both byte-commit edges sit 3 cycles after the pad rising edge that produces them
(**Definitions**). That addition counts clause 3's hold inclusive of the last rising edge's own
cycle and its setup exclusive of the first one's; counted both ways alike, as clause 3's "before"
is counted here, the hold runs one cycle further and the tightest legal case is **69**. The bound
stated on `FIF-*` is the smaller of the two, so it holds under either reading of clause 3 and is at
most one cycle stricter than the host can actually be. So the bound is 68 cycles and no more is
asked: `FIF-*` has 68 cycles from the edge at which it samples `host_rx_pop[s]` = 1 to present the
next word — the word is on `host_rx_data[s]` during cycle `C`+68 — and need never answer a pop
faster than that (issue #12). Two Acceptances check it between them — the one above, where a
burst returning two words in order is false if the head arrives late in the 24-bit-time case, and
`HST-FRM-007`'s truncated-read clause, which pins `HST-FRM-002`'s four clauses at their minimum and
is the 68-cycle case itself.

### HST-ATN-001 — `ATTN_CAUSE`: set while the cause holds, cleared by writing 1

**Statement**: `ATTN_CAUSE` (`0x13`) is W1C and this block holds it. Bit `i` is a flip-flop of this
block with exactly three writers, and each of the three writes *at* an edge and is read from the
edge after it. Where cause `i`'s condition (`HST-ATN-002`) holds at edge `e`, bit `i` = 1 at edge
`e+1`. Where edge `e` is the byte-commit edge of a write to `0x13` whose bit `i` is 1, bit `i` = 0
at edge `e+1`. Where those two fall at one edge `e`, bit `i` = 1 at edge `e+1` — the set wins, as it
does for the IRQ flags (`SEQ-IRQ-004`). At every other edge `e`, bit `i` at edge `e+1` is its value
at edge `e`, so a condition that held at one edge only stays reported until the host clears it; and
at edge `e` itself the bit is still whatever it carried before any of the three wrote there, a set
at that edge and a clear at that edge alike. A read clears nothing (`HST-MAP-003`). At every edge
after an edge at which `clear = 1` was sampled, `ATTN_CAUSE` = `0x00`, and bit `i` stays 0 until an
edge `e` at which cause `i`'s condition holds, reading 1 at edge `e+1` — a `clear` sampled at the
same edge as a set wins over it, being the one writer that outranks the set.

**Acceptance**: from a state in which bit 0 = 0, with cause 0's condition holding at edge `e` and
false at every edge after it, bit 0 = 0 at edge `e` and 1 at edge `e+1`, and every read of `0x13`
after it returns bit 0 set until a write of `0x01` whose byte-commit edge is `E`, where bit 0 = 1 at
edge `E` and 0 at edge `E+1`; with cause 0's condition holding at edge `E` as well, that same write
leaves bit 0 = 1 at edge `E+1`; a write of `0x02` leaves bit 0 standing; and from any state with
`clear` = 1 sampled at edge `e`, `ATTN_CAUSE` = `0x00` at edge `e+1` and a read after it returns
`0x00` if no condition has held since.

**Note**: edge `e+1` and not edge `e`, for the reason `README.md`'s **Timing** and **Reset**
conventions give: bit `i` is a flip-flop of this block, so it captures a set or a clear *at* edge
`e`, and the value a flip-flop captures at edge `e` is its value at edge `e+1` — "value at edge `e`"
being the value a flip-flop *reading* the signal captures there. A requirement putting the bit at
its new value *at* the edge the condition or the write is sampled would be met by no synchronous
design at all, which is the reading issue #142 took out of `seq.md`'s reset requirements and issue
#154 raises against `SEQ-IRQ-004`. Three clauses already in place read it this way and need no
correction: `HST-FRM-005` puts a write's value in the register it reaches "during that cycle",
which for a byte-commit edge `E` is cycle `E` and so that register's value at edge `E+1` (`top.md`,
**Definitions**, *Cycle c*); this requirement's own reset clause is that same arithmetic read for
`clear`; and `HST-ATN-003`'s Note works the pin's off-by-one from a cause "cleared by the host at
edge `c+1`" whose expression is `0x00` during cycle `c+1`, which is the cleared bit read at edge
`c+2`. So "the edge in question" in `HST-ATN-002` is the edge a condition is *evaluated* at and not
the edge its bit reads 1, and a cause holding at edge `e` reaches `attn` during cycle `e+1`
(`HST-ATN-003`).

**Note**: the two other byte-commit-edge clauses of this file are not this shape and are left as
they stand. `HST-CTL-003`'s `irq_host_clr[k]` and `HST-STA-003`'s `fifo_err_clr[s][k]` are
**strobes** asserted at that edge (**Definitions**, *Strobe*) and not flip-flops of this block said
to have already moved: this block holds no bit of `IRQ` or of `SERR<s>` (`HST-RST-002`), and which
edge the flag or the sticky bit reads its new value at is the owning block's — `SEQ-IRQ-004` and
`FIF-ERR-005`. `ATTN_CAUSE` is the one W1C register of the map whose bits this block does hold,
which is why it is the one that had to state the edge.

**Note**: "set at every edge at which the condition holds", rather than at the edge the condition
becomes true, is what lets one rule serve both kinds of cause. A momentary condition latches until
the host clears it; a condition that still holds at the byte-commit edge of a clear, or at any edge
after it, re-sets the bit at the edge after that one, so a host that clears too early cannot lose an
attention — it sees the bit again and `ATTN` never drops. The alternative, a bit that tracked its
condition with no latch, would drop a cause the host had not yet read.

### HST-ATN-002 — The four causes

**Statement**: bits 3 down to 0 of `ATTN_CAUSE` carry these four conditions, each evaluated at the
edge in question and each over every sequencer `s` below `N`:

| Bit | Name | Condition |
|-----|------|-----------|
| 0 | `RXAVAIL` | `rx_level[s]` ≠ 0 for some `s` — the host has a word to read. |
| 1 | `TXSTARVE` | `run[s]` = 1 and `tx_level[s]` = 0 for some `s` — a running program is out of data. |
| 2 | `FERR` | some bit of `fifo_err[s]` is 1 for some `s` — a sticky FIFO error is standing. |
| 3 | `IRQSET` | `irq_flags` ≠ `8'h00` — a sequencer or its deadline timer has raised a flag. |

Bits 7 down to 4 are reserved (`HST-MAP-002`) and read 0. A requirement of another block may assign
one, under `HST-ATN-001`'s rule and with no change to it.

**Acceptance**: each of the four conditions, driven alone from a state in which `ATTN_CAUSE` is
`0x00`, sets its own bit and no other; with `run` = `4'h0`, an empty TX FIFO on every sequencer
leaves bit 1 at 0; and with `ATTN_MASK` = `0xFF` each of the four raises `attn` (`HST-ATN-003`).

**Note**: the host learns *that* something happened from the pin, *what kind* from these four bits
and *where* from `SSTAT<s>`, `SLVL<s>`, `SERR<s>` and `IRQ` — which is the division issue #9 asks
for: a register read to learn why is fine, a poll to learn whether is not. There is no per-sequencer
cause bit because `N` × 4 of them is two more registers and a wider mask, and a host whose
attention is up reads the per-sequencer status anyway.

**Note**: bit 1 is gated on `run[s]` because an unused sequencer's TX FIFO is empty for ever, and an
ungated cause would stand from reset for every sequencer the host never started — an attention that
is always up is an attention that tells the host nothing. The other three need no gate: a word in an
RX FIFO, a sticky error and a raised flag are each actionable whatever `run` carries.

**Note**: the first candidate for a reserved bit is `MAC-TMR-001`'s deadline trap (`mac.md`, **Open
points**, 8), which is the one event in the chip that is momentary by nature and that this
register's latch was shaped to carry.

### HST-ATN-003 — `ATTN_MASK` and the `attn` pin

**Statement**: `ATTN_MASK` (`0x14`) is RW and this block holds it, one bit per cause bit of
`ATTN_CAUSE`. The `attn` port carries the OR of `ATTN_CAUSE & ATTN_MASK` over the eight bit
positions — a **level**, not a pulse — through this block's output register: the value that
expression takes during cycle `c` reaches `attn`, and so `uo_out[0]` (`TOP-PIN-003`,
`TOP-LAT-001`), during cycle `c+1`. At every edge after an edge `e` at which `clear = 1` was
sampled, `ATTN_MASK` = `0x00` and `attn` = 0: the output register takes `clear` as `miso`'s does
(`HST-RST-001`), so `attn` = 0 from edge `e+1` whatever the expression carried during the cycle
`clear` was sampled in, and with `ATTN_CAUSE` = `0x00` as well (`HST-ATN-001`) it stays 0 — which is
`TOP-RST-004` read at this port.

**Acceptance**: from any state with `clear` = 1 sampled at edge `e`, `attn` = 0 at edge `e+1`, and
after it `attn` carries 0 during every cycle `c+1` for which `ATTN_CAUSE & ATTN_MASK` was `0x00`
during cycle `c`; with `ATTN_MASK` = `0x01` and cause 0 set during cycle `c`, `attn` = 1 during
cycle `c+1` and stays 1 until the cause is cleared or masked, dropping one cycle after either; and
with `ATTN_MASK` = `0x00` no cause raises it.

**Note**: the first clause is stated **in cycles** and not at edges, because the output register
puts the pin one cycle behind the expression and "`attn` = 0 at edge `f`" is "`attn` carries 0
during cycle `f-1`" (`README.md`, *Value at edge e*), which is the expression during cycle `f-2`.
Read at edges against the preceding cycle it would be one cycle out and falsifiable: an unmasked
cause holding during cycle `c` and cleared by the host at edge `c+1` makes the expression `0x00`
during cycle `c+1`, while `attn` is still 1 at edge `c+2`. That is the same cycle the second
clause's "dropping one cycle after either" names, from the other side.

**Note**: level, because a pulse the host misses is an attention lost and the point of the pin is
that the host never polls to learn *that* something happened (issue #9, issue #12). A level also
needs no minimum width stated against the host's own sampling, which a pulse on a pin read by
software would.

**Note**: the mask resets to 0, so the pin is silent until the host unmasks a cause. Not because a
cause stands at reset — none does: `rx_level`, `fifo_err` and `irq_flags` are all 0 after `clear`
(`SEQ-RST-005`, and `FIF-*`'s reset values), and `TXSTARVE` is gated on `run`, which is the reason
`HST-ATN-002`'s own Note gives for the gate. What the mask buys is the interval between reset and
the host's first write: `ATTN_CAUSE` latches (`HST-ATN-001`), so the first cause the chip raises
once the host starts configuring it would assert the pin at the next edge and hold it there, and a
mask resetting to `0xFF` would make that an interrupt into a host with no handler installed. The
host's order is configure, then unmask.

### HST-RST-001 — Reset: the link

**Statement**: at every edge after an edge at which `clear = 1` was sampled, the link
holds no transfer: no byte is in progress, bit numbering holds nothing, the current address is
`0x00`, the direction is write, every window byte index is 0, and `miso` = 0 — the last of which is
`TOP-RST-005` read at this port. A transfer in progress when `clear` arrives is abandoned: no byte
of it commits at any later edge, no strobe is asserted for it, and because `HST-FRM-001` begins a
transfer only at a cycle in which `csn` carries 0 after a cycle in which it carried 1, no new
transfer begins until the host raises `CSn` — whatever `CSn` and `SCK` were doing when `clear`
arrived.

**Acceptance**: from any state, including mid-byte of a write transfer and mid-byte of a read, with
`clear` = 1 sampled at edge `e`: `miso` = 0 at edge `e+1` and at every edge after it until the host
begins a read transfer; no register, FIFO, IRQ flag or pointer changes at any later edge of the
abandoned transfer, even where the host goes on clocking the remaining bits of a write byte with
`CSn` still low; and the first transfer after `CSn` next falls reads `ID` correctly.

**Note**: abandonment rather than resumption, because the bits already shifted in are half of a
command byte whose other half was clocked before a reset the host may not know happened. Requiring
`CSn` to rise is how the host and the chip agree on where the next byte boundary is, and it costs
the host nothing: a host that resets the chip raises `CSn` anyway.

**Note**: this Statement overrides six clauses that would otherwise bind over the abandoned
transfer, and each of them says so where it is stated rather than leaving the precedence to be
inferred here: `HST-FRM-004`'s constant address and direction, `HST-FRM-005`'s write at a
byte-commit edge, `HST-FRM-006`'s advance of the address, `HST-FIO-002`'s pop at `C`,
`HST-RDL-001`'s hold of a read bit — whose third terminator is also where `miso` = 0 starts, cycle
`k+1` for the cycle `k` in which `clear` carried 1, which is this Statement's edge `e+1` read at
`e` = `k+1` — and `HST-RDL-003`'s one capture over the bits of a read byte, which a `clear` leaves
binding on the bits `HST-RDL-002` had already assigned and on no later one. `HST-RDL-002` needs no
override but does need the scope `HST-FRM-004`'s aside gives it: the transfer it is stated over has
not ended — `csn` may carry 0 for the rest of the trace — so its direction clauses are read over
the direction the link currently holds, which this Statement has made write.

### HST-RST-002 — Reset: the registers this block holds

**Statement**: at every edge after an edge at which `clear = 1` was sampled, every register this
block holds reads its reset value: `RUN` = `0x00` (`HST-CTL-001`), `SRST` = `0x00`
(`HST-CTL-002`), `ATTN_CAUSE` = `0x00` (`HST-ATN-001`), `ATTN_MASK` = `0x00` (`HST-ATN-003`) and
`PMEM_PTR` = `0x00` (`HST-PGM-001`), and every reserved address reads `0x00` at every edge
(`HST-MAP-002`). `ID` reads `8'h47` at every edge, reset or not. Those five and `ID` are **all**
the state the map exposes that is this block's: `IRQ`, `SSTAT<s>`, `SLVL<s>` and `SERR<s>` read
ports whose reset values are `SEQ-RST-005`'s and `FIF-*`'s, and every WO address holds no readable
state at all (`HST-MAP-004`).

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, one read burst after it
returns `0x47` at `0x00` and `0x00` at `0x10`, `0x11`, `0x13`, `0x14` and `0x70`; and `run` = 0,
`srst` = 0 and `attn` = 0 at edge `e+1`, with no `cfg_we`, `pmem_we`, `host_tx_push`,
`host_rx_pop`, `irq_host_clr` or `fifo_err_clr` asserted at any edge from `e+1` until the host's
next complete data byte.

**Note**: the list is exhaustive on purpose. Tiny Tapeout forces no value on anything
(`TOP-RST-002`'s Note), and the two registers whose reset value is load-bearing rather than tidy
are `RUN` — `SEQ-RST-001`, and a sequencer running out of reset drives a pad before any
configuration write — and `ATTN_MASK`, which keeps the pin silent until the host is listening.

## Observations

Filed for the owner, as `seq.md`'s **Observations** are. Neither is a requirement and nothing is
built against either.

### The map does not survive `N` > 4

`N` is a build parameter and `PLAN.md` keeps it one, but the addresses above are literals laid out
for `N` = 4 and no larger. At `N` = 8 the per-sequencer rows alone want 16 status bytes — `SSTAT<s>`
*and* `SLVL<s>`, two per sequencer — 8 `SERR` bytes, 48 configuration bytes and 16 window
addresses, 88 in all, which with the 6 globals, the 2 program-load addresses, the 7
pin-configuration addresses and the 32-byte MAC region is 135 addresses against the 128 a 7-bit
address reaches. The
7-bit address is the owner's decision (issue #9) and program memory doubles at `N` = 8 in any case,
so this is recorded rather than designed around. If `N` ever grows, the two escapes are a second
address bit — a change to the command byte, and so to every host — or a per-sequencer *window*: a
`SEQSEL` register and one 8-byte block of the selected sequencer's registers, which costs a mux and
one extra write per sequencer switch and leaves the command byte alone.

### What a transfer costs at 6 MHz

Every number a host SDK budgets follows from `HST-FRM-002` and the map, at the 6 MHz ceiling
`TOP-CLK-004` sets: 1.33 µs per byte, so 2.67 µs to read one status byte, 6.67 µs to read a 32-bit
RX word (command plus four bytes, five in all), 88 µs to load one 32-word program and 344 µs to
load four. The first two sit inside the 10 µs deadline budget `PLAN.md` draws the host/chip line
at and the last two do not, which is the line's own justification: configuration crosses the link
and nothing with a deadline does.

## What this file does not specify

Named so that no reader has to infer it from silence:

- **Read-back of any WO register** — the configuration fields, the MAC region and the two write
  windows read `0x00` and there is no path by which the host reads a field it wrote
  (`HST-MAP-004`). The SDK holds its own copy.
- **A FIFO flush** — `srst` resets a sequencer's architectural state and no FIFO
  (`HST-CTL-002`); the host drains an RX FIFO by reading it and cannot drain a TX FIFO. `FIF-*`
  adds none either and no address here flushes one (`fif.md`, **What this file does not
  specify**).
- **Instruction memory read-back and park-and-reload** — `PMM-*`, `pmm.md`, which also owns what a
  sequencer does when the word at its `PC` is rewritten under it (`PMM-LD-003`) and provides no
  read-back either (`pmm.md`, **What this file does not specify**).
- **Which event sets a status bit** — `parked`, `stalled`, the four sticky error bits, the two
  levels and the cycle on which a pushed word becomes visible. `FIF-*`, issue #12. This file owns
  their addresses, bit positions and host-side clears.
- **The fields inside the MAC configuration region** — every field of `0x50` … `0x6F`, including
  the tick generator's divider and the deadline timer. `MAC-MAP-001`, `mac.md`. This file fixes
  only the region.
- **The effect of `srst` on sequencer state** — stated here as an obligation (`HST-CTL-002`) and
  checked in `seq.md` as `SEQ-RST-007` and in `mac.md` as `MAC-RST-002`.
- **The host SDK** — `PLAN.md` co-simulates it against the RTL; it is not part of MAS v1 and not
  this file (issue #9, **Explicitly out of scope**).
