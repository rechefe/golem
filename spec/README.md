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

## Which check a requirement gets

A requirement's check is an **emet block** when all three of these hold, and a prose
**Acceptance** line when any one of them fails:

1. **It is a property of the trace.** The check says what the block's signals do over time.
   A check on the synthesised *netlist* (which cells exist, what drives a port, which pin
   carries which signal) or on a flow config file (`info.yaml`, `src/config.json`, timing
   closure) is not a property of a trace. Neither is a check that is the *absence* of a
   constraint — a prohibition on what the harness, or the property set itself, may assume.
2. **Every signal it names is a port of the block.** A property is written in the ports the
   block's `unit` block declares, one per row of its interface table, and the compiled monitor
   is wired to those nets and no others (`emet.md`, "The compiled monitor"). A check that names
   a signal internal to the block, or a signal of a different block, cannot be written at all.
3. **It fits one of the six patterns without auxiliary state** (`emet.md`, "Limitations of
   v0").

A requirement that fails any one of these keeps its Acceptance line **whole**, even where part
of its check would have fitted. A check is never both an emet block and prose, so splitting one
would either leave its prose half unproven or state its emet half twice, and two normative
copies of one check drift.

## Which files carry emet

| Spec file    | Checks                                                                     |
|--------------|----------------------------------------------------------------------------|
| `uart_tx.md` | emet throughout. One prose exception, `UTX-FRM-002`, which says why it is one. |
| `top.md`     | Prose throughout. It carries no emet block and no `unit` block, by decision.  |
| `emet.md`    | Not a block spec. The compiler never reads it and nothing in it is a check.   |

**`top.md` is prose by decision, not because nobody has converted it yet**, and this is settled:
do not re-raise it as unfinished conversion work. Its checks are netlist and flow-config checks
(one clock net driving every flip-flop, no clock-gate or clock-divider cell, no external input
on a clock pin, `ena` in a port list and no expression, `info.yaml`, `CLOCK_PERIOD`, timing
closure), pin maps together with negative checks on which block may drive or read a named pin,
and prohibitions on what the `TOP-*` property set itself may assume — test 1 in every case. Of what is left, the reset values of the
top level's output pins hold "until" a cause that `SEQ-*` or `FIF-*` owns and the relation
between the `rst_n` pad and `clear` names `clear`; none of those signals is a port of
`tt_um_rechefe_golem`, so they fail test 2, and the hold-until shape has no pattern, so they
fail test 3 as well. The bound `top.md` places on the host's `SCK` level width is an assumption
the `HST-*` proofs take, and emet has no `assume`. So the whole file stays in one check language
rather than mixing two, and the open emet holes — the initial-state anchor (#22) and the proof
bound (#49) — do not decide it: closing both would leave every check above exactly as far
outside the language as it is now. A different answer needs a change to emet, not a conversion
pass over the file.
