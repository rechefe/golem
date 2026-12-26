# UART transmitter (`UTX`)

Status: **v1, gate block.** Temporary fixed-function block used to prove the Hardcaml → formal →
GDS flow end to end. It will be replaced by a sequencer program once the sequencer exists.

Transmits one byte as an 8N1 frame (1 start bit, 8 data bits LSB first, 1 stop bit, no parity)
with a programmable bit period.

Checks in this file are written in emet (`emet.md`); the two requirements that keep a prose
**Acceptance** line are `UTX-RST-002` and `UTX-FRM-002`, and each says below why it must. Both
*checks* are about the harness rather than the block. **Note** paragraphs are explanatory and
never checks, as `README.md` defines them.

This file states no **Proof bound** (`README.md`, "Proof obligations"), so every emet check in it
is discharged by an unbounded proof. The Acceptance lines of `UTX-RST-002` and `UTX-FRM-002` are
not proof obligations and take no bound, as that section says. Unbounded is reachable despite
`UTX-HSK-003`'s count reaching 655361 because the three counts over `T` are periodic in it; see
the Note under `UTX-HSK-003`.

## Interface

Module name: `golem_uart_tx`.

| Port      | Dir | Width | Description                                              |
|-----------|-----|-------|----------------------------------------------------------|
| `clock`   | in  | 1     | Rising-edge clock.                                       |
| `clear`   | in  | 1     | Synchronous reset, active high.                          |
| `data`    | in  | 8     | Byte to transmit.                                        |
| `valid`   | in  | 1     | Request to transmit `data`.                              |
| `divisor` | in  | 16    | Bit period minus one, in clock cycles.                   |
| `tx`      | out | 1     | Serial output. Idle high.                                |
| `ready`   | out | 1     | High when the block can accept a byte.                   |

```emet
unit UTX golem_uart_tx {
  clock clock;
  reset clear;

  in  clear   1;
  in  data    8;
  in  valid   1;
  in  divisor 16;
  out tx      1;
  out ready   1;

  // The accept edge, from "Definitions" below.
  let accept = valid && ready && !clear;
}
```

One `in`/`out` line per row of the table above, in the table's order; `clock` is the `clock`
row. The table and this block must agree — a mismatch is a spec bug.

**Definitions**

- *Accept edge*: an edge at which `valid = 1`, `ready = 1` and `clear = 0` are sampled.
- *T*: the bit period in cycles, `T = divisor + 1`, using the `divisor` value sampled at the
  accept edge. `T` ranges from 1 to 65536.
- *Frame bits*: `F[0] = 0` (start), `F[1..8] = data[0..7]` sampled at the accept edge,
  `F[9] = 1` (stop).

## Requirements

### UTX-RST-001 — Reset state

**Statement**: At the first edge after an edge where `clear = 1` was sampled, `tx = 1` and
`ready = 1`. This holds whatever the block was doing, including mid-frame.

```emet
property UTX-RST-001.tx    { at 1 after clear: tx; }
property UTX-RST-001.ready { at 1 after clear: ready; }
```

**Note**: the trigger is the reset itself, and a firing is cancelled when `clear` is still
true at the next edge, so the check lands on the first edge after the *last* edge of a run of
`clear` — which is what the statement means by "the first edge after".

**Note**: "the first edge after" and not the asserting edge itself, and this block is the worked
case for why (`README.md`, **Reset**). The flip-flops behind `tx` and `ready` capture their reset
values *at* the edge at which `clear = 1` is sampled, and a value a flip-flop captures at edge k is
its value at edge k+1, not at edge k. That is the arithmetic of this file's own frame: for an
accept edge k, `UTX-FRM-001` puts the start bit on `tx` at edge k+1 and `UTX-HSK-002` drops `ready`
from edge k+1, both of them values the block decides at edge k. Reset is the same arithmetic, so at
the asserting edge `tx` and `ready` still carry what the block was doing — mid-frame, `tx = 0` and
`ready = 0`. A property asserting `tx` at an edge at which `clear = 1` is sampled is therefore not
a stronger version of this requirement but a false one, and `at 1 after clear` is the offset the
behaviour has.

### UTX-RST-002 — Traces begin in reset

**Statement**: In every trace presented to a checker of this block, `clear = 1` is sampled at
edge 1 and at edge 2 of that trace. A harness *presents* a trace to a checker from a chosen edge
of its run onwards: that edge is edge 1 of the presented trace, and at no earlier edge of the run
does that checker read a `UTX-*` check or a `UTX-*` firing occur. A harness may hold `clear` for
longer; the anchor is those two edges.

**Note**: which edge a harness presents from is the harness's choice, and that is what makes the
Statement satisfiable by either kind of harness there is — a checker either can be withheld or
cannot, and the two cases exhaust it:

- A harness that **cannot** withhold its checks — they are live from edge 2 of the run and fire
  with no regard for the harness — has no choice: edge 1 of the trace it presents is edge 1 of
  its run, so it satisfies the Statement only by holding `clear = 1` at the run's first two
  edges. A compiled emet monitor is always of this kind (`emet.md`, "The execution model"), and
  so is a hand-written monitor whose asserts a harness cannot hold back — a gate that only makes
  them live from edge 2, as `formal/uart_tx_props.v`'s `past_valid` does, is not holding one
  back. Only a harness that drives `golem_uart_tx.clear` itself can anchor such a run; see the
  carve-out Note below.
- A harness that **reads every check under its own control** may choose any later edge: any edge
  at which `clear = 1` is sampled and at whose next edge `clear = 1` is sampled too, having read
  no `UTX-*` check before it.

**Acceptance**: every harness for this block establishes the anchor — a formal harness as an
assumption its proofs take, a simulation harness as the reset it drives before it reads any
check — and therefore rejects a substitute design that holds `ready = 0` and `tx = 0` at every
edge up to and including the first edge after the harness's initial `clear` run, whatever its
inputs, and follows the rest of this file from the next edge on. A harness under which that
design passes has not anchored the trace and does not check this block. The proofs that take
the anchor as an assumption are every `UTX-*` assertion `formal/uart_tx.sby` discharges over
`formal/uart_tx_props.v`: each is proven under that harness's two-edge `clear` assume and none of
them is discharged by a job that lacks it. What those assertions rest on is *edge 1*, which fixes
the state their first checked edge reads: without it the engine chooses the state at edge 2, and
two of them fail there on a correct block — `UTX_IDL_001`, because the engine may choose
`ready = 1` with `tx = 0`, and `UTX_HSK_004`, because it asserts `ready` at an edge where the
engine may have chosen `ready = 0`. *Edge 2* is not what any of them rests on: that harness gates
`UTX_RST_001_tx` and `UTX_RST_001_ready` on a *registered* `clear`, so both are checked at edge 2
even when `clear` was sampled at edge 1 alone, and it asserts `UTX_HSK_004` globally rather than
reaching it through an `UTX-RST-001` firing. Edge 2 is what the compiled monitor meant to replace
that file needs; the Note below on why both edges are load-bearing says why.

**This requirement has no emet block, and must not be given one.** Its check *is* the
constraint rather than a property the block owes, which is test 2 of `README.md`, "Which check a
requirement gets": a check that is the constraint "keeps its Acceptance line, and names the
proofs that take it as an assumption", which the line above does. emet has nothing to write it
with — there is no `assume` (`emet.md`, "What emet is, and what it is not") — and the Statement
quantifies over the traces a harness presents rather than describing one trace, which no
property inside a trace can see.

**Note**: the mutant in the Acceptance line is phrased against the harness's initial `clear`
run and not against a fixed edge, so it stays rejected under every run length the Statement
allows. Under a harness that releases `clear` at edge 6, `UTX-RST-001`'s surviving firing
checks at edge 6, where the mutant still holds `ready = 0`; a mutant pinned to edge 3 would be
passed by exactly those harnesses, and would then condemn a harness that satisfies this
requirement.

**Note**: for a compiled monitor — the strictest reader of the two routes — both edges are
load-bearing, and for different reasons. *Edge 2* is what emet needs:
no firing happens at edge 1 (`emet.md`, "The execution model"), so `clear` at edge 1 alone
triggers nothing and `UTX-RST-001` never fires. With `clear` at edges 1 and 2, `UTX-RST-001`
fires at edge 2 and its check lands at the first edge after the last edge of the initial `clear`
run — edge 3 if the harness releases `clear` there. *Edge 1* anchors the state that the first
checked edge reads: `UTX-IDL-001` is an `invariant` and is live from edge 2, and under formal
the values at edge 2 come from whatever initial state the engine chose, so `ready = 1` with
`tx = 0` there is a spurious failure of a correct block. Edge 2 anchors the firing; edge 1
anchors what that firing's edge sees. The Statement asks the same two edges of every harness,
including the hand-written one in the tree today that needs only the first of them, so that the
anchor has one form and a harness which later gains a monitor does not have to change its reset
to keep it.

**Note**: the floor of two edges is not a claim about how long this block takes to reset, and
the two numbers are not to be reconciled. One asserted edge is enough for the block to reach its
reset state — that is `UTX-RST-001`, the check `top.md`'s `TOP-RST-001` reads at the top level —
but the second edge is what makes `UTX-RST-001` *fire* in a compiled monitor, so a harness does
not trim its initial `clear` run to the block's reset latency. `TOP-RST-001`'s Acceptance line
drives two pad-low cycles for that reason and not because the block needs them.

**Note**: the carve-out for a harness that does not drive `clear`. `clear` is not `rst_n`:
`top.md`'s `TOP-RST-001` makes every block's `clear` the inverse of `rst_n` *after* that input's
depth-2 synchroniser, so `clear` carries 1 during cycle `c+2` for every cycle `c` in which the
pad carries 0, and `TOP-RST-006` leaves that chain's two stages unreset because they are the
source of `clear`. A harness that reaches `clear` only through the chain therefore cannot assert
it at the first two edges of its run at all — the value there is a power-up value no stimulus
reaches — and the first route above is closed to it. It takes the second, presenting its trace
from the first edge at which `clear = 1` is sampled: hold `rst_n = 0` long enough that `clear`
carries 1 across two consecutive cycles, and read no `UTX-*` check before the first of them.
`TOP-RST-001`'s own Acceptance line certifies exactly such a trace, with the pad low for at
least two cycles and then high, so the two requirements ask for the same stimulus and not for
different ones. That floor of two is `TOP-RST-001`'s floor on its own check's stimulus and not a
restriction on its Statement, which maps a pad-low pulse of any length: this requirement
strengthens what a harness drives, not what `clear` means.

**Note**: a consequence for the plan in `formal/uart_tx.sby` to retire `uart_tx_props.v` in
favour of a generated `emet_utx` monitor. That monitor takes the first route by construction, so
it satisfies this requirement bound to `golem_uart_tx` at the block level and cannot satisfy it
bound inside the top level. Nor would what goes wrong there be legible: `unit UTX` declares
`reset clear`, and with the chain unreset `clear` is x at the run's first edges in simulation.
That is the paragraph of `emet.md`, "Expressions" that calls the `reset` row the highest-stakes
one in its range-check table, and which holds for an x from any source and not only from the
arithmetic that table is about: `emet_reset` x makes `L_live` x while a firing is outstanding, so
every *triggered* check in the unit stops checking while `emet_fail` stays 0, and formal, having
no x, proves them all. The trace does not pass in silence, though: `UTX-IDL-001` is an
`invariant`, whose window is `emet_started`, so it goes on checking, which is what that same
paragraph says catches such a trace — and in a top-level simulation the unit's own outputs are x
at the run's first edges anyway, the hypothesis that section names and hands to the harness. So the likely report is a loud x-failure of `UTX-IDL-001` at edge 2 naming neither the
unreset chain that caused it nor the triggered checks that went quiet beside it. Loud and
misattributed, not silent, and it argues for the same conclusion.

**Note**: both harnesses in the tree satisfy this requirement, by the two routes above.
`formal/uart_tx_props.v` drives `golem_uart_tx.clear` itself and assumes it while fewer than two
edges have passed, so every trace its `.sby` job proves over carries `clear` at edges 1 and 2 of
the run — the first route. `test/test.py` reaches `clear` only through the `rst_n` chain and
takes the second: its shared `reset()` holds the pad at 0 across the run's first five cycles
and returns two edges after releasing it, so under `TOP-RST-001` `clear` carries 1 across five
consecutive cycles, every one of them before the first `UTX-*` check any test in that file
reads. This requirement needs two of the five. The claim rests on when the pad is held, never
on `rst_n` and `clear` being one signal. Those files are the verifier's lane, and this is the
ID they cite for it.

**Note**: this is what gives `UTX-HSK-004` a base case, and with it the whole file.
`UTX-RST-001` puts `ready = 1` at the first edge after the initial `clear` run; `UTX-HSK-004`
arms there and pins `ready` to the next accept edge; `UTX-HSK-002` and `UTX-HSK-003` carry it
across a frame and hand it back at k+10T+1, where `UTX-HSK-004` re-arms. Every edge after the
initial `clear` run is covered, so a design that holds `ready = 0` until the first `clear` —
which satisfies every emet property in this file on its own — is rejected by `UTX-RST-001`
instead.

**Note**: a requirement of this shape carries an **Acceptance** line and no emet property, so
what catches a harness that stops asserting `clear` at those edges is a reviewer reading that
line, not a tool; nothing downstream should assume otherwise. An ID with no property of its own
satisfies `PLAN.md`'s per-block definition of done all the same: item 1 carves out the
trace-anchor shape and asks instead for the harness assumption, stimulus or absence of an
assumption that discharges it to cite `UTX-RST-002` in a comment in `test/` or `formal/`. The
earlier wording of that item, which asked every ID for a property or a test, left this shape
unmeetable; the conflict was raised as issue #84 and item 1 answers it (`README.md`,
"Initial-state anchor").

### UTX-IDL-001 — Idle line is high

**Statement**: Whenever `ready = 1`, `tx = 1`.

```emet
property UTX-IDL-001 { invariant ready -> tx; }
```

**Note**: an `invariant` is live from edge 2, where under formal the state is the engine's to
choose unless something fixes it, so this check needs an anchor. UTX-RST-002 supplies it: `clear`
at edge 1 of every presented trace puts `tx = 1` and `ready = 1` at edge 2 (UTX-RST-001). That
anchor is an obligation on the harness; without it a correct block can fail here.

### UTX-HSK-001 — Single acceptance

**Statement**: A byte is accepted only at an accept edge. `valid` while `ready = 0` has no
effect and is not queued.

```emet
property UTX-HSK-001 {
  stable tx after (ready && !accept && !clear) until accept;
}
```

**Note**: `tx` is pinned to its idle value from every idle edge through the next accept edge
inclusive, so the start bit can first appear one edge after an accept edge and nowhere else.
An unqueued `valid` is the same claim read at the end of a frame: at the edge where `ready`
returns with `valid = 0`, `tx` is pinned high until a real accept edge arrives.

### UTX-HSK-002 — Busy during a frame

**Statement**: For an accept edge k and no `clear`, `ready = 0` at edges k+1 through k+10T.

```emet
property UTX-HSK-002 {
  sample T = divisor + 1;
  hold 10 * T after accept: !ready;
  cover shortest_bit: $t == $n && T == 1;
}
```

### UTX-HSK-003 — Ready after the frame

**Statement**: For an accept edge k and no `clear`, `ready = 1` at edge k+10T+1.

```emet
property UTX-HSK-003 {
  sample T = divisor + 1;
  at 10 * T + 1 after accept: ready;
  cover back_to_back: $t == $n && valid;
}
```

**Note**: the earliest next accept edge is therefore k+10T+1, which leaves exactly one extra
idle-high cycle between back-to-back frames. The firing retires at its check edge, so that
back-to-back accept edge is not an overlap. `cover back_to_back` asks for that trace: `$t ==
$n` is the check edge k+10T+1, where this property asserts `ready`, and `valid` there makes it
an accept edge. It asserts nothing; it is the witness that the retire-at-the-check-edge rule
leaves back-to-back frames reachable.

**Note**: `10 * T + 1` reaches 655361, but no register in the monitor ever holds that number.
The count is periodic in the `sample` `T` and `$t` is used only as `$t == $n`, so it compiles to
the pair encoding of `emet.md`, "Counter encoding": a 4-bit count of whole bit periods and a
counter the width of `T` within one. UTX-HSK-002 is periodic the same way, with `$t` only in its
cover's `$t == $n`; UTX-FRM-001 is the one that carries the `$t <= i * T` chain, which is the
other recognised form. `T = divisor + 1` is at least 1 at every edge, so all three meet the
period obligation that form carries.

### UTX-HSK-004 — Ready holds while idle

**Statement**: Once `ready = 1`, it stays 1 at every following edge up to and including the
next accept edge, unless `clear` intervenes.

```emet
property UTX-HSK-004 {
  stable ready after (ready && !accept && !clear) until accept;
}
```

**Note**: each idle edge re-arms the firing, so `ready` is pinned high from wherever it last
went high through the next accept edge. UTX-RST-001 anchors it at the first edge after a
`clear` edge and UTX-HSK-003 restores it at k+10T+1, where this property re-arms. So from any
edge at which `ready = 1`, every later edge at which no frame is in progress is covered.

**Note**: *from any edge at which `ready = 1`* is the whole of the claim, so this property is
only as strong as the guarantee that such an edge exists. Every trigger in this file requires
`ready = 1`, directly or through `accept`; UTX-RST-001 supplies one only at an edge that follows
a `clear` edge, and emet has no `assume` with which to require that a trace contains one
(`emet.md`, "Limitations of v0"). The edge is supplied instead by UTX-RST-002, which puts
`clear` at edges 1 and 2 of every trace: UTX-RST-001 fires at edge 2, so `ready = 1` at the
first edge after the initial `clear` run — edge 3 if the harness releases `clear` there. That
anchor is an obligation on the harness, written here as a requirement so that it has an ID to
cite and an **Acceptance** line a reviewer can hold a harness against — not so that a dropped
anchor is detected, which UTX-RST-002's own last Note says no tool does. UTX-RST-002 also says
why it cannot be an emet block instead.

### UTX-FRM-001 — Frame waveform

**Statement**: For an accept edge k and no `clear`, at edge k+n for n = 1 .. 10T,
`tx = F[(n-1) div T]`.

```emet
property UTX-FRM-001 {
  sample T = divisor + 1;
  sample F = {1'b1, data, 1'b0};      // F[0] start, F[1..8] data LSB first, F[9] stop
  hold 10 * T after accept:
    tx == ($t <= 1*T ? F[0] :
           $t <= 2*T ? F[1] :
           $t <= 3*T ? F[2] :
           $t <= 4*T ? F[3] :
           $t <= 5*T ? F[4] :
           $t <= 6*T ? F[5] :
           $t <= 7*T ? F[6] :
           $t <= 8*T ? F[7] :
           $t <= 9*T ? F[8] :
                       F[9]);
  cover byte_a5: $t == $n && F == 10'b1_1010_0101_0;
  cover clear_midframe: $t > 4*T && clear;
}
```

**Note**: the division is a comparison chain — bit i applies while `i*T < $t <= (i+1)*T` —
because a divider by a runtime value puts an unbounded proof out of reach.

### UTX-FRM-002 — Inputs latched at acceptance

**Statement**: Changes to `data`, `divisor` or `valid` after the accept edge do not alter the
frame in progress.

**Acceptance**: UTX-FRM-001 and UTX-HSK-002/003 hold with `data`, `divisor` and `valid`
unconstrained after the accept edge.

**This requirement has no emet block, and must not be given one.** It is a prohibition on what
a harness may assume, not a property of a trace: the check is the *absence* of a constraint on
`data`, `divisor` and `valid` after the accept edge. emet has no `assume` (`emet.md`,
"What emet is, and what it is not"), so there is nothing to write, and the `sample`s in
UTX-FRM-001 and UTX-HSK-002/003 are the mechanism by which the properties above already carry
it. A block added here could only restate one of those properties, and would then be a second
normative copy of it.
