# The emet compiler

Reads the emet blocks out of the block specs (`spec/README.md`'s Files table) and writes
one plain-Verilog monitor module per `unit` block, used by both SymbiYosys and cocotb. The
language is `spec/emet.md`'s (frozen at the 2026-10-10 milestone); this file is the compiler's
own design decisions, issue #19.

Written in Python rather than OCaml/Hardcaml: it parses Markdown and emits text, it has no use
for Hardcaml's circuit-description API, and `test/` (this lane's other half) is already Python.
`formal/emet/emet/` is a small hand-written recursive-descent compiler (lexer, parser, an
expression compiler that does width/value-range inference and Verilog codegen together) with
no dependencies beyond the standard library; `formal/emet/test/` is its pytest suite.

## Status: spec PRs #18 and #21 have landed; `generated/` is compiled from the real spec

`spec/emet.md` (#18) and the emet conversion of `spec/uart_tx.md` (#21) are both merged to
`main`, so `formal/emet/generated/` here is `python3 formal/emet/compile.py`'s real output
against `spec/uart_tx.md` as it stands today — one unit (`UTX`), seven requirement IDs with
properties — not the zero-unit placeholder this file described while those PRs were open.
`formal/emet/test/fixtures/uart_tx_emet.md` is no longer the only thing exercising the
compiler against real content; it stays as a pinned regression fixture for the compiler's own
pytest suite, independent of whatever `spec/uart_tx.md` does next.

## 1. Reaching a unit that is not the top module

`test/tb.v` reaches a block's ports through a hierarchical reference `user_project.<module>.
<port>` (`user_project` is `tb.v`'s existing instance of `tt_um_rechefe_golem`), generated into
`formal/emet/generated/tb_emet.vh` and `` `include``d from `tb.v`. This relies on a convention
that holds today but isn't enforced anywhere: a Hardcaml-generated top level instantiates a
block using the block's own module name as the instance name (`rtl/`: `golem_uart_tx
golem_uart_tx (...)` inside `tt_um_rechefe_golem`). Some of a unit's ports (e.g. UTX's
`divisor`, tied to a constant inside the top level) aren't top-level pins at all, so watching
the top-level unit instead was not an option, and Icarus's lack of a usable `bind` rules that
mechanism out too (`emet.md` already says as much).

If a future block's instance name ever diverges from its module name, `make sim` fails loudly
(`` `include``d hierarchical path unresolved) rather than silently watching the wrong signals;
the fix is a one-line rename in `rtl/`, not a change here. Verified against the real
Hardcaml-generated `src/golem.v`: with `spec/uart_tx.md`'s emet conversion overlaid locally, the
full cocotb suite passes 4/4 with the monitor live (`emet_any_fail` never rises across six
frames) and, mutation-tested by hand (invert the `tx` net the monitor is wired to),
`UTX-IDL-001` fails at the first checkable edge, `UTX-FRM-001` inside the first frame, and the
cocotb test fails with it.

Formal does not have this problem: `formal/emet/generated/emet_<unit>_formal.v` instantiates
the block module directly, the same way the hand-written `formal/uart_tx.sby` does, never going
through the pin-mapped top.

## 2. Build integration

**Not wired into the root `Makefile` on `main` today.** `Makefile` is outside every agent's
lane (PLAN.md's "No owner gates"); a prior round of this PR added the targets below directly
and the reviewer rejected that as a lane violation (issue #78), so the hunk was reverted.
Nothing in this list exists in the tree yet -- run the compiler and its tests directly:
`python3 formal/emet/compile.py`, `python3 -m pytest formal/emet/test -q`. The owner should
add:

- `make emet`, invoking the compiler in `formal/emet/`, writing `formal/emet/generated/`: one
  `emet_<unit>.v` monitor, one `emet_<unit>_formal.v` harness + `emet_<unit>.sby` job,
  `tb_emet.vh` (sim wiring), `sim_sources.mk` (a fragment `test/Makefile` would include),
  `covers.py` (cover-flag labels for cocotb) and `traceability.md` per unit found.
- `check-emet-generated`: `git status --porcelain` (not `git diff` -- the monitor for a
  newly-added unit is an *untracked* file, which `git diff` does not see) after a fresh
  `make emet`, the same role `check-generated` plays for `src/golem.v`. Should fail when a
  spec edit wasn't recompiled.
- `make emet-test`, running the compiler's own pytest suite (`formal/emet/test`). While
  `spec/` holds only one emet-converted block, this suite is most of what exercises the
  compiler, so it belongs in `make ci` rather than something a developer has to remember.
- An ordering in `make ci` of `rtl unit check-generated emet-test emet check-emet-generated
  sim formal` -- `emet` before `sim`/`formal`, since both harnesses consume its output.
- `SBY_JOBS` to pick up `formal/emet/generated/*.sby` alongside the hand-written
  `formal/*.sby`, with `make formal`'s recipe `cd`ing to each job's own directory
  (`dirname`) rather than assuming every job lives flat in `formal/`.
- `make clean` to keep deleting SymbiYosys's work directories without deleting this
  compiler's own source tree: today `find formal -mindepth 1 -maxdepth 1 -type d -exec rm -rf
  {} +` takes `formal/emet/` with it (`! -name emet`, plus a separate sweep of
  `formal/emet/generated/`'s own work dirs, avoids that) -- **do not run `make clean` on this
  branch**.

None of this runs in CI regardless (`.github/workflows/ci.yaml` calls the individual targets,
not `make ci`), and its artifact globs (`formal/*/engine_*/*.vcd`) would also miss the
generated jobs' run directories under `formal/emet/generated/`. All of the above, including
the `make clean` hazard, is tracked on **issue #50** for the owner.

## 3. What the two harnesses do with the monitor

- **Simulation**: `emet_fail` is checked once, at the end of each cocotb test
  (`test/test.py`'s `assert_emet_ok`), not at the edge it rises. It's sticky, so this still
  catches a failure anywhere earlier in the test; checking at the rising edge would only add a
  slightly more precise failure message cocotb's own assertion traceback already gives (the
  test that was running, roughly where in it). Not present under `GATES=yes`: a gate-level
  netlist doesn't preserve the block-level instance names p.1's hierarchical references need,
  so `test/Makefile` only defines `EMET_SIM` and compiles the generated monitors in for RTL sim.
- The `<LABEL>_cover_<tag>_hit` flags (and every `__fired`) are reported by a dedicated
  `test_emet_coverage_report` cocotb test, defined last in `test/test.py` so it runs after
  (and therefore sees the accumulated hits of) every test above it in the same continuing
  simulation. It reads `formal/emet/generated/covers.py` (generated: the label list, scraped
  from the compiled Verilog rather than plumbed a second time through `compile_unit.py`'s
  return value) and logs hit/missed for each. Informational only (it still fails via
  `assert_emet_ok` if a check itself failed); turning a miss into a hard CI failure is future
  work once there's a real coverage target to hold blocks to.
- **Formal**: one generated `.sby` job per unit, `prove`/`cover` tasks, modeled on
  `formal/uart_tx.sby` (`abc pdr` unbounded, `cover` at depth 40). `prove` carries a
  `timeout 600`: these monitors either converge in about a minute or not at all (§4), `sby` has
  no default timeout, and an unbounded wait turns `make formal` from a check into a hang that
  reads as CI flake. A timeout weakens no property -- the obligation is unchanged and an
  expired job *fails* (`sby` exits 8, `DONE (TIMEOUT)`), it does not pass. The harness
  additionally
  `assume`s the unit's `reset` expression through edges 1 and 2 -- emet itself has no `assume`
  (a property must mean the same thing to both harnesses), but a *harness*-level assumption
  about the environment's start state is exactly what the hand-written harness already does.
  One edge is not enough: `emet_started` (and so every trigger built on it) reads 0 at edge 1,
  so a check anchored on it cannot fire there, and without the assumption surviving to edge 2
  PDR finds a trivial "reset never happened" counterexample against `UTX_RST_001` instead of
  proving it (reviewer finding B1, PR #30 round 2).

## 4. Proof feasibility of the emitted counters

Confirmed the concern the issue raised. Against `spec/uart_tx.md` as #21 converts it:

- The hand-written `formal/uart_tx_props.v` (the `(bit, sub)` pair `emet.md` mentions) proves
  the whole block unbounded in ~53s (`abc pdr`).
- The emet-compiled monitor's flat `UTX-HSK-003` counter (`10 * T + 1`, 20 bits, the exact
  example the issue names) does **not** converge: isolated to that one property alone, `abc pdr`
  neither proves nor refutes it within 5 minutes; the full 7-property monitor was killed at the
  8-minute mark still expanding frames, no proof and no counterexample either way. (The `cover`
  task is unaffected -- BMC-based reachability, not PDR -- and passes in under a second,
  including every `__fired` non-vacuity check.)

This is exactly the fallback PLAN.md names: "proven to a stated depth, justified in the spec."
The compiler emits the counter literally as `emet.md` specifies it (the spec's pseudocode is
the language's semantics, not an implementation suggestion the compiler is free to improve on),
so closing this gap is not a compiler fix -- it would mean either a `smtbmc` bounded run with a
depth `spec/uart_tx.md` states and justifies (e.g. "40 > one full frame at divisor 3", the
style `formal/uart_tx.sby`'s own comment already uses), or a language change (letting a property
suggest an internal encoding) that is explicitly not the verifier's call under emet v0's freeze.
Reported on issue #19 itself with this evidence, per the issue's own instruction, and
originally filed as issue #49 (`agent:spec`), which laid out the three candidate homes for a
stated depth; #49 is now closed, and the live work continues as **#76** (spec: fixing
`emet.md`'s counter-encoding clause ambiguities) and **#55**/**#58** (compiler: emit the
`(bit, sub)` pair encoding for periodic counts instead of a flat counter -- #58 is a draft,
blocked on #55's design settling). Until one of those lands, a unit whose counters are this
wide should keep its hand-written `formal/*.sby` alongside the generated one rather than
replace it. The generated `prove` job's `timeout` (§3) is the harness-side half of this: it
makes the non-convergence a red check that names the job instead of a silent hang, without
pretending the property is proven.

Re-measured after the operand-widening fix (§7, which changes the emitted arithmetic) and the
reset-anchoring fix (§3, B1): the four requirements that converge still converge, `abc pdr`, in
under a second each with the three wide-counter properties removed -- `UTX-RST-001` (both
properties), `UTX-IDL-001`, `UTX-HSK-001`, `UTX-HSK-004`. The `cover` task still passes with
all 12 cover statements reached, none unreached.

## 5. Traceability

`formal/emet/generated/traceability.md`: requirement ID -> unit -> property labels, one row per
requirement, regenerated by `make emet`. Mutation-kill status is *not* wired up for emet
monitors yet: `mcy` today mutates `src/golem.v` and checks it against `formal/*.sby`; a
generated `.sby` job is picked up by the same mechanism with no changes needed, so participation
is really "point `mcy`'s config at `formal/emet/generated/*.sby` too" plus a per-property (not
just per-job) kill breakdown, which is more than this issue's scope. Filed as **issue #51**.

The matrix carries the `Mutation-kill` column PLAN.md asks for regardless, reading
`not measured (#51)` on every row: a column that is absent lets a reader assume the status was
measured and fine, where a column that says `not measured` cannot.

## 6. Diagnostics

Every compiler error is `path/to/spec-file.md:<line>: error: ...`, pointing at the Markdown
line inside the `` ```emet `` fence, not generated Verilog -- the extractor
(`emet/extract.py`) records each block's starting line, and the lexer/parser/expression
compiler carry that offset through every token and AST node, so a mistake three levels into an
expression still resolves to a real source line a spec author can jump to.

The `unit` block vs. interface table cross-check is cheap and implemented
(`driver.py:_check_unit_matches_table`): for every `in`/`out` port the `unit` block declares,
if the interface table above it lists that same port name, their widths must agree. It does
not check *presence* both ways (a port only in the table, or only in the block, isn't caught)
since matching table rows to block ports by position rather than name would be brittle across
edits; matching what's cheap and leaving the rest to the reviewer, as the issue allows.

Errors a spec author can hit that would otherwise surface as an `iverilog` complaint about
generated Verilog, and so are diagnostics here instead: a property-level `let`/`sample` that
shadows a port, a unit-level `let` or another name in scope; two properties whose labels
collide; a duplicate `cover` tag; a bit- or part-select on something other than a name
(Verilog-2005 has no select on an expression); and an unterminated `` ```emet `` fence, which
is an `EmetError` like everything else rather than a bare `SystemExit`.

## 7. Arithmetic widths: the emitted text is exactly as wide as the value

`spec/emet.md` says **arithmetic does not wrap** and the compiler "widens operands so that
every intermediate result fits exactly". Knowing the exact width is not enough to deliver that;
the emitted Verilog has to be told. IEEE 1364-2005 Table 5-22 gives `+ - * / %` the
self-determined length max(L(lhs), L(rhs)) -- the wider *operand*, not the result -- and
comparison operands form a self-determined context of their own, so a product under a
comparison is evaluated at the width of its own operands. `a * b > 4'd10` with 4-bit `a`, `b`
and `a = b = 5` computes 25 mod 16 = 9, decides `9 > 10` is false, and reports a violation
emet's own arithmetic does not have. The hole is reachable from real spec text: `2 * T > 16'd1000`
with UTX's 17-bit `T` sizes to 17 bits and wraps at `T = 65536`, silently making a reachable
`cover` unreachable.

So every `Result` in `emet/expr.py` carries the invariant that **its emitted text is exactly
`width` bits wide**, and arithmetic zero-extends an operand up to the computed width
(`_sized`), which raises the operation's self-determined length to it; the other operand is
context-determined and the simulator extends it to match. Two consequences worth naming:

- An arithmetic result's width is `bits_for(max_value)` but never narrower than either operand:
  `a * 1'd0` is one *value* bit and four *operand* bits wide, and a text narrower than the
  operands could not be emitted truthfully. The same applies to a conditional, whose arms
  Verilog sizes to max(L(then), L(else)).
- `~` is pinned to its own width with a single-element concatenation. Unlike the other
  operators it is context-determined *and* value-changing: in a wider context Verilog extends
  the operand first and inverts the padding too, so `(~a) == 8'd10` with 4-bit `a = 5` would
  compare `8'hfa`, not the 4-bit complement emet means.

`formal/emet/test/test_compiler.py` checks these by *running* the generated monitor under
`iverilog`/`vvp` with the operands driven, not by reading the emitted text: a width bug of this
shape passes every text assertion one could write about it.
