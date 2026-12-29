# Data path (`FIF`)

Status: **v1, MAS v1.** The per-sequencer TX and RX FIFOs — the path a byte takes between a
sequencer and the host — the backpressure that path applies, and the status every bit of it reports
to the host.

Four things are the owner's decisions (issue #12) and this file specifies them; it does not
re-derive them: **a TX and an RX FIFO per sequencer** rather than one shared queue with tagged
entries, **`DEPTH` = 4 words of 32 bits** each with the depth a build parameter, **backpressure that
stalls and never drops**, and **sticky** overflow and underflow bits where a word is lost anyway.
Silent data loss is the one failure mode that cannot be debugged from a waveform, and this chip's
whole value proposition is that its waveforms are computable.

Checks in this file are **prose Acceptance lines throughout**, and that is a decision rather than a
conversion still pending: `README.md`, "Which files carry emet" carries the row, and "Why `fif.md`
is prose" under it works the five tests over the shapes a `FIF-*` Statement takes. There is no
`unit` block, so nothing here compiles to a monitor.

This file states no **Proof bound** (`README.md`, "Proof obligations"), and needs none: an
Acceptance line is not a proof obligation and takes no bound, as that section says. Every check
here is discharged by simulation, by the executable reference model, or by reading the generated
Verilog.

**Note** paragraphs are explanatory and are never checks, as `README.md` defines them.

## Scope

This file owns:

- the geometry of the `2N` FIFOs, their order, and which edge changes a FIFO's contents;
- the cycle on which a word pushed at one end becomes visible at the other, in both directions,
  and what each end reads from an empty FIFO;
- the FIFO half of a blocking `PUSH`/`PULL`: the edge at which a word or a free slot releases one;
- the status this block presents to the host — `parked`, `stalled`, the stall cause, the two
  levels and the four sticky error bits — and which event sets each of them;
- the reset state of every FIFO and every sticky bit, and which traces a harness may present to a
  checker of this block (`FIF-RST-003`).

It does **not** own, and names only across an interface:

| Block   | File / issue | What it owns that this file reads or writes |
|---------|--------------|----------------------------------------------|
| `TOP-*` | `top.md`     | The pads, the clock and `clear` (`TOP-CLK-001`, `TOP-RST-001`), and the 6 MHz ceiling on `SCK` every host-side cost here is counted at (`TOP-CLK-004`). |
| `SEQ-*` | `seq.md`     | `PUSH`, `PULL`, autopush and autopull — which instruction asserts which strobe at which edge (`SEQ-FIO-002`, `SEQ-FIO-003`, `SEQ-FIO-004`, `SEQ-REG-005`, `SEQ-REG-006`, `SEQ-OUT-004`) — and the four stall causes and their bit order (`SEQ-EXE-004`). |
| `HST-*` | `hst.md`     | The register map this block's status is read through and its sticky bits cleared through (`HST-STA-001` … `HST-STA-003`), the two FIFO data windows (`HST-FIO-001`, `HST-FIO-002`), the `RUN` register behind `run` (`HST-CTL-001`), and the whole of `ATTN` — the cause register, the mask and the pin (`HST-ATN-001` … `HST-ATN-003`). |
| `PMM-*` | `pmm.md`     | Park-and-reload, which leaves every FIFO standing (`PMM-PAR-004`). |
| `MAC-*` | `mac.md`     | The tick generator behind `tick_en` and the deadline timer, which is the one writer of `PC` that is not an instruction. |

## Parameters and named constants

| Name | v1 value | Kind | Meaning |
|------|----------|------|---------|
| `N` | 4 | Build parameter | Sequencers, as `seq.md` defines it. This block holds two FIFOs per sequencer. |
| `DEPTH` | 4 | Build parameter | Words in one FIFO (`FIF-MEM-001`). 4 words is 16 bytes, comfortably above USB low speed's 8-byte maximum payload (issue #12). |
| `WORDW` | 32 | **Not** a parameter | Bits in a FIFO word. Fixed by `OSR` and `ISR` (`SEQ-REG-003`, `SEQ-REG-004`) and by the windows' word length (`HST-FIO-001`, `HST-FIO-002`). |

`DEPTH` is the second build parameter of this directory and `PLAN.md` keeps it one ("Sequencer
count and FIFO depth are parameters, so 8x4 tiles (if it arrives) is a config change"). No
requirement below reads its value: each is written over the contents of a FIFO that holds at most
`DEPTH` words, and the level fields saturate at 15 so that no value of `DEPTH` leaves one undefined
(`HST-STA-002`, `FIF-STA-004`, `FIF-STA-005`).

**Note**: `DEPTH` is a FIFO's depth in words and has nothing to do with `SDEPTH`, `seq.md`'s
synchroniser depth (`SEQ-PIN-010`). The two names are near neighbours and name unrelated things;
no requirement in either file reads the other's.

## Interface

**Module name: not fixed by this file**, for the reason `seq.md`'s, `hst.md`'s and `pmm.md`'s
**Interface** sections give: this file declares no `unit` block (`README.md`, "Which files carry
emet"), so no requirement here binds to a Verilog module's ports. What this table fixes is the
**name and width of every signal of this block's own interface**. `FIF-*` Statements and Acceptance
lines also name peers' ports and registers — `tick_en`, `pc` and every architectural register in
`seq.md`'s tables, `SSTAT<s>`, `SLVL<s>`, `SERR<s>`, `RUN` and the two windows in `hst.md`'s map —
which are listed there and not here. How the signals below are partitioned into Hardcaml modules —
whether this block is a module of its own or the queues sit inside the sequencer array — is the
designer's lane.

Signals marked *per sequencer* exist once per sequencer and the **Width** column gives one
sequencer's copy; `s` is the sequencer index, `0` to `N-1`.

| Signal | Dir | Width | Peer | Description |
|--------|-----|-------|------|-------------|
| `clock` | in | 1 | `TOP-*` | The only clock, rising edge (`TOP-CLK-001`). |
| `clear` | in | 1 | `TOP-*` | Synchronous reset, active high (`TOP-RST-001`). |
| `run` | in | 1 | `HST-*` | *Per sequencer.* 1 = sequencer `s` retires instructions (`HST-CTL-001`, `SEQ-EXE-005`). Read here only to drive `parked[s]` (`FIF-STA-001`). |
| `stall` | in | 4 | `SEQ-*` | *Per sequencer.* That sequencer's stall cause, one bit per cause, in `SEQ-EXE-004`'s bit order. |
| `tx_data` | out | 32 | `SEQ-*` | *Per sequencer.* The word at the head of the TX FIFO (`FIF-TXQ-003`). |
| `tx_empty` | out | 1 | `SEQ-*` | *Per sequencer.* 1 = that TX FIFO holds no word (`FIF-TXQ-002`). |
| `tx_pop` | in | 1 | `SEQ-*` | *Per sequencer.* 1 at an edge at which the sequencer takes `tx_data` or attempts to (`SEQ-FIO-003`). |
| `rx_data` | in | 32 | `SEQ-*` | *Per sequencer.* The word the sequencer pushes. |
| `rx_full` | out | 1 | `SEQ-*` | *Per sequencer.* 1 = that RX FIFO holds `DEPTH` words (`FIF-RXQ-002`). |
| `rx_push` | in | 1 | `SEQ-*` | *Per sequencer.* 1 at an edge at which the sequencer pushes `rx_data` or attempts to (`SEQ-FIO-002`). |
| `parked` | out | 1 | `HST-*` | *Per sequencer.* The `parked` status bit, `SSTAT<s>` bit 0 (`HST-STA-001`). |
| `stalled` | out | 1 | `HST-*` | *Per sequencer.* The `stalled` status bit, `SSTAT<s>` bit 1. |
| `stall_cause` | out | 4 | `HST-*` | *Per sequencer.* The four stall causes, `SSTAT<s>` bits 5 down to 2. |
| `tx_level` | out | 4 | `HST-*` | *Per sequencer.* Words in the TX FIFO, saturating at 15 (`HST-STA-002`). |
| `rx_level` | out | 4 | `HST-*` | *Per sequencer.* Words in the RX FIFO, saturating at 15. |
| `fifo_err` | out | 4 | `HST-*` | *Per sequencer.* The four sticky error bits (`HST-STA-003`). |
| `fifo_err_clr` | in | 4 | `HST-*` | *Per sequencer.* 1 at the edge at which the host's write clears one; the bit reads 0 at the edge after it (`FIF-ERR-005`). |
| `host_tx_data` | in | 32 | `HST-*` | The word a `TXD<s>` window write presents, **shared** by every sequencer (`HST-FIO-001`). |
| `host_tx_push` | in | 1 | `HST-*` | *Per sequencer.* 1 at the edge at which that word is pushed. |
| `host_rx_data` | out | 32 | `HST-*` | *Per sequencer.* The word at the head of the RX FIFO (`FIF-RXQ-003`). |
| `host_rx_pop` | in | 1 | `HST-*` | *Per sequencer.* 1 at one edge per word the host reads (`HST-FIO-002`). |

**Note**: every direction here is the mirror of the peer's table and the two agree rather than
disagree: `tx_data`, `tx_empty` and `rx_full` are inputs of `seq.md`'s table and outputs of this
one, `tx_pop`, `rx_data` and `rx_push` outputs there and inputs here, and the eleven `HST-*` signals
are the mirror of `hst.md`'s rows one for one. `run` is the one row whose width differs: `hst.md`
states it as a single `N`-wide bus because it is the value of one register of the map, and this
table gives one sequencer's bit at width 1, which is the convention `seq.md`'s **Interface**
states for exactly this case.

**Note**: there is no `srst` among these ports, and that absence is a decision rather than an
omission. `srst[s]` resets a sequencer's architectural state and **no FIFO** (`HST-CTL-002`), so a
block that cannot see it cannot break that; and `parked[s]` reports `run[s]` alone
(`PMM-PAR-001`), so a second control among these ports would leave it ambiguous about which of the
two stopped the sequencer. What a host does about a stale word in a restarted program's TX FIFO is
**What this file does not specify**.

**Note**: `parked`, `stalled` and `stall_cause` are functions of `run[s]` and `stall[s]` and of no
FIFO state at all (`FIF-STA-001` … `FIF-STA-003`), so this block holds no flip-flop for any of
them. They are specified here because `hst.md`'s map reads all three from this block's ports
(`HST-STA-001`) and one file has to fix their values; whether the three wires physically pass
through the same Hardcaml module as the queues is the designer's lane, as the paragraph above
says of every signal in this table.

## Definitions

- *Edge e*, *value at edge e*, *cycle c*, *pad*: as `README.md` and `top.md`, "Definitions" define
  them for `clk`. `clock` here is that `clk` (`TOP-CLK-001`). In particular a signal *carries* a
  value *during cycle c* exactly when its *value at edge c+1* is that value, so a value at edge `e`
  is the value an observer sampling at edge `e` reads and not the one the edge loads.
- *Strobe*: an input this file reads as 1 "at edge `e`" carries 1 during cycle `e-1` and is sampled
  at edge `e`, which is the convention `seq.md` and `hst.md` both use. The six strobes this block
  reads are `tx_pop`, `rx_push`, `host_tx_push`, `host_rx_pop`, `fifo_err_clr` and `clear`.
- *TX FIFO of `s`* and *RX FIFO of `s`*: the two queues of sequencer `s` (`FIF-MEM-001`). The TX
  FIFO is written by the host and read by the sequencer; the RX FIFO is written by the sequencer
  and read by the host. Both names are the host's point of view, as `hst.md`'s windows are.
- *Contents* of a FIFO *at edge e*: a sequence of between 0 and `DEPTH` words of 32 bits, oldest
  first, in the sense of *value at edge e* above. The contents are state of this block and reach a
  port only through the three values each FIFO exposes — its flag, its head word and its level
  (`FIF-TXQ-002`, `FIF-TXQ-003`, `FIF-RXQ-002`, `FIF-RXQ-003`, `FIF-STA-004`, `FIF-STA-005`). The
  *oldest word* is the first of the sequence
  and the *newest* the last; a FIFO is *empty* at edge `e` when its contents at that edge are the
  empty sequence and *full* when they hold `DEPTH` words. Its *level* at edge `e` is how many words
  they hold.
- *Write edge* and *read edge* of a FIFO: the two edges at which that FIFO's contents may change.
  The TX FIFO of `s` has write edges where `host_tx_push[s]` = 1 is sampled and read edges where
  `tx_pop[s]` = 1 is sampled; the RX FIFO of `s` has write edges where `rx_push[s]` = 1 is sampled
  and read edges where `host_rx_pop[s]` = 1 is sampled. Each FIFO therefore has exactly one writer
  and one reader (`FIF-MEM-001`), and an edge may be both a write edge and a read edge of one FIFO.
- *Tick edge*, *applied*, *blocked*: as `seq.md`, "Definitions" defines them. This block drives two
  of the inputs a blocked FIFO access turns on — `tx_empty[s]` and `rx_full[s]` — and reads none of
  that sequencer's own state.

## Requirements

### FIF-MEM-001 — Two FIFOs per sequencer, and nothing shared

**Statement**: this block holds `2N` FIFOs — a TX FIFO and an RX FIFO for each sequencer `s` below
`N` — each holding at most `DEPTH` words of 32 bits. The storage is flip-flops:
2 × `N` × `DEPTH` × 32 = 1024 bits at v1, and no more. No word of storage is shared between two
FIFOs or between two sequencers, there is no shared queue with tagged entries, and each FIFO has
exactly one writer and one reader (**Definitions**), so no requirement in this file arbitrates
between two writers of one FIFO or between two sequencers for one queue.

**Acceptance**: the generated Verilog holds 1024 bits of FIFO storage at `N` = 4 and `DEPTH` = 4
and no more, with one write port and one read port per FIFO; and a cocotb test that pushes four
words to `TXD0` (`HST-FIO-001`) leaves every other sequencer's `tx_level`, `rx_level`, `tx_empty`
and `rx_full` at their reset values, while a program on sequencer 0 `PULL`s all four.

**Note**: two FIFOs per sequencer rather than one tagged queue is the owner's decision (issue #12)
and the preamble quotes it. What it buys this file is the sentence above about writers: a shared
queue would need an arbiter between the `N` sequencers and the host at both ends, and an arbiter is
a determinant of `pin_out` that `SEQ-EXE-006` does not name — two runs agreeing on every input it
does name would still be free to disagree on which sequencer's push went first.

**Note**: flip-flops rather than a macro is the answer `pmm.md` reached for instruction memory
(issue #11, `PMM-MEM-001`), and here it is forced rather than chosen: the head of each FIFO is read
**combinationally** (`FIF-TXQ-003`, `FIF-RXQ-003`), which is what answers a pop inside
`HST-FIO-002`'s bound and what lets a word reach `tx_data[s]` at the edge after the push, and no
SRAM macro on this flow offers a combinational read. 1024 bits is half of what `PMM-*` already
spends, and `pmm.md`'s **Observations** carries the arithmetic and the macro that was turned down.

### FIF-MEM-002 — Each FIFO is first in, first out

**Statement**: in every trace, the `k`-th read edge of a FIFO at which that FIFO is not empty
delivers and removes the `k`-th word its write edges appended (`FIF-TXQ-001`, `FIF-RXQ-001` say
which write edges append a word and which discard one). So a FIFO delivers the words appended to it
in the order they were appended, no word twice and none skipped, and the only words that go missing
are the ones a write edge at a full FIFO never appended — each of which sets a sticky bit
(`FIF-ERR-001`, `FIF-ERR-003`) and so is reported rather than lost silently.

**Acceptance**: a cocotb test writes four distinct words to `TXD1`, runs a program that `PULL`s
each one and pushes it back through its RX FIFO unchanged, and reads `RXD1` four times: the four
words come back in the order written. The RX direction is checked the same way in reverse — a
program that pushes four distinct words with no host read between them, after which four reads of
`RXD1` return them in the order pushed — and the executable reference model of `SEQ-EXE-006` agrees
with the RTL on `tx_data` edge by edge over both.

### FIF-TXQ-001 — What changes a TX FIFO's contents

**Statement**: the contents of sequencer `s`'s TX FIFO at edge `e+1` are its contents at edge `e`
with both of these applied, and with nothing else applied at any edge:

- where `e` is a write edge of that FIFO at which it is **not full**, `host_tx_data`'s value at
  edge `e` appended as the newest word;
- where `e` is a read edge of that FIFO at which it is **not empty**, the oldest word removed.

Both conditions are read on the **contents at edge `e`**, which is what makes the two applications
commute and the order of the list immaterial — one appends at the newest end and the other removes
from the oldest — and it is also why a read at that edge does not make room for the write and the
write does not supply a word for the read: a write edge at a full FIFO
appends nothing and the word is discarded (`FIF-ERR-001`), and a read edge at an empty FIFO removes
nothing and delivers no word (`FIF-ERR-002`), whatever the other does at that same edge. At every
edge that is neither, the contents hold, `clear` aside (`FIF-RST-001`), and nothing else in the
chip writes them: no `srst` (`HST-CTL-002`), no flush, and no host read-back of a word already
pushed (**What this file does not specify**).

**Acceptance**: a cocotb test drives every combination of `host_tx_push[0]` and `tx_pop[0]` at one
edge against a TX FIFO holding 0, 1, `DEPTH-1` and `DEPTH` words, and after each `tx_level[0]`
(`FIF-STA-004`) is the level the two clauses above give: one higher where only a non-full write
fired, one lower where only a non-empty read fired, unchanged where both fired on a FIFO that was
neither full nor empty, one **lower** where both fired on a full FIFO — the write discarded and the
read served — and one **higher** where both fired on an empty one; and over a randomised run of the
whole chip,
`tx_level[0]` changes at no edge that is neither a write edge nor a read edge of that FIFO.

**Note**: the coincident case is decided on the contents rather than on the other strobe, and that
is the cheaper answer as well as the simpler one: letting a read at the same edge make room for the
write puts the read strobe in the write path's own enable, which is a combinational dependency
between two masters that share no clock discipline — the host's `SCK` and the sequencer's tick —
for one word of margin the host can always retry. The host is told it was discarded
(`FIF-ERR-001`), which is the whole of what the owner's decision asks.

### FIF-TXQ-002 — `tx_empty`

**Statement**: `tx_empty[s]`'s value at edge `e` is 1 exactly where sequencer `s`'s TX FIFO is
empty at edge `e`, and this block holds no flip-flop of its own for it — it is a combinational
function of the contents. So a word appended at a write edge `e` of an empty TX FIFO puts
`tx_empty[s]` = 0 at edge `e+1`, and a read edge `e` that removes that FIFO's last word puts
`tx_empty[s]` = 1 at edge `e+1`.

**Acceptance**: in a cocotb test, `tx_empty[2]` is 1 at every edge at which `tx_level[2]` = 0 and 0
at every edge at which it is not, over a run that fills and drains that FIFO from both ends; a
single write to `TXD2` whose `host_tx_push[2]` edge is `e` puts `tx_empty[2]` = 0 at edge `e+1` and
not at edge `e`; and a `PULL` that empties it puts `tx_empty[2]` = 1 at the edge after its own.

### FIF-TXQ-003 — `tx_data`, and what an empty TX FIFO presents

**Statement**: `tx_data[s]`'s value at edge `e` is the oldest word of sequencer `s`'s TX FIFO's
contents at edge `e`, and `32'h00000000` where those contents are empty. It is a combinational
function of the contents, with no flip-flop of its own, so the word a write edge `e` appends to an
empty TX FIFO is on `tx_data[s]` at edge `e+1` — **the exact edge at which a host-written word
becomes visible to a `PULL`** — and it stays there until the edge after the read edge that removes
it.

**Acceptance**: a write of `32'h12345678` to `TXD2` whose `host_tx_push[2]` edge is `e` puts
`tx_data[2]` = `32'h12345678` at edge `e+1`, holds it there until the edge after the `PULL` that
takes it, and `32'h00000000` from that edge until the next word arrives; and a `pull block` whose
first tick edge is `e+1` loads `OSR` = `32'h12345678` (`SEQ-FIO-003`).

**Note**: zero while empty, rather than the last word delivered, costs a 32-bit gate of mask per
sequencer and buys the one reading that cannot be mistaken for data. The alternative a register
file gives for free — hold the word at the read pointer — makes an empty FIFO present the word it
last delivered, so a design that popped one word too few would feed a program the previous word
again and the waveform would show a plausible value at a plausible time. A program cannot see this
value through a conforming `PULL` in any case: a blocking `PULL` is not applied while
`tx_empty[s]` = 1 and a non-blocking one leaves `OSR` alone (`SEQ-FIO-003`), so the zero is for the
waveform and for a design that is wrong, which is what makes it worth stating.

### FIF-RXQ-001 — What changes an RX FIFO's contents

**Statement**: the contents of sequencer `s`'s RX FIFO at edge `e+1` are its contents at edge `e`
with both of these applied, and with nothing else applied at any edge:

- where `e` is a write edge of that FIFO at which it is **not full**, `rx_data[s]`'s value at edge
  `e` appended as the newest word;
- where `e` is a read edge of that FIFO at which it is **not empty**, the oldest word removed.

Both conditions are read on the **contents at edge `e`**, exactly as `FIF-TXQ-001` reads them: a
write edge at a full FIFO appends nothing and the word is discarded (`FIF-ERR-003`), and a read
edge at an empty FIFO removes nothing and delivers no word (`FIF-ERR-004`), whatever the other does
at that same edge. At every edge that is neither, the contents hold, `clear` aside
(`FIF-RST-001`), and nothing else in the chip writes them.

**Acceptance**: a cocotb test drives every combination of `rx_push[0]` and `host_rx_pop[0]` at one
edge against an RX FIFO holding 0, 1, `DEPTH-1` and `DEPTH` words and reads back `rx_level[0]`
(`FIF-STA-005`) after each, which is the level the two clauses above give in each case; a
`push block` applied at edge `e` with the FIFO not full puts `rx_data[0]`'s value at edge `e` into
it and `rx_level[0]` one higher at edge `e+1`; and over a randomised whole-chip run `rx_level[0]`
changes at no edge that is neither a write edge nor a read edge of that FIFO.

### FIF-RXQ-002 — `rx_full`

**Statement**: `rx_full[s]`'s value at edge `e` is 1 exactly where sequencer `s`'s RX FIFO is full
at edge `e` — where its contents at that edge hold `DEPTH` words — and this block holds no
flip-flop of its own for it. So a read edge `e` of a full RX FIFO puts `rx_full[s]` = 0 at edge
`e+1`, and a write edge `e` that brings it to `DEPTH` words puts `rx_full[s]` = 1 at edge `e+1`.

**Acceptance**: in a cocotb test, `rx_full[2]` is 1 at every edge at which `rx_level[2]` = `DEPTH`
and 0 at every other edge, over a run that fills and drains that FIFO from both ends; a host read
of `RXD2` from a full FIFO, whose `host_rx_pop[2]` edge is `e`, puts `rx_full[2]` = 0 at edge `e+1`
and not at edge `e`.

### FIF-RXQ-003 — `host_rx_data`, and what an empty RX FIFO presents

**Statement**: `host_rx_data[s]`'s value at edge `e` is the oldest word of sequencer `s`'s RX
FIFO's contents at edge `e`, and `32'h00000000` where those contents are empty — so **the four
bytes of a read of an empty `RXD<s>` all carry `0x00`**. It is a combinational function of the
contents, with no flip-flop of its own, so the word a write edge `e` appends to an empty RX FIFO is
on `host_rx_data[s]` at edge `e+1` — **the exact edge at which a pushed word becomes visible to the
host** — and the word after a read edge `C` is on `host_rx_data[s]` at edge `C+1`, which is 68
cycles inside the only bound `hst.md` asks of this block (`HST-FIO-002`'s last Note: the next word
is required on `host_rx_data[s]` during cycle `C`+68, and it is there from cycle `C`).

**Acceptance**: with two words in sequencer 3's RX FIFO, a read burst of 8 data bytes from `RXD3`
returns both words in order (`HST-FIO-002`), and a read burst of 4 data bytes followed by a second
transfer returns the second word in the second transfer — the 68-cycle case, and the one a head
arriving late falsifies; a read of `RXD3` with that FIFO empty returns `0x00 0x00 0x00 0x00`; and a
`PUSH` applied at edge `e` into an empty RX FIFO puts its word on `host_rx_data[3]` at edge `e+1`.

**Note**: 68 cycles is the bound and one cycle is the answer, and the slack is not waste — it is
what a combinational head read costs, which is nothing. `HST-FIO-002` places the pop one byte after
the capture and argues at length that neither edge can move; a FIFO that answered a pop by
registering the next head would still be inside the bound, and this file does not forbid one. What
it forbids is the design that cannot answer by the next capture, which the Acceptance above
falsifies in both of the cases that Note names.

### FIF-RXQ-004 — A read beyond the reported level loses the word that arrives during it

**Statement**: this block sees no capture cycle of the `RXD<s>` window — `HST-FIO-002`'s capture
asserts no strobe — so a read edge of an RX FIFO removes the oldest word of its contents at that
edge whether or not that word is the one the host captured. Where the contents of sequencer `s`'s
RX FIFO are **empty at the capture cycle `E`** of a read of `RXD<s>`, so that the host captured the
empty-FIFO `32'h00000000` of `FIF-RXQ-003`, a word appended at a write edge later than `E` and no
later than that read's pop edge `C` is therefore removed at `C` and is not delivered by that read,
and no sticky bit records it: the FIFO is not empty at `C`, so `FIF-ERR-004`'s condition does not
hold there. Where those contents are not empty at `E`, nothing is lost — no read edge of that FIFO
falls between `E` and `C`, so the oldest word at `C` is still the one the host captured, and a word
appended between the two is in the FIFO after `C` and is delivered by the next read. **A host
therefore reads `RXD<s>` only while `rx_level[s]` is non-zero, and reads no more words in one burst
than the `rx_level[s]` it last read reported**; a host that keeps that rule meets no capture of an
empty FIFO, since words leave its RX FIFO only at its own pops, and so loses no word.

**Acceptance**: discharged as an obligation on the host, not as a property of this block, and read
in two places. A cocotb test that keeps the rule — reading `RXD<s>` only after `SLVL<s>`
(`HST-STA-002`) or `RXAVAIL` (`HST-ATN-002`) reports a word, and at most that many words per burst
— delivers every pushed word in order with `fifo_err[s]` = `4'b0000` throughout, over a run in
which the program pushes at edges spread across the read transfers; and the host model in the
whole-chip tests `PLAN.md` asks for cites `FIF-RXQ-004` in a comment where it reads the level
first. A test that breaks the rule — a read of an empty `RXD<s>` with a `PUSH` placed between its
capture and its pop — observes the four `0x00` bytes, the word gone from `rx_level[s]`, and
`fifo_err[s]` = `4'b0000`, which is this requirement's own worked case and not a design fault.

**This requirement has no emet block**, beyond the file-wide reasons of `README.md`, "Why `fif.md`
is prose": its check *is* a constraint on the environment rather than an obligation on the block,
which is test 2 of `README.md`, "Which check a requirement gets", and emet has no `assume`.
`HST-FRM-002` is the same shape and `hst.md` says the same of it.

**Note**: stated rather than left to silence, because it is the one place in the data path where a
word can go missing with no sticky bit set, and a reader who found it in a waveform would otherwise
have to guess whether it was a defect. Closing it in hardware needs a capture strobe from `HST-*`
and a flip-flop per sequencer remembering that the captured value was the empty-FIFO zero, so that
the pop could be suppressed — a port and a requirement in a file whose pop placement took three
review rounds to settle, for a case the host's own `RXAVAIL` already tells it to avoid. `hst.md`
accepts a host-caused loss of exactly this size one requirement earlier: `HST-FRM-007`'s carve-out
lets a read transfer that ends after byte index 0 pop a word it did not deliver in full.

### FIF-BLK-001 — A word in the TX FIFO releases a blocked `PULL` at the next tick edge

**Statement**: where sequencer `s` presents a blocking `PULL` (`SEQ-FIO-003`) or an `OUT` that
`SEQ-OUT-004` blocks, and that instruction is blocked at a tick edge because `tx_empty[s]` = 1
there and stays blocked at every tick edge up to a write edge `e` of that TX FIFO, that write edge
releases it: the instruction is applied at the **first tick edge at or after edge `e+1`** at which no
autopush blocks it (`SEQ-REG-006`), and at no earlier edge. Edge `e+1` is the earliest edge at which
`tx_empty[s]` = 0 (`FIF-TXQ-002`) and the word is on `tx_data[s]` (`FIF-TXQ-003`), and
`SEQ-EXE-001` applies the instruction at the first tick edge at which it is not blocked — so with
`tick_en` = 1 and no such autopush at edge `e+1` it is applied there, one edge after the word
arrived and not later.

**Acceptance**: a cocotb test parks a program on `pull block` with an empty TX FIFO and `tick_en`
held at 1, writes one word to `TXD<s>`, and finds `pc` unchanged and `stalled[s]` = 1 at every edge
up to the `host_tx_push[s]` edge `e`, the `PULL` applied at edge `e+1` with `OSR` holding that word
and `stalled[s]` = 0 there; the same test with the tick generator dividing applies it at the first
tick edge at or after `e+1` and at no earlier edge; and an `OUT` blocked by `SEQ-OUT-004` behaves
the same way, driving the first bit of the arriving word and not a 0.

**Note**: which bit of `SSTAT<s>` is up over the wait follows from `SEQ-EXE-004`'s priority order
and is worth reading off, since a stall that is not observable makes a program's timing unprovable
(issue #12). At a tick edge of the wait, `stall[s]` = `4'b1000` and so `stalled[s]` = 1 with
`stall_cause[s][3]` = 1 — `SSTAT<s>` = `8'h22`. At an edge of the wait that is not a tick edge,
`tick_en` = 0 takes priority and `stall[s]` = `4'b0001`, so `stalled[s]` is still 1 but the cause
reads tick — `SSTAT<s>` = `8'h06`. Both readings are correct and neither is this block's choice:
`stalled[s]` is the OR and `stall_cause[s]` the copy (`FIF-STA-002`, `FIF-STA-003`), and a host
that wants to know a program is waiting on *data* polls `SLVL<s>` in the same burst, which is why
`hst.md` put the two registers at consecutive addresses.

### FIF-BLK-002 — A free slot in the RX FIFO releases a blocked `PUSH` at the next tick edge

**Statement**: where sequencer `s` presents a blocking `PUSH` (`SEQ-FIO-002`) or an instruction
whose autopush `SEQ-REG-006` blocks, and that instruction is blocked at a tick edge because
`rx_full[s]` = 1 there and stays blocked at every tick edge up to a read edge `e` of that RX FIFO,
that read edge releases it: the instruction is applied at the **first tick edge at or after edge
`e+1`** at which no other requirement blocks it, and at no earlier edge. A `PUSH` and an `IN` have no
other block; an instruction of another opcode that `SEQ-REG-006` blocks can have one (`SEQ-WAI-002`,
`SEQ-IRQ-003`, `SEQ-OUT-004`, `SEQ-FIO-003`). Edge `e+1` is the earliest edge at which
`rx_full[s]` = 0 (`FIF-RXQ-002`), and `SEQ-EXE-001` applies the instruction at the first tick edge
at which it is not blocked.

**Acceptance**: a cocotb test fills sequencer `s`'s RX FIFO, parks a program on `push block` with
`tick_en` held at 1, and reads one word out of `RXD<s>`: `pc` is unchanged and `stalled[s]` = 1 at
every edge up to the `host_rx_pop[s]` edge `e`, and the `PUSH` is applied at edge `e+1`, with the
pushed word read out by a following transfer; the same test with the tick generator dividing
applies it at the first tick edge at or after `e+1`; and an `IN` whose autopush is blocked behaves
the same way, shifting its bit exactly once (`SEQ-REG-006`).

**Note**: the two releases are symmetric and the asymmetry a reader might expect is not there. The
host's pop is placed by `HST-FIO-002` at the byte-commit edge of a word's byte index 0, three bytes
before the host has finished reading that word — so the slot a program is waiting for frees up
about 4 µs earlier than the end of the transfer that drains it, at `TOP-CLK-004`'s 6 MHz ceiling.
Nothing here depends on that; it is one more reason the pop sits where it does.

### FIF-STA-001 — `parked`

**Statement**: `parked[s]`'s value at edge `e` is 1 exactly where `run[s]`'s value at edge `e` is
0. It is a combinational inversion of that input and this block holds no flip-flop for it, so
`SSTAT<s>` bit 0 carries the complement of `run[s]`'s value during the cycle `HST-RDL-003` captures
the byte at (`HST-STA-001`). Nothing else sets it: no FIFO state reaches `parked[s]`, and `srst[s]`
is not a port of this block (**Interface**).

**Acceptance**: a read of `SSTAT<s>` returns bit 0 set at every value of the other status inputs
while `RUN[s]` = 0, and clear while `RUN[s]` = 1, including over the edge at which the host's own
write to `RUN` changes it; and a sequencer parked at a self-`jmp` for a reload reads bit 0 set
throughout the reload (`PMM-PAR-001`, `PMM-PAR-002`).

**Note**: park is `run[s]` = 0 and nothing else, which is `HST-CTL-001`'s decision quoted through
`PMM-PAR-001` and not re-made here. This file adds only that the bit is combinational, which is
what makes the host's read-back of its own `RUN` write immediate: the host writes `RUN`, and its
next read transfer of `SSTAT<s>` already reports the park. That is a second transfer and not a
later byte of the first, a transfer having one direction (`HST-FRM-004`).

### FIF-STA-002 — `stalled`

**Statement**: `stalled[s]`'s value at edge `e` is the OR of the four bits of `stall[s]`'s value at
edge `e`. It is a combinational function of that input and this block holds no flip-flop for it. So
`stalled[s]` = 1 at exactly the edges at which sequencer `s` is running, is not held in reset and
applies no instruction, and 0 at every edge at which it applies one and at every edge at which
`clear = 1`, `srst[s] = 1` or `run[s] = 0` is sampled — which is `SEQ-EXE-004`'s one-hot clause and
its zero clause read at this port.

**Acceptance**: over the directed and randomised cocotb tests `SEQ-EXE-004` names, `stalled[s]` is
1 at exactly the edges at which `stall[s]` is non-zero; a sequencer blocked on a `WAIT` whose
condition is false reads `SSTAT<s>` = `8'h12` and one retiring an instruction every tick edge reads
`8'h00` (`HST-STA-001`); and a parked sequencer reads `8'h01` — bit 0 alone, since `SEQ-EXE-004`
puts `stall` at `4'b0000` while `run[s]` = 0.

### FIF-STA-003 — `stall_cause`

**Statement**: `stall_cause[s]`'s value at edge `e` is `stall[s]`'s value at edge `e`, bit for bit:
bit 0 tick, bit 1 delay, bit 2 wait and bit 3 fifo, which is the order `SEQ-EXE-004` fixes and
`HST-STA-001` reads into `SSTAT<s>` bits 5 down to 2. It is a copy and this block holds no
flip-flop for it, nor does it re-derive any cause: which bit is up, and that exactly one is up at a
stalled edge, is `SEQ-EXE-004`'s check and lives there.

**Acceptance**: over the same tests, `stall_cause[s]` equals `stall[s]` at every edge; a sequencer
blocked on a blocking FIFO access at a tick edge reads `SSTAT<s>` bit 5 set and bits 4, 3 and 2
clear (`FIF-BLK-001`); and a burst read of `SSTAT<s>` and `SLVL<s>` returns the cause and the two
levels of one sequencer in two bytes.

### FIF-STA-004 — `tx_level`

**Statement**: `tx_level[s]`'s value at edge `e` is sequencer `s`'s TX FIFO's level at edge `e` as
a 4-bit unsigned, **saturating at 15**: a level above 15 reads `4'hF` (`HST-STA-002`). It is a
function of that FIFO's contents at edge `e` and of nothing else, so a word appended at a write edge
`e` is counted from edge `e+1` and one removed at a read edge `e` is uncounted from edge `e+1`, and
no edge reads a level that the contents at that edge do not have. At `DEPTH` = 4 the field never
saturates and `tx_level[s]` is 0 to 4.

**Acceptance**: with `k` words in sequencer `s`'s TX FIFO, a read of `SLVL<s>` returns `k` in its
low nibble for every `k` from 0 to `DEPTH`, and a read changes it by nothing; and over a randomised
whole-chip run `tx_level[s]` at edge `e+1` is `tx_level[s]` at edge `e` plus the writes and minus
the reads `FIF-TXQ-001` admits at edge `e`.

### FIF-STA-005 — `rx_level`

**Statement**: `rx_level[s]`'s value at edge `e` is sequencer `s`'s RX FIFO's level at edge `e` as
a 4-bit unsigned, **saturating at 15**, and is otherwise exactly what `FIF-STA-004` states of
`tx_level[s]`: a function of that FIFO's contents at edge `e` and of nothing else, a word appended
at a write edge `e` counted from edge `e+1` and one removed at a read edge `e` uncounted from edge
`e+1`.

**Acceptance**: with `k` words in sequencer `s`'s RX FIFO and none in its TX FIFO, a read of
`SLVL<s>` returns `k` in its high nibble and 0 in its low one, for every `k` from 0 to `DEPTH`
(`HST-STA-002`); and reads of `SLVL<3>` before and after a read burst that returns two words differ
by two in their high nibble (`HST-FIO-002`).

**Note**: the two levels are separate requirements rather than one because they are separate
behaviours over separate state, and `HST-STA-002`'s Acceptance checks them in one byte read. The
saturation is `hst.md`'s decision and is restated here rather than cited alone because this block
drives the field: a level that wrapped would read "empty" on a full FIFO, which is the one wrong
answer a host acts on.

### FIF-ERR-001 — TX overflow: the host pushed to a full TX FIFO

**Statement**: `fifo_err[s][0]`'s condition holds at every write edge of sequencer `s`'s TX FIFO at
which that FIFO is full — the edge at which `host_tx_data`'s word is discarded (`FIF-TXQ-001`) —
and at no other edge. What the bit then does, until the host clears it, is `FIF-ERR-005`'s.

**Acceptance**: a cocotb test writes `DEPTH + 1` words to `TXD<s>` with no `PULL` between them and
reads `SERR<s>`: bit 0 is 1 and bits 3 down to 1 are 0, `tx_level[s]` is `DEPTH`, and the word the
program `PULL`s first is the **first** one written, not the discarded one (`FIF-MEM-002`); writing
`DEPTH` words sets no bit.

### FIF-ERR-002 — TX underflow: the sequencer pulled from an empty TX FIFO

**Statement**: `fifo_err[s][1]`'s condition holds at every read edge of sequencer `s`'s TX FIFO at
which that FIFO is empty — the edge at which no word is delivered (`FIF-TXQ-001`) — and at no other
edge. What the bit then does is `FIF-ERR-005`'s.

**Acceptance**: a cocotb test runs `pull noblock` on an empty TX FIFO and reads `SERR<s>`: bit 1 is
1 and the other three are 0, and `OSR` and `osc` are unchanged (`SEQ-FIO-003`); the same
instruction on a FIFO holding a word sets no bit; `pull block` on an empty FIFO sets no bit however
long it blocks (`FIF-BLK-001`); and `pull ifempty block` below its threshold sets no bit even on an
empty FIFO (`SEQ-FIO-004`).

**Note**: one instruction reaches this condition and the others are excluded for reasons worth
naming, since a bit that fired on backpressure working as designed would be useless. A non-blocking
`PULL` on an empty FIFO is applied and asserts `tx_pop[s]` as the attempt it is (`SEQ-FIO-003`).
A blocking `PULL` and an `OUT` blocked by `SEQ-OUT-004` are **not applied** while
`tx_empty[s]` = 1 and assert no `tx_pop[s]`, so a stall never sets the bit; an autopull fires only
where `tx_empty[s]` = 0 (`SEQ-REG-005`); and a `PULL` below its `ifempty` threshold asserts no
strobe at all, having read neither the level nor `tx_empty[s]` (`SEQ-FIO-004`). A reserved field
makes the whole instruction a no-operation with `tx_pop[s]` = 0 (`SEQ-ENC-007`).

### FIF-ERR-003 — RX overflow: the sequencer pushed to a full RX FIFO

**Statement**: `fifo_err[s][2]`'s condition holds at every write edge of sequencer `s`'s RX FIFO at
which that FIFO is full — the edge at which `rx_data[s]`'s word is discarded (`FIF-RXQ-001`) — and
at no other edge. What the bit then does is `FIF-ERR-005`'s.

**Acceptance**: a cocotb test fills sequencer `s`'s RX FIFO and runs `push noblock`, then reads
`SERR<s>`: bit 2 is 1 and the other three are 0, `rx_level[s]` is `DEPTH`, `ISR` and `isc` are 0
(`SEQ-FIO-002`), and the `DEPTH` words the host then reads are the ones pushed **before** the
discarded one; `push block` on a full FIFO sets no bit however long it blocks (`FIF-BLK-002`), and
`push iffull block` below its threshold sets no bit.

### FIF-ERR-004 — RX underflow: the host popped an empty RX FIFO

**Statement**: `fifo_err[s][3]`'s condition holds at every read edge of sequencer `s`'s RX FIFO at
which that FIFO is empty — the pop of an empty FIFO the link still makes (`HST-FIO-002`), at which
no word is delivered and the four bytes the host reads carry `0x00` (`FIF-RXQ-003`) — and at no
other edge. What the bit then does is `FIF-ERR-005`'s.

**Acceptance**: a cocotb test reads one word from an empty `RXD<s>` and then `SERR<s>`: bit 3 is 1
and the other three are 0, the four data bytes were `0x00`, and `rx_level[s]` is still 0; a read
transfer whose command byte addresses `RXD<s>` and which ends with no data byte at all sets no bit,
there being no pop (`HST-FIO-002`); and a read of a FIFO holding one word followed by a second read
sets the bit exactly once, at the second read's pop.

### FIF-ERR-005 — A sticky bit holds until the host clears it, and the set wins

**Statement**: each of the four bits of `fifo_err[s]` is a flip-flop of this block with exactly
three writers, and each of the three writes *at* an edge and is read from the edge after it. Where
bit `k`'s own condition (`FIF-ERR-001` … `FIF-ERR-004`) holds at edge `e`, `fifo_err[s][k]` = 1 at
edge `e+1`. Where `fifo_err_clr[s][k]` = 1 is sampled at edge `e` (`HST-STA-003`),
`fifo_err[s][k]` = 0 at edge `e+1`. Where those two fall at one edge `e`, `fifo_err[s][k]` = 1 at
edge `e+1` — the set wins, as it does for the IRQ flags (`SEQ-IRQ-004`) and for `ATTN_CAUSE`
(`HST-ATN-001`). Where `clear = 1` is sampled at edge `e`, `fifo_err[s][k]` = 0 at edge `e+1`
whichever of the other two wrote there, `clear` outranking both (`FIF-RST-002`, which states the
window that follows). At every other edge `e`, `fifo_err[s][k]` at edge `e+1` is its value at edge
`e`, so a condition that held at one edge only stays reported until the host clears it; and at edge
`e` itself the bit is still whatever it carried before any of the three wrote there, a set at that
edge and a clear at that edge alike. A read of `SERR<s>` clears nothing (`HST-STA-003`).

**Acceptance**: a cocotb test sets bit 2 of `fifo_err[1]` with a discarding `push noblock` whose
write edge is `e`, after which `fifo_err[1]` = `4'b0000` at edge `e` and `4'b0100` at edge `e+1`;
it reads `SERR<1>` twice with no write between and gets `0x04` both times; it writes `0x04` with
byte-commit edge `E`, where bit 2 is 1 at edge `E` and 0 at edge `E+1` and a read after it returns
`0x00`; a write of `0x08` leaves bit 2 standing; a write of `0x04` whose byte-commit edge `E` is
the same edge as a discarding `push noblock` leaves bit 2 = 1 at edge `E+1`, and a second write of
`0x04` with byte-commit edge `E2` and no further push leaves it 0 at edge `E2+1`, which a read
after that edge returns as `0x00`; and a `clear` sampled at the edge of a discarding push leaves
`fifo_err[1]` = `4'b0000` at the edge after it.

**Note**: edge `e+1` and not edge `e`, for the reason `README.md`'s **Timing** and **Reset**
conventions give and **Definitions** above restates for this file: bit `k` is a flip-flop of this
block, so it captures a set, a host clear or a `clear` *at* edge `e`, and the value a flip-flop
captures at edge `e` is its value at edge `e+1` — a value at edge `e` being what an observer
sampling at edge `e` reads and not what that edge loads. A requirement putting the bit at its new
value *at* the edge its condition or the host's clear is sampled would be met by no synchronous
design at all, which is the reading issue #142 took out of `seq.md`'s reset requirements, issue
#154 raises against `SEQ-IRQ-004` and issue #233 against `HST-ATN-001`. Two clauses read it this
way already, and their disagreement with the wide form this Statement carried before is the defect
issue #236 reports: the `clear` clause, whose window `FIF-RST-002` opens at the edge *after* the
`clear` edge, and the Acceptance's last clause, which has always left `fifo_err[1]` = `4'b0000` at
the edge after a `clear` sampled at a discarding push. It is also the arithmetic the contents are
written in — a word appended at write edge `e` is in the contents at edge `e+1` (`FIF-TXQ-001`,
`FIF-RXQ-001`) — so the sticky bits and the queues this file specifies move on one clock and not
two.

**Note**: `FIF-ERR-001` … `FIF-ERR-004` are left exactly as they stand, and this is the reason.
Each of the four states the edges at which its bit's **condition holds** — a write or a read edge
of a named FIFO in a named state — and says in its own text that what the bit then does is this
requirement's. A condition is a function of that FIFO's contents and of the strobes at the edge in
question, so evaluating it at edge `e` is a claim about that edge and about no flip-flop's output,
and there is no at-edge/after-edge reading in it to narrow: the one register in the chain is bit
`k`, and the edges it reads 1 and 0 at are stated here, the one other requirement that names them
— `FIF-RST-002`, for the first set after a reset — citing this one. Their four Acceptance
lines read the bit back over a later `SERR<s>` transfer rather than at the event's own edge, and
`FIF-ERR-004`'s "sets the bit exactly once, at the second read's pop" names that set's edge in the
sense the Statement above fixes, so none of the four pins an edge this requirement contradicts.

**Note**: **write 1 to clear, and a read clears nothing** — which is `HST-STA-003`'s register
behaviour and this requirement's flip-flop behaviour agreeing, and the answer to the trap issue #12
names. Clear-on-read is unsafe here because the bits have more than one reader: the host SDK polls
them, a debugger reads them over the same link, and `ATTN`'s `FERR` cause is a third reader that
reads the same four bits without going through `SERR<s>` at all (`HST-ATN-002`). Under
clear-on-read whichever reader got there first would consume the report and the others would see a
clean chip, and the one that consumed it might be a human typing a register read. W1C costs one
extra transfer and tells every reader the same story.

**Note**: the set wins for the reason `SEQ-IRQ-004` gives for the IRQ flags and `HST-ATN-001` for
the cause register, and this block owns the flip-flop, so it owns the check: a lost set is a lost
error report and a lost clear is one more read. A host that has to know a bit is clear reads it back
after writing, exactly as `HST-CTL-003` asks of the IRQ flags.

**Note**: `clear` outranks the set as well, and that is not a third policy but the same reset rule
every register in this directory follows — `HST-ATN-001` states it in these words for
`ATTN_CAUSE`. A bit set at a `clear` edge reports an event from before the chip was reset, which no
host can act on.

### FIF-RST-001 — Reset: every FIFO is empty

**Statement**: the contents of each of the `2N` FIFOs are empty at every edge after an edge at which
`clear = 1` was sampled, and at every edge after that until a write edge of **that** FIFO appends a
word to it. So at every such edge `tx_empty[s]` = 1, `rx_full[s]` = 0, `tx_level[s]` = `4'h0`,
`rx_level[s]` = `4'h0`, `tx_data[s]` = `32'h00000000` and `host_rx_data[s]` = `32'h00000000`
(`FIF-TXQ-002`, `FIF-TXQ-003`, `FIF-RXQ-002`, `FIF-RXQ-003`, `FIF-STA-004`, `FIF-STA-005`). A
`clear` sampled at the same edge as a write edge of a FIFO leaves that FIFO empty: `clear` is the
one writer that outranks a write, as it outranks a set in `FIF-ERR-005`.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, a read of `SLVL<s>` after
edge `e` returns `0x00` for every `s`, a read of `RXD<s>` returns four `0x00` bytes, and a
`pull block` by a restarted program blocks — the TX FIFO being empty however many words it held
before the reset; and `clear` = 1 sampled at the byte-commit edge of a four-byte `TXD<s>` write
leaves `tx_level[s]` = `4'h0` at the edge after it.

**Note**: the asserting edge is outside the window for the reason `README.md`, **Reset** gives in
full: a synchronous reset cannot move a flip-flop's output before the edge that loads it, so the
contents at the `clear` edge itself are still whatever the FIFO held. The clause about a coincident
write edge is about the *contents*, which this block's flip-flops hold, and not about the host's
strobe, which this block does not gate.

**Note**: `clear` is the only reset that reaches a FIFO. `srst[s]` reaches none of them
(`HST-CTL-002`) and is not a port of this block, so a program the host restarts with `SRST` starts
again over whatever its TX FIFO still held — the gap `hst.md` names and this file closes with a
decision rather than with hardware (**What this file does not specify**).

### FIF-RST-002 — Reset: the sticky error bits are 0

**Statement**: at every edge after an edge at which `clear = 1` was sampled, `fifo_err[s]` =
`4'b0000` for every `s`, and bit `k` stays 0 until an edge `e` at which its own condition holds
(`FIF-ERR-001` … `FIF-ERR-004`), reading 1 at edge `e+1` (`FIF-ERR-005`). A `clear` sampled at the
same edge as a set wins over it (`FIF-ERR-005`).

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e`, a read of `SERR<s>` after
edge `e` returns `0x00` for every `s` if no condition has held since, and `0x00` again where that
`clear` edge was itself a discarding write edge of a full FIFO; and `ATTN_CAUSE`'s `FERR` bit is 0
out of reset, which is the claim `HST-ATN-003`'s last Note makes about this block
(`HST-ATN-002`).

### FIF-RST-003 — Traces begin in reset

**Statement**: in every trace presented to a checker of this block, `clear = 1` is sampled at edge
1 of that trace. A harness *presents* a trace from a chosen edge of its run onwards, as
`SEQ-RST-006` defines: that edge is edge 1 of the presented trace, and at no earlier edge does that
checker read a `FIF-*` check. A harness may hold `clear` for longer; the anchor is that one edge.

**Acceptance**: every harness for this block establishes the anchor — a simulation harness as the
reset it drives before it reads any check, the executable reference model (PLAN.md) as the state it
starts from — and cites `FIF-RST-003` in a comment where it does, as PLAN.md's definition of done
asks of a trace anchor. A harness that presents a trace this requirement does not admit reports a
correct design as failing rather than letting a wrong one pass: the contents of a FIFO are
`32'hxxxx_xxxx` per word in an RTL simulation that never reset them, and a `PULL` propagates that X
through `OSR` onto `pin_out`.

**This requirement has no emet block, and must not be given one** — beyond the file-wide reasons of
`README.md`, "Why `fif.md` is prose", which reach it as they reach every requirement here. Its
check *is* the constraint rather than a property the block owes, which is test 2 of `README.md`,
"Which check a requirement gets", and its Statement quantifies over the traces a harness presents
rather than describing one trace, which no property inside a trace can see — test 1 as well.
`seq.md`'s `SEQ-RST-006`, `pmm.md`'s `PMM-RST-002` and `uart_tx.md`'s `UTX-RST-002` are the same
shape and say the same of themselves.

**Note**: one edge, where `SEQ-RST-006` needs three. Every bit of state this block holds — the
contents of `2N` FIFOs, whatever length or pointer state an implementation keeps to present them,
and `4N` sticky bits — has a reset value and reads it at the edge after a single asserted edge
(`FIF-RST-001`, `FIF-RST-002`); this block holds no synchroniser chain, which
is the whole of what buys `seq.md` its second and third edges. A harness for the chip therefore
establishes both anchors at once: every trace `SEQ-RST-006` admits is a trace this requirement
admits.

## Observations

Filed for the owner, as `seq.md`'s and `hst.md`'s **Observations** are. Neither is a requirement and
nothing is built against either.

### What a depth of 4 buys the three Must programs

Every number follows from `HST-FRM-002` and the map at the 6 MHz ceiling `TOP-CLK-004` sets
(`hst.md`, **Observations**): 6.67 µs to read one 32-bit RX word and the same to write one TX word,
so a host that keeps a FIFO fed one word at a time can sustain about 150 k words/s, or 600 kB/s,
across all four sequencers together.

- **UART** at 115 200 baud is 11.5 kB/s per sequencer: one TX word every 348 µs, in which the link
  has time for 52 word writes. The depth is irrelevant to the deadline and buys only the host's
  scheduling jitter.
- **SPI** clocks one bit per tick edge, so one 32-bit word every 32 tick edges; with a tick of a
  few cycles the host cannot keep up word by word and a program runs in bursts of at most `DEPTH`
  words, which is what makes `TXSTARVE` (`HST-ATN-002`) a cause worth masking in.
- **I2C** moves 9 bits per byte with clock stretching between them, so the FIFO is never the
  limit; what the depth buys there is the host's freedom to queue a whole 4-byte register write
  before the start condition.

So `DEPTH` = 4 is not a bandwidth decision for any of the three — it is 16 bytes of jitter
absorption, above USB low speed's 8-byte payload, which is the one protocol in the tiers where a
whole packet has to be in flight at once (issue #12).

### What a flush would cost, and the drain loop that stands in for one

`srst` resets no FIFO (`HST-CTL-002`) and this file adds no flush (**What this file does not
specify**). A host that wants a clean TX FIFO before restarting a program has the program drain it,
in three words of its prologue, with `AUTOPULL` = 0 across them:

```
drain:  out null, 32        ; osc := 32, so osre is true
        pull noblock        ; takes a word if there is one, osc := 0; else nothing
        jmp !osre, drain    ; branches iff a word arrived
```

`OUT null, 32` puts `osc` at 32 (`SEQ-REG-003`, `SEQ-OUT-001`); a `pull noblock` that finds a word
sets `osc` to 0 and a `pull noblock` on an empty FIFO leaves it at 32 (`SEQ-FIO-003`); and
`JMP !osre` branches exactly where `osc` is below `PULL_THRESH` (`SEQ-REG-007`, `SEQ-JMP-002`), so
the loop runs once per queued word and falls through on the first empty `PULL`. It costs three of
the 32 words (`WORDS`) and at most `DEPTH + 1` iterations, it sets the TX underflow bit on its last
one (`FIF-ERR-002`), and it is the reason a flush register is not worth an address. A phase that
wants autopull pays more than the three words: the host has to write `AUTOPULL` = 0 before the
drain and restore it after, so the stand-in is three words plus two host writes and the
synchronisation point that orders them against the loop — still less than an address of a map whose
128 are all assigned (`HST-MAP-001`), a decode and a per-sequencer strobe.

## What this file does not specify

Named so that no reader has to infer it from silence:

- **A FIFO flush, in either direction** — and that is a decision, not a gap. `srst` resets no FIFO
  (`HST-CTL-002`) and no address of the map flushes one, so a host restarting a program either
  drains the TX FIFO from the program (**Observations**) or lives with the stale word. A flush
  would cost an address of a map whose 128 are all assigned (`HST-MAP-001`), a decode and a
  per-sequencer strobe into this block, to replace three words of a program's prologue; the RX side
  the host already drains by reading (`HST-FIO-002`).
- **`ATTN`** — the cause register, the per-cause mask, the pin's level and its W1C clearing are all
  `hst.md`'s (`HST-ATN-001` … `HST-ATN-003`). What this block provides is the three signals three
  of the four causes read — `rx_level[s]` for `RXAVAIL`, `tx_level[s]` for `TXSTARVE` and
  `fifo_err[s]` for `FERR` — with the meanings above, and nothing about when the pin fires.
  Splitting one pin's value across two blocks would have meant one of them reading the other's
  flip-flops; the mask is a host register, so the composition sits with the host link.
- **What the deadline timer does to a blocked `PUSH` or `PULL`** — `SEQ-MAC-006`, with the
  timer itself in `MAC-TMR-001`. Nothing here depends on it: a blocked access is **not applied**
  (`SEQ-FIO-002`, `SEQ-FIO-003`) and so asserts no strobe, which means no FIFO's contents and no
  sticky bit turn on how long it was blocked. A trap that breaks the stall writes `PC`, which is
  `SEQ-*`'s, and the FIFO it was waiting on is in the state it was in before the instruction — so
  the trap needs no behaviour of this block that `FIF-TXQ-001` and `FIF-RXQ-001` do not already give
  it.
- **Read-back of a word already pushed** — there is no path by which the host reads a word it wrote
  to `TXD<s>` (`HST-MAP-004`) and none by which a sequencer reads one it pushed. The SDK holds its
  own copy, as it does for every WO register.
- **Any ordering between two sequencers' FIFOs** — each FIFO has one writer and one reader
  (`FIF-MEM-001`), and nothing in this file relates an edge of one sequencer's FIFO to an edge of
  another's.
- **The host SDK's polling policy** — which of `ATTN`, `SSTAT<s>`, `SLVL<s>` and `SERR<s>` it reads
  and how often. `PLAN.md` co-simulates the SDK against the RTL; the one thing this file asks of
  any host is `FIF-RXQ-004`.
