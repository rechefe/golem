# Golem MAS (micro-architecture specification)

This directory is the single source of truth for Golem's behaviour. Every agent builds and
checks against it; nothing here is inferred from the RTL.

## Files

| File          | Block                                          |
|---------------|------------------------------------------------|
| `uart_tx.md`  | UART transmitter (Hardcaml gate block)         |
| `top.md`      | Tiny Tapeout top-level pin mapping             |
| `emet.md`     | emet: the property language checks are written in (not a block) |

## Conventions

**Requirement IDs** have the form `<BLOCK>-<AREA>-<NNN>`, e.g. `UTX-FRM-001`: `<BLOCK>` and
`<AREA>` are two to four upper-case letters each and `<NNN>` is exactly three digits. That is
the whole shape, and it is stated here and nowhere else: `emet.md`'s grammar gives `req-id` as
a pointer back to this paragraph rather than as a second copy to drift from it, and the
compiler that reads that grammar matches the shape above exactly. So a block whose usual name
begins with a digit takes an alphabetic `<BLOCK>` of its own (10BASE-T's is `ETH`, never
`10BT`). IDs are permanent: a removed requirement is marked **Withdrawn** with the date, never
deleted or renumbered.

**Every requirement** has three parts:

- **ID** and a one-line title.
- **Statement**: one behaviour, in terms of the block's named ports. A requirement whose check
  is a constraint on the **harness** rather than a behaviour of the block is the one exception:
  its Statement is about the traces a harness presents, still in terms of the block's named
  ports within them. There are two shapes of it, and no others — the initial-state anchor
  ("Initial-state anchor" below) and a prohibition on what a harness may assume
  (`UTX-FRM-002`).
- **Check**: the observable check that proves it — an **emet** block (`emet.md`) sitting
  directly under the requirement, or, where the tests in "Which check a requirement gets" send
  it the other way, a prose **Acceptance** line. Never both, never neither.

A requirement may also carry one or more **Note** paragraphs: prose that says how to read its
check, or records a consequence of it. A Note is explanatory and is **never itself a check** —
nothing in it is proven. A claim that needs proving belongs in a Statement and a check, in this
requirement or another one.

**Timing** is cycle-exact and uses these terms:

- *Edge e*: the e-th rising edge of `clock`.
- *Value at edge e*: the value a flip-flop clocked by `clock` captures at edge e.
- *Accept edge*: defined per block (for a handshake, the edge where `valid & ready`).

**Reset**: all blocks use a synchronous, active-high `clear`. "After clear" means at every
edge following an edge at which `clear = 1` was sampled, until the block's state changes.

**Initial-state anchor**: an emet check can only constrain edges a trace actually reaches, and
emet has no way to require that a trace reaches any particular edge (`emet.md`, "Limitations of
v0"). A property set whose triggers all require some state to have been reached is therefore
satisfied vacuously by a design that never reaches it. Closing that hole is an obligation on
the **harness** and not on the block: every harness that checks a block spec with a reset,
formal or simulation, must begin every trace with that reset asserted.

The obligation is written down and not left to each harness to remember. **A block spec that
carries emet properties, for a unit whose `unit` block declares a `reset`, states it as its own
requirement** — an ID in the block's `RST` area, a Statement that says at which edges that reset
port is asserted, and a prose **Acceptance** line. It never carries an emet block, and for two
of the tests below rather than one: the anchor is a property of *which traces a harness
presents* and not of what the signals do within one (test 1), and it is a constraint on the
harness rather than an obligation on the block (test 2). `UTX-RST-002` in `uart_tx.md` is the
worked example.

**The floor is edges 1 and 2, in every block spec that states one.** Two, not one, because no
firing happens at edge 1 (`emet.md`, "The execution model"): a reset asserted only at edge 1
triggers an `at 1 after <reset>` anchor property nowhere, so nothing is anchored. Edge 1
constrains the state that edge 2 — the first checked edge — reads. A block whose anchor needs a
longer run says so and says why; none may ask for less.

**The floor is not a claim about how long a block takes to reset**, and the two numbers are not
to be reconciled. A block may reach its reset state one edge after a single asserted edge —
`UTX-RST-001` does, which is what `top.md`'s `TOP-CLK-001` rests on — and still need two
asserted edges at the head of every trace that checks it, because the second edge is what makes
the anchor property fire at all. So a harness does not trim its initial reset run to the block's
reset latency: `test/test.py`'s five-cycle reset satisfies the floor and a one-cycle reset
matching `TOP-CLK-001` would not, even though both leave the block in its reset state.

**A unit whose `unit` block declares no `reset`** — `reset <expr>;` is optional (`emet.md`, "The
unit block") — states no anchor requirement, because it has no reset port to assert and nothing
to anchor with. Its property set carries the burden instead: every trigger in it must be
reachable from any initial state the engine may choose, so that no check is vacuous without an
anchor. A block spec that declares a reset and carries emet properties but no anchor
requirement is a spec bug, and so is a harness that drops the constraint.

**What catches a harness that drops it is a reader, not a tool.** `PLAN.md`'s traceability
matrix maps requirement ID → properties/tests → mutation-kill status, and an anchor requirement
has neither a property nor a test, so it appears there with an empty check column exactly as
`UTX-FRM-002` does; a harness that quietly stops asserting the reset moves nothing in it.
Writing the anchor as a requirement is what gives the obligation an ID to cite, a home in the
block spec and an **Acceptance** line a reviewer can hold a harness against. It does not make
the obligation mechanically detected, and nothing downstream should assume it does.

A block spec with no emet properties — `top.md`, by the decision in "Which files carry emet"
below — needs no anchor requirement: it has no triggered check for an unreached state to make
vacuous. If that decision is ever revisited and the file gains a `unit` block with emet
properties, the rule above reaches it like any other block spec.

**emet**: the property language, defined in `emet.md`. A property block is a fenced ```` ```emet ````
block sitting directly under the requirement it checks; each property in it is named after that
requirement's ID, and the compiler in `formal/emet/` turns it into the one Verilog monitor that
both SymbiYosys and the cocotb simulation use. A requirement whose check does not become an
emet block keeps a prose **Acceptance** line instead; what decides which it is — emet being
unable to express the check is one ground of five, not the only one — is "Which check a
requirement gets" below. Requirements written before emet still carry Acceptance lines;
they are converted file by file, and until a file is converted its Acceptance lines are its
checks. Which files those are — and which carry prose by decision rather than by backlog — is
"Which files carry emet" below; the test that decides any one requirement is the section before
it.

## Which check a requirement gets

These tests apply to what a check would have to **prove** — the requirement's Statement — and
not to whatever prose stands under it today. A prose Acceptance line is often a
*corroboration*: an observable consequence that is evidence for the Statement without being the
whole of it. A frame arriving on a pin is evidence that the pin is wired to the block that
frames it, but the Statement is the wiring; promote the corroboration to an emet block and the
check proves something narrower than the requirement while reading as though it proved all
of it.

A requirement's check is an **emet block** when all five of these hold, and a prose
**Acceptance** line when any one of them fails:

1. **It is a property of the trace.** The check says what the block's signals do over time.
   A check on the synthesised *netlist* (which cells exist, what drives a port, which pin
   carries which signal) or on a flow config file (`info.yaml`, `src/config.json`, timing
   closure) is not a property of a trace. Neither is a check that is the *absence* of a
   constraint — a prohibition on what the harness, or the property set itself, may assume —
   nor one stated as a *difference between two designs*, which compares two traces and so is a
   property of neither. Nor is a check on *which traces a harness presents at all*: the
   initial-state anchor (`UTX-RST-002`, and "Initial-state anchor" above) quantifies over
   traces, and a property inside one trace cannot see that.
2. **It is an obligation on the block, not an assumption about its environment.** emet has no
   `assume` (`emet.md`, "What emet is, and what it is not"), so there is no way to write a
   constraint on what the host, the far end or the board does. An emet block is an assertion,
   and an assertion of an environment bound asserts an obligation the design does not carry: it
   fails on a legal trace of a non-compliant environment, which is exactly the trace the
   requirement declares out of contract. A property that merely *needs* an input constrained
   puts that constraint in its own trigger and passes this test; a check that **is** the
   constraint keeps its Acceptance line, and names the proofs that take it as an assumption.
3. **Every signal it names is a port of the block's Verilog module.** A property names that
   module's ports, the `let`s and `sample`s derived from them, `$t`, `$n` and literals, and
   nothing else; the compiled monitor is wired to those nets and no others (`emet.md`, "The
   compiled monitor", "Limitations of v0"). A check that names a signal internal to the module,
   or a signal of a different block, cannot be written at all. The test is on the module's
   ports, not on whether the block spec has a `unit` block yet: a spec gains that block when
   its first requirement passes these tests, so a missing one decides nothing.
4. **It fits one of the six patterns without auxiliary state** (`emet.md`, "Limitations of
   v0").
5. **It is not already proven at the ports it belongs to.** A check has one normative home.
   Where what this requirement would assert is already a property of another block, at that
   block's own ports, the requirement here keeps prose that names where (`emet.md`, "What
   happens to the Acceptance line"). Two normative copies of one check drift, and the copy
   further from the signals it constrains is the one that goes stale.

A requirement that fails any one of these keeps its Acceptance line **whole**, even where part
of its check would have fitted. A check is never both an emet block and prose, so splitting one
would either leave its prose half unproven or state its emet half twice — the same drift test 5
turns away, inside one requirement instead of across two.

## Which files carry emet

| Spec file | Checks                                                            |
|-----------|-------------------------------------------------------------------|
| `top.md`  | Prose throughout. No emet block and no `unit` block, by decision.  |

**emet is the default.** A block spec with no row here carries an emet block wherever the tests
above allow one, so a missing row is not an open question; a row is how a **file-wide**
exception gets recorded, and nothing else. A single requirement that keeps prose is recorded at
that requirement — `uart_tx.md` has no row, and each of its two prose checks, `UTX-RST-002` and
`UTX-FRM-002`, says why in its own text. `emet.md` has no row because it is not a block spec (see **Files**).

### Why `top.md` is prose

**By decision, not because nobody has converted it yet**, and this is settled: do not re-raise
it as unfinished conversion work. What decides it is the five tests above, applied to the
*shapes* a `TOP-*` Statement takes rather than to a list of IDs — so a `TOP-*` requirement
written later is decided by the tests too, and not by whether it was named here.

Worked on the two requirements the v1 gate wiring carries, each by its Statement. `TOP-CLK-001`
states that `clk` drives every block's `clock` (test 1, the netlist) and that `clear` is
`not rst_n` (test 3: `clear` is not a port of `tt_um_rechefe_golem`). `TOP-PIN-001` states a
pin map (test 1, connectivity) — and, in the same Statement, that `uio_oe`, `uio_out` and the
unused `uo_out` bits carry 0, which read alone is `invariant`-shaped at ports the top level
does expose. That half does not convert on its own: the requirement is one check, and a check
with a part that fails a test keeps its Acceptance line whole, per the paragraph above. Each
requirement carries a behavioural Acceptance line, and each of those is a corroboration of its
Statement rather than the Statement itself: a frame on `uo_out[0]` at 434 cycles per bit is
`UTX-FRM-001`, and the UART reaching its reset state is `UTX-RST-001`, both already proven at
`golem_uart_tx`'s own ports — test 5 as well, and the reason an emet block here would be a
second copy of a `UTX-*` property rather than a check of the wiring. (#53 withdraws
`TOP-PIN-001` and restates `TOP-CLK-001` as one clock domain, moving `clear` to `TOP-RST-001`;
the tests reach the same answer for both, and for the 25 requirements it adds.)

Every shape a `TOP-*` Statement takes fails at least one test — plus one case that is not a
shape at all, a clause sitting inside a requirement that fails, which the whole-rule keeps
prose along with the rest of that requirement's check (`TOP-PIN-001`'s tie-off of `uio_oe`,
`uio_out` and the unused `uo_out` bits is the one in the file today):

- **Netlist and generated-source checks** — a clock report naming exactly one clock net; no
  flip-flop with a connected asynchronous set or reset; every path from a pad reaching the core
  through a synchroniser chain; where an invert cell sits in that chain; "every output port is
  driven directly by a flip-flop"; "`ena` appears in the generated Verilog only in a port
  list". Test 1: properties of the design's text or of the synthesised netlist, not of a trace.
- **Flow config** — `info.yaml`'s `clock_hz`, `src/config.json`'s `CLOCK_PERIOD`, and timing
  closure at the target period. Test 1.
- **Pin maps** — which block's port the top level connects to a named pin, and the negative
  half, which blocks may drive or read it. Test 1: connectivity.
- **Prohibitions on the property set itself** — "no `TOP-*` property constrains the value of a
  synchroniser stage", "no property or test constrains `t_co`". Test 1: the absence of a
  constraint. (`UTX-FRM-002` fails test 1 for the same reason but is not the same case: it
  prohibits an assumption a *harness* may make, these prohibit a constraint the *property set*
  may carry. No property inside a set can state either.)
- **A latency stated as a difference between two designs** — the pad-to-pad timing of a fixed
  core path moving later by exactly `L_in + L_out` once the synchronisers and output registers
  land. Test 1: it compares two traces of two designs, so it is a property of neither.
- **A bound on the host** — each `SCK` level held for at least 4 `clk` cycles. Test 2: an
  obligation on the environment, which the `HST-*` proofs take as an assumption and emet cannot
  write.
- **Anything stated at a signal the top level does not expose** — `clear`; a synchroniser
  stage; "the value the core reads during cycle `c+d`"; a core path's own cost `N`, which the
  block providing the path states. Test 3: none of these is a port of `tt_um_rechefe_golem`.
- **An output pin's reset value, holding "until" a named cause** — `uio_oe`, `uio_out`, `ATTN`
  and MISO out of reset. The *shape* is writable: an `at` property anchoring the value, plus a
  value-triggered `stable` that re-arms while the value holds, which is how `UTX-RST-001` and
  `UTX-HSK-004` cover `ready` between them (`emet.md`, "Limitations of v0"). Test 3 is what
  stops it here, not the shape — the anchor is `clear` and the releases are causes `SEQ-*` and
  `FIF-*` own, and none of those is a port of `tt_um_rechefe_golem`.

So the whole file stays in one check language rather than mixing two. The open emet holes do
not decide this either way: the initial-state anchor — closed as "Initial-state anchor" above,
and permanently outside emet — and the proof bound (#49) are both real, but every Statement
above fails a test that neither of them touches, so closing both would leave the file exactly
where it is. A different answer needs a change to emet — an
`assume`, or a way to name a signal below the top level's own ports — and not a conversion pass
over the file.
