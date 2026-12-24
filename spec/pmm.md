# Program memory (`PMM`)

Status: **v1, MAS v1.** The instruction memory each sequencer fetches from, the host's write path
into it, and **park-and-reload**: the mechanism by which a protocol longer than the 32-word ceiling
runs as phases.

The storage is **flip-flops** — `N` × `WORDS` × `IW` = 2048 bits at v1 — and **not an SRAM macro**.
That is the owner's decision (issue #11) and this file specifies it; it does not re-derive it. What
the decision buys is `PMM-MEM-002`, a combinational read, which is why a taken branch costs no
bubble cycle; **Observations** records the arithmetic and the macro that was turned down, so that
no reader has to re-open it.

Checks in this file are **prose Acceptance lines throughout**, and that is a decision rather than a
conversion still pending: `README.md`, "Which files carry emet" carries the row, and "Why `pmm.md`
is prose" under it works the five tests over the shapes a `PMM-*` Statement takes. There is no
`unit` block, so nothing here compiles to a monitor.

This file states no **Proof bound** (`README.md`, "Proof obligations"), and needs none: an
Acceptance line is not a proof obligation and takes no bound, as that section says. Every check
here is discharged by simulation, by the executable reference model, or by reading the generated
Verilog.

**Note** paragraphs are explanatory and are never checks, as `README.md` defines them.

## Scope

This file owns:

- the geometry of instruction memory and the combinational read at `pc`;
- what a write edge on the host's load path does to a word, and what it does not do;
- the reset contents — that there are none — and which traces a harness may present to a checker of
  this block (`PMM-RST-002`);
- park-and-reload: what parks a sequencer, what a reload over a parked one guarantees, the resume
  address, what survives a reload, and the rule that keeps a reload out of a deadline window.

It does **not** own, and names only across an interface:

| Block   | File / issue | What it owns that this file reads or writes |
|---------|--------------|----------------------------------------------|
| `TOP-*` | `top.md`     | The pads, the clock and `clear` (`TOP-CLK-001`, `TOP-RST-001`), and the 6 MHz ceiling on `SCK` a reload's cost is counted at (`TOP-CLK-004`). |
| `SEQ-*` | `seq.md`     | `PC` and the instruction word's encoding, which instruction is applied at which edge, and every register, pin and flag that survives a reload. |
| `HST-*` | `hst.md`     | The program-load window at the link — `PMEM_PTR`, `PMEM_DATA`, the byte order and the pointer's advance (`HST-PGM-001`, `HST-PGM-002`) — and the `RUN` and `SRST` registers a park is written through (`HST-CTL-001`, `HST-CTL-002`). |
| `FIF-*` | `fif.md`     | The FIFOs a reload leaves standing, and the `parked` status bit that reports `run`. |
| `MAC-*` | issue #13    | The tick generator behind `tick_en` and the deadline timer's trap, which is the one writer of `PC` that is not an instruction. |

## Parameters and named constants

| Name | v1 value | Kind | Meaning |
|------|----------|------|---------|
| `N` | 4 | Build parameter | Instruction memories, one per sequencer, as `seq.md` defines `N`. |
| `WORDS` | 32 | **Not** a parameter | Instruction words per sequencer, addressed by the 5-bit `pc` (`SEQ-REG-001`). |
| `IW` | 16 | **Not** a parameter | Instruction word width in bits (`SEQ-ENC-001`). |
| `BITS` | 2048 | **Not** a parameter | `N` × `WORDS` × `IW`, the whole of this block's storage at v1 (`PMM-MEM-001`). |

The three names and their kinds are `seq.md`'s, quoted here rather than re-decided: `N` is the one
build parameter and this block's geometry is a function of it, while `WORDS` and `IW` are fixed by
the instruction encoding — `SEQ-ENC-002` spends `JMP`'s whole operand field on `cond[2:0]` +
`addr[4:0]`, so a sixth address bit does not fit a 16-bit word — and changing either is a new
instruction set rather than a rebuild.

**Note**: `BITS` is a derived name and not a fourth decision; it is named because it is the number
every area argument in **Observations** is about and because `PMM-MEM-001`'s Acceptance reads it
off the generated Verilog. At `N` = 8 it is 4096 and nothing else in this file changes.

## Interface

**Module name: not fixed by this file**, for the reason `seq.md`'s and `hst.md`'s **Interface**
sections give: this file declares no `unit` block (`README.md`, "Which files carry emet"), so no
requirement here binds to a Verilog module's ports, and one of the five interfaces above belongs to
a block spec that does not exist yet. What this table fixes is the **name and width of every signal of
this block's own interface**. `PMM-*` Statements and Acceptance lines also name peers' ports, which
are listed in the peers' tables and not here — `run`, `srst`, `tick_en`, `stall`, `pin_out` and
`pin_oe` in `seq.md`'s, `attn` in `hst.md`'s — and peers' registers and architectural state, such as
`parked[s]`, `irq_flags`, `osc` and `isc`. Those are all named only across an interface (**Scope**).
How the signals below are partitioned into Hardcaml modules — whether this block is a module of its
own or the memories sit inside the sequencer array — is the designer's lane.

Signals marked *per sequencer* exist once per sequencer and the **Width** column gives one
sequencer's copy; `s` is the sequencer index, `0` to `N-1`.

| Signal | Dir | Width | Peer | Description |
|--------|-----|-------|------|-------------|
| `clock` | in | 1 | `TOP-*` | The only clock, rising edge (`TOP-CLK-001`). |
| `clear` | in | 1 | `TOP-*` | Synchronous reset, active high (`TOP-RST-001`). It writes **no** word of this block and the memory has no reset contents (`PMM-RST-001`); the port is named so that the negative is stated at a port rather than inferred from a missing row, and a design that leaves it unconnected at this block conforms. |
| `pc` | in | 5 | `SEQ-*` | *Per sequencer.* The instruction address — that sequencer's `PC` (`SEQ-REG-001`). |
| `instr` | out | 16 | `SEQ-*` | *Per sequencer.* The word stored at `pc`, read combinationally (`PMM-MEM-002`). |
| `pmem_waddr` | in | 8 | `HST-*` | `{sequencer[2:0], word[4:0]}` — the word a load write is to (`HST-PGM-001`). |
| `pmem_wdata` | in | 16 | `HST-*` | That instruction word (`HST-PGM-002`). |
| `pmem_we` | in | 1 | `HST-*` | 1 at the edge at which it is written (`HST-PGM-002`). |

**Note**: every direction here is the mirror of the peer's table and the two agree rather than
disagree: `pc` is an output of `seq.md`'s table and an input of this one, `instr` an input there
and an output here, and the three `pmem_*` signals are outputs of `hst.md`'s table and inputs here.
The widths are identical, `pmem_waddr`'s 8 bits included — this block decodes the sequencer index
out of it rather than taking a separate port.

**Note**: there is no `run`, no `srst` and no `parked` among these ports, and that absence decides
`PMM-LD-003`. This block cannot tell a running sequencer from a parked one, so "ignore a write
while the sequencer runs" is not a behaviour it could implement without an interface change in both
directions; what it can do is write the word and say exactly when the word is read, which is what
`PMM-LD-001` and `PMM-MEM-002` do between them. Park-and-reload is therefore a **contract on the
host** stated here (`PMM-PAR-001`, `PMM-PAR-002`) and not a gate in this block's logic.

**Note**: nor is there a host read port. `HST-PGM-002` provides no read-back of instruction memory
and this block provides no second read port for one; **What this file does not specify** says what
adding one would cost.

## Definitions

- *Edge e*, *value at edge e*, *cycle c*, *pad*: as `README.md` and `top.md`, "Definitions" define
  them for `clk`. `clock` here is that `clk` (`TOP-CLK-001`). In particular a signal *carries* a
  value *during cycle c* exactly when its *value at edge c+1* is that value.
- *Word (`s`, `w`)*: word `w` of sequencer `s`'s instruction memory, for `s` below `N` and `w` below
  `WORDS`. Its *contents at edge e* are the 16 bits it holds at that edge, in the sense of *value at
  edge e* above, and its *contents during cycle c* are its contents at edge `c+1` — the same
  identity as the one above, read on this state rather than on a port. The contents are state of
  this block and reach a port only through `instr`, and only while that sequencer's `pc` addresses
  that word.
- *Write edge*: an edge at which `pmem_we` = 1 is sampled. *The write's word* is the word
  `pmem_waddr`'s value at that edge names, and *the write's data* is `pmem_wdata`'s value at that
  edge — the two values `HST-PGM-002` presents during the cycle before it.
- *Reload of sequencer `s`*: any set of one or more write edges whose `pmem_waddr[7:5]` is `s`. Its
  *write window* is every edge from the earliest of those edges to the latest, inclusive. Which
  write edges a host means as one reload is the host's own grouping and nothing here reads it:
  `PMM-PAR-002` holds for every grouping, which is what makes it checkable without one.
- *Parked*: sequencer `s` is parked at an edge at which its `run[s]` = 0 is sampled
  (`HST-CTL-001`, `SEQ-EXE-005`), which is what `parked[s]` reports to the host (`HST-STA-001`,
  `FIF-*`).
- *Deadline window*: an interval the protocol a program implements fixes — never this chip —
  between an event on a protocol pin and the edge by which the program must have responded. Every
  one of them in v1 is below the 10 µs `PLAN.md` draws the host/chip line at; USB low speed's 240
  cycles is the shortest the workloads name — issue #11, the owner's, and 240 cycles at
  `TOP-CLK-002`'s 48 MHz is 5 µs. No requirement of this directory states that window: it is the
  protocol's and not the chip's, which is why this definition names where it comes from instead of
  citing a requirement for it.

## Requirements

### PMM-MEM-001 — `N` memories of `WORDS` × `IW` bits

**Statement**: this block holds `N` independent instruction memories, one per sequencer `s` below
`N`, each of `WORDS` = 32 words of `IW` = 16 bits, so `BITS` = 2048 bits in all at v1. Sequencer
`s`'s `instr` is a function of sequencer `s`'s memory and of sequencer `s`'s `pc` alone: no
sequencer reads another's memory, and a write reaches a word of exactly one memory (`PMM-LD-001`).
There is no further storage in this block — no shadow copy and no buffer between a write edge and
the word it writes — and no read path into a memory other than that sequencer's own `instr`.

**Acceptance**: the generated Verilog holds 2048 bits of instruction storage and no more, with one
16-bit read path per sequencer and one write path in all; with a different program loaded into each
of the four memories, each sequencer's `instr` is the word its own `pc` addresses in its own
program at every edge, which the reference model of `SEQ-EXE-006` checks edge by edge; and a
32-word load of sequencer 1 changes no word of sequencers 0, 2 and 3, read back by running each of
those three before and after it.

**Note**: per sequencer and not shared, because four cycle-exact sequencers each need an
instruction during every cycle (`PMM-MEM-002`) and one memory with one read port can serve one of
them. That is the half of the owner's storage decision that no area number can move, and
**Observations** records it with the rest.

### PMM-MEM-002 — The read is combinational

**Statement**: sequencer `s`'s `instr` carries, during every cycle `c`, the contents of word (`s`,
`w`) where `w` is the value sequencer `s`'s `pc` carries during cycle `c`. No flip-flop sits
between `pc` and `instr` or between a memory word and `instr`, and the read costs no cycle: the
*presented instruction* (`seq.md`, **Definitions**) is a function of `PC` and of the addressed
word's contents **at the same edge**, so an instruction applied at edge `e` is the word `instr`
carries during cycle `e-1`. In particular a `JMP` applied at tick edge `e` loads `PC` at that edge
(`SEQ-JMP-001`, `SEQ-EXE-002`), so `pc` carries the target during cycle `e`, `instr` carries the
target's word during that same cycle `e`, and the target is the presented instruction at edge `e+1`
— the next edge, with no edge in between at which the sequencer has no instruction to apply.

**Acceptance**: in the generated Verilog no flip-flop sits on any path from `pc` or from an
instruction-memory flip-flop's output to `instr`. A two-word program whose word 0 is
`jmp always, 1` and whose word 1 is `jmp always, 0` (`SEQ-JMP-001`, `SEQ-JMP-002` with
`cond` = `3'd0`), run with `tick_en` = 1 at every edge, `run` = 1 and nothing blocking,
applies an instruction at **every** tick edge with `pc` alternating 0, 1, 0, 1 and no tick edge at
which none is applied (`SEQ-EXE-001`, `SEQ-EXE-003` with `d` = 0); and the reference model of
`SEQ-EXE-006`, which reads its memory combinationally at the same edge, agrees with the RTL on `pc`
and `instr` at every edge.

**Note**: this requirement is the whole reason for the storage choice, which is why the issue that
opened this file asks for it explicitly. An IHP SRAM macro is **synchronous** — the address is
captured at an edge and the data arrives after it — and a taken branch does not know its target
until the branch is applied, so a macro costs a bubble cycle on every taken branch, which the
Acceptance above is written to catch. The USB RX inner loop the study records has no spare tick for
one. Sequential fetch could hide the latency with a prefetch; a branch cannot.

**Note**: combinational in this direction only. The write path is registered — a word takes its new
value at a write edge (`PMM-LD-001`) — so `pmem_wdata` is not forwarded to `instr` during the cycle
before that edge, and a sequencer reading a word that is about to be written reads the old contents
until the edge at which the new ones land. `PMM-LD-003` states that composition cycle by cycle.

### PMM-LD-001 — A write edge writes one whole word

**Statement**: at every write edge `e` whose `pmem_waddr[7:5]` is a sequencer index `s` below `N`
and whose `pmem_waddr[4:0]` is a word index `w`, word (`s`, `w`) takes the write's data — its
contents at edge `e+1` are `pmem_wdata`'s value at edge `e` — and holds it at every edge after that
until the next write edge whose word it is. At edge `e+1` the contents of **every other word** of
every memory are what they were at edge `e`: one write edge changes one word. The word changes as
one value at one edge, so no edge presents a word some of whose bits are the written value and the
rest the value it replaced.

**Acceptance**: with `pmem_waddr` = `8'h05` and `pmem_wdata` = `16'hA53C` carried during the cycle
before a single `pmem_we` = 1 edge, word (0, 5) reads `16'hA53C` at every edge after it, read back
on `instr` with that sequencer's `pc` = 5, while words (0, 4) and (0, 6) and every word of
sequencers 1, 2 and 3 still read what they held before; over `HST-PGM-002`'s own 32-word Acceptance
burst, `instr` with `pc` = `w` is the `w`-th word of that burst for every `w` from 0 to 31; and the
reference model of `SEQ-EXE-006` writes the same word at the same edge and none other.

**Note**: whole-word-at-one-edge is the **hardware** half of "a reload is atomic with respect to
execution": no sequencer can ever fetch an instruction that is half the old word and half the new
one, whatever else is going on. The **program** half — that no sequencer fetches a half-loaded
*program* — is not a property of the write path at all, because 32 words arrive as at least 64
bytes over the link with nothing making them one event; it needs the park, and `PMM-PAR-002` is
where it is stated.

**Note**: this file reads `pmem_waddr` and `pmem_wdata` at a write edge and constrains them at no
other edge, which is the other half of `HST-PGM-001`'s first Note: that port need not mirror
`PMEM_PTR` between writes, because nothing here reads it where `pmem_we` = 0. A design that drove
`pmem_waddr` with `PMEM_PTR` continuously satisfies both files, and so does one that holds the last
value.

### PMM-LD-002 — A write to a sequencer index at or above `N` reaches no memory

**Statement**: at a write edge whose `pmem_waddr[7:5]` is at or above `N`, the contents of every
word of every memory at the next edge are what they were at that edge: there is no memory of that
index, and the write neither creates one nor aliases onto one that exists. `HST-PGM-002` holds
`pmem_we` at 0 for such a word, so a conforming link never presents this case; this requirement is
what makes the aliasing absent rather than merely unreached.

**Acceptance**: with `pmem_waddr` = `8'h85`, arbitrary `pmem_wdata` and `pmem_we` = 1 at one edge,
no word of any of the four memories changes — each of the four sequencers runs the program it held
before that edge, unchanged — and in the generated Verilog no value of `pmem_waddr[7:5]` at or
above `N` enables a write to any word.

**Note**: the same safety `HST-PGM-001`'s third Note states at the link, stated again at the memory
because the two are independent: an SDK that computed a sequencer index wrongly must not overwrite
a running program, and two blocks each declining the write is what makes that true of the chip
rather than of one of its ends.

### PMM-LD-003 — A write while the sequencer is running takes effect immediately

**Statement**: a write edge writes its word whatever that sequencer's `run` and `srst` carry — this
block has neither among its ports (**Interface**) and `HST-PGM-002` requires neither `run[s]` = 0
nor `srst[s]` = 1 during a load — and the write **takes effect immediately**: it is never ignored
and never undefined. Cycle-exactly, as `PMM-LD-001` and `PMM-MEM-002` compose, for a write to word
(`s`, `w`) at edge `e`, and for `e'` the next write edge after `e` whose word it is where the trace
has one: an instruction of sequencer `s` applied at edge `e` with `PC` = `w` is the word the write
replaced; word (`s`, `w`) holds the written word at every edge after `e` and at or before `e'`, so
sequencer `s`'s `instr` carries the written word during every cycle from `e` to `e'-1` at which its
`pc` carries `w` and during no other (`PMM-MEM-002`); and an instruction applied at an edge after
`e` and at or before `e'` with `PC` = `w` is the written word. Where the trace has no such `e'`
those clauses run to its end, and where it has one, the write at `e'` stands to it in exactly the
relation this write stands in to `e`: the word is the written one up to and including `e'` and the
next write's from there, which is `PMM-LD-001`'s bound read through the fetch. A running sequencer
whose program is rewritten under it therefore executes a defined mixture of the words the reload
has already written and the words it has not yet reached, word by word in the order the write edges
land.

**Acceptance**: a sequencer looping over words 0 and 1 with `tick_en` = 1 at every edge, whose word
1 is rewritten at edge `e` while it runs, applies the replaced word 1 at every tick edge up to and
including `e` at which its `PC` = 1 and the written word at every such tick edge after `e`; and the
reference model of `SEQ-EXE-006`, which applies a write at that same edge, agrees with the RTL on
`pc`, `stall`, `pin_out` and `pin_oe` at every edge of a randomised trace that rewrites words under
a running sequencer.

**Note**: the issue that opened this file offers three honest answers — ignored, undefined, takes
effect immediately — and asks for one. *Ignored* is unbuildable here and unusable there: this block
has no `run` input to gate on, and a host that cleared `RUN[s]` one write too late would lose part
of a phase with no symptom at the link, there being no read-back of instruction memory
(`HST-PGM-002`). *Undefined* is the one answer `SEQ-EXE-006` forbids: a program's waveform is a
function of the memory contents and of the named inputs, so a write whose effect is undefined makes
`pin_out` uncomputable from the program for the rest of the trace, which is the block's whole
point, and it would put the reference model and the RTL on different traces. *Immediately* costs no
logic, is what a flip-flop with a write enable does, and leaves `SEQ-EXE-006` exactly as it stands
with the memory contents as one of its inputs.

**Note**: immediately does **not** mean mid-instruction. An instruction already applied is not
re-read: its delay was decoded at the edge it was applied at (`SEQ-EXE-003`), and `PC` has already
advanced past its word (`SEQ-EXE-002`, and `SEQ-EXE-001`'s first Note, which turns on exactly
that), so rewriting that word changes neither the delay in progress nor anything else about it. A
rewrite is read when the word is next presented at an applied edge, and `SEQ-EXE-001`'s "no
instruction has a second stage and none is applied partially" is undisturbed.

### PMM-RST-001 — No reset contents, and `clear` writes no word

**Statement**: instruction memory has **no reset contents**. At an edge at which `clear = 1` is
sampled, the contents of every word at the next edge are what they were at that edge — except, where
that edge is also a **write edge** (**Definitions**), for that write's word, about which this
requirement says nothing and `PMM-LD-001` and `PMM-LD-003` say everything: `clear` is not a write of
this block, and a write edge is the only thing in this file that changes a word (`PMM-LD-001`,
`PMM-LD-002`). A word that no write edge of the trace has reached therefore carries
**one unchanging value** over the whole of that trace — the same 16 bits at every edge — and which
value that is, this file does not constrain. A sequencer whose `run` rises before any word of its
memory was written executes those unchanging words as the program they encode (`SEQ-ENC-001`): a
defined trace of this block, and an undefined program.

**Acceptance**: from any state, with `clear` = 1 sampled at edge `e` and at any number of edges
after it, every word written before `e` reads the written value at every edge after `e` at which no
later write edge has reached that word — read back
by running the sequencer, and in the reference model of `SEQ-EXE-006`, whose memory `clear`
likewise does not change; a single write edge at which `clear` = 1 is also sampled leaves its word
holding that write's data at every edge after it and every other word unchanged, in the RTL and in
that same reference model, exactly as `PMM-LD-001`'s Acceptance reads a write back at an edge where
`clear` = 0; and in the generated Verilog no instruction-memory flip-flop has a reset, a clear or a
set term on it, so the 2048 bits cost no reset logic and `clear` reaches none of them.

**Note**: the exception is why `clear` and `pmem_we` are two independent channels at this block. An
edge at which both are sampled is a write edge like any other and its word takes the write's data
(`PMM-LD-001`), as it does whatever `run` and `srst` carry (`PMM-LD-003`); `clear` neither
suppresses such a write nor delays it. That edge is not a hypothetical: `HST-RST-001` abandons a
transfer in progress by committing no byte of it at any edge **later** than the one at which `clear`
is sampled, so a `PMEM_DATA` byte whose own commit edge is that edge still asserts `pmem_we`
(`HST-PGM-002`). Nor could this block decline the write if this file asked it to — the **Interface**
table lets a design leave `clear` unconnected here, and a design that does cannot gate a write on
it. Read without the exception, the sentence above would contradict `PMM-LD-001`'s "at **every**
write edge … word (`s`, `w`) takes the write's data" at exactly that edge, which is the ambiguity
issue #208 reports; the exception removes it in favour of the write, and adds no behaviour that
`PMM-LD-001` and `PMM-LD-003` did not already state unconditionally.

**Note**: this is the silence three peer requirements already quote, and it is now stated rather
than deferred. `HST-CTL-001`'s last Note, `SEQ-EXE-005`'s last Note and `SEQ-RST-001`'s last Note
each rest on "instruction memory has no defined reset contents", and each names the same
mitigation: `run` = 0 for every sequencer out of reset, so nothing executes an unwritten memory
unless the host starts it. Nothing above weakens that, and the host's order — load, then `RUN[s]` =
1 — is `HST-CTL-002`'s second Note.

**Note**: *unchanging* rather than arbitrary at each edge, and that is the load-bearing half. The
flip-flops of a word no write reaches have no enable asserted in the trace, so they hold whatever
they powered up with; a memory whose contents moved by themselves would be a determinant of
`pin_out` that `SEQ-EXE-006` does not name, and two runs agreeing on every input it does name would
still be free to disagree. What the value *is* stays unconstrained, which is why a checker needs
`PMM-RST-002`.

**Note**: 2048 bits with no reset is also the area answer. A reset on every bit is a second input
on every flip-flop and a clear net reaching all of them, for a value no program depends on: a
sequencer that may run at all has had its program loaded, and one that has not is held at `run` =
0.

### PMM-RST-002 — Traces begin with a known memory

**Statement**: in every trace presented to a checker of this block, every word an instruction reads
holds a 16-bit value the harness or the trace put there. A harness establishes that **either** by
initialising all `BITS` bits to known values before edge 1 of the presented trace **or** by a write
edge of the trace itself reaching each such word before the first edge at which an instruction of
that sequencer is applied with its `PC` addressing it. A harness *presents* a trace from a chosen
edge of its run onwards, as `SEQ-RST-006` defines: that edge is edge 1 of the presented trace, and
at no earlier edge does that checker read a `PMM-*` check.

**Acceptance**: every harness for this block establishes the anchor — a simulation harness by
initialising the memory before it releases reset, or by loading a program over the host link before
it raises `run` (`HST-PGM-002`); the executable reference model (PLAN.md) as the memory state it
starts from; a formal harness as an assumption its proofs take — and cites `PMM-RST-002` in a
comment where it does, as PLAN.md's definition of done asks of a trace-anchor requirement. A
harness that reads a check through an uninitialised word reports a correct design as failing rather
than letting a wrong one pass: the word is `16'hxxxx` in an RTL simulation and X-propagates through
the instruction decode onto `pin_out`, and a gate-level netlist has no initial value either, which
is why loading a program over the link is the one anchor that works in both.

**This requirement has no emet block, and must not be given one** — beyond the two file-wide
reasons of `README.md`, "Why `pmm.md` is prose", which reach it as they reach every requirement
here. Its check *is* the constraint rather than a property the block owes, which is test 2 of
`README.md`, "Which check a requirement gets", and its Statement quantifies over the traces a
harness presents rather than describing one trace, which no property inside a trace can see — test
1 as well. `seq.md`'s `SEQ-RST-006` and `uart_tx.md`'s `UTX-RST-002` are the same shape and say the
same of themselves.

**Note**: this anchor and `SEQ-RST-006`'s are independent and a harness for the chip establishes
both: three `clear` edges put the sequencer's own state at its reset values and say nothing about
the memory, which `clear` does not reach (`PMM-RST-001`). A harness that loads a program over the
link satisfies this one from the edge the load completes, which is why the whole-chip tests
`PLAN.md` asks for need no memory backdoor.

### PMM-PAR-001 — What parks a sequencer, and how the host knows

**Statement**: a sequencer is **parked** while its `run[s]` = 0 is sampled, which the host writes
by clearing bit `s` of `RUN` (`HST-CTL-001`) and reads back as `parked[s]`, bit 0 of `SSTAT<s>`
(`HST-STA-001`). There is **no park instruction and no second park control**: no instruction of
`seq.md` writes `run`, and this block offers no control of its own. Which word a parked sequencer
stopped at is reported by no address of the register map (`hst.md`, **The register map**) — no
address carries `PC` and instruction memory has no read-back (`HST-PGM-002`) — so the one
observable by which a host learns that a program has reached a chosen word is a flag the program
raises there with `IRQ set i` (`SEQ-IRQ-002`), which the host reads at `IRQ` (`HST-CTL-003`) and
which raises `attn` through `ATTN_CAUSE`'s `IRQSET` bit (`HST-ATN-002`, `HST-ATN-003`).

**Acceptance**: a program whose last word of a phase is `irq set 0` followed by a `jmp` to its own
word raises `attn` with `ATTN_MASK` bit 3 set, and a read of `IRQ` returns `8'h01`; the host then
writes `RUN` with bit `s` = 0 and a read of `SSTAT<s>` returns bit 0 set with the sequencer
applying nothing further (`SEQ-EXE-005`); and no address of `hst.md`'s map returns `PC` or a word
of instruction memory, which is read off that map and not off a trace.

**Note**: "park is `run[s]` = 0" is `HST-CTL-001`'s decision and is quoted here, not re-made: a
second control that also stopped a sequencer would need a precedence rule against `RUN` and would
leave `parked` ambiguous about which of the two stopped it. What this file adds is the other end of
it — that park-and-reload is built on that control and needs no other.

**Note**: the spin is a **program convention and not a requirement**. What the hardware gives a
program is the flag and the park; a phase that ends by jumping to its own word holds `PC` at that
word for as long as the host takes to notice the flag and clear `RUN[s]`, which is what makes the
resume address predictable (`PMM-PAR-003`). A phase that instead ran on past its end would be
parked at whatever word the host's write happened to catch, which is a legal trace and an unusable
phase boundary.

**Note**: the host therefore learns two different things from two places, and both are needed: the
flag says the *program* arrived, `parked[s]` says the *sequencer* stopped. Reading only the flag
would start the reload while the sequencer still ran, which is `PMM-LD-003` and not a park.

### PMM-PAR-002 — A reload over a parked sequencer is atomic with respect to execution

**Statement**: where at every edge of a reload's write window (**Definitions**) sequencer `s` is
either **parked** (**Definitions**: `run[s]` = 0 sampled at that edge, `HST-CTL-001`) or **held in
reset** (`srst[s]` = 1 sampled at that edge, `HST-CTL-002`) — the two need not be the same one at
every edge of the window, only one of them at each — no instruction of sequencer `s` is applied at
any edge of that window (`SEQ-EXE-005`, `SEQ-RST-007`). So the reload presents no intermediate
state of the memory at any applied edge. Take a word (`s`, `w`) that a write edge of the reload
names, let `B` be the data of the last such write edge — the word the reload wrote — and `A` be word
(`s`, `w`)'s contents at the window's first edge, which is the word the reload replaced. Then every
instruction sequencer `s` applies with `PC` = `w` at an edge after the window and at or before the
next write edge whose word it is, where the trace has one (`PMM-LD-001`, `PMM-LD-003`), is `B`; and
every instruction it applied with `PC` = `w` at an edge at or before the window's first edge, and
after the latest write edge before the window whose word it is where the trace has one, was `A`.
Where the trace has no such neighbouring write edge on a side, that side's claim runs to the end of
the trace, or back to edge 1 of it, and `A` is then the unchanging value of `PMM-RST-001`.
Where the reload rewrites every word the phase uses and no write edge outside the window reaches
any of them, no instruction of the replaced program is applied after the window and none of the
reloaded program before it.

**Acceptance**: a sequencer parked at a self-`jmp`, reloaded with a 32-word phase over bursts of
arbitrary length with arbitrary gaps between them and `tick_en` = 1 throughout, applies no
instruction between the first and the last write edge — `pc` holds and `stall` is `4'b0000`
(`SEQ-EXE-004`, `SEQ-EXE-005`) — and the first instruction it applies after `RUN[s]` is set again
is a word of the reloaded phase; the same trace with the park omitted (`run[s]` = 1 throughout)
applies words of both phases, which is `PMM-LD-003` and is checked there; and the reference model
of `SEQ-EXE-006` retires nothing over the window in the parked trace.

**Note**: the atomicity is **the park's**, not the write path's, and this requirement is written as
a conditional for exactly that reason. The write path gives `PMM-LD-001`'s whole-word guarantee and
nothing more; a program is 32 words, 66 bytes and 88 µs of link time (`PMM-PAR-005`), and no part
of the link makes those writes one event. `HST-PGM-002` deliberately requires neither `run[s]` = 0
nor `srst[s]` = 1 during a load, so the contract is stated here, where park-and-reload is
specified, and is a rule the host keeps rather than a gate the chip enforces.

**Note**: the window is read from the first write edge to the last **inclusive**, and only its first
edge is slack: an instruction applied at the first write edge reads the memory during the cycle
before it (`PMM-MEM-002`), which no write of the reload has reached. Its last edge is not slack —
there the earlier writes have landed and the last one has not, which is exactly the mixture this
requirement is about — and the edge after it is already outside the window and reads the memory
fully written. Stating the window over the write edges themselves rather than over the host's bytes
is what makes it one a host can keep by clearing `RUN[s]` before the first byte of the load and
setting it after the last, and what makes the `srst` route satisfy it on the same reading.

**Note**: `A` and `B` are per word and per reload, and bounding the two claims by the neighbouring
write edges is what makes this requirement hold of the trace the file exists for — load phase 1,
run, park, load phase 2, run. Phase 2's write edges are write edges after phase 1's window, so
phase 1's claim about `B` ends at them and phase 2's `A` is phase 1's `B`: the two reloads compose
rather than contradict. Unbounded, each reload's claim would be false from the other's writes
onwards and the canonical trace would satisfy neither. It is the same bound `PMM-LD-001` carries as
"until the next write edge whose word it is", read one level up.

### PMM-PAR-003 — The resume address

**Statement**: a sequencer parked by `run[s]` = 0 and reloaded resumes at the `PC` it held while
parked. `SEQ-EXE-005` holds `PC` at every edge at which `run[s]` = 0 is sampled, a write edge of
this block writes no `PC` (`PMM-PAR-004`), and `SEQ-REG-001`'s writers of `PC` are an applied
instruction, reset and the deadline timer's trap — so the first instruction sequencer `s` applies
after its `run[s]` rises again is word (`s`, `PC`) of the reloaded program, for the `PC` it carried
through the park, that trap aside (`MAC-TMR-001`, issue #13). A sequencer parked and then reset
with `srst[s]` = 1 instead resumes at **word 0**, `SEQ-RST-007` putting its `PC` at `5'd0`; the
host's four-write sequence of `HST-CTL-002`'s second Note — `SRST[s]` = 1, the load, `SRST[s]` = 0,
`RUN[s]` = 1 — is the one that always starts a phase at address 0.

**Acceptance**: a program that parks by spinning on a `jmp` to its own word 7, reloaded while
parked with `srst[s]` = 0 throughout and restarted by setting `RUN[s]`, applies word 7 of the
reloaded phase as its first instruction; the same park followed by `SRST[s]` = 1, the reload,
`SRST[s]` = 0 and `RUN[s]` = 1 applies word 0 of the reloaded phase first; and the reference model
of `SEQ-EXE-006` agrees with the RTL on `pc` over both traces.

**Note**: so a phase boundary is a **number the two phases agree on**, and the program author picks
which of the two routes carries it. Laying the next phase's entry at the word the previous phase
spins on keeps everything `PMM-PAR-004` lists; the `srst` route puts every phase's entry at word 0
and costs that sequencer's architectural state (`SEQ-RST-007`) — `X`, `Y`, `OSR`, `ISR` and both
shift counters — which is exactly the loss the issue that opened this file names as fatal for SWD,
a protocol whose phase boundary falls in the middle of a word still sitting in the `OSR`. Neither
route touches a FIFO (`HST-CTL-002`'s last Note).

### PMM-PAR-004 — A reload writes no state but instruction memory

**Statement**: a write edge changes one word of instruction memory (`PMM-LD-001`) and nothing else
in the chip. It writes no `PC`, `X`, `Y`, `OSR`, `ISR`, `osc` or `isc` of any sequencer
(`SEQ-REG-001` … `SEQ-REG-004`), no field of either **Configuration registers** table of `seq.md`
(`SEQ-RST-003`), no pin value and no pin direction (`SEQ-PIN-012`), no bit of `irq_flags`
(`SEQ-IRQ-004`), no FIFO word and no FIFO level (`FIF-*`, issue #12) and no MAC state (`MAC-*`,
issue #13). This block's only output is `instr` (**Interface**), so it is a writer of none of them,
and the closed writer lists of `SEQ-REG-001`, `SEQ-IRQ-004` and `SEQ-PIN-012` are unchanged by this
file. Everything a phase leaves behind therefore survives the reload of the next one: both scratch
registers, both shift registers and their counters, every configuration field, every pin, every IRQ
flag, and both FIFOs and their levels. No state `MAC-*` holds changes on account of a write edge
either; what the tick generator and the timer do on their own over the time a reload takes is that
block's and not a consequence of the reload.

**Acceptance**: a sequencer parked with known `X`, `Y`, `OSR`, `ISR`, `osc` and `isc`, two words in
its TX FIFO, one word in its RX FIFO and one IRQ flag set, reloaded with a full 32-word phase while
parked, resumes with every one of those unchanged — the registers and the counters read back by the
next phase's own instructions (`MOV`, `IN`, `OUT`), the levels by `SLVL<s>` and the flag by `IRQ`
at the link, each read before and after the reload — and the reference model of `SEQ-EXE-006` shows
no change in any of them at any edge of the write window.

**Note**: nothing survives a reload *because* the reload preserves it; it survives because no
mechanism in this file touches it, and the list above is an enumeration of that absence rather than
a second set of hold rules. That is also why a phase boundary can carry data: the `OSR` a phase was
half way through shifting is still half shifted when the next phase's first `OUT` reaches it.

**Note**: `srst` is the exception a host chooses deliberately. It is not a write edge and not this
block's, and it clears the architectural state (`SEQ-RST-007`) while leaving the FIFOs
(`HST-CTL-002`); `PMM-PAR-003`'s Note is where the two routes are weighed.

### PMM-PAR-005 — Park-and-reload is never used inside a deadline window

**Statement**: a park-and-reload costs at least one SPI transfer, which is 66 bytes and **88 µs**
for one 32-word phase at the 6 MHz ceiling `TOP-CLK-004` sets (`hst.md`, **What a transfer costs at
6 MHz**; 344 µs for all four sequencers), plus the host's own latency in noticing the park, which
no requirement of this directory bounds. **No program may place a phase boundary inside a deadline
window** (**Definitions**): a park-and-reload falls where the protocol imposes no deadline on the
response. A protocol whose response window is shorter than one reload — USB low speed's 240 cycles,
5 µs at `TOP-CLK-002`'s 48 MHz (**Definitions**) — is not served by this mechanism at all, and the
other escape from the 32-word ceiling, an `IRQ` handoff between two sequencers (`SEQ-IRQ-002`), is
the one that fits inside such a window.

**Acceptance**: discharged by inspection and not by a trace, this being an obligation on the
program and the host rather than on the block. Every program this project builds that uses
park-and-reload names, in a comment citing `PMM-PAR-005`, the word it parks at and the
deadline-free interval the swap sits in; no program places one inside a deadline window; and the
arithmetic is `hst.md`'s — 1.33 µs per byte at 6 MHz, 88 µs for the 66 bytes of one phase — against
the 10 µs line `PLAN.md` draws between host and chip.

**Note**: written down rather than left as folklore, because it is the one cost of this mechanism
that a post-freeze author cannot see from the instruction set. Park-and-reload reads like a
sequencer feature and is really a host round trip: free for SWD, SPI and I2C, which have no
bus-imposed deadline between phases, and impossible inside USB's response window by a factor of
about 17.

**Note**: 88 µs and not the 85 µs an arithmetic over the 64 data bytes alone gives. `hst.md` counts
the command byte and the pointer byte of the transfer that carries them, and this file quotes
`hst.md` rather than recomputing: 66 bytes, 8 bits each, at 6 MHz.

## Observations

Filed for the record, as `seq.md`'s **Observations** are. Nothing here is a requirement and nothing
is built against it.

### Why flip-flops and not an SRAM macro

The owner's decision on issue #11, recorded so that it is not re-opened. The ground is correctness
and not area:

- IHP's SRAM macros are **synchronous**: the address is captured at a clock edge and the data
  arrives after it. Sequential fetch hides that with a prefetch, but a taken branch does not know
  its target until the branch is applied, so it costs a bubble cycle — and the study's USB RX inner
  loop, `in pins, 1 [6]` then `jmp !macflag EOP, rx_bit`, has no spare tick. A bubble on every taken
  branch breaks the cycle-exactness `seq.md` pins, and `PMM-MEM-002` is that decision turned into a
  requirement.
- A single shared macro is disqualified a second time over: it is single-port, and `N` cycle-exact
  sequencers each need an instruction during every cycle (`PMM-MEM-001`).
- Area, for the record: 2048 bits of flip-flops is roughly 100,000 µm² raw against a 916,214 µm²
  die, so 16–20% of it with the read muxing. The 8 kbit `RM_IHPSG13_1P_1024x8_c2_bm_bist` macro
  would be 5.4%, and brings manual placement with a mandatory 90° rotation, a hand-written PDN from
  Metal4 to TopMetal1 across two supplies, Magic DRC downgraded and LVS blackboxed. Density was
  never the deciding factor; the branch bubble was.

### What a 64-word program would cost here

`seq.md`'s **Observations** record that no program in the study uses a delay above 15, so a 4-bit
delay/side-set field would free `instr[12]` and give `JMP` a 6-bit address and 64-word programs —
and they name `PMM-*` as the real cost of it. It is this: `WORDS` = 64 doubles `BITS` to 4096,
doubles the read mux with it, and widens `pc` and `PMEM_PTR`'s word index to 6 bits, which pushes
`PMEM_PTR`'s sequencer index to 2 bits and so caps the map at `N` = 4 (`HST-PGM-001`). The owner
decided it on issue #103, closed 2026-12-19: **do not narrow the delay/side-set field** — this cost,
roughly a sixth of the tile becoming roughly a third, falls due before any program has overflowed
32 words (SWD fits in 28), and the two escapes that already exist are an `IRQ` handoff between
sequencers (`SEQ-IRQ-002`) and the park-and-reload this file specifies. So this file specifies the
32-word version, and the question is answered rather than open.

## What this file does not specify

Named so that no reader has to infer it from silence:

- **Read-back of instruction memory** — there is none. The map has no address for it
  (`HST-PGM-002`) and this block has no second read port (`PMM-MEM-001`). Adding one costs an
  address in the map, a `WORDS`-way read mux per sequencer and a second byte window, and the SDK
  holds its own copy instead, as it does for every WO register (`hst.md`, **What this file does not
  specify**). A `PMM-*` requirement cannot add it alone: the address is `hst.md`'s.
- **The program-load window at the link** — `PMEM_PTR`, `PMEM_DATA`, the byte order of an
  instruction word, the pointer's advance and what a truncated transfer leaves behind are
  `HST-PGM-001`, `HST-PGM-002` and `HST-WIN-001`. This file begins at `pmem_we`.
- **Which event sets `parked[s]`** — `FIF-*`, issue #12. This file reads `parked[s]` only as the
  host's view of `run[s]` (`PMM-PAR-001`).
- **What `srst` does to a sequencer** — `SEQ-RST-007`, named here only as the second route through
  a phase boundary (`PMM-PAR-003`).
- **Where a program's phase boundaries go** — which words each phase occupies, which word it parks
  at and how a phase is assembled are the program's and the assembler's, neither of which `seq.md`
  defines either. This file fixes what a boundary costs and what crosses it, not where to put one.
- **A hardware instruction-memory initialiser** — no `$readmemh`, no boot ROM and no power-on load.
  `PMM-RST-001` is the whole of what the memory holds before the host writes it, and `PMM-RST-002`
  is what a harness has to do about it.
