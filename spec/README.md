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
checks. Which files those are — and which carry prose by decision rather than by backlog — is
"Which files carry emet" below; the test that decides any one requirement is the section before
it.

## Which check a requirement gets

A requirement's check is an **emet block** when all four of these hold, and a prose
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
   constraint keeps its Acceptance line, and names the proofs that take it as an assumption.
3. **Every signal it names is nameable in the unit.** A property names the ports the block's
   `unit` block declares — one per row of its interface table — the `let`s and `sample`s
   derived from them, `$t`, `$n` and literals, and nothing else; the compiled monitor is wired
   to those nets and no others (`emet.md`, "The compiled monitor", "Limitations of v0"). A
   check that names a signal internal to the block, or a signal of a different block, cannot be
   written at all.
4. **It fits one of the six patterns without auxiliary state** (`emet.md`, "Limitations of
   v0").

A requirement that fails any one of these keeps its Acceptance line **whole**, even where part
of its check would have fitted. A check is never both an emet block and prose, so splitting one
would either leave its prose half unproven or state its emet half twice, and two normative
copies of one check drift.

## Which files carry emet

| Spec file    | Checks                                                                 |
|--------------|------------------------------------------------------------------------|
| `uart_tx.md` | emet throughout. One prose exception, `UTX-FRM-002`, which says why.    |
| `top.md`     | Prose throughout. No emet block and no `unit` block, by decision.       |
| `emet.md`    | Not a block spec. The compiler never reads it; nothing in it is a check. |

### Why `top.md` is prose

**By decision, not because nobody has converted it yet**, and this is settled: do not re-raise
it as unfinished conversion work. What decides it is the four tests above, applied to the
*shapes* the file's checks take rather than to a list of IDs — so a `TOP-*` requirement written
later is decided by the tests too, and not by whether it was named here.

`top.md` today is **v1, gate wiring**: two live requirements. `TOP-CLK-001` checks one clock
net over the netlist (test 1) and the `rst_n` → `clear` relation, which names `clear` (test
3). `TOP-PIN-001`'s check is the gate pin map (test 1), corroborated at the pads by a frame
that `UTX-FRM-001` already proves at `golem_uart_tx`'s own ports — where an emet block for it
would be a second normative copy of one check. The MAS v1 top level is much larger (25
requirements, landing with #53) and adds no shape that passes:

- **Netlist checks** — a clock report naming exactly one clock net; no flip-flop with a
  connected asynchronous set or reset; every path from a pad reaching the core through a
  synchroniser chain; where an invert cell sits in that chain; "every output port is driven
  directly by a flip-flop"; "`ena` appears in the generated Verilog only in a port list".
  Test 1: properties of the synthesised netlist, not of a trace.
- **Flow config** — `info.yaml`'s `clock_hz`, `src/config.json`'s `CLOCK_PERIOD`, and timing
  closure at the target period. Test 1.
- **Pin maps** — which block's port the top level connects to a named pin, and the negative
  half, which blocks may drive or read it. Test 1: connectivity.
- **Prohibitions on the property set itself** — "no `TOP-*` property constrains the value of a
  synchroniser stage", "no property or test constrains `t_co`". Test 1: the absence of a
  constraint, which is `UTX-FRM-002`'s case as well.
- **A latency stated as a difference between two designs** — the pad-to-pad timing of a fixed
  core path moving later by exactly `L_in + L_out` once the synchronisers and output registers
  land. Test 1: it compares two traces of two designs, so it is a property of neither.
- **A bound on the host** — each `SCK` level held for at least 4 `clk` cycles. Test 2: an
  obligation on the environment, which the `HST-*` proofs take as an assumption and emet cannot
  write.
- **Anything stated at a signal the top level does not expose** — `clear`; a synchroniser
  stage; "the value the core reads during cycle `c+d`"; an output reset value that holds until
  a cause `SEQ-*` or `FIF-*` owns; a core path's own cost `N`, which the block providing the
  path states. Test 3: none of these is a port of `tt_um_rechefe_golem`.
- **"… and at every edge after it, until a named cause"** — the output pins' reset values.
  Test 4: no unbounded `hold`, and `stable` is not the substitute it looks like (`emet.md`,
  "Limitations of v0").

So the whole file stays in one check language rather than mixing two. The open emet holes do
not decide this either way: the initial-state anchor (#22) and the proof bound (#49) are both
real, but every check above fails a test that neither of them touches, so closing both would
leave the file exactly where it is. A different answer needs a change to emet — an `assume`, a
way to name a signal below the top level's ports, an unbounded `hold` — and not a conversion
pass over the file.
