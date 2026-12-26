# emet — the property language

Status: **v0.** Frozen at the 2026-10-10 milestone. Every check in this directory that can be
written as a property of a clocked interface is written in emet. No syntax and no pattern's
meaning has changed since the freeze. Two things in "Expressions" have: `a - b` is max(wa,wb)
bits rather than wa, and an arithmetic range check is live wherever its own expression is
evaluated rather than in the property's check window — both so that a width rests on shape
alone. Six cases the file used to leave unstated are now compiler errors rather than silent
reinterpretations: an overflowing sized literal, an operand of `!`, `&&`, `||` or `->` wider
than one bit, a replication count that is zero or not a literal, a `unit` block's `reset`
expression wider than one bit, a reference cycle among `let`s, and a select index that is not a
literal, is not below the width of what it selects from, or — in a part-select — is written low
bound first. A seventh is a failed check rather than a compiler error, because its operand need
not be a constant: `a / b` and `a % b` carry a range check that `b` is at least 1, the same shape
a subtraction's has. No property or `unit` block in `spec/` is written any of those ways — none
divides at all, and every select it writes is a literal index in range — and none of them changes
meaning. Two things are additions rather than changes, and a compiler author diffing
their own against this file should read them: how an expression's **maximum** is computed, which
is what fixes `Wn` where the file used to pin it with an example and an assertion, and that a
`let` may name another declared after it, in the `unit` block and in a property alike — which is
what makes the cycle an error worth naming.

One of the compiler's own labels has changed, and it now reaches checks the file used to leave
unnamed. One block can owe more than one range check — one for a `<count>`, one for each partial
operator the block writes — and the single `<LABEL>__range` could not be emitted twice in one
module, so the checks are numbered, per block: the k-th is `<OWNER>__range<k>`, counting from 0
in the order of the sites in that block's source, where `<OWNER>` is the block that owes the
check — a property's label, or the literal `emet` for a check the `unit` block owes, in its
`reset <expr>` or in a unit-level `let` ("Range checks are numbered").
Every `at`, `within` and `hold` in `spec/` owes exactly one of them — its `count >= 1`, or the
period check `(<X>) >= 1` where its count is periodic ("The period is an obligation") — which is
now `<LABEL>__range0`; none owes a second, because no property here subtracts or divides, and
`UTX`'s `unit` block owes none. No requirement's meaning changes — a check keeps its window and
its condition, and only its name is new.

"Counter encoding" adds no syntax either, and it moves **two** observables, which are the two an
owner signing off the freeze should read first. One is a check: a **periodic** count — one
written `k * X + c` — carries an obligation that its period `X` is at least one edge, which the
compiler checks ("The period is an obligation"). For `c = 0` that is the v0 count check under
another name; for `c = 1` it is a genuine strengthening, because the flat encoding's
`k * X + c >= 1` is satisfied even at `X = 0`. The other is a further compiler error, beyond the
six above: `$t` or `$n` in a pattern's **trigger** or in a **unit-level `let`** is rejected,
where v0's text permitted both — a trigger is a plain `expr` and `$t` is a legal operand, so
nothing in v0 closed those two placements. Both are inert for everything written today: no
property in `spec/` puts a `$t` in either place, and `T = divisor + 1` is at least 1 at every
edge, so no existing check can fail the period obligation.

What those two cost is bounded, and the bound is on **counts**: no count that was legal in v0
becomes unwritable, because a count whose period may be zero is written in the non-periodic form
and keeps the v0 monitor exactly ("The period is an obligation"). The two closed placements are
the loss — a property that wrote `$t` into a trigger or into a unit-level `let` was legal under
v0's text and is a compiler error now — and they are the second behaviour change, not a tidying
of the first.

emet is small on purpose: six pattern types and one directive, one compile target, and no way
to say anything that a plain-Verilog monitor cannot check. A property written here means the
same thing to the designer, to the verifier, to SymbiYosys and to cocotb, because all four
read the same compiled monitor.

This file is the language reference. It is documentation, not a block spec: the compiler never
reads it, so the emet blocks below are illustrations and constrain nothing. The properties
below use invented IDs from blocks that are not specified yet, so that no property has a second
copy here to drift from its normative home. One illustration *is* lifted from a real block
spec — the `UTX` unit block — because the reference is written throughout against the UART's
ports and the monitor they compile to. `spec/uart_tx.md` is its normative copy: if the two
disagree, that file wins and this one is the bug.

## What emet is, and what it is not

- **Six patterns, no more**: invariant, `at` (implication at a fixed cycle offset), `within`
  (bounded response), `hold` (hold-for-n), `stable ... until`, and `onehot`/`mutex`. Plus the
  `cover` directive, which is a directive and not a pattern.
- **One compile target**: a plain-Verilog monitor module, used by *both* SymbiYosys and the
  cocotb simulation. One generator, two harnesses, so a property cannot drift between formal
  and sim.
- **No SVA.** Yosys' SVA support is partial and SymbiYosys is happiest with plain `always`
  blocks and immediate asserts. A tooling constraint, not a preference.
- **No OCaml back end.** PLAN.md's executable OCaml reference model stays, written by hand
  against the spec. A property language that also generated the golden model would be
  checking itself.
- **No `assume`.** An assumption constrains a formal engine and is invisible in simulation, so
  the same monitor would mean two different things in the two harnesses. emet has no way to
  write one: a property that needs an input constrained puts that constraint in its trigger,
  and a requirement whose check is a constraint on the harness rather than a property of the
  trace keeps a prose **Acceptance** line instead (see `UTX-FRM-002`, and `UTX-RST-002` for the
  initial-state anchor every harness must establish).
- The compiler lives in `formal/emet/` — the verifier's lane. This file specifies the
  language; the verifier builds the compiler.

## Where emet lives in the MAS

### The fenced-block convention

An emet block is a fenced code block whose info string is exactly `emet`:

    ```emet
    property SPI-BSY-002 {
      invariant resp_valid -> !busy;
    }
    ```

Extraction rules, so that reading the Markdown is unambiguous:

- The block opens with exactly three backticks followed by `emet` and nothing else, at column
  0, and closes with exactly three backticks at column 0.
- The compiler reads the **block specs**: the block files of the Files table in
  `spec/README.md` — every `spec/*.md` except `README.md` and this file, which are conventions
  and not blocks. Everything else in `spec/` — `workloads/`, prose, tables — is invisible to
  it.
- A block's **section** is the nearest `###` heading above it. A `property` in a block under a
  requirement's heading belongs to that requirement. A `##` heading **closes** the section a
  `###` heading opened: a block separated from the last `###` heading by a `##` heading has no
  section at all, rather than belonging to a requirement from the section before. A `property`
  there is a compiler error by the next subsection's rule.
- The `unit` block sits in the block spec's `## Interface` section, directly under the
  interface table.

### Naming, and traceability

A property is named after the requirement it checks: the requirement's ID, optionally followed
by `.` and a lower-case tag when one requirement needs more than one property.

```emet
property SPI-RST-001.busy { at 1 after clear: !busy; }
property SPI-RST-001.resp { at 1 after clear: !resp_valid; }
```

The compiler **fails** if a property's ID does not match the ID of the section it sits in, and
it fails the same way on a property that sits in **no** section — above the first `###` heading
of the file, or under a `##` heading that closed the last one. Having no ID to compare is that
failure and not an exemption from it. That is what makes the traceability matrix (PLAN.md) a
fact about the spec rather than a promise: requirement ID → property labels falls out of
extraction.

In generated Verilog a property's label is its name with `-` and `.` replaced by `_`:
`SPI-RST-001.busy` becomes `SPI_RST_001_busy`. Labels containing a double underscore are reserved
for the compiler's own checks (`__overlap`, `__range<k>`, `__fired`); never write one in a spec.
The literal `emet` is reserved the same way, as the `<OWNER>` of a check the `unit` block writes
("Range checks are numbered"); no property's label can collide with it, requirement IDs being
upper-case.

### What happens to the Acceptance line

**A requirement has an emet block or an Acceptance line, never both.**

- **Statement** stays, unchanged and prose: it says what the block does.
- Where the check is a property of the block's clocked interface and the tests in `README.md`,
  "Which check a requirement gets" send it to emet, the emet block *is* the check and there is
  no Acceptance line. Two normative statements of one check drift; one does not.
- A check has **one normative home across block specs too**. Where what a requirement would
  assert is already proven as a property of *another* block, at that block's own ports, this
  requirement does not restate it as an emet block: the Acceptance line stays and names where
  the check lives. Of two copies of one check, the one further from the signals it constrains
  is the one that goes stale.
- Where emet cannot express the check — a pin map, a synthesis or flow constraint, a
  requirement about what the *harness* may not assume (`UTX-FRM-002`), the initial-state anchor
  it must establish (`UTX-RST-002`), a bound the block's *environment* must respect — the prose
  **Acceptance** line stays and there is no emet block. That list is illustrative; `README.md`,
  "Which check a requirement gets" is the exhaustive one.

A requirement with neither, or with both, is a spec bug; the reviewer treats it as one.

Requirements written before emet still carry Acceptance lines. They are converted file by
file; until a file is converted, its Acceptance lines are its checks. Which way a given
requirement goes is `README.md`, "Which check a requirement gets"; which files are converted,
and which carry prose by decision rather than by backlog, is the section after it.

## The execution model

Everything below is stated in the cycle-exact terms of `spec/README.md`: *edge e* is the e-th
rising edge of the unit's clock, and the *value at edge e* of an expression is the value it
takes from the values its signals have at edge e — the values a flip-flop clocked by that edge
captures. emet never looks backwards; there is no `$past`.

**One clock.** A unit has one clock, named in its `unit` block, and every check happens at its
rising edge. Multi-clock properties are out of scope for v0.

**The trace starts at edge 1.** No check and no firing happens at edge 1: nothing in the unit
has been clocked yet. Every property is live from edge 2 on.

**Firings.** `at`, `within`, `hold` and `stable` have a *trigger*: a boolean expression. The
property *fires* at every edge k ≥ 2 at which the trigger is true. A firing carries:

- `$n` — the value of the pattern's count expression at edge k, latched. It never changes
  during the firing, so `$n` is a property of edge k and not of the signals it was computed
  from. `at`, `within` and `hold` have a count; `stable` does not, and has no `$n`.
- `$t` — the number of edges since the firing edge: at edge k+j, `$t` is j. `$t` is 1 at the
  first edge of the firing's window.
- one register per `sample` declaration, holding that expression's value at edge k.

`$t` and `$n` exist in `at`, `within` and `hold`. `stable` has neither: its window is bounded
by a release condition and not by a count, so there is nothing to count towards.

`$t`, `$n` and the samples are what make "the frame in progress ignores later input changes"
a consequence of the language rather than a separate requirement.

**Reset cancels a firing.** The `unit` block may name a reset expression. A firing started at
edge k is *cancelled* at the first edge j > k at which the reset is true: nothing is checked at
edge j or after it for that firing, and it is not a failure. This is what "and no `clear`" in a
requirement's statement compiles to.

A trigger fires normally at an edge where the reset is true — otherwise a property *about* the
reset (`UTX-RST-001`, whose trigger is `clear` itself) could never fire. So a trigger that is
meaningless during reset must say so: write `&& !clear` into it. Conventionally the unit's
`let accept = valid && ready && !clear;` carries it once for everyone.

**One firing at a time.** `at`, `within` and `hold` track exactly one firing. A trigger that
is true while a firing of the same property is still outstanding fails the compiler-generated
check `<LABEL>__overlap`. A firing that *retires* at edge j — reaches its check edge, is
discharged early, or is cancelled by reset at j — does not conflict with a trigger at edge j,
so back-to-back triggers at the earliest legal edge are fine (`UTX-HSK-003` relies on this).

Overlap is a failure and not a silent weakening: a design where the trigger really can overlap
cannot be checked by that pattern, and the property must be split or its trigger qualified
until it cannot. `stable` is the exception: a trigger during a live firing re-arms it with the
value the firing already requires the expression to have, which can neither weaken nor
contradict it, so `stable` has no `__overlap` check.

## Units, properties, declarations

### The unit block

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

  let accept = valid && ready && !clear;
}
```

- `unit <NAME> <verilog-module>` — `<NAME>` is the block's requirement-ID prefix (`UTX`) and
  `<verilog-module>` is the module the monitor watches.
- `clock <port>;` — the clock. Required; implicitly a 1-bit input.
- `reset <expr>;` — the reset condition, in terms of the unit's ports and its unit-level `let`s.
  Optional; without it no firing is ever cancelled.
- `in`/`out <port> <width>;` — one line per row of the interface table, widths in bits,
  scalars are width 1. `in` and `out` are both inputs of the monitor; the direction is there so
  the block and the table can be read against each other. They must agree: the table is what a
  human reads, this block is what the compiler reads, and a mismatch is a spec bug.
- `let <name> = <expr>;` — a named abbreviation, available to every property in the file. Its
  expression may use the unit's ports and another unit-level `let`, declared before it or after
  it: the declarations above have no order, and the `reset <expr>` may use a `let` the same way.
  A property-level `let` may name another in its own block the same way, before it or after it.
  The one order a declaration must respect is a `sample`'s on the *samples* it names, stated with
  the `sample` bullet below. A reference cycle among `let`s is a spec bug and the compiler reports
  it — one defined from itself, directly or around a ring, denotes no value.

**At most one `unit` block per block spec**, and every property in that file attaches to it.
All four cases are decided, so that none of them is settled by what a compiler happens to do:

1. One `unit` block and one or more properties — the ordinary case. One monitor.
2. No `unit` block and no properties: legal, and compiles to no monitor. That is
   `spec/top.md`'s standing state — a block spec whose checks are all prose by the decision
   recorded in `README.md`, "Which files carry emet", and not a conversion still pending.
3. One `unit` block and no properties under it: legal, and compiles to no monitor too — there
   is nothing to check. It is what a file looks like between declaring its interface and
   converting its first requirement.
4. Two `unit` blocks in one file, or a property in a file with no `unit` block: a spec bug, and
   the compiler reports it.

### The property block

```emet
// An invented example: the host SPI link is not specified yet.
property SPI-BSY-001 {
  sample N = len + 1;
  hold 8 * N after cmd_start: busy;
  cover shortest: $t == $n && N == 1;
}
```

A property block contains, in this order:

1. any number of `let` and `sample` declarations,
2. at most one pattern statement,
3. any number of `cover` directives.

- `let <name> = <expr>;` — an abbreviation local to the property. Unlike a `sample` it is
  combinational: it takes the value its signals have at the edge where it is used.
- `sample <name> = <expr>;` — latched at the firing edge (above). Legal only in a property
  whose pattern has a trigger. A `sample` may refer to a `let` of either scope, declared before
  it or after it, and to a sample declared before it, but never to `$t` or `$n`. The restriction
  is on samples alone: a sample's value is latched from the samples already latched at that
  firing edge, and a `let` is combinational and has no such order.
- A block with no pattern statement is a **cover-only** block: its covers are evaluated at
  every edge from edge 2 on. This is how a requirement asks for a directed scenario without
  asserting anything new.

A `let` or `sample` name must differ from every port name, every unit-level `let` and every
other name in scope. Names are `[A-Za-z_][A-Za-z0-9_]*`.

### Grammar

Whitespace and newlines are insignificant; every statement ends in `;`. A comment runs from
`//` to the end of the line. The whole of emet v0:

```
block       ::= { unit | property }

unit        ::= "unit" ident ident "{" { unit-decl } "}"
unit-decl   ::= "clock" ident ";"
              | "reset" expr ";"
              | ("in" | "out") ident integer ";"
              | let-decl

property    ::= "property" prop-name "{" { let-decl | sample-decl } [ pattern ] { cover } "}"
let-decl    ::= "let" ident "=" expr ";"
sample-decl ::= "sample" ident "=" expr ";"

pattern     ::= "invariant" expr ";"
              | "at"     count "after" expr ":" expr ";"
              | "within" count "after" expr ":" expr ";"
              | "hold"   count "after" expr ":" expr ";"
              | "stable" expr "after" expr "until" expr ";"
              | ("onehot" | "mutex") "{" expr { "," expr } "}" ";"
cover       ::= "cover" tag ":" expr ";"
count       ::= expr

prop-name   ::= req-id [ "." tag ]
req-id      ::= see spec/README.md, "Conventions"          // one home for the ID shape
tag         ::= (lower | digit | "_")+
ident       ::= (letter | "_") { letter | digit | "_" }
expr        ::= see "Expressions" below
```

Keywords — `unit`, `property`, `clock`, `reset`, `in`, `out`, `let`, `sample`, `invariant`,
`at`, `within`, `hold`, `stable`, `after`, `until`, `onehot`, `mutex`, `cover` — are reserved
and cannot name a port, a `let` or a `sample`. The one exception is the clock: a port named
`clock` is fine, because no expression ever mentions it. `$t` and `$n` are reserved too, and
are unreachable as identifiers: an emet identifier cannot begin with `$`.

## Expressions

An emet expression is a Verilog-2005 expression restricted to what a monitor can evaluate
combinationally, plus one operator Verilog does not have.

**Operands**: port names, `let` and `sample` names, `$t`, `$n`, and Verilog integer literals
(sized or unsized, any base).

**Operators**, Verilog-2005 precedence: `~ ! & | ^ && || == != < <= > >= + - * / % ?:`,
concatenation `{a, b}` and replication `{n{a}}`, the constant selects — bit-select `a[i]` and
part-select `a[i:j]` — and implication `->`.

- `& | ^` are each **both** a binary operator and a unary reduction, as in Verilog, told apart
  by position: `a & b` is bitwise and, `&a` is and over every bit of `a`. The three reductions
  `&a`, `|a`, `^a` are the only way to collapse a vector to one bit without comparing it, and
  are what "Conditions are one bit" below sends a wider expression to.
- **Both indices of a select are integer literals.** In `a[i]` and `a[i:j]`, each of `i` and
  `j` is a single Verilog integer literal — never a port, a `let`, a `sample`, `$t` or `$n`, and
  never a constant expression either: `a[1+2]` is a compiler error and `a[3]` is how to write
  it. Each is below `wa`, the width of `a`: `wa > i` for a bit-select and `wa > i >= j` for a
  part-select, whose high bound is written first. A non-literal index, and a literal index
  outside that range, are both compiler errors. "Values are unsigned integers" below is why
  `j >= 0` is not a separate rule. The part-select was already required to be "constant"; this
  rule is narrower than that word is in Verilog-2005, where a constant expression qualifies too,
  and the bit-select is held to the same narrow rule, because the two are one syntactic slot and
  an index that is a constant in one of them and a runtime value in the other would be two
  languages. No select in `spec/` is written any other way.
- `a -> b` is implication. It binds looser than everything else and is right-associative;
  parenthesise it inside a larger expression. Verilog has no binary `->` in expressions, so
  nothing is being redefined; the compiler emits `(!(a) || (b))`.
- Not available: `===`, `!==`, `<<`, `>>`, the negated reductions `~&`, `~|`, `~^`, function
  calls, system functions, `$past`. The x-sensitive comparisons are out because formal has no
  x; the shifts are out because they wrap silently and `*` says what is meant; the negated
  reductions are out because `!(&a)` already says it and one spelling is enough.

**Values are unsigned integers.** There are no signed values and no negative numbers.

**Arithmetic does not wrap.** The widths below are chosen so that every intermediate result
fits exactly: `T = divisor + 1` with a 16-bit `divisor` is 17 bits wide and reaches 65536, as
`spec/uart_tx.md` says it must. `/` and `%` are floor division and remainder on non-negative
integers.

Three operators are **partial** over the non-negative integers, and for each one **a spec
writes** the compiler emits a range check that its operands are in the domain where the
operator has a value:

- `a - b`: that the left operand is at least the right. `$t - 1` may not underflow silently.
- `a / b` and `a % b`: that the right operand is at least 1. **`a / 0` and `a % 0` have no
  value in emet.** Nothing is claimed about the expression at an edge where its divisor is
  zero; the check is what fails there. Defining `a / 0` to be some number instead — 0, or all
  ones — would make this the one place in the file where an expression means something other
  than what Verilog means by it, and what Verilog means by it is x, which formal does not have.

A failed range check is a failed check — not necessarily a failed property, since the ones the
`unit` block writes belong to no property, as the numbering rule below says — so both harnesses
report a divide by zero, and report it as the same check failing: a monitor's verdict is the
disjunction of its checks (`emet_fail` under `EMET_SIM`, the assertion set in formal) and this
check is in both. What the division *itself* evaluates to is relied on nowhere, which is just as
well, because the harnesses do not agree about it: in simulation `a / 0` is x, so a condition
that reads it is x unless something else in the condition masks it, and an x condition fails on
the `!== 1'b1` of the check form below; formal has no x and gives the divider some total value,
which may well satisfy the condition. The range check is what keeps that disagreement
unobservable — whatever either harness makes of the division, the check has already failed at
that edge, in both.

Which edge that is, and that it is an edge both harnesses reach, is the table below. A check is
live **wherever its own expression is evaluated**. What fixes that is where the compiler's
emitted Verilog evaluates the expression the operator sits in, which is not always the window of
the property's own check, and is not read off where the expression sits in the pattern:

| A `-`, `/` or `%` in                      | Its range check is live at                   |
|-------------------------------------------|----------------------------------------------|
| a `<count>` or a `sample` expression      | the firing edge                              |
| a `<trigger>`                             | `emet_started`                               |
| the `<release>` of `stable ... until`     | `L_busy`                                     |
| the `<cond>` of `at`                      | `L_live && L_t == L_n`                       |
| the `<cond>` of `within` or of `hold`     | `L_live`                                     |
| the `<expr>` of `stable`                  | the firing edge, and `L_live`                |
| an `invariant`, an `onehot`/`mutex` entry | `emet_started`                               |
| a `cover` condition                       | the cover window: `L_busy` or `emet_started` |
| the `unit` block's `reset <expr>`         | `emet_started`                               |
| a `let`                                   | every window above that its uses sit in      |

The firing edge is `L_fire` in the patterns that have one and `emet_started && (<trigger>)` in
`stable`. The `reset` row is `emet_started` because `wire emet_reset = clear;` is read at every
edge the monitor runs, exactly as a trigger is. A `let` has no window of its own, only its uses'
— a property-level `let` used in a count and in the body is live at both, and a **unit-level**
`let` is used wherever a property reads it, so its window is the `||` of all of those. A use is
read **through** another `let`, in either scope: a `let` that a property reaches only by naming a
second one defined from it — a unit-level `let` through another unit-level `let`, or through one
of the property's own — is used in that property's windows exactly as one the property names
directly, because the value the property evaluates is the first `let`'s. The `reset <expr>`
is a use site too, with the window its own row gives, so a `let` the reset alone uses is live at
`emet_started` by the rule. A `let` nothing reads at all — a unit-level one that no property and
no `reset` reaches, and a property-level one its own property never names — is live at
`emet_started` as well, the window of the wire the compiler emits for it, there being no use to
narrow it to.

Every window named is the one the compiler emits for that position — the monitor sketches of
"The six patterns" for the pattern rows, the shared preamble there for `emet_started`, and "The
cover directive" for the cover window — so every row is a reading of the rule above and not an
exception to it. Four rows are wider than the check sitting beside them: a trigger is read at
every edge, because the firing is `emet_started && (<trigger>)`; a `<release>` is read over
`L_busy`, which includes the reset-cancel edge that the `stable` check's `L_live` excludes;
`within`'s `<cond>` is read by the discharge `L_hit` at every live edge and not only at the
deadline; and `stable`'s `<expr>` is latched at the firing edge and compared at every live edge,
the one row that names two windows — and where the subject names a `sample` they evaluate that
one text in two different scopes, which is one check with two conditions and not two checks ("A
check with several windows asserts its condition at each of them", below). Pinning the check to
the evaluation is the whole of it: `sample X = a - b;` latches at the firing edge, and a check
that fired later would be testing operands the latched value never saw — and a subtraction in a
trigger that underflows is itself what suppresses, or spuriously causes, the firing in whose
window a later check would have looked.

The `<trigger>` row is what a division needs and a subtraction did not. A subtraction never
produces x, so both harnesses always agree on whether a trigger fired, and only the check's
timing was ever at stake; a division by zero makes them disagree about the firing itself. Take
`at 5 after (a / b == 3): c;` with `b` held at 0 for the whole trace. In simulation `a / b` is
x, so the trigger is x, so `L_fire` is x and `if (L_fire)` takes no branch: the property never
fires and no window ever opens. In formal there is no x, the divider has some total value
which may equal 3, and the property fires. A `b >= 1` check pinned to the firing edge, or to the
window that firing opens, would therefore fail in formal and never evaluate in simulation — the
very disagreement this section exists to prevent, wearing the face of a property that passes.
Pinned to `emet_started` the check applies at every edge from edge 2 on and fails at the first
of them in both, whether or not anything fired.

Every other row closes the same way, and the general form of the argument is short: a monitor's
windows are built from `emet_started`, `L_busy`, `L_live`, `L_t` and `L_n`, and those are x-free
unless a partial operator a spec wrote reaches one of them — in which case that operator's own
check is live where the compiler evaluates it, which is at or before the first edge at which the
two harnesses' windows can part. That is what "the check has already failed at that edge, in
both" rests on.

The argument has one hypothesis, and it is not one of the three checks above: **the unit's own
outputs are x-free.** A trigger reads them, so a register the unit has not driven yet puts an x
in `L_fire` in simulation where formal has a value. That is the harness's obligation and not the
language's, and `emet` has no way to state it; it is named with the initial-state anchor under
"Limitations of v0". The hypothesis a select once added is gone: both indices of a select are
literals below the operand's width ("Operators" above), so no select reads past the end of its
operand in either harness ("A select is not a fourth", below).

The `reset` row carries the highest stakes of any in the table, and for the same reason. With
`reset (a / b) == 1;` and `b` held at 0, `emet_reset` is x in simulation, so `L_live` is x in
every property whenever a firing is outstanding: a window that is x evaluates nothing, `if (W)`
never reaches its condition, and so every triggered check in the unit silently stops checking
while `emet_fail` stays 0. Formal, having no x, proves all of them. The firings themselves go on
as if nothing were wrong: `L_live = L_busy && !emet_reset` is 0 and not x while `L_busy` is 0,
because `1'b0 && 1'bx` is `1'b0`, and `L_retire = L_busy && (emet_reset || L_t == L_n)` is 1 at
the deadline edge, because `1'bx || 1'b1` is `1'b1`, so each property fires, retires on time and
fires again, checking nothing in between.
An `invariant`, whose window is `emet_started`, keeps checking. The check at `emet_started`
is what makes that trace a failure in both — and it is one check for the whole unit, because the
reset expression belongs to the `unit` block and not to any property that reads it.

The rule is about the expressions a spec writes and not about the Verilog the compiler writes
for its own bookkeeping; the `onehot`/`mutex` codegen is the one place that relies on a wrap,
and says so where it is written.

**A select is not a fourth.** Those three operators are the whole list, and a select past the
end of its operand is not on it: both indices of a select are literals below the operand's
width ("Operators" above), so there is no value an index can take at which `a[i]` or `a[i:j]`
has no bit to read, and nothing is left for a range check to guard. The disagreement an
out-of-range select would open is the same shape as a zero divisor's — simulation reads it as x
and so fails the `!== 1'b1` of the check form, while formal has no x and reads whatever
synthesising the select produces, typically 0 — and it is settled a step earlier, by a compiler
error rather than by a failed check, because an index is a literal and a divisor need not be. A
spec that wants "the `$t`-th bit" writes the conditional chain `UTX-FRM-001` writes
("Limitations of v0").

**One operator is one check**, whatever its window and however many windows that is, because an
operator belongs to exactly one **block** — the block whose braces textually contain it — and the
check is the block's: a subtraction inside a `let` used in two positions is one check, live over
both of their windows, and not one check per use; a division inside a *unit-level* `let` that two
properties mention is one check of the `unit` block, live over the `||` of their windows, and not
one check per using property. Each of these checks has a label of its own, numbered among its own
block's range checks alongside a `<count>`'s, next; what one check asserts when it is live at
several windows — including the two positions where those windows do not evaluate the same text —
is "A check with several windows asserts its condition at each of them" below.

**Range checks are numbered.** One block can owe several of these checks, and two of them can be
live in the same window: `at a - b after trig: c;` owes `count >= 1` and `a >= b`, both at the
firing edge, and `invariant (a - b) + (c - d) < 8;` owes two over W, the property's check window
("The six patterns"). So each one is a check of its own with a name of its own: the k-th check a
block owes is `<OWNER>__range<k>`, where

- `<OWNER>` is that block's name in generated Verilog — a property's label for a check the
  property writes, in its pattern, its covers or one of its own `let`s and `sample`s, and the
  literal `emet` for one the `unit` block writes, in its `reset <expr>` or in a unit-level `let`.
  A property's label is a requirement ID with `-` and `.` replaced by `_`, and a requirement ID is
  upper-case (`spec/README.md`, "Conventions"), so no property's label is `emet` and the two
  cannot collide.
- `<k>` counts from 0 over every range check that block owes, a `<count>`'s own check included —
  `count >= 1`, or the period check `(<X>) >= 1` where the count is periodic ("The period is an
  obligation") — in the order of their sites below. It counts the block's checks and not a
  window's: the numbering does not restart where the window changes.

One check per obligation is what lets a counterexample name which check broke, which is what style
rule 2 asks of a property's checks generally. The alternative, one `<LABEL>__range` per window
asserting the conjunction of everything live in that window, is declined: a block's checks fall in
as many windows as the table above distinguishes — a `<count>`'s or a `sample`'s at the firing
edge, a trigger's at `emet_started`, a pattern body's over W — so the conjunction needs a name per
window too, a naming rule in place of a naming rule, and its counterexample still says only that
some range check in this property broke.

The number is written even where a block owes exactly one check, and what that buys is narrow and
worth stating exactly: no label ever silently changes meaning, because a block whose one check is
`<OWNER>__range0` and which later gains a second is not a block whose `<OWNER>__range` has
quietly become something narrower. It is **not** a promise that `<OWNER>__range0` keeps denoting
the same check. A number is a position, so a check whose site is earlier shifts every number after
it: give `UTX-HSK-002` a `sample U = divisor - 1;` above its `hold` and the subtraction's check,
sited in the declarations, takes `__range0` while the count's becomes `__range1`. Whatever has to
follow a check across edits of the spec — a waiver, a golden monitor, a report that compares two
revisions — keys on the condition and the site and not on `<k>`.

**The order is the order of the sites.** A check's *site* is the position in its block's source of
the token that owes it, which is not where the check is evaluated (the table above) and not where
the guarded value is used:

- a partial operator's site is that operator's own token, in the declaration, the pattern
  statement, the cover or the `reset <expr>` that contains it — so of the two subtractions in
  `(a - b) - c` the inner one, whose `-` stands first, is numbered first;
- a `<count>`'s own check has the site of the pattern's keyword (`at`, `within`, `hold`), which
  stands before the count, so a count's own check is numbered ahead of every check inside that
  count — whether its condition is `count >= 1` or the period check a periodic count gets, the
  site being the keyword either way.

Sites are read in the order they are written in the block that owes them. In a property that is
its `let` and `sample` declarations in the order declared, then the pattern statement, then the
covers, which is the order "The property block" fixes; in the `unit` block it is the order its
declarations are written, the grammar fixing no order among them.

Because a site is where an expression is written and one operator is one check, a *name* is never
a site — which settles the two cases where the number of checks is not the number of mentions:

- A partial operator inside a `let` or a `sample` is numbered once, at that declaration, and a
  later mention of the name owes nothing further — not a `let` used in two positions (one check,
  over both of their windows), and not a sample whose defining expression a `<count>` substitutes
  ("Counts are at least 1"), which is that same firing-edge value.
- A unit-level `let` is declared in the `unit` block, so its checks are the unit's: they are
  numbered among `emet`'s, at their sites in that block, and a property that mentions the name
  owes nothing further. How many properties mention it, and whether any does, changes nothing
  about the label or the number — only the window, which the table's `let` row gives as the `||`
  of its uses' and as `emet_started` where nothing uses it. In particular a unit-level `let` that
  reaches a property only through another unit-level `let` is checked exactly as one it names
  directly, the check following the operator's block and never the text of a property.

```emet
// Invented, as SPI-BSY-001 above is. Three checks, all three at the firing edge.
property SPI-BSY-003 {
  sample N = len - 1;                   // SPI_BSY_003__range0: len >= 1
  at len / N after cmd_start: !busy;    // __range1: the count >= 1, __range2: (len - 1) >= 1
}
```

The `at` keyword stands before the count, so the count's own check takes `__range1` and the
division inside it `__range2`. `N` in that count is the sample's **defining expression**,
substituted there rather than read from `L_s_N` ("Counts are at least 1"), so the divisor check is
`(len - 1) >= 1` at this firing's own operands; the name adds no third site either way.

Style rule 6 would not write that property — its divisor is a runtime value — but the numbering
is what the compiler does with one that is written.

```emet
// Invented too. Two checks of the unit, and none of any property: SPI-BSY-003
// above writes no operator of the unit's and owes nothing for one.
unit SPI spi_host {
  clock clock;
  // ... the in/out lines ...
  let span = hi - lo;                   // emet__range0: hi >= lo
  let scaled = span + 1;
  reset clear || timer == limit - 1;    // emet__range1: limit >= 1
}
```

The `let` is written before the `reset` line, so its check is `emet__range0` and the reset's is
`emet__range1`; the `unit` block's declarations have no order the grammar fixes, so the order
written is the only order there is. That no property names `span`, and several may name `scaled`,
moves neither label: both checks are the unit's. The windows come from the table and from the
clause that reads a use through another `let` — `emet__range1` at `emet_started`, because it is
the reset's, and `emet__range0` over the `||` of the windows in which `scaled` is read, `span`
being used wherever `scaled` is, or `emet_started` if nothing reads either.

**A check with several windows asserts its condition at each of them.** A check is one label and
one obligation, and the obligation is the operator's domain condition at **every** window the
check is live at. So the assertion is the conjunction, over those windows, of each one implying
that condition **as that window evaluates it**:

```verilog
  L__range<k>: assert ((!W1 || C1) && (!W2 || C2));   // one label, one check, two windows
```

Where the operator's operands have the same value at every window, the conditions coincide and the
conjunction is the `||` of the windows, `assert (!(W1 || W2) || C)` — the same assertion written
shorter, and either form discharges the check. That is every multi-window check in `spec/` today.

The conditions come apart in exactly one circumstance: the guarded expression names a `sample`,
directly or through a `let` (the value the property evaluates being the `let`'s), **and** the
check's windows include both the firing edge and an edge after it. A sample name is its defining
expression at the firing edge and its register from then on, so those two windows read two
different operands. Two rows of the table reach that pair. One is the `<expr>` of `stable`, whose
own row gives both ("5. stable ... until"). The other is a `let` **that names a sample**, whose
row is the `||` of its uses': one such `let` used in a `<count>` and again in the body of that
same `at`, `within` or `hold` is evaluated from the defining expression for the count and from
the register for the body. A `let` over no sample has one value everywhere and one scope. No
other row spans the pair — a `<count>` and a `sample` expression are evaluated at the firing
edge and nowhere else, and every remaining position reads a sample name from its register
wherever it is evaluated, so one scope is all any of them has.

A partial operator in either of those two positions therefore owes **one** check with two
conditions. Not two checks: that would number one operator as two sites and shift every later
`<k>` in the property, against "One operator is one check" above. And not one condition at one of
the two windows: the other evaluation would go unguarded, against "A check is live wherever its
own expression is evaluated".

```emet
// Invented, like the two above. One operator, one check, two windows, two conditions.
property SPI-BSY-004 {
  sample S = len;
  stable S - 1 after cmd_start until done;
}
```

`SPI_BSY_004__range0` is the subtraction's only check, and it asserts `len >= 1` at the firing
edge `emet_started && (cmd_start)` — `S`'s defining expression, substituted there exactly as the
latch `L_v <= (<expr>)` substitutes it — and `L_s_S >= 1` over `L_live`, where the comparison
reads the register instead. The `stable` statement is the first site in the property that owes
anything, `sample S = len;` writing no partial operator and `stable` having no count, so the
number is 0.

**Widths are structural.** Every expression has a width, computed from its leaves upwards, and
no expression is narrower than one bit:

- A **sized** literal `w'dN` is `w` bits, and `N` must fit in them: `3'd9` is a compiler error,
  not Verilog's silent `3'd1`. A truncating literal is a silent value change, which is what
  "Arithmetic does not wrap" above forbids everywhere else, and the error is how this paragraph
  leaves no value as well as no width unaccounted for. An **unsized** literal is as wide as its
  own value needs — `0` and `1` are 1 bit, `10` is 4 — never Verilog-2005's 32; the compiler
  emits every literal with an explicit size.
- A port is as wide as its `unit` block declares; a `let` or a `sample` is as wide as its
  defining expression. `$t` and `$n` are `Wn` bits, the firing counter's width below.
- `a + b` is max(wa,wb)+1 bits, `a * b` is wa+wb, `a - b` is max(wa,wb) — wide enough to hold
  both operands untruncated, which is what makes the width exact by shape rather than by the
  range check above — and `a / b`, `a % b` are wa.
- `~a` is wa bits; `a & b`, `a | b`, `a ^ b` are max(wa,wb) with the narrower operand
  zero-extended; `c ? a : b` is max(wa,wb), also with the narrower operand zero-extended, and
  `c` is one bit.
- `{a, b}` is wa+wb bits and `{n{a}}` is n*wa, where `n` is an integer literal of at least 1: a
  replication whose `n` is `0`, or is anything other than a literal, is a compiler error and not
  a one-bit result. `a[i]` is 1 bit and `a[i:j]` is i-j+1, for the literal in-range indices
  "Operators" above requires: no select is narrower than one bit, and none reads past the end of
  its operand.
- Every comparison is one bit, with its operands zero-extended to the wider of the two, and so
  are `!a`, `a && b`, `a || b`, `a -> b` and the reductions `&a`, `|a`, `^a`.

A width is a property of an expression's **shape** and never of the values it can take.
`sample F = {1'b1, data, 1'b0}` in `UTX-FRM-001` is 10 bits, and stays 10 bits if that leading
constant is written as a zero, which is what keeps `F[9]` the bit the spec means.

**Maxima are computed the same way.** One number in a monitor is fixed by a value range and not
by a shape — `Wn`, because the firing registers of the next section hold a number and not an
expression — so the range is computed as explicitly as the width is. Every expression has a
**maximum**, the largest value it can take, computed from its leaves upwards beside its width:

- A literal's maximum is its own value. A port's is 2^w − 1 for the width `w` its `unit` block
  declares: a port ranges over everything its width holds, because emet has no `assume` and so
  nothing here constrains an input. A `let`'s or a `sample`'s is its defining expression's.
- An operator's maximum is that operator applied to its operands' maxima, with the exceptions
  in the two bullets below: `a + b` is max_a + max_b, `a * b` is max_a · max_b, `{a, b}` is
  max_a · 2^wb + max_b, `{n{a}}` is that same rule over its n copies, and `c ? a : b` is the
  larger of max_a and max_b. `a - b`, `a / b` and `a % b` take max_a. A maximum bounds an
  expression at the edges where that expression's own range checks hold, and at an edge where one
  of them fails that check has failed, so no maximum is owed there: for `/` and `%` the
  check of "Arithmetic does not wrap" above holds only where the divisor is 1 or more, and with
  `b >= 1` both `a / b <= a` and `a % b <= a` — the remainder is `a` itself when `b > a` and is
  below `b` otherwise. max_a is the tight bound for `-` where the right operand can be 0, and an
  overestimate by one where it cannot: `divisor - 1` takes max_divisor and attains
  max_divisor − 1. It is tight for `/` at a divisor of 1; for `%` it is tight only where some
  legal divisor exceeds the dividend, since `a % 1` is 0, and where max_b − 1 is below max_a it
  is an overestimate, which widens `Wn` and never narrows it. Had a zero divisor been given a
  value rather than a failed check, max_a would not bound `/`: the obvious candidate is the
  all-ones a divider in hardware conventionally returns, which is 2^wa − 1 — not Verilog's own
  answer, which is the x this file declines to redefine. The same convention returns the dividend
  for `a % 0`, which max_a does bound, so it is the quotient alone that a defined zero divisor
  would cost.
- Four forms are not monotone in their operands' maxima and take instead the largest value
  their own width admits, 2^w − 1 for a result `w` bits wide: `~a`, and the bitwise `a & b`,
  `a | b`, `a ^ b`.
- These one-bit forms have maximum 1: every comparison, `!a`, `a && b`, `a || b`, `a -> b`, the
  reductions `&a`, `|a`, `^a`, and `a[i]`. A part-select `a[i:j]` has 2^(i−j+1) − 1. The list is
  the rule and not an instance of a wider "one bit wide means maximum 1", which would reach
  literals too: a one-bit literal keeps the value the first bullet gives it, so `1'b0` has
  maximum 0 and a count `{2{1'b0}} + n` is sized from max_n and not from 3 + max_n.
- `$t` and `$n` have no maximum and need none: a count may not mention either ("Counts are at
  least 1"), so the recursion that computes `Wn` never reaches one.

`Wn` is the number of bits the maximum of a pattern's `<count>` needs: ⌈log2(max + 1)⌉, and at
least 1. `UTX-HSK-003`'s `at 10 * T + 1 after accept`, with `sample T = divisor + 1` over a
16-bit `divisor`, has maximum 10 · 65536 + 1 = 655361, so `L_t` and `L_n` are 20 bits wide —
not the 50 a 32-bit unsized literal would give. Narrowing from the count expression's own
22-bit structural width loses nothing: every maximum above fits the width its expression's
shape gives it, so a structural width always covers the value range underneath it.

**Conditions are one bit.** The expression in an `invariant`, a trigger, a release, a pattern
body, an `onehot`/`mutex` entry, a `cover` or the `unit` block's `reset` must be 1 bit wide.
Compare wider expressions explicitly: `invariant state` is a compiler error and
`invariant state == 3'd2` is a property; `reset state` is a compiler error and
`reset state == 3'd0` is a reset. The `reset` is the one condition a spec writes outside any
property, and `wire emet_reset = clear;` is where it lands, so a wider one would quietly make
every firing's cancellation mean "the reset expression is nonzero".

**So are the operands of `!`, `&&`, `||` and `->`.** The same rule one level down, and it is
deliberate: `invariant state && ready` is a compiler error exactly as `invariant state` is,
rather than quietly meaning `(state != 0) && ready`, and the same goes for `!state` and for
`state -> y`. A wider expression is collapsed where a reader can see it — compare it
(`state == 3'd2`), or reduce it (`|state` for "any bit set", `&state` for "all of them"). The
bitwise `~ & | ^` are the operators that take wide operands; the logical ones do not.

**Counts are at least 1.** A count expression may mention ports, `let`s and `sample`s — all
evaluated at the firing edge, so the compiler substitutes a sample's defining expression there
— but never `$t` or `$n`. The compiler emits a range check at the firing edge for `count >= 1`,
numbered among the property's range checks at the site of the pattern's keyword ("Range checks
are numbered"), except for a periodic count, where that same check tests the period instead — a
stricter obligation, and one an author who cannot meet it avoids by not writing the count in that
form ("Counter encoding", "The period is an obligation"). Offset 0 is not a count; it is an
`invariant`.

## The six patterns

Each pattern below gives its syntax, its meaning in edges, and the shape of the Verilog the
compiler emits. Counts and offsets are in clock cycles throughout.

Three things are shared by every monitor and are written once per module:

```verilog
  reg emet_started = 1'b0;               // 0 at edge 1, 1 from edge 2 on
  always @(posedge clock) emet_started <= 1'b1;
  wire emet_reset = clear;               // the unit's `reset` expression, or 1'b0
```

and every check, whatever the pattern, is emitted as one `always` block over a *window* W (the
edges at which the check applies) and a *condition* C:

```verilog
`ifdef EMET_SIM
  reg LABEL_fail = 1'b0;                 // sticky, one per check
  always @(posedge clock)
    if (W) if ((C) !== 1'b1) begin
      $display("emet: LABEL failed at edge %0d (%0t)", emet_edge, $time);
      LABEL_fail <= 1'b1;
    end
`else
  always @(posedge clock) if (W) LABEL: assert (C);
`endif
```

The sim form tests `!== 1'b1` rather than `!C`, so a condition that is x is a failure and not
a silent pass. Only the window and the condition differ between patterns, so only those are
given below. The compiler's own checks — `__overlap`, `__range<k>` — are checks like any other
and take this same dual form; they are written as bare asserts in the monitor sketches below
only to keep them short.

### 1. invariant

```emet
invariant <cond>;
```

`<cond>` is true at every edge e ≥ 2, including edges at which the reset is true: an invariant
has no firing, so there is nothing for the reset to cancel. An invariant that is only meant to
hold out of reset says so: `invariant !clear -> ...`.

- W = `emet_started`, C = `<cond>`.

### 2. at — implication at a fixed cycle offset

```emet
at <count> after <trigger>: <cond>;
```

For every firing at edge k, with N the value of `<count>` at edge k: `<cond>` is true at edge
k+N, unless the firing is cancelled first. Nothing is claimed about edges k+1 .. k+N-1.

```verilog
  reg [Wn-1:0] L_t = 0, L_n = 0;         // $t, $n; Wn as "Expressions" sizes it
  reg          L_busy = 1'b0;
  reg [Ws-1:0] L_s_<name>;               // one per `sample`, Ws its expression's width
  wire L_live   = L_busy && !emet_reset;
  wire L_retire = L_busy && (emet_reset || L_t == L_n);
  wire L_fire   = emet_started && (<trigger>);

  always @(posedge clock) begin
    if (L_retire)     L_busy <= 1'b0;
    else if (L_busy)  L_t    <= L_t + 1'b1;
    if (L_fire) begin
      L_busy <= 1'b1;
      L_t    <= 1;
      L_n    <= (<count>);               // samples substituted by their expressions
      L_s_<name> <= (<sample expr>);
    end
    L__overlap:  assert (!(L_fire && L_busy && !L_retire));
    L__range<k>: assert (!L_fire || (<count>) >= 1);  // <k>: "Range checks are numbered"
  end
```

- W = `L_live && L_t == L_n`, C = `<cond>`.

The firing's registers are what `$t`, `$n` and the sample names mean inside `<cond>`.

### 3. within — bounded response (a deadline)

```emet
within <count> after <trigger>: <cond>;
```

For every firing at edge k, with N the value of `<count>` at edge k: `<cond>` is true at at
least one of the edges k+1 .. k+N. The firing is *discharged* at the first such edge, so a new
trigger may fire there. Cancelled by reset as usual.

Same firing block as `at`, with the discharge folded into the retirement:

```verilog
  wire L_hit    = L_live && (<cond>);
  wire L_retire = L_busy && (emet_reset || L_hit || L_t == L_n);
```

- W = `L_live && L_t == L_n`, C = `<cond>`.

The window is the same as `at`'s: at the deadline edge the response must be there. The
difference between the two patterns is the early discharge — `at` says *exactly then*,
`within` says *by then at the latest*.

### 4. hold — hold-for-n

```emet
hold <count> after <trigger>: <cond>;
```

For every firing at edge k, with N the value of `<count>` at edge k: `<cond>` is true at every
edge k+1 .. k+N, up to but not including the edge at which the firing is cancelled. `<cond>`
may use `$t` (1 .. N) to say something different at different edges of the window.

Same firing block as `at`.

- W = `L_live`, C = `<cond>`.

### 5. stable ... until

```emet
stable <expr> after <trigger> until <release>;
```

For every firing at edge k, let V be the value of `<expr>` at edge k. `<expr>` equals V at
every edge k+1 .. j, where j is the first edge after k at which `<release>` is true — the
release edge included. If `<release>` is never true the requirement runs to the end of the
trace, and a trace that ends with the firing outstanding is not a failure: `stable` is a safety
pattern, and a deadline is `within`.

A trigger during a live firing re-arms it (no `__overlap`), which is how "stays stable from
whenever it last became that, until the release" is written without looking backwards.

```verilog
  reg          L_busy = 1'b0;
  reg [Wv-1:0] L_v;
  wire L_live   = L_busy && !emet_reset;
  wire L_retire = L_busy && (emet_reset || (<release>));
  always @(posedge clock) begin
    if (L_retire) L_busy <= 1'b0;
    if (emet_started && (<trigger>)) begin
      L_busy <= 1'b1;
      L_v    <= (<expr>);                  // samples substituted by their expressions
    end
  end
```

- W = `L_live`, C = `(<expr>) == L_v`.

`<expr>` may be any width; `stable` is the one pattern whose subject is not a condition.

**The subject is the one expression a property evaluates in two scopes**, which is what its row
of the per-position range-check table ("Expressions") is reading. V is the value of `<expr>` at
the firing edge, where a `sample` the subject names has its own register written at that same
edge, so the latch computes that name from its **defining expression** — exactly as
`L_n <= (<count>)` does ("Counts are at least 1"), and for the same reason: the register still
holds the previous firing's value until this edge retires. C is read at every live edge after it,
where the same name is the register `L_s_<name>`, as it is in the `<cond>` of `at`, `within` and
`hold`. Both readings are the subject, so a `-`, `/` or `%` inside it owes one range check with
one condition per window ("A check with several windows asserts its condition at each of them").

### 6. onehot / mutex — one-hot and mutual exclusion

```emet
onehot { <cond>, <cond>, ... };
mutex  { <cond>, <cond>, ... };
```

At every edge e ≥ 2, exactly one (`onehot`) or at most one (`mutex`) of the listed conditions
is true. Two or more entries; each is one bit. Like `invariant`, these have no firing and the
reset does not cancel them.

```verilog
  wire [K-1:0] L_bits = { (<condK>), ..., (<cond1>) };
```

- `onehot`: W = `emet_started`, C = `L_bits != 0 && (L_bits & (L_bits - 1)) == 0`.
- `mutex`:  W = `emet_started`, C = `(L_bits & (L_bits - 1)) == 0`.

A one-hot over the bits of a vector is written as a list of bit-selects; emet has no vector
form.

`L_bits - 1` is the compiler's own bookkeeping, which is the wrap "Expressions" exempts: with
`L_bits` zero it is `{K{1'b1}}`, and the `(0 & {K{1'b1}}) == 0` that falls out is exactly
`mutex`'s legal "none of them" case. It owes no range check, and `{K{1'b1}}` is a
replication in the emitted Verilog, where `K` is a number the compiler already knows — not an
emet expression, which "Expressions" would reject for replicating a non-literal. The all-ones
is written with its width rather than as `~0`, because an unsized `0` is one bit here and `~0`
would then be a single `1`.

## Counter encoding

`$t` and `$n` are values in edges. The `L_t` and `L_n` registers of the sketches above are one
way to hold them; this section fixes a second way and says exactly when each is used, because
the flat pair is sometimes too wide to prove and the choice cannot be left to the implementer:
a property compiles to one monitor, the same one for everyone.

**No syntax is added and no pattern's meaning changes.** Every pattern's definition in edges is
untouched: a v0 property means what its pattern section says it means, before and after this
section, and what is fixed here is only which registers the compiler emits to count with.

There are **two exceptions, and both are additions rather than changes**. They are the part of
this section an owner signing off the v0 freeze should look at first, and they are both on this
file's Status line.

The first is a check. Writing a count in the periodic form claims that its period is at least one
edge, and the compiler checks that claim ("The period is an obligation", below). A count that
cannot make the claim is written in the non-periodic form and keeps the v0 monitor unchanged, so
**no count that was legal in v0 becomes unwritable**.

The second is a compiler error, and it is the one that costs something. `$t` and `$n` are now
confined to a pattern's condition, a `cover` and the body of a property-level `let` ("Periodic
counts", below). Two of the placements that closes — a pattern's **trigger** and a **unit-level
`let`** — v0's text permitted, since a trigger is a plain `expr` and `$t` is a legal operand, so
a property written either way was legal then and is rejected now. That is a real loss and the
claim above does not cover it: it is about counts, not about placements.

### Why there is a second encoding

With a 16-bit `divisor`, `UTX-HSK-003`'s count `10 * T + 1` reaches 655361, so `L_t` and `L_n`
are 20 bits and the check edge is a 20-bit comparison against a product of a free input. On
that monitor `abc pdr` returns neither a proof nor a counterexample; the same requirement over
a two-register pair proves unbounded in about 53 s, because no register ever holds the product.
Those are measurements, taken on this block both ways and reported in `formal/emet/README.md`
§4 and in issue #49; the pair they describe is the `(bit, sub)` counter of
`formal/uart_tx_props.v`, which proves the block today. The difference between the two runs is
the encoding alone, so the encoding is specified here rather than discovered per block.

### Periodic counts

A count is **periodic** when it is written `k * X + c`, where

- `k` is an integer literal ≥ 1,
- `c` is the integer literal `0` or `1`, and `+ c` may be omitted for `c = 0`,
- `X` is a single **`sample`** name — not a port, not a `let`, not a compound expression.

It counts `k` whole periods of `X`, then `c` further edges.

Whether `X` is in fact at least 1 at every firing edge is **not** a condition of that list. The
form is recognised syntactically, so a count whose `X` can be 0 is periodic all the same, and
being periodic is what makes the compiler check it ("The period is an obligation", below). Read
as a defining condition the requirement would be undecidable at compile time and self-defeating
besides: the obligation would attach to exactly the counts that cannot violate it, and there
would be nothing left to report.

The form is recognised **syntactically**, on the count as the spec writes it. With
`sample T = divisor + 1`, `10 * T + 1` is periodic with k = 10, X = `T`, c = 1, and `10 * T` is
periodic with c = 0. `2 * T + 3` is not periodic (c is 3), nor is `8 * (len + 1)` (X is
compound), nor is `10 * divisor` (`divisor` is a port, not a `sample`), nor is a bare name — a
count written `N` is not read as `1 * N + 0`. In the compound and port cases, naming the
expression with a `sample` makes the count periodic; naming the *whole* count with a `sample`
does the opposite, which is the escape the next subsection turns on.

**The match is on the token order `k * X [+ c]`.** `T * 10` and `1 + 10 * T` evaluate to the
same counts as `10 * T` and `10 * T + 1`, but they are not written in that order, so they are
not periodic and keep the flat counter. The compiler does not commute, reassociate or otherwise
normalise a count before matching it: the rule that makes the escape below work — match first,
substitute second — is the same rule that leaves `T * 10` flat, and a canonicaliser clever
enough to catch the one would be clever enough to undo the other. Write the multiplier first.
(`10 * T + 0` is periodic: `c` may be written out.)

**Why `X` must be a `sample`.** The pair holds one period register, latched at the firing edge,
so `i * X` inside the window is read against the period *that firing* started with. A port or a
`let` is combinational ("Units, properties, declarations": a `let` "takes the value its signals
have at the edge where it is used"), so under the flat counter `$t <= i * X` reads `X` at the
current edge, and the two monitors would disagree on any trace where `X` moves mid-firing —
exactly the traces `UTX-FRM-002` exists to keep legal. A `sample` cannot move during a firing,
which makes the rewriting below exact rather than nearly so. This is style rule 5 ("Latch with
`sample`, not with prose") turned from advice into a condition: a count of periods is a claim
about a period the firing fixed, and the way emet fixes a value at a firing edge is `sample`.

A property is compiled with the **pair encoding** when its pattern's count is periodic *and*
every occurrence of `$t` and `$n` anywhere in the property matches a row of this table, with `i`
an integer literal ≥ 0 and `X` the same `sample` name the count uses. The enumeration of
*anywhere* is exhaustive, which it can be because `$t` and `$n` are meaningful only inside a
firing's window: **they may appear only in a pattern's condition, in a `cover`, and in the body
of a property-level `let`, and nowhere else.** A `$t` in a trigger, a count, a `sample`, a
release or a unit-level `let` is a compiler error. Three of those were errors in v0 already — in
a count and in a `sample` by rule ("Counts are at least 1"; "Units, properties, declarations"),
and in a release because `stable` is the only pattern with one and has no `$t` or `$n` at all
("The execution model"). The **trigger** and the **unit-level `let`** are closed here, so the
list is closed. A `let` is substituted where it is used, so `let w = $t <= 2 * T;` is an
occurrence like any other and is matched like one.

Two positions the list does not name are settled by "The execution model" rather than here,
because `$t` and `$n` exist only in `at`, `within` and `hold`: **`stable`'s subject** is not a
condition and has no `$t` to permit or forbid, and "a pattern's condition" reaches only the
patterns that have a firing, so a `$t` in an `invariant` or in an `onehot`/`mutex` entry is no
more writable than one in a trigger. With those two read in, the three permitted positions above
are the whole of it, and every other position in a property is an error.

| written       | means                               | compiled to                 |
|---------------|-------------------------------------|-----------------------------|
| `$t <= i * X` | the firing is within period i       | `L_q < i`                   |
| `$t > i * X`  | the firing is past period i         | `L_q >= i`                  |
| `$t == $n`    | the firing is at its check edge     | `L_q == k && L_r == 0`      |
| `$t != $n`    | the firing is not at its check edge | the negation of the row above |

Row 3 is written for `c = 1`. For `c = 0` the check edge is one period earlier and lands on the
last edge of it, so the row is `L_q == k-1 && L_r == L_p`; row 4 negates whichever of the two
applies.

Every other property — a non-periodic count, or a periodic one with a `$t` the table does not
cover — counts in the flat `L_t`/`L_n` registers, advancing and retiring exactly as its pattern
section says.

**What falls back is the counter, and only the counter.** A periodic count's range check is a
period check under either encoding, because the obligation is attached to the **notation** and
not to the registers: writing `k * X + c` is what claims `X` is a period ("The period is an
obligation", below). So a periodic count with one `$t` the table does not cover counts in
`L_t`/`L_n` and still asserts `(<X>) >= 1` at its firing edge; the way back to the flat
`k * X + c >= 1` is to stop writing the count in the periodic form, which is the escape that
subsection gives, and it is the only way there. Any other reading would compile one property
text to two monitors depending on where a `$t` happened to sit, which is what this section exists
to rule out.

The table's right-hand column is a rewriting, not an approximation: under the representation
invariant below, each row is exact in both directions for every value `X` can take, so the
property's own check is the same check under either encoding. Pair and flat differ in the width
of what they count in, and in nothing a property can observe.

The table is a whitelist and the flat counter is the fallback, which is what makes this sound by
construction: a property the table does not cover is compiled the old way, never approximated.
The near misses are easy to write by accident — `$t < 5 * T` and `$t >= 5 * T` are the
strict/non-strict mirrors of rows 1 and 2 and are *not* rows, and neither is a bare `$t <= X`,
which is what anyone "simplifying" `$t <= 1 * X` writes and which would silently drop
`UTX-FRM-001` to the flat counter. The literal `i` is required, the same way a count written `N`
is not read as `1 * N + 0`. So **the compiler reports the encoding it chose for each property**.
At UTX's widths the difference between the two is a proof and a job that returns neither a proof
nor a counterexample, and a one-line report turns the second into a legible diagnostic instead of
a mystery.

Style rules 6 and 7 below already steer every author into these forms: write `10 * T`, not
`10 * divisor + 10`, and compare `$t` against a multiplied constant rather than dividing it.
A property that reads naturally in emet is a property that proves unbounded.

### The pair

For a firing of a periodic count, in place of `L_t` and `L_n`:

```verilog
  reg [Wq-1:0] L_q = 0;   // whole periods of X elapsed; Wq holds the literal k
  reg [Wx-1:0] L_r = 0;   // edges into the current period, 0 .. L_p
  reg [Wx-1:0] L_p = 0;   // X - 1 at the firing edge; Wx is the width of X
```

with the representation invariant, at every edge of the firing,

```
  $t == L_q * (L_p + 1) + L_r + 1
```

**The invariant is not emitted.** It is what justifies the table below, not a line of the
monitor: `L_q * (L_p + 1)` is the very product this section exists to keep out of the design, so
an implementer who asserts it as a sanity check puts the 20-bit multiply back and loses the
convergence the encoding is for. Check it on paper; do not check it in Verilog.

and the firing block of `at` (`within`, `hold`) with its counter half replaced by:

```verilog
    if (L_retire)    L_busy <= 1'b0;
    else if (L_busy) begin
      if (L_r == L_p) begin L_q <= L_q + 1'b1; L_r <= 0; end
      else                                     L_r <= L_r + 1'b1;
    end
    if (L_fire) begin
      L_busy <= 1'b1;
      L_q    <= 0;
      L_r    <= 0;
      L_p    <= (<X>) - 1;
      L_s_<name> <= (<sample expr>);
    end
    L__overlap: assert (!(L_fire && L_busy && !L_retire));
    L__range<k>: assert (!L_fire || (<X>) >= 1);  // <k>: "Range checks are numbered"
```

`<X>` here is the sample's **defining expression**, substituted exactly as `L_n <= (<count>)`
substitutes it in the flat block: the sample's own register is being written at this same edge,
so the period is computed from the expression and not read from the register.

`L_q` and `L_r` are 0 at the firing edge's successor, where `$t` is 1, and `L_p` is `X - 1`
throughout, so the invariant holds from the first edge of the window. The widths are what make
this worth doing: `L_q` is as wide as the literal `k` (4 bits for `k = 10`), `L_r` and `L_p` as
wide as `X` — never as wide as the product.

`Wx` is an upper bound and a compiler may use fewer bits where it can show the period fits: for
`sample T = divisor + 1` the rule gives 17 bits, while `L_p = divisor` never exceeds 65535, and
`formal/uart_tx_props.v`'s `m_sub` and `m_div` — the registers the 53 s was measured on — are
both 16 bits. Narrowing is an optimisation and changes no check; widening past `Wx` is a bug.

The firing's retirement and window are the same conditions the pattern section gives, with
`L_t == L_n` read through the table: `L_retire` for `at` is
`L_busy && (emet_reset || <$t == $n>)`, the window of `at` and `within` is
`L_live && <$t == $n>`, `hold`'s window is `L_live` unchanged, and `__fired` covers
`L_live && <$t == $n>` for `at` and `hold`.

`within` is the one worth spelling out, because its retire folds in a hit: `L_retire` for
`within` is `L_busy && (emet_reset || L_hit || <$t == $n>)`, with `L_hit` exactly as its pattern
section builds it — the deadline half is what the table rewrites, and the hit half is untouched.

### The period is an obligation

**The count's check is a period check, not a count check.** For a periodic count the compiler
emits `(<X>) >= 1` in place of the `count >= 1` that "Counts are at least 1" would otherwise give
it, which here would read `k * X + c >= 1` — the same check for `c = 0`, and a stricter one for
`c = 1`, which `k * X + c >= 1` satisfies even at `X = 0`. It is the same check in the same place:
one check, sited at the pattern's keyword and numbered there ("Range checks are numbered"), with
its condition read off the count's form. The `(<X>) - 1` of "The pair" therefore
never underflows, and it takes no `<OWNER>__range<k>` of its own: it is a subtraction the
compiler writes for its own bookkeeping, not one a spec wrote, which is the distinction
"Arithmetic does not wrap" draws. Unlike the `onehot`/`mutex` codegen it does not rely on a wrap
— this check is what rules the wrap out.

**It goes by the count's form, not by which counter the property got.** A periodic count whose
`$t` the table does not cover counts in `L_t`/`L_n` and still carries `(<X>) >= 1`: the claim is
made by writing `k * X + c`, and nothing about where a `$t` sits in the rest of the property
retracts it.

This is the one obligation the notation adds, so it is stated as one rather than slipped in as a
side effect of the encoding: **writing a count as `k * X + c` claims that `X` is a period, and a
period is at least one edge.** A trace with `X = 0` at a firing edge is a counterexample to that
claim and the monitor reports it. For `c = 0` this is the count check under another name; for
`c = 1` it is a real strengthening, because the count is then `1` even at `X = 0` and the flat
form has nothing to object to.

**What an author whose period may be zero writes instead.** Not a disfigured count — name the
whole count with a `sample`:

```emet
property SPI-CMD-001 {
  sample D = 8 * len + 1;   // the count, named; len may be 0
  at D after cmd_start: done;
}
```

`D` is a bare name and not of the form `k * X + c`, so this count is not periodic, the property
keeps the flat `L_t`/`L_n` counter, and its range check is the ordinary `8 * len + 1 >= 1`, which
`len = 0` satisfies. The property means exactly what `at` says it means, as it did in v0.

This works only because the form is matched on the count **as written, before a sample's
defining expression is substituted into it**. The substitution of "Counts are at least 1" is how
the count is *evaluated*; it is not a rewriting the match sees. A compiler that substituted
first would read `D` back as `8 * len + 1`, and one that then matched a substituted `sample`
name would undo the escape this subsection exists to provide. Match first, substitute second.

What the author gives up is the pair encoding, which is the right trade: a count that can be as
small as `c` is not `k` periods of anything, and the flat counter is only too wide when the count
is genuinely large — which is to say, when the period really is at least 1.

So the fallback is reachable by writing the count the way the requirement reads, in both
directions: name the period and get the pair, name the count and get the flat counter. That is
what keeps the whitelist above sound without leaving any legal v0 count unwritable.

## The cover directive

```emet
cover <tag>: <cond>;
```

`cover` asks for a witness, never for a guarantee: it fails nothing. Its label is
`<LABEL>_cover_<tag>`. In a triggered property a cover is evaluated at every edge at which the
firing is *outstanding* — `L_busy`, which unlike `L_live` includes the edge where a reset
cancels it — so it may use `$t`, `$n` and samples, and so "the reset arrived mid-frame" is a
scenario one can ask to see. In a cover-only or untriggered block a cover is evaluated at every
edge from edge 2 on.

"It fails nothing" is about the cover's own condition. A `-`, `/` or `%` written inside one is
not an exception: that expression is evaluated over the cover window, so its range check is live
there ("Arithmetic does not wrap"), and that check belongs to the property and not to the cover
— a divide by zero in a scenario one asked to see is still a divide by zero. It is numbered with
the property's other range checks, after those of its declarations and of its pattern statement,
where it has one ("Range checks are numbered").

- Formal: W = the property's cover window (`L_busy`, or `emet_started`), and the compiler
  emits `LABEL_cover_<tag>: cover (<cond>);`. The `cover` task of the block's SymbiYosys job
  is what proves the witness exists.
- Simulation: the same window sets a sticky `reg LABEL_cover_<tag>_hit`, which the cocotb test
  reads hierarchically to report which scenarios a run actually exercised.

**Non-vacuity is automatic.** For every property the compiler also emits `<LABEL>__fired`,
which covers the property doing real work, so a property that can never fire is caught without
anyone remembering to write a cover:

| Pattern              | `__fired` covers                          |
|----------------------|-------------------------------------------|
| `at`, `hold`         | `L_live && L_t == L_n` — a full window    |
| `within`             | `L_live && (<cond>)` — a response arrives |
| `stable`             | `L_live && (<release>)` — a release       |
| `invariant A -> B`   | `A` — the antecedent is reachable         |
| other `invariant`, `onehot`, `mutex` | nothing               |

`L_t == L_n` here is the flat counter's spelling of "the check edge". Under the pair encoding it
is row 3 of the table in "Counter encoding", which carries `__fired` across unchanged; the
guarantee this paragraph makes does not depend on which encoding a property got.

Hand-written covers are for the scenarios that matter to a reader — back-to-back frames, the
shortest bit period, a reset in the middle of one — not for repeating this.

## The compiled monitor

One unit compiles to one module, `emet_<unit>` lower-cased (`emet_utx`), in one file — one
*with* properties under it does, that is; a `unit` block with none compiles to no monitor at all,
which is case 3 of "The unit block" above. Its ports are the unit's clock and every port of the
unit, all inputs, in declaration order, plus one output:

```verilog
// Generated by the emet compiler from spec/uart_tx.md. Do not edit.
`default_nettype none
module emet_utx (
    input  wire        clock,
    input  wire        clear,
    input  wire [7:0]  data,
    input  wire        valid,
    input  wire [15:0] divisor,
    input  wire        tx,
    input  wire        ready,
    output wire        emet_fail
);
```

- The monitor never instantiates the unit. Both harnesses wire it to the same nets the unit's
  instance is on, which is what makes one monitor serve both.
- `emet_fail` is the simulation verdict: under `EMET_SIM` it is the OR of every check's own
  sticky `<LABEL>_fail` flag, so it goes high at the first failing edge and stays high, and
  cocotb can read the individual flags to name the property. Without `EMET_SIM` it is tied to
  0 — formal reports failures as assertion traces.
- `` `ifdef EMET_SIM `` selects the simulation form of every check. Undefined — the default —
  gives the immediate-assert form that SymbiYosys reads. The `EMET_SIM` build also has a
  32-bit `emet_edge` counter whose value at edge e is e, so a simulation failure reports the
  same edge number the spec talks about.
- Unit-level `let`s become `wire`s; property-level `let`s become wires prefixed with the
  property's label; every firing register is prefixed with the property's label. Every
  identifier the compiler invents begins with `emet_` or a property label, so a monitor can
  never collide with the unit it watches.

The two harnesses are the verifier's lane; what the language fixes is the contract:

- **Formal**: the `.sby` harness instantiates the unit and `emet_<unit>` on the same nets. The
  `prove` task proves the asserts; the `cover` task reaches the covers.
- **Simulation**: `tb.v` instantiates `emet_<unit>` on the same nets and the test fails if
  `emet_fail` is ever 1.

## Style — so that two readers write the same property

1. **Say it forwards.** emet has no `$past`; every temporal claim starts at a trigger and looks
   forward. "X after Y" is a trigger on Y, never a look-back from X.
2. **One observable per property.** Split `tx && ready` into `.tx` and `.ready` so a
   counterexample names which one broke.
3. **Offset 0 is an `invariant`,** never `at 0` (which fails the count's range check): a claim
   about the same edge is `invariant A -> B`.
4. **Put the reset in the trigger** of everything except a property about the reset itself, and
   prefer a unit-level `let` (`accept`) to repeating the qualification.
5. **Latch with `sample`, not with prose.** Anything the requirement says is fixed at the
   trigger edge — a bit period, a byte, a length — is a `sample`. This one is load-bearing:
   only a count over a `sample` is periodic ("Counter encoding"), and only a periodic count
   proves unbounded at a 16-bit period.
6. **Prefer comparisons to division.** `$t <= 2*T` is a comparator; `($t - 1) / T` is a
   divider, and a divider by a runtime value puts an unbounded proof out of reach. Multiply the
   constant, do not divide the counter. The divider also owes the `b >= 1` check of "Arithmetic
   does not wrap", so a divisor nothing bounds away from zero is a second way it fails; a
   comparison chain owes nothing.
7. **Name counts as the spec names them.** If the requirement says `10T`, write `10 * T`, not
   the expanded `10 * divisor + 10`.
8. **Cover the interesting trace, not the trigger.** `__fired` already covers the trigger.

## Limitations of v0

Named so that no one has to guess whether they exist:

- No `assume`, no input constraints, no environment model.
- **No way to constrain or anchor the initial state.** There is no `assume`, and a trigger can
  only select edges a trace already reaches, so "the unit starts in reset" is not sayable. A
  property set whose triggers all require some state to have been reached is vacuously
  satisfied by a design that never reaches it, and emet cannot rule that design out.

  This is a permanent division of labour and not a gap waiting for a v1 construct. The anchor is
  a constraint on the traces a harness presents, not a property of the unit within a trace, so an
  `initial <expr>;` would be the rejected `assume` under another name: under formal it would
  *constrain* the engine, under simulation it could at best *check* that the testbench complied.
  One construct, two meanings, two harnesses — exactly what "No `assume`" above is there to
  prevent. So the anchor lives in the MAS as a prose requirement instead, in the block spec whose
  checks need it, where it has an ID to cite and an **Acceptance** line a reviewer can hold a
  harness against: `README.md`, "Initial-state anchor" says which specs state one, how long it
  is, why it is never an emet block, and what does and does not catch a harness that drops it,
  and `UTX-RST-002` in `spec/uart_tx.md` is the worked example.

  A requirement in that position — one whose emet block needs the anchor — **must say in a Note**
  where its anchor comes from and that the anchor is an obligation on the harness (`README.md`,
  "Initial-state anchor", which states that rule; `UTX-HSK-004` in `spec/uart_tx.md` is the
  worked example of a property that needs one and of the Note). The harnesses that discharge it
  are the verifier's lane.
- No `$past` and no look-back operators; no `rose`/`fell`.
- One clock per unit; no clock-domain-crossing properties.
- No liveness: every pattern is a safety property, and "eventually" is `within` with a
  deadline.
- No overlapping firings for `at`, `within` and `hold` — the overlap is reported, not tracked.
- No auxiliary state machines. A requirement that needs a reference model to state its check
  is either decomposable into these six patterns (`$t` plus `sample`s reach further than they
  look — see `UTX-FRM-001`) or it keeps a prose Acceptance line and a hand-written monitor.
- `onehot`/`mutex` take a list of conditions, not a vector.
- **No runtime indexing.** Both indices of a select are literals, so "the `$t`-th bit of the
  frame" is not sayable as `F[$t]`: `UTX-FRM-001` writes a ten-way conditional chain over `$t`
  instead, and a property about a mux — `out == in[sel]` for a port `sel` — enumerates `sel`'s
  values the same way, or keeps a prose Acceptance line. What that buys is that no select can
  read past the end of its operand: a select is total, needs no range check, and reads the same
  bit in both harnesses.
- **No single pattern for "from here on until a named cause".** `hold` is bounded by a count,
  and `stable` triggered at the anchoring edge is not the substitute it looks like: V is the
  value the expression *had at the trigger edge* ("The execution model"), so
  `stable port after clear until <cause>` requires the **pre-reset** value, not the reset one.
  What the language has instead is a decomposition, in two properties: an `at` property that
  anchors the value at the edge after the cause, and a **value-triggered**
  `stable X after (X == V && !release && !clear) until release`, which re-arms at every edge
  where `X == V` and so requires V by construction (the `&& !clear` is Style rule 4, which the
  schematic carries because it is what gets copied). `UTX-RST-001` and `UTX-HSK-004` are the
  worked pair, and `UTX-HSK-004`'s second Note is the limit of what the pair claims. The
  shape is unwritable only when the anchor's trigger or the release condition is not nameable
  in the unit; a requirement in that position keeps a prose Acceptance line.
- **No x-freeness guarantee from the language.** The range checks of "Arithmetic does not
  wrap" cover `-`, `/` and `%` and nothing else; a unit output that is x before the unit drives
  it puts an x into a monitor in simulation where formal has a value, and that is not checked.
  A select cannot, both of its indices being literals below the operand's width, so the one
  hypothesis left is named where the argument uses it, under that heading.
- Properties are per-unit **and per-port**: the only signals a property can name are the unit's
  declared ports and the `let`s and `sample`s derived from them (the remaining operands,
  `$t`, `$n` and integer literals, are not signals — see "Expressions"). A signal internal to
  the unit is not nameable — the monitor is wired to the unit's ports and never instantiates
  it — and there is no way to relate two units' signals.
- **No way to state a proof depth**, and none is wanted: how deep a check is proven is a
  property of the block, not of the property language, so a bound is a **Proof bound** line in
  the block spec (`README.md`, "Proof obligations") and emet has no syntax for one. A unit
  whose properties will not converge unbounded is first a question about its counters
  ("Counter encoding" above); only when that is exhausted is it a question about depth.

## Worked examples

A worked example of every pattern this file defines lives in the block spec that uses it, and
nowhere else: a property has one normative home, and a copy of it here would be a second one to
drift from.

`spec/uart_tx.md` is the worked example for `invariant`, `at`, `hold` and `stable`, and for
`sample`, `$t`, `$n` and `cover`: its unit block sits under the interface table, seven of its
nine `UTX-*` requirements carry the properties between them, and the other two are the worked
examples of a requirement that keeps a prose Acceptance line — `UTX-FRM-002`, a prohibition on
what a harness may assume, and `UTX-RST-002`, the initial-state anchor. Read it alongside this
file.

`within` and `onehot`/`mutex` have no use in a block as small as the UART. The first block spec
that will carry one is the host SPI link, and they read like this. **Both IDs below are
invented** and neither names a requirement: `SPI-*` because that block is not specified yet, and
`SEQ-STE-001` because `spec/seq.md` — the sequencer, which *is* specified — carries no emet block
and no `unit` block at all (`README.md`, "Why `seq.md` is prose"), so it has no `STE` area and
`st_fetch`, `st_wait` and `st_exec` are not signals any property there could name. The second
example is kept because it is the clearest reading of `onehot` there is, and it stays an
illustration under this file's house rule that where it and a block spec disagree the block spec
wins:

```emet
// "The chip answers a read within 8 cycles of the command byte" — a deadline.
property SPI-RSP-001 { within 8 after cmd_done: resp_valid; }

// "The sequencer is in exactly one of fetch, wait, execute" — an encoding invariant.
property SEQ-STE-001 { onehot { st_fetch, st_wait, st_exec }; }
```
