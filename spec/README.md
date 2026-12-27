# Golem MAS (micro-architecture specification)

This directory is the single source of truth for Golem's behaviour. Every agent builds and
checks against it; nothing here is inferred from the RTL.

## Files

| File          | Block                                          |
|---------------|------------------------------------------------|
| `uart_tx.md`  | UART transmitter (Hardcaml gate block)         |
| `top.md`      | Tiny Tapeout top level: pin map, clock, reset, synchronisers, pad latency |
| `seq.md`      | PHY sequencer: the instruction set, the architectural state and the protocol pin array |
| `hst.md`      | Host SPI link: framing, the register map, program load and `ATTN` |
| `pmm.md`      | Program memory: the instruction memory each sequencer fetches from, its load path and park-and-reload |
| `fif.md`      | Data path: the per-sequencer TX and RX FIFOs, backpressure, and the status the host reads |
| `mac.md`      | MAC-assist units: tick generator, deadline timer, CRC, stuffer, line coder and SOP/EOP detector, and the chain they form |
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
- **Statement**: one behaviour, in terms of the block's named ports. Some requirements state
  something that is not a behaviour of the block at all, and each is an exception rather than a
  second default. Three such shapes are named here because a requirement in any block spec may
  take them: a **trace anchor**, whose subject is which traces a harness may present to a checker
  of the block (`UTX-RST-002`, `SEQ-RST-006`, `PMM-RST-002`; "Initial-state anchor" below); an
  **environment bound**, whose subject is what the host, the far end or the board must do
  (`TOP-CLK-004`, `HST-FRM-002`); and a **prohibition on the property set itself**, whose subject
  is what no property or test may constrain (`TOP-RST-006`, `TOP-LAT-003`). Each is still stated
  at the block's edge — the ports or pads at which the harness, the environment or the property
  set meets it, or, where no port exposes the subject at all, the state the block's own
  requirements name (the instruction words `pmm.md`'s `PMM-RST-002` requires a harness to have
  put there, which reach a port only as `PMM-MEM-002` fetches them) — and each keeps a prose
  **Acceptance** line. **The three are not a closed set**, and they are not a census of the
  Statements here that are not block behaviour: "Why `top.md` is prose" enumerates shapes a
  `TOP-*` Statement takes today which are none of these three and none of them a behaviour of the
  block either — netlist and generated-source checks, flow config, pin maps, and a latency stated
  as a difference between two designs. What decides any one requirement is the five tests in
  "Which check a requirement gets", applied to the Statement it has; a shape not named here is
  decided by them too, and finding one is not a licence to write a Statement that names nothing
  the block or its environment does. A requirement whose *check* is a constraint on the harness
  is not by itself one of these: `UTX-FRM-002`'s Statement is a behaviour of the block in the
  block's own ports ("Changes to `data`, `divisor` or `valid` after the accept edge do not alter
  the frame in progress"), and it is that requirement's check, not its Statement, that is about
  what a harness may assume.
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

**The asserting edge is outside that window, and this is the whole of why.** A signal's value at
edge e is the value a flip-flop reading it captures at edge e (**Timing** above), which is the
value it carries over the interval ending at edge e. A flip-flop that `clear` resets captures its
reset value *at* the edge at which `clear = 1` is sampled, so that value is the flip-flop's value
at edge e+1 — the first edge of the window — and its value at edge e is whatever it was carrying
when the reset arrived. No design does better: a synchronous reset cannot move a flip-flop's
output before the edge that loads it. It is the same arithmetic every other requirement in this
directory is written in — `uart_tx.md`'s `UTX-FRM-001` puts the start bit of a frame accepted at
edge k on `tx` at edge k+1, not at edge k — and reset is not an exception to it. `uart_tx.md`'s
`UTX-RST-001` is the one instance proved rather than argued: adding its same-edge half to
`formal/uart_tx_props.v` (`assert (tx)` and `assert (ready)` under `if (clear)`) fails in seconds
on RTL whose proof of the requirement itself passes, with a counterexample that accepts a frame at
one edge and samples `clear = 1` at the next, where `tx = 0` and `ready = 0` and both are 1 one
edge later — which is what `at 1 after clear` already asserts.

A reset requirement that means to say something about the asserting edge therefore cannot say that
a flip-flop reads its reset value there. Two kinds of claim about that edge are satisfiable, and
both are in use: one about what *reads* the state rather than what the state reads (`seq.md`'s
`SEQ-RST-001`, "No instruction is applied at any edge at which `clear = 1` was sampled"; `top.md`'s
`TOP-RST-006` is the same shape turned on the property set, no `TOP-*` property reading a
synchroniser stage over the cycles it carves out), and one about a value the block **drives
combinationally** at that edge rather than a flip-flop's value (`seq.md`'s `SEQ-EXE-004` puts the
whole of `stall` at `4'b0000` at every edge at which `clear = 1` is sampled, which `SEQ-RST-002`'s
last Note composes with its own window). What no reset requirement may say is that a flip-flop's
output has already moved.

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

**Initial-state anchor**: a check constrains only the edges a trace actually reaches, and
nothing in a check can require that a trace reaches any particular edge — emet least of all,
which has no `assume` and whose triggers select edges a trace already reaches (`emet.md`,
"Limitations of v0"). A check whose trigger requires some state to have been reached is
therefore satisfied vacuously by a design that never reaches it. Closing that hole is an
obligation on the **harness** and not on the block: a harness must begin every trace it presents
to a checker of the block with that block's reset asserted — or, where the state to be anchored
is not a reset's to establish, in a state the harness or the trace itself determines.

The obligation is written down rather than left to each harness to remember. **A block spec
whose checks need it states it as its own requirement** — an ID in the block's `RST` area, a
Statement quantified over the traces a harness presents that names the edges at which the
block's reset port is asserted, or the state those traces must otherwise establish, and a prose
**Acceptance** line. It never carries an emet block, and for two of the five tests in "Which
check a requirement gets" rather than one: the anchor is a property of *which traces a harness
presents* and not of what the signals do within one (test 1), and the check **is** the constraint
rather than an obligation on the block (test 2).
`uart_tx.md`'s `UTX-RST-002` is the worked example, `seq.md`'s `SEQ-RST-006` and `fif.md`'s
`FIF-RST-003` are the same shape in a file whose checks are prose throughout, and `pmm.md`'s
`PMM-RST-002` is the shape with a known memory rather than an asserted reset as its subject.

**A requirement whose emet block needs the anchor must say in a Note where its anchor comes
from, and that the anchor is an obligation on the harness.** That is on the requirement that
needs one, not on the anchor: the anchor names the checks it serves, but a reader arriving at the
property first has no other sign that the check is not self-contained, and a check whose trigger
is unreachable without an anchor reads as a passing check either way. One Note may speak for
several requirements of its file where it says which. `uart_tx.md`'s
`UTX-HSK-004` is the worked example of a property that needs one and of the Note that records it
— every trigger in that file requires `ready = 1`, `UTX-RST-001` supplies such an edge only after
a `clear` edge, and `UTX-RST-002` is what puts `clear` at edges 1 and 2 of every presented trace.

**A requirement checked by an Acceptance line owes no such Note**, whether or not its check is
read on an anchored trace. The reason above is about an emet trigger, and an Acceptance line has
none: it names the stimulus a harness applies and what the harness then observes. What its reader
needs is in the file's anchor requirement, which binds every harness that reads a check of that
file and says what dropping the anchor does. `SEQ-RST-006`, `FIF-RST-003` and `PMM-RST-002` each
say that a harness which drops it reports a correct design as failing rather than letting a wrong
one pass. So no requirement of `fif.md` owes a Note naming `FIF-RST-003`, `PMM-MEM-002` owes none
naming `PMM-RST-002`, and neither absence is an omission. Such a requirement may still name its
anchor where that helps a reader, as `SEQ-EXE-006` and `PMM-RST-001` do.

**Which block specs state one.** A spec that carries emet properties, for a block whose
interface table has a reset port, always does. What decides that is the port, not the `unit`
block's `reset <expr>;` declaration: that declaration says which firings a reset **cancels** and
is what "and no `clear`" in a Statement compiles to (`emet.md`, "The execution model"), while a
property *about* the reset triggers on the port expression whether the declaration is there or
not (`UTX-RST-001`'s trigger is `clear` itself). The reason the anchor is needed is the harness
and not the declaration: under formal the state at the first checked edge is otherwise the
engine's to choose, which empties a triggered check and fails an `invariant` live from edge 2 on
a correct block alike (`uart_tx.md`'s `UTX-IDL-001`, an `invariant` the engine's chosen state can
break at edge 2). A spec in that position with no anchor requirement is a spec bug, as is a
harness that drops the constraint.

A spec whose checks are prose throughout states one where a check in it can be read only on a
trace whose initial state something outside the check established — `SEQ-RST-006` for
`SEQ-EXE-006`'s two runs and `FIF-RST-003` for FIFO contents an unreset simulation leaves at X,
both anchored by an asserted reset as `mac.md`'s `MAC-RST-003` is, and `PMM-RST-002` for the
instruction words `clear` does not reach, anchored instead by what the harness or an earlier edge
of the trace wrote there. `top.md` states none, and that is not an omission: its own reset
requirements are checked **from any state** with `clear` sampled at a named edge (`TOP-RST-002`'s
Acceptance line is the pattern), and the sub-block checks its other Acceptance lines read are
anchored by their own blocks' requirements — which is why `TOP-RST-001`'s line drives two pad-low
cycles, `UTX-RST-002`'s floor seen through the `rst_n` synchroniser. `hst.md` states none for the
first of those reasons alone: every check in it that turns on a reset state is stated from any
state with `clear` sampled at a named edge (`HST-RST-001`, `HST-RST-002`, `HST-CTL-001`), and the
transfers its framing checks read are opened inside the presented trace by a fall of `csn`
(`HST-FRM-001`) rather than by a state a harness must establish before edge 1.

**How long the anchor is, is the block's own and the requirement states it**: two edges for
`UTX-RST-002`, three for `SEQ-RST-006`, one for `FIF-RST-003` and `MAC-RST-003`. **A spec that
carries emet properties may not ask for fewer than edges 1 and 2.** Two, not one, because no
firing happens at edge 1 (`emet.md`, "The execution model"): a reset asserted at edge 1 alone
triggers an `at 1 after <reset>` anchor property nowhere, so nothing is anchored, while edge 1 is
what fixes the state that edge 2 — the first checked edge — reads. Edge 2 anchors the firing and
edge 1 anchors what that firing's edge sees. A spec whose checks are prose throughout has no
firing to place and takes the length its own checks need, which its requirement says and
justifies; a longer run than the floor is open to any spec on the same terms.

**An anchor's length is not a claim about how long the block takes to reset**, and the two
numbers are not to be reconciled. A block may reach its reset state one edge after a single
asserted edge — `UTX-RST-001` does, which is what `top.md`'s `TOP-RST-001` rests on — and still
need two asserted edges at the head of every presented trace, because the second edge is what
makes the anchor's check fire at all. So a harness does not trim its initial reset run to the
block's reset latency. An anchor longer than that latency carries the reconciliation in a
**Note** of its own (`UTX-RST-002`'s fourth, `SEQ-RST-006`'s third), because the numbers it
reconciles are its block's; an anchor as long as the latency and no longer — `FIF-RST-003` —
has nothing to reconcile and says instead why it is shorter than its neighbours'.

**A unit that declares no `reset` states its anchor all the same.** `reset <expr>;` is optional
(`emet.md`, "The unit block"), and omitting it changes nothing about which traces the spec admits,
for the reason "Which block specs state one" gives: the declaration governs cancellation within a
trace, and the anchor is about which traces reach the checker at all. Omitting it is no bug — a
unit that cancels no firing wants it absent — but a spec for a block that needs an anchor and
states none is one either way.

**What the anchor is stated over is whatever establishes the state it anchors, and not whichever
port the block has.** That is the key this section opened with, and it has two branches. Where the
state is the block's reset to establish, the Statement names the edges at which the reset port is
asserted: `UTX-RST-002`, `SEQ-RST-006` and `FIF-RST-003`. Where it is not, the Statement names the
state the harness or the trace itself must establish instead — and a block can be in that branch
while having a reset port, which is where `pmm.md`'s `PMM-RST-002` is. `clear` is a port of that
block and writes no word of the instruction memory (`PMM-RST-001`) — its interface row is there to
state that negative at a port rather than leave it inferred from a missing row, so the presence of
the row says nothing about what the reset establishes. An anchor stated over `clear` would
therefore anchor nothing those checks read, and the requirement quantifies over the words a
harness, or an earlier write edge of the same trace, put there instead. A block with no reset port
at all is this second branch with the first unavailable rather than a case of its own, and no
block spec in this directory is in it today.

**Where nothing outside the checks can establish the state, there is no anchor to state and the
property set carries the burden instead**, in two halves: every trigger in it must be reachable
from any initial state the engine may choose, so that no triggered check is vacuous, and no
`invariant` in it may be one the block satisfies only from a state a reset would have established,
since an `invariant` is live from edge 2 whatever the engine chose. Leaving `reset <expr>;`
undeclared buys neither half.

**What catches a harness that drops the constraint is a reader, not a tool.** An anchor
requirement has no property of its own by its own shape, so what makes it traceable is the
citation PLAN.md's definition of done asks for: the harness assumption, stimulus or absence of
an assumption that discharges it names the requirement ID in a comment in `test/` or `formal/`.
(That item's earlier wording — every requirement ID covered by at least one property or test —
left this shape unmeetable; the contradiction was raised as issue #84, which PLAN.md's current
item 1 answers.) Writing the anchor as a requirement is what gives the obligation an ID to cite,
a home in the block spec and an **Acceptance** line a reviewer can hold a harness against. It
does not make the obligation mechanically detected, and nothing downstream should assume it
does: a harness that quietly stops asserting the reset still reports a correct design as
failing, or passes a design the anchor exists to reject, and only a reader of the harness sees
it.

**Proof obligations** apply to the checks a formal tool discharges by proving an assertion: an
emet block, or a hand-written monitor's asserts. An **Acceptance** line is discharged some other
way — by simulation, by the flow, or by inspecting the harness itself: a pin map, a synthesis
constraint, a prohibition on what the harness may assume (`UTX-FRM-002`, discharged by the formal
harness carrying no assumes on the named ports), an anchor every harness must establish
(`UTX-RST-002`, discharged by reading what each harness drives before its first check — a
two-edge `clear` assume in the formal one, a held reset in the simulation one).
None of those carries a proof obligation and none takes a Proof bound.

Every check that does carry one is discharged by an **unbounded** proof unless the block spec
says otherwise, and it says otherwise in one place only — a **Proof bound** line. The line sits
in the block's preamble, where it binds every proof obligation in the file, or directly under one
requirement, where it binds that requirement's check alone and overrides the preamble's for that
requirement. At most one of each; two preamble bounds, or two under one requirement, is a spec
bug.

**The line has exactly one form**, because a generated job reads its depth from it (below) and a
tool cannot be asked to parse an example:

> `**Proof bound**: <N> edges — <justification>`

`<N>` is a decimal integer, the word `edges` follows it literally, and an em dash separates the
number from the justification, which runs to the end of the paragraph. So:

> **Proof bound**: 44 edges — `UTX-RST-002` puts `clear` at edges 1 and 2 of the trace and an
> accept edge samples `clear = 0`, so the earliest accept edge is edge 3; one full frame at
> `divisor = 3` (`10T = 40` edges) runs to edge 43, and the idle edge `UTX-HSK-003` checks at
> `k + 10T + 1` is edge 44.

**A bound is read out of block specs and out of nothing else.** This file and `emet.md` are
conventions, not block specs, so the example above is an illustration and binds nothing: it
names real requirements because the arithmetic has to be checkable, and where it and
`uart_tx.md` disagree, **`uart_tx.md` wins** — that file states no bound, and `UTX-HSK-003` is
proven unbounded. The same house rule `emet.md` keeps for its own illustrations.

A number of edges, then why that number reaches the behaviour the check is about. Both halves
are required: a bound with no justification is a spec bug, and so is a justification that does
not name what the bound reaches — count the edges before writing the number, because a bound
one edge short of the behaviour it names is the error this line exists to catch. Count them
**from the start of the trace, not from the trigger**: the number is an absolute position, so a
justification that reasons from a firing edge has to add that edge's own position back on, as
the example above does.

The unit is edges, because that is the unit every requirement in a block spec is written in, and
**edge e is SymbiYosys step e-1**: edges are numbered from 1 here, steps from 0 there. So a
Proof bound of N edges is `depth N`, which explores steps 0 through N-1 — the trace up to and
including edge N. The translation is stated rather than left to the reader, because a bound is
useless if the number is right and the depth is one short.

This line is the whole of PLAN.md's "proven unbounded, or to a stated depth justified in the
spec", and it governs **the job that discharges a check's assertions**: that job, generated or
hand-written, takes its depth from here and from nowhere else. It does not govern a `cover`
task. A cover discharges no check, so it can never be "unbounded" and always needs a depth; how
deep to look for a witness is the verifier's call, and `formal/*.sby` carries it without the
spec saying anything.

A stated bound is discharged by a **bounded model check** to that depth, not by a bounded
induction: an unbounded proof that will not converge does not become a bounded one by being cut
short, it just fails. Which mode and engine deliver that is the verifier's lane, and the names a
`.sby` uses are not the spec's business; what the spec fixes is the depth and what it has to
reach.

Two consequences, both deliberate:

- A Proof bound is **not a check** and never replaces one. It bounds how far the check named
  above it is proven, and a requirement still has exactly one emet block or one Acceptance
  line.
- A `prove` job that will not converge where the spec states no bound is **a defect to report,
  not a bound to invent**. The bound is the spec's call, because it is the spec that knows which
  traces matter; an agent that meets a non-converging proof opens an issue against the block.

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
   property of neither.
2. **It is an obligation on the block, not an assumption about its environment.** emet has no
   `assume` (`emet.md`, "What emet is, and what it is not"), so there is no way to write a
   constraint on what the host, the far end or the board does. An emet block is an assertion,
   and an assertion of an environment bound asserts an obligation the design does not carry: it
   fails on a legal trace of a non-compliant environment, which is exactly the trace the
   requirement declares out of contract. A property that merely *needs* an input constrained
   puts that constraint in its own trigger and passes this test; a check that **is** the
   constraint keeps its Acceptance line, and names the checks that take it as an assumption —
   proofs where the file carries properties, tests where it does not (`HST-FRM-002`).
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
| `seq.md`  | Prose throughout. No emet block and no `unit` block, by decision.  |
| `hst.md`  | Prose throughout. No emet block and no `unit` block, by decision.  |
| `pmm.md`  | Prose throughout. No emet block and no `unit` block, by decision.  |
| `fif.md`  | Prose throughout. No emet block and no `unit` block, by decision.  |
| `mac.md`  | Prose throughout. No emet block and no `unit` block, by decision.  |

**emet is the default.** A block spec with no row here carries an emet block wherever the tests
above allow one, so a missing row is not an open question; a row is how a **file-wide**
exception gets recorded, and nothing else. A single requirement that keeps prose is recorded at
that requirement — `uart_tx.md` has no row, and each of its two prose checks, `UTX-RST-002` and
`UTX-FRM-002`, says why in its own text. `emet.md` has no row because it is not a block spec
(see **Files**).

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
the tests reach the same answer for both, and for the 25 requirements it adds beside them.)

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
  obligation on the environment, which the `HST-*` checks take as an assumption and emet cannot
  write. (`HST-*` carries no properties at all — "Why `hst.md` is prose" below — which is why
  `TOP-CLK-004`'s Acceptance names those checks and not a proof.)
- **Anything stated at a signal the top level does not expose** — `clear`; a synchroniser
  stage; "the value the core reads during cycle `c+d`"; a core path's own cost `N`, which the
  block providing the path states. Test 3: none of these is a port of `tt_um_rechefe_golem`.
- **An output pin's reset value, holding "until" a named cause** — `uio_oe`, `uio_out`, `ATTN`,
  MISO and the output-only protocol and trace pins out of reset. The *shape* is writable: an
  `at` property anchoring the value, plus a value-triggered `stable` that re-arms while the
  value holds, which is how `UTX-RST-001` and `UTX-HSK-004` cover `ready` between them
  (`emet.md`, "Limitations of v0"). Test 3 is what stops it here, not the shape — the anchor is
  `clear` and the releases are causes `SEQ-*`, `FIF-*` and `HST-*` own, and none of those is a
  port of `tt_um_rechefe_golem`.

So the whole file stays in one check language rather than mixing two. The two emet holes this
paragraph used to name as open did not decide it either way, and both are now answered, outside
emet: the initial-state anchor is stated as a requirement with a prose **Acceptance** line
(`uart_tx.md`'s `UTX-RST-002`), and a proof depth is the **Proof bound** line of "Conventions"
above. Both stay listed under `emet.md`, "Limitations of v0", because neither answer gave emet a
syntax for them. Every Statement above fails a test that neither of them touches, so answering
both left the file exactly where it is. A different answer needs a change to emet — an `assume`,
or a way to name a signal below the top level's own ports — and not a conversion pass over the
file.

### Why `seq.md` is prose

**By decision, not because nobody has converted it yet**, and reached the same way as `top.md`'s
row: by applying the five tests above to the *shapes* a `SEQ-*` Statement takes, so that a
`SEQ-*` requirement written later is decided by the tests too.

Two of the reasons are file-wide and either one alone would carry the row.

**The block's interface is a function of a build parameter.** `N`, the number of sequencers, is a
build parameter with v1 targeting 4, and PLAN.md keeps it one ("Sequencer count and FIFO depth
are parameters, so 8x4 tiles (if it arrives) is a config change"). Every per-sequencer signal —
`pc`, `instr`, `run`, `tick_en`, `stall`, the FIFO handshakes — is therefore `N` wide or `N`
times a width, and a property about *a* sequencer needs an index. emet has none: both indices of
a select are integer literals and there is no parameter and no quantifier (`emet.md`,
"Limitations of v0", "No runtime indexing"), so such a property is either unwritable or is one
property per literal sequencer index — a property set that is a function of `N`, which is not a
thing the language can express and not a thing a `unit` block's fixed `in`/`out` widths can
declare. Test 4, and test 3 for the width. It reaches every requirement in the file but the
handful whose signals are shared rather than per-sequencer — those that name only `irq_flags`,
`pin_out`, `pin_oe` or a pin map — and those are covered by the shapes below. `SEQ-IRQ-004` is
the mixed case the whole-rule decides: its host-clear half names shared ports alone and its
"the sequencer's set wins" half is quantified over the `N` sequencers, so the requirement keeps
its Acceptance line whole. `SEQ-IRQ-005` is not mixed: its subject is `irq_flags[k]`, a shared
port, but what it triggers on is a disagreement among the writes of the `N` sequencers, so the
parameter reason reaches the whole of it and no whole-rule is needed.

**Almost every Statement's subject or trigger is architectural state, and none of it is a port.**
`PC`, `X`, `Y`, `OSR`, `ISR`, `osc`, `isc` and every configuration field of `seq.md`'s
**Configuration registers** tables are internal under any decomposition — the configuration
fields sit behind the `HST-*` register map and `PC` reaches a port only as the address `PMM-*`
needs. And what an instruction-semantics Statement triggers on is the *decode* of the presented
instruction, which reaches a port only as the undecoded word. Test 3.

The remaining shapes, each by its Statement:

- **Pin maps** — which index of which pin space is which pad (`SEQ-PIN-001`), that no index
  reaches `ATTN`, MISO or a host link pin, that the six output-only pins have no direction
  (`SEQ-PIN-014`), and that no trace output exists (`SEQ-PIN-015`). Test 1: connectivity, and in
  the last case the absence of a driver.
- **Generated-source and netlist checks** — "no flip-flop sits between a synchroniser chain
  output and the instruction decode that reads it" (`SEQ-IN-003`), the same for the output
  register (`SEQ-PIN-013`), "no path from `SDEPTH` reaches either chain flip-flop's data, enable,
  set or reset input" (`SEQ-PIN-011`), and where the input invert cell sits (`SEQ-PIN-009`).
  Test 1: properties of the design's text, not of a trace.
- **A backward existential over the trace** — `SEQ-PIN-011`'s cycle-exact condition, which `top.md`
  hands it in `TOP-SYN-004`'s Acceptance: for every cycle `k` in which a pin's synchronised value
  changes, *there is an earlier cycle* `j` at which the pad drove it. emet never looks backwards
  and has no `$past` (`emet.md`, "The execution model"), and style rule 1 says a temporal claim
  starts at a trigger and looks forward. Test 4.
- **A reset value holding "until" a named cause** — `SEQ-RST-004` and `SEQ-RST-005`, the two
  requirements whose signals are shared rather than per-sequencer and which the parameter
  argument above does not reach. Each carries its "until" in its own Statement rather than taking
  it from the **Reset** convention, because the clause is what the shape turns on. The shape is
  writable, as `top.md`'s last bullet says: an `at` property anchoring the value plus a
  value-triggered `stable` that re-arms while it holds. What stops them is the same thing that
  stops it there — the releases are causes no port names. The releases for `pin_out` and
  `pin_oe` are a pin write by one of `N` sequencers and a host write to a pin's `OINV`, and the
  release for `irq_flags` is an `IRQ set i` by one of them or a deadline. Test 3.
- **A check whose normative home is another file** — `SEQ-RST-004`'s pad-side half is
  `TOP-RST-002`, `TOP-RST-003` and `TOP-RST-007`, and `SEQ-PIN-009`'s placement of the input
  invert is `TOP-SYN-005`. Test 5, and the reason both Acceptance lines name where the check
  lives instead of restating it.
- **A trace anchor** — `SEQ-RST-006`, which states which traces a harness may present to a
  checker of this block rather than what the block does in one of them. Tests 1 and 2, the same
  pair that keeps `uart_tx.md`'s `UTX-RST-002` in prose in a file that otherwise carries emet
  throughout: the check *is* the constraint, emet has no `assume`, and a Statement quantified over
  the traces a harness presents is not visible from inside any one of them. PLAN.md's definition
  of done gives the shape its coverage rule — such a requirement has no property of its own and is
  covered by the harness assumption or stimulus that discharges it. `SEQ-MAC-001`, which bounds
  what a harness may drive on the MAC inputs, is the same shape.
- **Determinism stated as a relation between two runs** — `SEQ-EXE-006`: two runs that agree on
  the named inputs agree on the pins. Test 1, the same reason `top.md` gives for a latency stated
  as a difference between two designs — it compares two traces and so is a property of neither.
  Every Acceptance line that discharges a check by agreement with the executable reference model
  (PLAN.md) is the same shape.

So `seq.md` stays in one check language, as `top.md` does, and for overlapping reasons. A
different answer needs a change to emet — a parameter or a quantifier, and a way to name a signal
below a block's own ports — and not a conversion pass over the file. The first candidate if that
ever arrives is `SEQ-RST-005`, whose only obstacle is the release cause.

### Why `hst.md` is prose

**By decision, not because nobody has converted it yet**, and reached the same way as the two rows
above: by applying the five tests to the *shapes* an `HST-*` Statement takes, so that an `HST-*`
requirement written later is decided by the tests too.

One reason is file-wide and would carry the row alone. **Every behaviour in the file is triggered by
a transition of `sck` or of `csn`.** A *sample cycle* — the block's view of an `SCK` rising edge —
is defined by `sck` carrying 1 during one cycle and 0 during the one before, and every bit, byte,
commit edge, register write, strobe and `miso` update is placed relative to one. emet has **no
`$past` and no `rose`/`fell`** (`emet.md`, "Limitations of v0"), and a trigger names only values at
its own edge, so "a rising edge of `sck`" is not a trigger any property can carry and the transition
cannot be reconstructed from a port, there being no registered copy among them. Test 4. It reaches
`HST-FRM-001` and `HST-FRM-003` … `HST-FRM-008`, all three `HST-RDL-*`, both `HST-PGM-*`, both
`HST-FIO-*`, `HST-WIN-001`, the write half of every `HST-MAP-*`, `HST-CTL-*`, `HST-STA-*` and
`HST-ATN-*`, and both `HST-RST-*`, whose Acceptance lines read the reset values back over a
transfer and whose abandonment clause is about the bytes and strobes of a transfer in progress.

The remaining shapes, each by its Statement:

- **State internal to the block** — the bit numbering, the byte boundary, the current address, the
  direction, a window's byte index, the shift registers, and `ATTN_CAUSE`'s latch, which a host
  reaches only one bit per `SCK` edge over a transfer. None is a port. Test 3. This is also the
  rest of both `HST-RST-*`: the link state `HST-RST-001` resets is this same list, and of the five
  registers `HST-RST-002` names only `RUN` and `SRST` appear at a port bit for bit — `ATTN_CAUSE`
  and `ATTN_MASK` reach `attn` through the masked OR alone, and `PMEM_PTR` is pinned onto
  `pmem_waddr` only at a `pmem_we` edge — `HST-PGM-001`'s first Note settles that the port is
  otherwise unconstrained, a continuous mirror being permitted and not required — so neither value
  is readable from a port at an arbitrary edge.
- **A bound on the host** — `HST-FRM-002`'s four clauses, of which `top.md` carries the first as
  `TOP-CLK-004`'s Statement, the other three being new here. Test 2: an obligation on the
  environment, which these checks take as an assumption and emet cannot write. `TOP-CLK-004`'s
  Acceptance is amended to name those four clauses as the assumption, since the four are stricter
  than its own Statement and there is no `HST-*` property for its earlier wording to quantify over.
- **A width or an index that is a function of `N`** — `run`, `srst`, the per-sequencer status
  registers and the eight FIFO windows, exactly as in `seq.md`'s first file-wide reason. Tests 3
  and 4.
- **A check whose normative home is another block** — `srst`'s effect on a sequencer (`SEQ-*`), what
  a push to a full FIFO or a pop of an empty one does (`FIF-*`), what instruction memory does with a
  loaded word (`PMM-*`), and the set-wins race on a flag or a sticky bit (`SEQ-IRQ-004` and the same
  obligation asked of `FIF-*`). Test 5, and the reason those Acceptance lines name where the check
  lives instead of restating it.
- **A property of the map rather than of a trace** — `HST-MAP-001`'s "the table covers all 128
  addresses, none missing and none twice" and the assignment of each `seq.md` field to an address.
  Test 1: a property of this document and of the decode built from it, not of the block's signals
  over time.
- **A netlist check** — `HST-RDL-001`'s "exactly one flip-flop between the link state and
  `uo_out[3]`". Test 1.

So `hst.md` stays in one check language, as its two neighbours do. A different answer needs the same
change to emet they need, plus a look-back operator; the first candidate if that ever arrives is
`HST-ATN-003`, whose `attn` is a function of two registers — the cause register and the mask
(`hst.md`, `HST-ATN-001` and `HST-ATN-003`) — and would be an `invariant` the day both are ports.

### Why `pmm.md` is prose

**By decision, not because nobody has converted it yet**, and reached the same way as the three rows
above: by applying the five tests to the *shapes* a `PMM-*` Statement takes, so that a `PMM-*`
requirement written later is decided by the tests too.

Two reasons are file-wide and either one alone would carry the row.

**The block's interface is a function of `N`**, exactly as in `seq.md`'s first file-wide reason:
`pc` and `instr` exist once per sequencer and this block holds `N` memories (`PMM-MEM-001`), so a
property about *a* sequencer's fetch needs an index that emet does not have — both indices of a
select are integer literals, and there is no parameter and no quantifier (`emet.md`, "Limitations of
v0"). Tests 3 and 4. It reaches every requirement in the file except the ones whose subject names no
per-sequencer signal — `PMM-LD-002`'s is the shared write port, `PMM-PAR-005`'s a cost obligation on
programs and `PMM-RST-002`'s the set of traces a harness presents — and the shapes below cover all
three.

**Every Statement's subject is the contents of a word, and the contents are not a port.** A word's
value reaches a port only through `instr`, and only during the cycles that sequencer's `pc`
addresses it (`PMM-MEM-002`), so "word (`s`, `w`) holds what the last write to it wrote"
(`PMM-LD-001`) names state no port exposes and "no other word changed" (`PMM-LD-001`, `PMM-LD-002`,
`PMM-RST-001`) names 2047 more of them. Test 3. It is the same reason `hst.md`'s row gives for
`PMEM_PTR`, one level further in: the pointer is pinned onto `pmem_waddr` at a write edge, and what
that edge writes is visible only when a sequencer next fetches it.

The remaining shapes, each by its Statement:

- **Netlist and generated-source checks** — 2048 bits of instruction storage "and no more" with one
  read path per sequencer (`PMM-MEM-001`), no flip-flop on any path from `pc` or a memory word to
  `instr` (`PMM-MEM-002`), no reset, clear or set term on an instruction-memory flip-flop
  (`PMM-RST-001`), and no value of `pmem_waddr[7:5]` at or above `N` enabling a write
  (`PMM-LD-002`). Test 1: properties of the design's text or of the synthesised netlist, not of a
  trace.
- **A trace anchor** — `PMM-RST-002`, which states which traces a harness may present rather than
  what the block does in one of them. Tests 1 and 2, the pair that keeps `SEQ-RST-006` and
  `UTX-RST-002` in prose; that requirement says so in its own text, as those two do.
- **An obligation on the host or on the program** — the park sequence `PMM-PAR-001` requires before
  a reload, `PMM-PAR-002`'s park precondition, and `PMM-PAR-005`'s prohibition on a phase boundary
  inside a deadline window. Test 2: emet has no `assume`, and a *deadline window* is fixed by the
  protocol and visible at no port of this block at all.
- **A property of the register map rather than of a trace** — `PMM-PAR-001`'s "no address of the map
  reports `PC`". Test 1, the same shape as `HST-MAP-001`'s coverage of the 128 addresses.
- **A check whose normative home is another block** — which instruction a sequencer applies and what
  its registers, pins, flags and FIFOs hold across a reload (`PMM-PAR-002`, `PMM-PAR-003`,
  `PMM-PAR-004`). Those are `SEQ-*`'s and `FIF-*`'s ports and state, and each Acceptance line names
  where the check lives. Tests 5 and 3.

So `pmm.md` stays in one check language, as its three neighbours do, and for the reasons the first
two of them give. A different answer needs the same change to emet `seq.md` needs — a parameter or a
quantifier, and a way to name a signal below a block's own ports — and not a conversion pass over the
file.

### Why `fif.md` is prose

**By decision, not because nobody has converted it yet**, and reached the same way as the four rows
above: by applying the five tests to the *shapes* a `FIF-*` Statement takes, so that a `FIF-*`
requirement written later is decided by the tests too.

Two reasons are file-wide and either one alone would carry the row.

**The block's interface is a function of `N`**, as in `seq.md`'s and `pmm.md`'s first file-wide
reason: this block holds two FIFOs per sequencer (`FIF-MEM-001`) and every port but `clock`, `clear`
and `host_tx_data` exists once per sequencer, so a property about *one* FIFO needs an index emet
does not have — both indices of a select are integer literals, and there is no parameter and no
quantifier (`emet.md`, "Limitations of v0"). Tests 3 and 4. It reaches every requirement in the file
except the three whose subject names no per-sequencer signal — `FIF-MEM-001`'s is the geometry,
`FIF-RXQ-004`'s a rule for the host and `FIF-RST-003`'s the set of traces a harness presents — and
the shapes below cover all three.

**Every Statement's subject is the contents of a FIFO, and the contents are not a port.** The
contents reach a port only as the oldest word (`FIF-TXQ-003`, `FIF-RXQ-003`), as two one-bit flags
(`FIF-TXQ-002`, `FIF-RXQ-002`) and as two levels that saturate at 15 on the way out
(`FIF-STA-004`, `FIF-STA-005`), so "the contents at edge `e+1` are the contents at edge `e` with
the oldest word removed" (`FIF-TXQ-001`, `FIF-RXQ-001`) names state no port exposes, and so does
the hold `FIF-RST-001` asserts over it. Test 3, and the same reason `pmm.md`'s row gives for the
contents of an instruction word.

The remaining shapes, each by its Statement:

- **Netlist and generated-source checks** — 1024 bits of FIFO storage "and no more" with one write
  port and one read port per FIFO (`FIF-MEM-001`), and the "no flip-flop of its own" clause that
  seven requirements carry for the values this block derives combinationally from the contents, from
  `run[s]` and from `stall[s]` (`FIF-TXQ-002`, `FIF-TXQ-003`, `FIF-RXQ-002`, `FIF-RXQ-003`,
  `FIF-STA-001` … `FIF-STA-003`). Test 1: properties of the design's text or of the synthesised
  netlist, not of a trace. In the seven it is a clause inside a requirement whose other clause is a
  value, which is `TOP-PIN-001`'s case — a check with a part that fails a test keeps its Acceptance
  line whole. `FIF-STA-004` and `FIF-STA-005` carry no such clause — they state their levels as a
  function of the contents at that edge and of nothing else, which is a property of a trace — and
  the two file-wide reasons above are what keep those two in prose, as they reach every
  per-sequencer requirement here.
- **A counting claim over the whole trace** — `FIF-MEM-002`: the `k`-th read edge that finds a FIFO
  non-empty delivers the `k`-th word its write edges appended. There is no trigger to start from
  and the claim needs auxiliary state — two counters and a model of the queue. Test 4.
- **An obligation on the host** — `FIF-RXQ-004`'s rule that a host reads `RXD<s>` only while
  `rx_level[s]` is non-zero and for no more words than it reported. Test 2: emet has no `assume`,
  and the requirement says so in its own text, as `hst.md`'s `HST-FRM-002` does.
- **A trace anchor** — `FIF-RST-003`, which states which traces a harness may present rather than
  what the block does in one of them. Tests 1 and 2, the pair that keeps `SEQ-RST-006`,
  `PMM-RST-002` and `UTX-RST-002` in prose; that requirement says so in its own text, as those
  three do.
- **A composition with another block's instruction semantics** — `FIF-BLK-001` and `FIF-BLK-002`,
  whose subject is the edge at which a blocked `PUSH` or `PULL` is *applied*. Which instruction a
  sequencer presents is a decode of `instr` against that sequencer's `PC`, and the applied edge is
  `SEQ-EXE-001`'s. Tests 3 and 5: neither names a port of this block, and the half that is a
  property of this block's own ports — when `tx_empty[s]` falls and when `rx_full[s]` does — is
  already `FIF-TXQ-002`'s and `FIF-RXQ-002`'s check.

So `fif.md` stays in one check language, as its four neighbours do, and for the reasons the first
two of them give. A different answer needs the same change to emet `seq.md` needs — a parameter or
a quantifier, and a way to name a signal below a block's own ports. The first candidate if that
ever arrives is `FIF-STA-002`, whose `stalled[s]` is the OR of four bits of one input port and
would be an `invariant` the day emet had an index.

### Why `mac.md` is prose

**By decision, not because nobody has converted it yet**, and reached the same way as the five rows
above: by applying the five tests to the *shapes* a `MAC-*` Statement takes, so that a `MAC-*`
requirement written later is decided by the tests too.

Two reasons are file-wide.

**The block's interface is a function of `N`**, as in `seq.md`'s, `pmm.md`'s and `fif.md`'s first
file-wide reason: every port but `clock`, `clear`, the three `cfg_*`, `mac_flags`, `mac_crc`, `pin_in`
and `irq_set` exists once per sequencer, and emet has no index, no parameter and no quantifier
(`emet.md`, "Limitations of v0"). Tests 3 and 4.

**The subjects are registers that are not ports.** Who owns a unit, `CRC<s>`, `TMR<s>`, the run count,
the owed ticks, `LV` and every configuration field are internal to the block, and the region they are
configured through is write-only, so the values a Statement names never appear at a port. Test 3.

The remaining shapes, each by its Statement:

- **Netlist and elaboration checks** — no flip-flop on the chain (`MAC-CHN-004`), one instance of each
  shared unit (`MAC-CLM-006`), one source at two widths (`MAC-CRC-005`), no input reaching `tick_en`
  combinationally (`MAC-CLK-006`). Test 1.
- **Counts over an unbounded stretch of a trace** — the fractional divider's average (`MAC-CLK-001`),
  a stall measured in raw ticks and not in edges (`MAC-STF-001`), a deadline of up to 2^24 − 1 edges
  read from a field (`MAC-TMR-001`). Each needs auxiliary state. Test 4.
- **A difference between two runs** — that a stall changes one signal and no other (`MAC-STF-005`) and
  that the count of a deadline does not depend on the divider or the stuffer (`MAC-TMR-002`). Test 1.
- **A composition with another block's instruction semantics** — which instruction is blocked and
  which edge it is applied at (`MAC-STF-006`, `MAC-TMR-003`, `MAC-TMR-004`) are `SEQ-*`'s. Tests 3 and 5.
- **A trace anchor** — `MAC-RST-003`. Tests 1 and 2, as for `SEQ-RST-006`, `PMM-RST-002`,
  `FIF-RST-003` and `UTX-RST-002`.

So `mac.md` stays in one check language, as its five neighbours do. A different answer needs the same
change to emet `seq.md` needs: a parameter or a quantifier, and a way to name a signal below a block's
own ports.
