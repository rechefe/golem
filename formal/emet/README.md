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
Hardcaml-generated `src/golem.v` and the merged `spec/uart_tx.md`: the full cocotb suite passes
4/4 with the monitor live (`emet_any_fail` never rises across six frames) and, mutation-tested
by hand (invert the `tx` net the monitor is wired to),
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
  (`dirname`) rather than assuming every job lives flat in `formal/`. **Not yet for the `prove`
  task**: #76 and #55 (the pair encoding) have both landed and the 20-bit counter is gone, but
  the generated `prove` task still cannot pass as committed -- it ends `DONE (TIMEOUT)` with six
  of eighteen assertions unproved -- so wiring the generated jobs in today turns `make formal`,
  and so `make ci`, red. §4 now says *why* (issue #156, closed): with `divisor` a free input PDR
  cannot relate the monitor's counters to the DUT's; tie `divisor` and the whole monitor proves in
  3 s. Clearing it is **issue #164**. The `cover` task does pass (§4) if it is worth wiring the
  two tasks in separately. `formal/emet/experiments/`, §4's instrument, must stay out of any glob
  that feeds `make formal`: its jobs are *expected* to time out.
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
  `timeout 600`: what PDR closes here it closes in seconds and what it does not it expands
  frames on indefinitely (§4: 12 of 18 assertions proved inside the first seconds, the other
  six still open at 601 s), `sby` has no default timeout, and an unbounded wait turns
  `make formal` from a check into a hang that reads as CI flake. A timeout weakens no property
  -- the obligation is unchanged and an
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

Confirmed the concern the issue raised, and issue **#55** (emit the pair encoding `emet.md`'s
"Counter encoding" specifies, for a count that matches its periodic form) has now landed:

- The hand-written `formal/uart_tx_props.v` (the `(bit, sub)` pair `emet.md` mentions) proves
  the whole block unbounded in ~53s (`abc pdr`).
- Before #55, the emet-compiled monitor's flat `UTX-HSK-003` counter (`10 * T + 1`, 20 bits, the
  exact example the issue names) did **not** converge: isolated to that one property alone,
  `abc pdr` neither proved nor refuted it within 5 minutes; the full 7-property monitor was
  killed at the 8-minute mark still expanding frames. (The `cover` task was unaffected --
  BMC-based reachability, not PDR -- and passed in under a second throughout.)
- With #55, the compiler now recognises all three of `UTX-HSK-002`, `UTX-HSK-003` and
  `UTX-FRM-001` as periodic in `T` and emits the pair encoding for each (`compiled.encodings`
  reports `pair` for all three; `test_a_periodic_property_emits_nothing_wider_than_its_sample`
  pins it down) -- `L_q` 4 bits wide (`bits_for(10)`), `L_r`/`L_p` 17 bits (`T`'s own width),
  never the 20-bit `L_t`/`L_n` the flat counter needed. The 20-bit-times-17-bit product the flat
  counter's `UTX_HSK_003__range0` and `L_n` computation needed is gone from the generated text
  entirely.
- **The width is gone and the `prove` task still does not pass.** Re-measured after #55, with
  the job's own `timeout 600`: `sby -f formal/emet/generated/emet_utx.sby prove` ends
  `DONE (TIMEOUT, rc=8)` at 601 s, having proved **12 of the monitor's 18 assertions**. The six
  it never closes are exactly the three periodic properties' own check and `__overlap`:
  `UTX-HSK-002`, `UTX-HSK-003` and `UTX-FRM-001` (outputs 8, 9, 11, 12, 15, 16, named from the
  job's own `model/design_aiger.ywa` assert map). Every other assertion proves, including all
  three periodic `__range0` period checks and both `UTX-RST-001` properties.
- **Isolation does not help, so this is not AIG size.** Cutting the monitor down to
  `UTX-HSK-002` alone (every other `assert` deleted by hand from a copy, which `prep`'s
  `opt_clean` then prunes to 83 latches over the whole job -- 40 of them the monitor's own --
  against 206 for the full monitor's job) still ends `DONE (TIMEOUT)` at 300 s, with that
  property's `__range0` proved and its check and `__overlap` open. The hand-written
  `formal/uart_tx_props.v` job is 105 latches by the same count and proves the *whole* block in
  50 s (5-14 s on the box this round's table was measured on, over two runs -- wall-clock figures
  compare within a round, not across rounds). So the obstacle is not the size of the AIG: the smaller job is the
  one that does not close. (It is not "one pair-encoded property is harder than the hand-written
  model of the same
  `(bit, sub)` shape" either -- the `handwritten` row of the table below cuts the hand-written
  monitor down to the same single property and it does not close in 300 s either.)
- **The latched arithmetic is not the cause.** The hand-written model copies `divisor` straight
  into a 16-bit `m_div` where the pair latches `L_p <= ((divisor + 1)) - 1` through a 17-bit add
  and subtract that `opt -full` does not fold, but hand-folding that latch to `{1'b0, divisor}`
  in the isolated copy above changes nothing -- same `DONE (TIMEOUT)` at 300 s, same two outputs
  open.

### The measurements, and how to re-run them

`formal/emet/experiments/utx_convergence.sby` is this section's instrument, one task per row of
the table below. It reads `generated/` verbatim -- no hand-edited copy of the monitor exists
anywhere any more -- and cuts the design down with `chformal`, which keeps a labelled
assertion's own name (`UTX_HSK_002`, `UTX_HSK_002__overlap`, …) all the way through `prep`, so a
selection can remove, assume or keep exactly one obligation. It reproduces the figures this
section recorded from those copies: 83 latches for the `UTX-HSK-002`-alone job against 206 for
the whole monitor's, and 105 for the hand-written job. It is **not** part of `make formal` and
must not be wired into it -- several tasks are *expected* to end `DONE (TIMEOUT)`; that is the
measurement. Run one at a time, from the job's own directory, with the work directory outside
the tree (a run directory under `formal/emet/experiments/` is not covered by `.gitignore`):

```
cd formal/emet/experiments
sby -f -d /tmp/g156/<task> utx_convergence.sby <task>
```

All of the below on one otherwise-idle 4-core box, `abc pdr` unless the row says otherwise, each
task run alone (a contended run measures the contention -- that is what made a prior round's
parallel runs unscorable):

| task | what it asks PDR to prove | latches | result |
|------|---------------------------|---------|--------|
| `isolated_long` | `UTX-HSK-002`'s check + `__overlap` + `__range0`, alone | 83 | `TIMEOUT` at 1800 s (`isolated` is the same job stopped at 300 s) |
| `assume_overlap` | the check, with `__overlap` *assumed* | 82 | `TIMEOUT` at 301 s |
| `assume_check` | `__overlap`, with the check *assumed* | 81 | **`PASS`, under 1 s** |
| `fixed_divisor` | as `isolated`, with `divisor` tied to 2 | 82 | **`PASS`, under 1 s** |
| `whole_fixed` | all 18 assertions, with `divisor` tied to 2 | 205 | **`PASS`, 3 s** |
| `fixed_cover` | `cover` mode at `divisor = 2` (non-vacuity) | 205 | 11 of 12 covers reached, 1 s |
| `handwritten` | the hand-written monitor's `UTX-HSK-002`, alone | 79 | `TIMEOUT` at 300 s |
| `hand_pair` | hand-written `UTX-HSK-002` + global `UTX-HSK-004` | 82 | `TIMEOUT` at 300 s |
| `formal/uart_tx.sby prove` | the hand-written monitor, all 7 assertions | 105 | **`PASS`, 14 s** (5 s on a repeat under `make formal`) |
| `ric3` | as `isolated`, under `rIC3` instead of `abc pdr` | 83 | `TIMEOUT` at 300 s |

- **Root cause: the symbolic bit period, not the encoding.** Tie `divisor` to a constant
  (`utx_fixed_divisor.v`, a wrapper around the generated harness) and *every* assertion closes:
  the isolated property in under a second, the whole 18-assertion monitor in **3 s**. Nothing the
  compiler emits is unprovable at a fixed period, and the pair encoding is not what is stuck. What
  `abc pdr` cannot do is relate the monitor's within-period counter `L_r` and whole-period counter
  `L_q` to the DUT's own counters when `T = divisor + 1` comes from a free 16-bit input: the
  invariant it
  would have to discover is an equality between two counters against a symbolic bound, and it
  expands frames on it indefinitely. The PASS is not vacuous -- `fixed_cover` reaches 11 of the
  12 covers at `divisor = 2`, `UTX_HSK_002__fired` (the retire edge, a complete frame) among them
  at step 33. The one miss is `UTX_HSK_002_cover_shortest_bit`, which asks for `T == 1`, i.e.
  `divisor = 0`, unreachable by construction once `divisor` is tied to 2.
- **`UTX-HSK-002`'s `__overlap` is a corollary of its own check, not a second obstacle.** Assume
  the check and `__overlap` falls out in under a second (`assume_check`): `L_fire` requires
  `ready`, and the check is `!ready` throughout `L_live`, so no second firing can start while one
  is live. Only `UTX-HSK-002` was isolated, so that is one measurement about one of the three
  pairs; for the other two it is an argument and not a measurement. All three fire on the same
  `accept` and `UTX-HSK-002` is the one that claims `ready` is low across the frame, so in the
  *whole* monitor its check is what rules out a second firing for all three -- including
  `UTX-HSK-003`, whose window runs one edge further, to k+10T+1, because that edge is its own
  `L_retire` and `__overlap` exempts a firing that retires. On that reading the six open outputs
  are three hard checks and three free riders rather than six independent obstacles; earlier
  rounds of this section counted six.
- **"PDR must discover the check and its `__overlap` as one joint invariant" is ruled out, and the
  round before this one did not actually rule it out.** Demoting one of the two to a `cover` and
  asserting only the other does not test that hypothesis (reviewer finding B1 on PR #157): because
  `__overlap` follows from the check, dropping either *obligation* leaves the same missing
  *lemma*, so two timeouts are exactly what the hypothesis predicts. The discriminating experiment
  is to hand PDR the lemma instead of taking away the obligation, which is what `assume_overlap`
  does -- and the check still ends `TIMEOUT` at 301 s with `__overlap` free. Joint discovery is
  not the obstacle; the check alone is.
- **Nor is any of this specific to the emet monitor.** `handwritten` cuts `formal/uart_tx_props.v`
  down to its own `UTX-HSK-002` -- the same claim, about the same DUT, from the monitor that
  proves the whole block in seconds -- and it does not close in 300 s either. The hand-written job's
  advantage is not a better counter: it is that all seven of its assertions constrain **one**
  reference model, so every clause PDR learns for one of them is a clause about the same
  `active`/`m_bit`/`m_sub` latches. The generated monitor gives each property its own private copy
  of the counter (`UTX_HSK_002_q/r/p`, `UTX_HSK_003_q/r/p`, `UTX_FRM_001_q/r/p` are three
  independent 38-bit replicas of the same count over the same trigger), so its 18 assertions
  cannot support each other that way. `hand_pair` rules out the obvious single missing lemma --
  the *global* `UTX-HSK-004` (`!active => ready`, the converse half, which the hand-written file
  carries and emet's local `stable` form does not): adding it to `UTX-HSK-002` and nothing else
  still times out, so it is the whole set that carries the hand-written proof, not one partner.
- **Not an engine and not wall-clock.** The OSS CAD Suite's `rIC3` (a portfolio IC3 solver,
  selectable as a drop-in `[engines]` swap with no compiler change) was the one untried thing
  this issue's own text pointed at: on its own uncontended run against the isolated job it ends
  `DONE (TIMEOUT)` at 300 s like `abc pdr`. Nor does `abc pdr` want for time -- `isolated_long`
  gives it 1800 s on the 83-latch job and ends `TIMEOUT` as well.
- This is not a `make ci` regression: the generated `prove` job still is not wired into
  `make formal` (§2, issue #50), and the `cover` task -- BMC, not PDR -- re-ran in the same
  session as a PASS in 1 s with all 12 cover statements reached, none unreached. But it is the
  reason §2's `SBY_JOBS` bullet still carries a blocker: #55 removed the counter width as the
  cause and did not make the `prove` task pass.

**What would make the generated `prove` task pass**, now that the cause is known, is one of three
things, and none of them is this issue's to pick:

1. **One shared pattern state per (trigger, period) group** in the compiler, so the three
   `UTX`-periodic properties constrain one count instead of three replicas of it, the way the
   hand-written model's seven assertions constrain one model. This is the only lever inside
   `formal/emet/` and it is a guess with evidence behind it, not a measurement: the table above
   shows the shared-model job proving and the replicated one not, but nothing here has built the
   shared version and measured it.
2. **A helper invariant** relating `L_q`/`L_r` to the design, emitted beside the check for PDR to
   use. emet cannot express one today (it has no `assume`, deliberately -- §3), and anything that
   reads the DUT's internal counters stops being a black-box property.
3. **Restricting `divisor` in the generated harness**, which is what every PASS in the table rests
   on. That is a *weakening* -- the proof would hold for one bit period and not for the 65536 the
   spec allows -- so it needs a decision and a `## Weakened properties` note, not a quiet patch.

Filed as **issue #164**.

**#55 is not only a counter width.** The same section that specifies the pair encoding also
specifies the periodic count's check: `emet.md`, "The period is an obligation", replaces
`count >= 1` with `(<X>) >= 1` for a count of the form `k * X + c`, and "It goes by the count's
form, not by which counter the property got" closes the escape -- a periodic count still carries
`(<X>) >= 1` even when it falls back to `L_t`/`L_n` (an unrecognised `$t`/`$n` form elsewhere in
the property, `_dollar_rows_covered` in `compile_unit.py`). Both the pair path and the flat
fallback now emit `(<X>) >= 1`, the strengthening that section calls for, in place of the
`count >= 1` a periodic count used to get.

**The pre-#55 record**, kept because it is what the measurement above is a change from: with the
flat counter, re-measured after every round that changed the emitted arithmetic -- the
operand-widening fix (§7), the reset-anchoring fix (§3, B1) and the structural-width fix (§7,
which put `UTX-HSK-003`'s count wire at 22 bits and its `L_t`/`L_n` at 20, neither of them
emitted any more) -- the four requirements that converged still converged, `abc pdr`, in under a
second with the three wide-counter properties removed: `UTX-RST-001` (both properties),
`UTX-IDL-001`, `UTX-HSK-001`, `UTX-HSK-004`. Those same assertions are inside the 12 that prove
today, so the pair encoding cost nothing that used to work.

## 5. Traceability

`formal/emet/generated/traceability.md`: requirement ID -> unit -> property labels, one row per
requirement, rewritten on every `python3 formal/emet/compile.py`. Mutation-kill status is
*not* wired up for emet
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

**A select's indices must be integer literals, and that is the language, not a narrowing.**
`parser.py`'s `expected a constant integer index` is exactly conformant: `emet.md`,
"Operators", now reads *"Both indices of a select are integer literals"* — "never a port, a
`let`, a `sample`, `$t` or `$n`, and never a constant expression either" — and *"A non-literal
index, and a literal index outside that range, are both compiler errors."* Said again under
"Range checks" (*"A select is not a fourth"*, which is why no select owes one) and in
"Limitations of v0" (*"No runtime indexing"*). Issue **#72**, which this section used to defer
the meaning of an out-of-range runtime select to, is closed and settled that same way: there is
no runtime index to be out of range. Nothing here is pending.

Where the compiler *is* narrower than the language, each one deliberate and each one a
diagnostic rather than a silent reinterpretation:

- **Labels of arithmetic range checks** read `<OWNER>__range<k>` (issue #70): `<OWNER>` is a
  property's label, or the literal `emet` for one the `unit` block owes; `<k>` counts from 0
  over every range check that block owes — a `<count>`'s own `count >= 1` included — in the
  order of the sites in that block's source (`emet.md`, "Range checks are numbered" / "The
  order is the order of the sites"). `compile_unit.py`'s `_emit_range_checks` sorts each
  block's Obligations by the line of the token that owes them to get that order, which also
  survives a forward reference compiling things out of turn (next point). No check is lost or
  weakened by the renaming — only the name a counterexample prints.
- **A `let` may name another declared after it**, in the `unit` block and in a property alike
  (`emet.md`, "The unit block" / "The property block"); a `sample` may name a `let` the same
  way but a sample only before it, and a reference cycle among `let`s is a compiler error, not
  unbounded recursion. `compile_unit.py`'s `LazyScope` resolves a name the first time anything
  asks for it, compiling that declaration right then wherever it sits in the file; `_Pending`'s
  `compiling` set is what turns a ring back into itself into the diagnostic instead of a stack
  overflow.
- **A sample's own expression, a `<count>`, and `stable`'s `<expr>` may name another sample only
  directly**, never through a chain of samples or through a `let` (issue #88). All three are
  evaluated at the firing edge, the same edge any sample they name is itself latched at, so the
  compiler substitutes a directly-named sample's own live defining expression there
  (`emet.md`, "Counts are at least 1") instead of reading its register, which still holds the
  *previous* firing's value until this edge retires. `sample B = A + 1;` is legal grammar
  (`emet.md`, "The property block" permits naming a sample declared before it) and `let w =
  10 * s;` used in a count is idiomatic, but neither is substituted transitively yet, so
  `compile_unit.py` rejects both with a diagnostic (`_let_touches_sample`, `_check_live_names`)
  rather than silently wiring a `<count>` or a sample's own latch to a stale register. Lifting
  the restriction is substituting transitively instead of rejecting -- open as future work, not
  filed as its own issue because nothing in `spec/` needs it yet.
- **`stable`'s `<expr>` may not name a sample *inside* an operator that owes a `__range` check**
  (issue **#119**). The row of the per-position table that gives this one position *two*
  windows — "the firing edge, and `L_live`" — is what collides with "One operator is one check,
  whatever its window and however many windows that is". Usually two windows are no trouble:
  the operator's emitted text is the same at both and `_emit_range_checks` gives it one check
  over the `||` (§8). When the subject names a sample, though, the firing edge wants that
  sample's live defining expression and every live edge wants its register ("Counts are at
  least 1"), so an operator whose *operand* is the sample has a different text at each window
  and no single check covers both; emitting two would number one operator as two sites,
  shifting every later `<k>` in the property. Which of three readings `emet.md` intends is the
  `agent:spec` question on #119, so `compile_unit.py` compiles the subject both ways and
  rejects only when some operator's condition text actually differs between them. Everything
  narrower than that still compiles, to one check: `stable s after ... until ...`, `stable a -
  b after ... until ...`, and a subject reaching a `-`, `/` or `%` through a `let` that names
  no sample. That is every `stable` in `spec/` today.
- **A property-level `let` may not name `$t` or `$n`** (issue #88 round 6). This placement is
  *legal* emet and `emet.md` prints an example of it — "they may appear only in a pattern's
  condition, in a `cover`, and in the body of a property-level `let`, and nowhere else", and
  "`let w = $t <= 2 * T;` is an occurrence like any other". The compiler does not emit it:
  `Wn` is not known until the count is compiled, so the `<label>_let_w` wire would be declared
  ahead of the `reg [Wn-1:0] L_t` it reads, and `default_nettype none` leaves no net to infer.
  The reject is in the property's declaration loop, so the diagnostic names the `let` and the
  two placements that do work, rather than letting `expr.py`'s "`$t` is not available in this
  pattern" claim the opposite of what the spec says — that message is still the right one
  outside a counted pattern, where there is indeed no `$t` to have. The five placements
  `emet.md` makes errors (a trigger, a count, a `sample`, a release, a unit-level `let`) are
  rejected as errors, and each now has a test.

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
`width` bits wide**, and arithmetic zero-extends an operand up to that width (`_sized`), which
raises the operation's self-determined length to it; the other operand is context-determined
and the simulator extends it to match.

**Width and maximum are two numbers, not one.** `emet.md` computes them by two separate
recursions — "Widths are structural … A width is a property of an expression's shape and never
of the values it can take", beside "Maxima are computed the same way" — and they meet in
exactly one place, `Wn`. `expr.py` keeps them apart: `width` is the shape (`a + b` is
max(wa,wb)+1, `a * b` is wa+wb, `a - b` is max(wa,wb), `a / b` and `a % b` are wa, `{n{a}}` is
n·wa) and `max_value` is the value range (compositional through `+`, `*`, `{,}` and `?:`,
max_a for `-`, `/` and `%`, all-ones for `~` and the bitwise operators, 1 for every one-bit
form). `compile_unit.py` reads the *maximum* for `Wn` alone: `UTX-HSK-003`'s `10 * T + 1` is a
22-bit expression with a maximum of 655361, so the monitor's count wire is 22 bits and
`L_t`/`L_n` are 20 — `emet.md`'s own number. Narrowing loses nothing (every maximum fits the
width its shape gives it), and the narrowing is written as a part-select on a named count wire
rather than a truncating assignment, so nothing silently drops a bit.

Sizing the width from the maximum instead, as a prior round of this PR did, is observable
wherever a width is: `{2{a + 0}}` with 4-bit `a` is a 10-bit expression worth 33 at `a = 1`,
and 8 bits worth 17 if `a + 0` is sized from its value range; `sample S = a + 0;` makes `S[4]`
a bit the sample has rather than an out-of-range select.

Three operators need more than `_sized` to hold the invariant:

- `~` is pinned to its own width with a single-element concatenation. Unlike the other
  operators it is context-determined *and* value-changing: in a wider context Verilog extends
  the operand first and inverts the padding too, so `(~a) == 8'd10` with 4-bit `a = 5` would
  compare `8'hfa`, not the 4-bit complement emet means.
- `/` and `%` are the one case that runs the other way: they are wa bits however wide the
  divisor is, so with `wb > wa` Verilog's self-determined max(L(a), L(b)) is *wider* than the
  expression. Both results are bounded by `a` wherever their own `b >= 1` check holds, so the
  high bits are zero and narrowing back to wa loses nothing — but Verilog has no part-select on
  an expression, so `_divide` emits a named `emet_wide_<k>` wire and selects from it. Nothing
  in `spec/` divides today; this is what the first spec that does will get. The same named wire
  serves one other case, for the same Verilog reason: a `sample` inside a `<count>` is
  substituted by its defining expression (the count is read at the firing edge, where the
  sample's register still holds the previous firing's value), so `F[0]` in a count has an
  expression and not a name on its left.
- The reductions `&a`, `|a`, `^a` are one bit wide with maximum 1, and are lexed as the same
  punctuation as the binary operators, told apart by position (`parse_unary` is only reached
  where an operand is expected). They matter more than their size: `require_bit`'s own advice
  names reducing a wide value as one of the two remedies, and `emet.md` calls them "what
  'Conditions are one bit' sends a wider expression to", so without them that advice sends an
  author to a lexer error. `~&a` is not the negated reduction `emet.md` excludes — whitespace
  is insignificant, so it parses as `~(&a)`, which on a one-bit operand is `!(&a)`, the
  spelling the spec asks for.

`formal/emet/test/test_compiler.py` checks these by *running* the generated monitor under
`iverilog`/`vvp` with the operands driven, not by reading the emitted text: a width bug of this
shape passes every text assertion one could write about it.

## 8. Where a `__range` check is live

`emet.md`'s "Arithmetic does not wrap" pins each `-`, `/` or `%` check "wherever its own
expression is evaluated", which is a different window per position — a trigger at
`emet_started`, a count or a `sample` at the firing edge, a `stable` release over `L_busy`, a
cover over the cover window, and so on through the table that section carries. The window is
not the property's own check window: pinned there, a subtraction in a trigger would be checked
only while a firing is live, so an underflow that *suppressed* the firing is never reported,
which is the case `emet.md` spells out at length.

A `let` has no window of its own, "only its uses'". So the obligations do not become checks
where the expression is compiled: `expr.py` creates one `Obligation` per operator and carries
it up through every expression that contains it (including out of a `let`'s definition and into
each use site), `compile_unit.py` records a window per position that evaluates it, and
`_emit_range_checks` emits one check per operator over the `||` of those windows — "one
operator is one check whatever its window". That works because the operator's emitted *text* is
the same at every window it is OR-ed over; `stable`'s sample-naming subject is the one position
where it is not, and §6 records that it is rejected rather than emitted twice, pending #119. An
expression nothing evaluates (a unit-level `let` no property mentions) keeps `emet_started`, the
window the `reset` row names.

No *obligation-derived* window is ever `1'b1`, where edge 1 would be checking a unit that has
not been clocked yet. Checks whose window the compiler fixes rather than deriving are a separate
matter and some of them are at `1'b1`: a `<count>`'s own `count >= 1` (the `FixedCheck` window),
every `__overlap` and every `__fired`. None of them reads an unclocked edge anyway — each
carries its own guard in the condition (`!L_fire ||`, or `L_live &&`), and `L_busy` and
`emet_started` both read 0 at edge 1 — so the window is `1'b1` only because the guard has
already been written into the condition.
