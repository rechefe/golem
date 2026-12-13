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

**Requirement IDs** have the form `<BLOCK>-<AREA>-<NNN>`, e.g. `UTX-FRM-001`. IDs are
permanent: a removed requirement is marked **Withdrawn** with the date, never deleted or
renumbered.

**Every requirement** has three parts:

- **ID** and a one-line title.
- **Statement**: one behaviour, in terms of the block's named ports.
- **Check**: the observable check that proves it — an **emet** block (`emet.md`) sitting
  directly under the requirement, or, only where emet cannot express the check, a prose
  **Acceptance** line. Never both, never neither.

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

**emet**: the property language, defined in `emet.md`. A property block is a fenced ```` ```emet ````
block sitting directly under the requirement it checks; each property in it is named after that
requirement's ID, and the compiler in `formal/emet/` turns it into the one Verilog monitor that
both SymbiYosys and the cocotb simulation use. Where emet cannot express a check — a pin map, a
flow constraint, a prohibition on what the harness may assume — the requirement keeps a prose
**Acceptance** line instead. Requirements written before emet still carry Acceptance lines;
they are converted file by file, and until a file is converted its Acceptance lines are its
checks.

**Proof obligations** apply to the checks a formal tool discharges by proving an assertion: an
emet block, or a hand-written monitor's asserts. An **Acceptance** line is discharged some other
way — by simulation, by the flow, or by inspecting the harness itself: a pin map, a synthesis
constraint, a prohibition on what the harness may assume (`UTX-FRM-002`, discharged by the formal
harness carrying no assumes on the named ports). None of those carries a proof obligation and
none takes a Proof bound.

Every check that does carry one is discharged by an **unbounded** proof unless the block spec
says otherwise, and it says otherwise in one place only — a **Proof bound** line. The line sits
in the block's preamble, where it binds every proof obligation in the file, or directly under one
requirement, where it binds that requirement's check alone and overrides the preamble's for that
requirement.
At most one of each; two preamble bounds, or two under one requirement, is a spec bug.

**The line has exactly one form**, because a generated job reads its depth from it (below) and a
tool cannot be asked to parse an example:

> `**Proof bound**: <N> edges — <justification>`

`<N>` is a decimal integer, the word `edges` follows it literally, and an em dash separates the
number from the justification, which runs to the end of the paragraph. So:

> **Proof bound**: 43 edges — the earliest accept edge is edge 2, so one full frame at
> `divisor = 3` (`10T = 40` edges) runs to edge 42, and the idle edge `UTX-HSK-003` checks at
> `k + 10T + 1` is edge 43.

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
