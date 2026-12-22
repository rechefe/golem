"""Compiler self-tests.

Each test builds a small repo_root fixture of its own and drives the compiler
the way `compile.py` drives it, so none of them depends on the state of the
real `spec/` tree -- except through `fixtures/uart_tx_emet.md`, a pinned copy
of the emet blocks `spec/uart_tx.md` carries (#21), kept as a regression target
for the worked example `spec/emet.md` is written against.
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emet import output
from emet.driver import compile_spec
from emet.errors import EmetError

REPO_ROOT = Path(__file__).resolve().parents[3]
UTX_MD = (REPO_ROOT / "formal" / "emet" / "test" / "fixtures" / "uart_tx_emet.md").read_text()


def make_repo(tmp_path, uart_tx_md, extra_files=None):
    spec = tmp_path / "spec"
    spec.mkdir(exist_ok=True)   # a test may build two fixtures in one tmp_path
    (spec / "README.md").write_text(
        "# fixture\n\n## Files\n\n"
        "| File          | Block                |\n"
        "|---------------|-----------------------|\n"
        "| `uart_tx.md`  | UART transmitter      |\n"
    )
    (spec / "uart_tx.md").write_text(uart_tx_md)
    for name, text in (extra_files or {}).items():
        (spec / name).write_text(text)
    return tmp_path


def compile_one(tmp_path, uart_tx_md):
    repo = make_repo(tmp_path, uart_tx_md)
    results = compile_spec(repo)
    assert len(results) == 1
    return results[0]


# ---- the real UART block, from spec PR #21 (spec/emet.md's worked examples) ----

def test_compiles_every_uart_requirement(tmp_path):
    r = compile_one(tmp_path, UTX_MD)
    assert r.compiled.req_ids == [
        "UTX-FRM-001", "UTX-HSK-001", "UTX-HSK-002", "UTX-HSK-003",
        "UTX-HSK-004", "UTX-IDL-001", "UTX-RST-001",
    ]
    assert r.compiled.properties["UTX-RST-001"] == ["UTX_RST_001_tx", "UTX_RST_001_ready"]


def test_counter_widths_match_worked_example(tmp_path):
    """spec/emet.md, "Counter encoding": `10 * T + 1` is periodic in the
    sample `T` and every `$t`/`$n` in UTX-HSK-003 matches the table (its
    cover's `$t == $n`), so it compiles to the pair -- `L_q` as wide as the
    literal `k = 10` (4 bits), `L_r`/`L_p` as wide as `T` (17 bits, T =
    divisor + 1) -- never the 20-bit `L_t`/`L_n` the flat counter needed for
    a maximum of 655361."""
    r = compile_one(tmp_path, UTX_MD)
    v = r.compiled.verilog
    assert "reg [16:0] UTX_HSK_002_s_T;" in v   # T = divisor + 1
    assert "reg [3:0] UTX_HSK_003_q = 0;" in v  # Wq = bits_for(10)
    assert "reg [16:0] UTX_HSK_003_r = 0;" in v  # Wx = T's own width
    assert "reg [16:0] UTX_HSK_003_p = 0;" in v
    assert "UTX_HSK_003_t" not in v
    assert "UTX_HSK_003_n" not in v
    assert "UTX_HSK_003_count" not in v


def test_the_encoding_is_reported_for_every_counted_property(tmp_path):
    """emet.md, "Counter encoding": "the compiler reports the encoding it
    chose for each property". UTX-HSK-002/003 and UTX-FRM-001 are all periodic
    in `T` (`README.md`, "Note" under UTX-HSK-003) and every `$t`/`$n`
    occurrence in each matches the table, so all three report `pair` -- the fix
    for README.md §4's non-convergent flat `UTX-HSK-003` counter (10*T+1, 20
    bits, neither proof nor counterexample under `abc pdr` within 5 minutes).
    `UTX-RST-001.tx`/`.ready` count a literal `1`, which is not `k * X + c`,
    and report `flat`: an author reads the chosen encoding for every counted
    property, not only for the ones that happened to match."""
    r = compile_one(tmp_path, UTX_MD)
    assert r.compiled.encodings == {
        "UTX_HSK_002": "pair", "UTX_HSK_003": "pair", "UTX_FRM_001": "pair",
        "UTX_RST_001_tx": "flat", "UTX_RST_001_ready": "flat",
    }


def test_a_periodic_property_emits_nothing_wider_than_its_sample(tmp_path):
    """The regression this encoding exists to keep shut: *nothing* a periodic
    property declares may be as wide as `k * X` (`UTX-HSK-003`'s count reaches
    655361, 20 bits) -- not just the pair's own `L_q` (as wide as the literal
    `k`) and `L_r`/`L_p` (as wide as `X` itself), but every `reg` and `wire`
    the property owns, since a reintroduced `wire [19:0] UTX_HSK_003_count`
    beside a correct pair is the same 20-bit counter back again."""
    import re
    r = compile_one(tmp_path, UTX_MD)
    v = r.compiled.verilog
    # `X`'s own width, read off its declaration rather than written out a
    # second time -- `test_counter_widths_match_worked_example` pins the same
    # fact as a literal, and two copies of a width drift apart.
    t_decl = re.search(r"reg \[(\d+):0\] UTX_HSK_002_s_T;", v)
    assert t_decl, "T's own register declaration"
    t_width = int(t_decl.group(1)) + 1

    periodic = {"UTX_HSK_002", "UTX_HSK_003", "UTX_FRM_001"}
    decl_re = re.compile(r"^\s*(?:reg|wire)\s+(?:\[(\d+):0\]\s+)?(UTX_\w+)", re.M)
    paired = set()
    for m in decl_re.finditer(v):
        owner = next((p for p in periodic if m.group(2).startswith(p + "_")), None)
        if owner is None:
            continue
        width = int(m.group(1)) + 1 if m.group(1) else 1
        assert width <= t_width, m.group(0).strip()
        if m.group(2).endswith(("_q", "_r", "_p")):
            paired.add(owner)
    # ... and all three really took the pair, so the bound above is not
    # vacuously true of a property that quietly dropped its counter.
    assert paired == periodic


def test_sample_used_live_in_the_pairs_period_latch_not_via_stale_register(tmp_path):
    """The pair's `L_p <= (<X>) - 1` substitutes `T`'s own live defining
    expression at the firing edge (the same rule the flat count's own
    substitution follows), not `T`'s register, which still holds the
    previous firing's value until this edge retires."""
    r = compile_one(tmp_path, UTX_MD)
    v = r.compiled.verilog
    latch = "UTX_HSK_002_p    <= ((({1'b0, divisor}) + (1'd1))) - 1'b1;"
    assert latch in v
    assert "UTX_HSK_002_s_T" not in latch


def test_generated_verilog_is_syntactically_valid_under_both_ifdef_branches(tmp_path):
    r = compile_one(tmp_path, UTX_MD)
    src = tmp_path / "emet_utx.v"
    src.write_text(r.compiled.verilog)
    subprocess.run(["iverilog", "-g2005-sv", "-tnull", "-DEMET_SIM", str(src)], check=True)
    # The non-EMET_SIM branch uses labelled immediate assert/cover statements,
    # a SystemVerilog-ism that SymbiYosys's `read -formal` accepts but plain
    # iverilog -g2005 does not; -g2005-sv covers both branches here.
    subprocess.run(["iverilog", "-g2005-sv", "-tnull", str(src)], check=True)


# ---- chip-level sim wiring (tb_emet.vh, issue #110) ----

def test_tb_include_gates_chip_level_ports_on_resets_two_edge_anchor(tmp_path):
    """UTX-RST-002's carve-out: a chip-level harness reaches `clear` only through
    `top.ml`'s `rst_n` synchroniser (TOP-RST-001/TOP-SYN-002), which carries no
    initial value (TOP-RST-006) and so reads X for its first two edges. Unlike
    `formal_harness`, sim cannot `assume` clear's value -- it can only wait for the
    first edge at which it has read a defined 1 for two consecutive edges, and hold
    every other port the monitor sees at a quiescent 0 until then, so an X on
    `clear` can never reach a check (every `_fail` reg is sticky)."""
    r = compile_one(tmp_path, UTX_MD)
    vh = output.tb_include([r])
    assert "emet_utx_chip_reset_prev" in vh
    assert "emet_utx_chip_anchor_seen" in vh
    assert "wire emet_utx_chip_started = emet_utx_chip_anchor_seen || " in vh
    # `===` rather than `==`, so an X on clear never reads as a false "1".
    assert "user_project.golem_uart_tx.clear) === 1'b1" in vh
    # Every port but the clock is muxed to 0 until the anchor, including clear
    # itself (the monitor's own `emet_reset`, which must not see X either).
    assert "wire emet_utx_chip_in_clear = emet_utx_chip_started ? (user_project.golem_uart_tx.clear) : (1'b0);" in vh
    assert "wire [7:0] emet_utx_chip_in_data = emet_utx_chip_started ? (user_project.golem_uart_tx.data) : ({8{1'b0}});" in vh
    assert ".clock(user_project.golem_uart_tx.clock)" in vh
    assert ".clear(emet_utx_chip_in_clear)" in vh
    assert ".data(emet_utx_chip_in_data)" in vh


def test_tb_include_emits_emet_any_started_so_a_dead_anchor_is_asserted(tmp_path):
    """PR #115 review, B1: `_chip_started` is an assume with no cover -- if a unit's
    anchor never rises, every port its monitor sees stays forced to 0 the whole run
    and that unit's `_fail` passes vacuously, with nothing checking for it.
    `emet_any_started` gives `assert_emet_ok` (test/test.py) something to assert
    alongside `emet_any_fail`, so a dead anchor fails the run instead of passing it."""
    r = compile_one(tmp_path, UTX_MD)
    vh = output.tb_include([r])
    assert "wire emet_any_started = emet_utx_chip_started;" in vh
    # Comes after emet_any_fail, same as the ordering of the two asserts in
    # assert_emet_ok.
    assert vh.index("wire emet_any_fail") < vh.index("wire emet_any_started")


def test_tb_include_output_is_syntactically_valid_against_a_hierarchy(tmp_path):
    """Builds the same `user_project.golem_uart_tx` hierarchy `test/tb.v` relies on
    (output.py design decision 1) and checks the generated include compiles against
    it -- the shape `make sim` actually exercises, not just the monitor in isolation."""
    r = compile_one(tmp_path, UTX_MD)
    (tmp_path / "emet_utx.v").write_text(r.compiled.verilog)
    (tmp_path / "tb_emet_check.v").write_text(
        "module golem_uart_tx (\n"
        "    input wire clock, input wire clear, input wire [7:0] data,\n"
        "    input wire valid, input wire [15:0] divisor,\n"
        "    output wire tx, output wire ready\n"
        ");\n"
        "  assign tx = 1'b1;\n"
        "  assign ready = 1'b1;\n"
        "endmodule\n"
        "module user_project;\n"
        "  reg clock = 1'b0, clear = 1'b0, valid = 1'b0;\n"
        "  reg [7:0] data = 8'd0;\n"
        "  reg [15:0] divisor = 16'd0;\n"
        "  wire tx, ready;\n"
        "  golem_uart_tx golem_uart_tx (\n"
        "      .clock(clock), .clear(clear), .data(data), .valid(valid),\n"
        "      .divisor(divisor), .tx(tx), .ready(ready)\n"
        "  );\n"
        "endmodule\n"
        "module tb_emet_check;\n"
        "  user_project user_project ();\n"
        + output.tb_include([r])
        + "endmodule\n"
    )
    subprocess.run(
        ["iverilog", "-g2012", "-tnull", "-DEMET_SIM", str(tmp_path / "tb_emet_check.v"), str(tmp_path / "emet_utx.v")],
        check=True,
    )


# ---- section / traceability ----

def test_property_id_must_match_its_section(tmp_path):
    bad = UTX_MD.replace("### UTX-IDL-001", "### UTX-IDL-002")
    with pytest.raises(EmetError, match="UTX-IDL-002"):
        compile_one(tmp_path, bad)


def test_unit_block_must_be_in_interface_section(tmp_path):
    bad = UTX_MD.replace("## Interface", "## Not Interface")
    with pytest.raises(EmetError, match="Interface"):
        compile_one(tmp_path, bad)


def test_port_width_mismatch_with_table_is_caught(tmp_path):
    bad = UTX_MD.replace("in  divisor 16;", "in  divisor 15;")
    with pytest.raises(EmetError, match="divisor.*bits"):
        compile_one(tmp_path, bad)


def test_two_unit_blocks_in_one_file_is_an_error(tmp_path):
    bad = UTX_MD + "\n\n## Interface\n\n```emet\nunit UTX golem_uart_tx { clock clock; in x 1; }\n```\n"
    with pytest.raises(EmetError, match="more than one"):
        compile_one(tmp_path, bad)


def test_traceability_skips_a_withdrawn_requirement(tmp_path):
    """NB3's fix walks every `###` heading, which would give a withdrawn
    requirement a row character-for-character identical to a live unchecked
    one -- the mirror of the absence NB3 fixed (issue #88 round 6, reviewer
    N2). `spec/top.md`'s `## Withdrawn requirements` section is the live case."""
    md = UTX_MD + (
        "\n## Withdrawn requirements\n\n"
        "### UTX-ZZZ-009 — Something — **Withdrawn 2026-12-13**\n\n"
        "Not a live requirement.\n"
    )
    table = output.traceability_md(compile_spec(make_repo(tmp_path, md)))
    assert "UTX-ZZZ-009" not in table
    assert "UTX-FRM-002" in table   # a live property-less one still gets its row


def test_a_unit_block_with_no_properties_compiles_to_no_monitor(tmp_path):
    """spec/emet.md, "The unit block", case 3: "One `unit` block and no
    properties under it: legal, and compiles to no monitor too -- there is
    nothing to check." Also under "The compiled monitor": "a `unit` block with
    none compiles to no monitor at all." The state a block spec is in between
    declaring its interface and converting its first requirement, so emitting
    an empty monitor would wire `tb_emet.vh` to a module `src/golem.v` need
    not contain yet (issue #88 round 5, reviewer B1)."""
    interface_only = UTX_MD[: UTX_MD.index("### UTX-")]
    assert "unit UTX" in interface_only and "property UTX-" not in interface_only
    r = compile_one(tmp_path, interface_only)
    assert r.unit is not None          # the unit block is still parsed and checked
    assert r.compiled is None          # but nothing is generated from it


def test_traceability_rows_a_requirement_with_no_properties(tmp_path):
    """PLAN.md's "Traceability matrix" wants requirement -> properties ->
    mutation-kill for every requirement, and `traceability.md`'s own preamble
    promises no row claims a status it does not have -- so a requirement with
    no emet property needs a `(none)` row, not absence, which would read the
    same as a measured-and-fine one (issue #88 round 5, reviewer NB3)."""
    results = compile_spec(make_repo(tmp_path, UTX_MD))
    table = output.traceability_md(results)
    assert "| UTX-RST-002 | UTX | (none — prose Acceptance) | n/a |" in table
    assert "| UTX-FRM-002 | UTX | (none — prose Acceptance) | n/a |" in table
    assert "| UTX-IDL-001 | UTX | `UTX_IDL_001` | not measured (#51) |" in table
    # Source order, not the compiler's own sorted req_ids: RST-002 sits between
    # the two requirements it is written between.
    assert table.index("UTX-RST-001") < table.index("UTX-RST-002") < table.index("UTX-IDL-001")


def test_a_unit_block_with_no_properties_generates_no_files(tmp_path):
    """The whole point of case 3: no `.v`, no `_formal.v`, no `.sby`, no
    `sim_sources.mk` entry and -- the one with teeth -- no `tb_emet.vh`
    instantiation reaching into a module that may not exist yet."""
    interface_only = UTX_MD[: UTX_MD.index("### UTX-")]
    results = compile_spec(make_repo(tmp_path, interface_only))
    assert output.sim_sources_mk(results) == "EMET_GENERATED_SOURCES = \n"
    assert "golem_uart_tx" not in output.tb_include(results)
    assert "emet_utx" not in output.tb_include(results)


# ---- expression semantics ----

MINI_UNIT = """\
## Interface

```emet
unit ABC dut {
  clock clock;
  reset clear;
  in  clear 1;
  in  a     4;
  in  b     4;
  out y     1;
}
```

### ABC-XXX-001 — placeholder

```emet
%s
```
"""


def compile_prop(tmp_path, body):
    md = MINI_UNIT % body
    return compile_one(tmp_path, md)


def test_invariant_rejects_non_bit_condition(tmp_path):
    with pytest.raises(EmetError, match="1 bit"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant a; }")


def test_at_zero_is_rejected_use_invariant_instead(tmp_path):
    # offset 0 is a `__range` failure at runtime, not a parse error, but the
    # grammar itself still requires a full expression after `at`; check the
    # __range check text is emitted so a proof would catch the 0-offset case.
    r = compile_prop(tmp_path, "property ABC-XXX-001 { at 1 after clear: y; }")
    assert "ABC_XXX_001__range" in r.compiled.verilog


def test_onehot_needs_at_least_two_entries(tmp_path):
    with pytest.raises(EmetError, match="two or more"):
        compile_prop(tmp_path, "property ABC-XXX-001 { onehot { y }; }")


def test_bit_select_out_of_range_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="out of range"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant a[4] == 1'd0; }")


def test_undefined_identifier_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="undefined"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant nope; }")


def test_dollar_t_outside_a_counted_pattern_is_rejected(tmp_path):
    with pytest.raises(EmetError, match=r"\$t"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant $t == 4'd0; }")


def test_sample_without_trigger_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="sample"):
        compile_prop(tmp_path, "property ABC-XXX-001 { sample s = a; invariant y; }")


# ---- where `$t` and `$n` may appear (spec/emet.md, "Limitations of v0") ----
#
# "they may appear only in a pattern's condition, in a `cover`, and in the body
# of a property-level `let`, and nowhere else. A `$t` in a trigger, a count, a
# `sample`, a release or a unit-level `let` is a compiler error." The suite had
# one test for the list; these cover the rest (issue #88 round 6, reviewer B1).

def test_dollar_t_in_a_pattern_condition_is_legal(tmp_path):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold 4'd3 after clear: $t <= $n; }")
    assert "ABC_XXX_001_t" in r.compiled.verilog


def test_dollar_t_in_a_cover_is_legal(tmp_path):
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { hold 4'd3 after clear: y; cover mid: $t == 4'd2; }",
    )
    assert "ABC_XXX_001_cover_mid" in r.compiled.verilog


def test_dollar_t_in_a_trigger_is_rejected(tmp_path):
    """Closed by "Counter encoding" (emet.md Status: "$t or $n in a pattern's
    trigger or in a unit-level `let` is rejected")."""
    with pytest.raises(EmetError, match=r"\$t"):
        compile_prop(tmp_path, "property ABC-XXX-001 { hold 4'd3 after $t == 4'd0: y; }")


def test_dollar_t_in_a_count_is_rejected(tmp_path):
    with pytest.raises(EmetError, match=r"\$t"):
        compile_prop(tmp_path, "property ABC-XXX-001 { hold $t after clear: y; }")


def test_dollar_t_in_a_sample_is_rejected(tmp_path):
    with pytest.raises(EmetError, match=r"\$t"):
        compile_prop(
            tmp_path, "property ABC-XXX-001 { sample s = $t; hold 4'd3 after clear: y; }")


def test_dollar_t_in_a_stable_release_is_rejected(tmp_path):
    """`stable` is the only pattern with a release and has no `$t`/`$n` at all."""
    with pytest.raises(EmetError, match=r"\$t"):
        compile_prop(tmp_path, "property ABC-XXX-001 { stable a after clear until $t == 4'd1; }")


def test_dollar_t_in_a_unit_level_let_is_rejected(tmp_path):
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  reset clear;\n  in clear 1;\n  in a 4;\n"
        "  out y 1;\n  let w = $t;\n}",
        "property ABC-XXX-001 { hold 4'd3 after clear: y; }",
    )
    with pytest.raises(EmetError, match=r"\$t"):
        compile_one(tmp_path, md)


def test_dollar_t_in_a_property_level_let_is_rejected_as_unsupported(tmp_path):
    """The one *permitted* placement the compiler does not implement. `emet.md`
    prints `let w = $t <= 2 * T;` as an example of it, so the diagnostic must
    not claim `$t` is unavailable here -- it says the `let` is what is
    unsupported, and names README.md §6 (issue #88 round 6, reviewer B1)."""
    with pytest.raises(EmetError, match=r"'w' names \$t or \$n.*permits here.*§6"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { let w = $t <= 4'd2; hold 4'd3 after clear: w; }",
        )


def test_dollar_t_in_a_property_level_let_without_a_count_still_says_unavailable(tmp_path):
    """Outside a counted pattern there is no `$t` to have, so the old message
    is the right one -- the new diagnostic must not swallow that case."""
    with pytest.raises(EmetError, match=r"\$t is not available"):
        compile_prop(tmp_path, "property ABC-XXX-001 { let w = $t; invariant w; }")


def test_subtraction_emits_a_range_check(tmp_path):
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { hold 4 after clear: (a - b) >= 4'd0; }",
    )
    assert "__range" in r.compiled.verilog
    assert "(a) >= (b)" in r.compiled.verilog


def test_replication_and_concat_widths(tmp_path):
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { invariant {4{a[0]}} == {a[0], a[0], a[0], a[0]}; }",
    )
    assert r.compiled  # compiles without a width mismatch


def test_bit_select_needs_a_name_on_its_left(tmp_path):
    # Verilog-2005 has no select on an expression, so emitting one would make
    # iverilog report the mistake instead of the compiler.
    with pytest.raises(EmetError, match="bit-select"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant (a + b)[0] == 1'd0; }")


def test_wn_comes_from_the_counts_maximum(tmp_path):
    """`Wn` is "the number of bits the maximum of a pattern's `<count>` needs".
    max(3 * a) = 3 * 15 = 45 -> 6 bits. A naive "unsized literal is 32 bits"
    rule would force this to 32+4=36 bits instead."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold 3 * a after clear: y; }")
    assert "reg [5:0] ABC_XXX_001_t = 0, ABC_XXX_001_n = 0;" in r.compiled.verilog


def test_wn_is_the_maximums_width_not_the_counts_own(tmp_path):
    """The one place width and maximum are allowed to disagree ("Maxima are
    computed the same way"): `10 * a + 1` is a 9-bit expression by shape with
    a maximum of 151, so the count wire is 9 bits and `L_t`/`L_n` are 8, the
    narrowing written as a part-select on the named count wire rather than a
    truncating assignment. `3 * a` above does not exercise this arm -- its
    shape and its maximum are both 6 bits -- and `10 * T + 1`, the spec's own
    worked example of the disagreement, is periodic now and so has no flat
    counter to narrow (`test_counter_widths_match_worked_example`); a port,
    which is never an `X`, keeps the flat path open to test."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold 10 * a + 1 after clear: y; }")
    v = r.compiled.verilog
    assert "wire [8:0] ABC_XXX_001_count = " in v
    assert "reg [7:0] ABC_XXX_001_t = 0, ABC_XXX_001_n = 0;" in v
    assert "ABC_XXX_001_n <= ABC_XXX_001_count[7:0];" in v


# ---- periodic counts and the pair encoding (emet.md, "Counter encoding", issue #55) ----

def test_periodic_count_with_c0_uses_the_pair_encoding(tmp_path):
    """`3 * s` is periodic (k=3, c=0, X=s); the cover's `$t == $n` is the
    only `$t`/`$n` occurrence, and it matches the table -- row 3, c = 0:
    `L_q == k-1 && L_r == L_p`."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a + b; hold 3 * s after clear: y; "
        "cover c: $t == $n; }",
    )
    v = r.compiled.verilog
    assert r.compiled.encodings["ABC_XXX_001"] == "pair"
    assert "reg [1:0] ABC_XXX_001_q = 0;" in v    # Wq = bits_for(3)
    assert "reg [4:0] ABC_XXX_001_r = 0;" in v    # Wx = s's own width (a + b)
    assert "ABC_XXX_001_t" not in v
    assert "ABC_XXX_001_count" not in v
    assert "(ABC_XXX_001_q == 2) && (ABC_XXX_001_r == ABC_XXX_001_p)" in v


def test_periodic_count_with_c1_uses_the_pair_encoding(tmp_path):
    """`3 * s + 1` is periodic with c = 1; row 3 for c = 1 is
    `L_q == k && L_r == 0`."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a + b; at 3 * s + 1 after clear: y; }",
    )
    v = r.compiled.verilog
    assert r.compiled.encodings["ABC_XXX_001"] == "pair"
    assert "(ABC_XXX_001_q == 3) && (ABC_XXX_001_r == 0)" in v


def test_periodic_counts_le_and_gt_table_rows(tmp_path):
    """The other two rows: `$t <= i * X` -> `L_q < i`, `$t > i * X` ->
    `L_q >= i`."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a + b; "
        "hold 4 * s after clear: (y && $t <= 2 * s) || (!y && $t > 2 * s); }",
    )
    v = r.compiled.verilog
    assert r.compiled.encodings["ABC_XXX_001"] == "pair"
    assert "(ABC_XXX_001_q < 2)" in v
    assert "(ABC_XXX_001_q >= 2)" in v


def test_an_unrecognised_dollar_form_keeps_the_flat_counter(tmp_path):
    """"The table is a whitelist ... never approximated": `$t < 2 * s` is the
    strict mirror of row 1 and is not itself a row, so the whole property
    falls back to the flat counter -- but the period obligation still
    strengthens its range check to `(<X>) >= 1`, in place of the ordinary
    count check ("The period is an obligation": "it goes by the count's
    form, not by which counter the property got")."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a + b; hold 4 * s after clear: $t < 2 * s; }",
    )
    v = r.compiled.verilog
    assert r.compiled.encodings["ABC_XXX_001"] == "flat"
    assert "ABC_XXX_001_t = 0, ABC_XXX_001_n = 0" in v
    assert "!ABC_XXX_001_fire || (((({1'b0, a}) + (b))) >= 1)" in v
    assert "!ABC_XXX_001_fire || ((ABC_XXX_001_count) >= 1)" not in v


def test_an_unrecognised_dollar_form_in_a_cover_also_falls_back(tmp_path):
    """"every occurrence ... anywhere in the property" includes covers: one
    unmatched `$t` in a cover falls the whole property back to flat, even
    though the pattern's own condition has none to object to."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a + b; hold 4 * s after clear: y; "
        "cover c: $t >= 2 * s; }",
    )
    assert r.compiled.encodings["ABC_XXX_001"] == "flat"


def test_wrong_token_order_is_not_periodic(tmp_path):
    """"The match is on the token order": `s * 4` is not `4 * s`, so this
    count keeps the flat counter even though it is the same value -- the
    compiler does not commute a count before matching it."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { sample s = a + b; hold s * 4 after clear: y; }")
    assert r.compiled.encodings["ABC_XXX_001"] == "flat"
    assert "ABC_XXX_001_t = 0, ABC_XXX_001_n = 0" in r.compiled.verilog


def test_sample_used_live_in_a_flat_count_not_via_stale_register(tmp_path):
    """The flat path's own live substitution, on the same non-periodic count
    as the test above: a `<count>` is evaluated at the firing edge, the same
    edge the sample latches, so it must inline the sample's defining
    expression and not read `L_s_s`, which still holds the previous firing's
    value at that edge ("Counts are at least 1"). The pair path's counterpart
    is `test_sample_used_live_in_the_pairs_period_latch_not_via_stale_register`;
    this arm stays reachable for every count the table does not cover."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { sample s = a + b; hold s * 4 after clear: y; }")
    v = r.compiled.verilog
    count = "wire [7:0] ABC_XXX_001_count = (({{3{1'b0}}, (({1'b0, a}) + (b))}) * (3'd4));"
    assert count in v
    assert "ABC_XXX_001_s_s" not in count
    assert "reg [4:0] ABC_XXX_001_s_s;" in v     # the register exists, unread by the count


def test_a_port_multiplied_is_not_periodic(tmp_path):
    """`X` must be a `sample`, "not a port, not a `let`" -- `3 * a` with `a`
    a port keeps the flat counter and the ordinary count check, unstrengthened
    (this is `test_wn_comes_from_the_counts_maximum`'s own count, which must
    stay flat for that test to mean what it says)."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold 3 * a after clear: y; }")
    assert r.compiled.encodings["ABC_XXX_001"] == "flat"
    assert "!ABC_XXX_001_fire || ((ABC_XXX_001_count) >= 1)" in r.compiled.verilog


def test_naming_the_whole_count_is_the_escape_from_periodic(tmp_path):
    """emet.md's own escape: naming the *whole* count with a sample (instead
    of naming just `X`) is a bare name, not `k * X + c`, so the count stays
    flat and its range check is the ordinary `count >= 1` -- which a period
    that may be 0 can still satisfy once `c >= 1`."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample D = 8 * a + 1; hold D after clear: y; }",
    )
    v = r.compiled.verilog
    assert r.compiled.encodings["ABC_XXX_001"] == "flat"
    assert "!ABC_XXX_001_fire || ((ABC_XXX_001_count) >= 1)" in v


def test_pair_encoded_monitor_is_syntactically_valid(tmp_path):
    """The generated text for the pair path, under both `` `ifdef`` branches
    -- same shape as `test_generated_verilog_is_syntactically_valid_under_both_ifdef_branches`,
    exercised here against a periodic property instead of UTX's own."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a + b; hold 3 * s + 1 after clear: "
        "$t <= 2 * s ? y : !y; cover c: $t == $n; }",
    )
    src = tmp_path / "emet_abc_pair.v"
    src.write_text(r.compiled.verilog)
    subprocess.run(["iverilog", "-g2005-sv", "-tnull", "-DEMET_SIM", str(src)], check=True)
    subprocess.run(["iverilog", "-g2005-sv", "-tnull", str(src)], check=True)


# ---- arithmetic really does not wrap (run under iverilog, not just read) ----

TB = """\
`timescale 1ns/1ps
module tb;
  reg clock = 1'b0;
  reg clear = 1'b1;
  reg [3:0] a = 4'd0, b = 4'd0;
  reg y = 1'b1;
  wire emet_fail;
  emet_abc mon (.clock(clock), .clear(clear), .a(a), .b(b), .y(y), .emet_fail(emet_fail));
  always #5 clock = ~clock;
  initial begin
    @(negedge clock);
    clear = 1'b0;
    a = %(a)s; b = %(b)s;
    repeat (8) @(negedge clock);
    if (emet_fail === 1'b0) $display("EMET_OK"); else $display("EMET_FAILED");
    $finish;
  end
endmodule
"""


def run_monitor(tmp_path, body, a, b):
    """Compile a one-property monitor and *run* it with `a`/`b` driven, so a
    property that is true of emet's arithmetic cannot pass by reading the
    generated text alone (spec/emet.md, "Arithmetic does not wrap")."""
    r = compile_prop(tmp_path, body)
    (tmp_path / "emet_abc.v").write_text(r.compiled.verilog)
    (tmp_path / "tb.v").write_text(TB % {"a": a, "b": b})
    vvp = tmp_path / "tb.vvp"
    subprocess.run(
        ["iverilog", "-g2005-sv", "-DEMET_SIM", "-o", str(vvp),
         str(tmp_path / "tb.v"), str(tmp_path / "emet_abc.v")],
        check=True,
    )
    out = subprocess.run(["vvp", str(vvp)], check=True, capture_output=True, text=True).stdout
    assert "EMET_OK" in out or "EMET_FAILED" in out, out
    return "EMET_OK" in out


def test_multiply_under_a_comparison_does_not_truncate(tmp_path):
    """`a * b > 4'd10` with a = b = 5 is 25 > 10, true. Verilog would evaluate
    the multiply at max(L(a*b), L(4'd10)) = 4 bits and see 25 % 16 = 9, i.e.
    report a violation emet's own arithmetic does not have."""
    assert run_monitor(tmp_path, "property ABC-XXX-001 { invariant a * b > 4'd10; }",
                       "4'd5", "4'd5")


def test_addition_under_a_comparison_does_not_truncate(tmp_path):
    """Same hole one operator down: 9 + 9 = 18 > 10, which 4-bit arithmetic
    turns into 2 > 10."""
    assert run_monitor(tmp_path, "property ABC-XXX-001 { invariant a + b > 4'd10; }",
                       "4'd9", "4'd9")


def test_a_genuinely_false_property_still_fails(tmp_path):
    """The counterweight: widening must not make every comparison true.
    2 * 3 = 6 is not > 10."""
    assert not run_monitor(tmp_path, "property ABC-XXX-001 { invariant a * b > 4'd10; }",
                           "4'd2", "4'd3")


def test_bitwise_not_keeps_its_own_width(tmp_path):
    """`~a` is 4 bits wide, so `(~a) == 8'd10` compares 8'h0a against the
    zero-extended complement. Left context-determined, Verilog would invert the
    padding too and compare 8'hfa."""
    assert run_monitor(tmp_path, "property ABC-XXX-001 { invariant (~a) == 8'd10; }",
                       "4'd5", "4'd0")


# ---- cover / __fired non-vacuity ----

def test_invariant_implication_gets_a_fired_cover(tmp_path):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant a == 4'd0 -> y; }")
    assert "ABC_XXX_001__fired" in r.compiled.verilog


def test_plain_invariant_gets_no_fired_cover(tmp_path):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant y || !y; }")
    assert "ABC_XXX_001__fired" not in r.compiled.verilog


# ---- duplicate names, labels and tags (PR #30 review round 2, non-blocking 3) ----
# Each diagnostic already existed; none of them had a test, which is exactly the
# gap the reviewer named.

def unit_md(unit_block, prop_body="property ABC-XXX-001 { invariant y; }"):
    return f"""\
## Interface

```emet
{unit_block}
```

### ABC-XXX-001 — placeholder

```emet
{prop_body}
```
"""


def test_duplicate_port_name_in_unit_block_is_rejected(tmp_path):
    md = unit_md("unit ABC dut {\n  clock clock;\n  in  a 4;\n  in  a 4;\n  out y 1;\n}")
    with pytest.raises(EmetError, match="duplicate name 'a' in unit block"):
        compile_one(tmp_path, md)


def test_duplicate_unit_level_let_shadowing_a_port_is_rejected(tmp_path):
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  in  a 4;\n  out y 1;\n  let a = a + 4'd1;\n}"
    )
    with pytest.raises(EmetError, match="duplicate name 'a' in unit block"):
        compile_one(tmp_path, md)


def test_property_level_let_shadowing_a_unit_level_let_is_rejected(tmp_path):
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  in  a 4;\n  out y 1;\n  let s = a;\n}",
        "property ABC-XXX-001 { let s = a; invariant y; }",
    )
    with pytest.raises(EmetError, match="duplicate name 's' in property"):
        compile_one(tmp_path, md)


def test_duplicate_property_label_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="duplicates"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { invariant y; }\nproperty ABC-XXX-001 { invariant !y; }",
        )


def test_duplicate_cover_tag_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="duplicate cover tag 'dup'"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { invariant y; "
            "cover dup: a == 4'd1; cover dup: a == 4'd2; }",
        )


def test_oversized_sized_literal_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="does not fit in 4 bits"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant a == 4'd20; }")


def test_an_unsized_based_literal_is_legal(tmp_path):
    """emet.md, "Operators": "Verilog integer literals (sized or unsized, any
    base)". The lexer only entered its number path on a digit, so `'d10` hit
    `unexpected character` (issue #88 round 5, reviewer NB5). Unsized means the
    width comes from the value, exactly as a plain decimal's does."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant a == 'hf; }")
    # Emitted as a sized decimal from its value, the same normalisation a plain
    # unsized decimal already gets: 'hf is 15, which needs 4 bits.
    assert "((a) == (4'd15))" in r.compiled.verilog


def test_an_unsized_based_literal_carries_no_width_of_its_own(tmp_path):
    """So it is not accepted where the grammar wants a *sized* literal, and an
    unsized one cannot be "oversized" -- there is no declared width to exceed."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant a == 'd20; }")
    assert "((a) == (5'd20))" in r.compiled.verilog


def test_an_unsized_based_literal_with_no_digits_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="expected a base letter"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant a == '; }")


def test_zero_replication_count_is_rejected(tmp_path):
    with pytest.raises(EmetError, match="replication count must be at least 1"):
        compile_prop(tmp_path, "property ABC-XXX-001 { invariant {0{a[0]}} == 1'd0; }")


def test_wide_reset_expression_is_rejected(tmp_path):
    md = unit_md("unit ABC dut {\n  clock clock;\n  reset clear;\n  in  clear 2;\n  out y 1;\n}")
    with pytest.raises(EmetError, match="reset expression.*1 bit"):
        compile_one(tmp_path, md)


# ---- `/` and `%` owe a `__range` check too (PR #30 review round 3, blocking 1) ----
# spec/emet.md: "`a / b` and `a % b` carry a `__range` check that `b` is at
# least 1, the same shape a subtraction's has."

def test_division_emits_a_range_check(tmp_path):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant (a / b) == 4'd0; }")
    v = r.compiled.verilog
    assert "__range" in v
    assert "(b) >= 1" in v


def test_modulo_emits_a_range_check(tmp_path):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant (a % b) == 4'd0; }")
    assert "(b) >= 1" in r.compiled.verilog


def test_modulo_maximum_is_the_dividends(tmp_path):
    """"`a - b`, `a / b` and `a % b` take max_a" -- an overestimate for `%`
    where max_b - 1 is below max_a, which "widens `Wn` and never narrows it"."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold a % b after clear: y; }")
    assert "reg [3:0] ABC_XXX_001_t = 0, ABC_XXX_001_n = 0;" in r.compiled.verilog


def test_a_divisor_wider_than_its_dividend_keeps_the_dividends_width(tmp_path):
    """`a / b` is wa bits however wide `b` is, but Verilog evaluates it at
    max(L(a), L(b)); the named wire is what lets the result be narrowed back
    to the width emet gives it (a part-select needs a name, not an
    expression)."""
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  reset clear;\n  in clear 1;\n"
        "  in n 2;\n  in d 8;\n  out y 1;\n}",
        "property ABC-XXX-001 { hold n / d after clear: y; }",
    )
    r = compile_one(tmp_path, md)
    v = r.compiled.verilog
    assert "wire [7:0] emet_wide_1 = (({{6{1'b0}}, n}) / (d));" in v
    assert "wire [1:0] ABC_XXX_001_count = (emet_wide_1[1:0]);" in v


# ---- a `__range` is live wherever its own expression is evaluated ----
# (PR #30 review round 3, blocking 2; spec/emet.md's per-position table)

def window_of(verilog, label):
    """The window of the one check named `label`, read back off the formal
    branch of its emitted `always` block."""
    for line in verilog.splitlines():
        if f") {label}: assert (" in line:
            return line.split("if (", 1)[1].rsplit(f") {label}: assert (", 1)[0]
    raise AssertionError(f"no check named {label} in\n{verilog}")


def test_a_triggers_range_check_is_live_at_emet_started(tmp_path):
    """The row with teeth: pinned to the property's window, "the underflow that
    *suppressed* the firing is never reported", because the window that firing
    would have opened never opens. `__range0` is the (constant) count's own
    check, sited at `hold`, ahead of the trigger's own subtraction, `__range1`."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { hold 4 after (a - b) > 4'd0: y; }")
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range1") == "emet_started"


def test_a_counts_range_check_is_live_at_the_firing_edge(tmp_path):
    """`__range0` is the count's own `count >= 1` (sited at the `hold`
    keyword, ahead of the count's own tokens); `__range1` is the subtraction
    inside it, live at the firing edge."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold a - b after clear: y; }")
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range1") == "ABC_XXX_001_fire"


def test_a_hold_conditions_range_check_is_live_over_the_window(tmp_path):
    """`__range0` is the (constant) count's own check; `__range1` is the
    condition's subtraction."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { hold 4 after clear: (a - b) == 4'd0; }")
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range1") == "ABC_XXX_001_live"


def test_an_at_conditions_range_check_is_live_at_the_check_edge(tmp_path):
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { at 4 after clear: (a - b) == 4'd0; }")
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range1") == \
        "ABC_XXX_001_live && ABC_XXX_001_t == ABC_XXX_001_n"


def test_a_covers_range_check_is_live_over_the_cover_window(tmp_path):
    """"a divide by zero in a scenario one asked to see is still a divide by
    zero" -- and the cover window is `L_busy`, not the property's own. The
    cover comes after the pattern in source order, so its check (the only
    other one this property owes, beyond the constant count's) is `__range1`."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { hold 4 after clear: y; cover c: (a - b) == 4'd0; }",
    )
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range1") == "ABC_XXX_001_busy"


def test_a_stable_subjects_range_check_is_live_at_the_firing_edge_and_live(tmp_path):
    """`stable` owns no count, so the subject's subtraction is this
    property's only range check, `__range0`."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { stable a - b after clear until y; }")
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range0") == \
        "(emet_started && (clear)) || (ABC_XXX_001_live)"


def test_a_stable_releases_range_check_is_live_over_busy(tmp_path):
    """`L_busy` and not `L_live`: the release is read at the reset-cancel edge
    that the `stable` check itself excludes."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { stable y after clear until (a - b) == 4'd0; }")
    assert window_of(r.compiled.verilog, "ABC_XXX_001__range0") == "ABC_XXX_001_busy"


def test_a_unit_level_let_is_live_at_its_uses_windows(tmp_path):
    """A `let` "has no window of its own, only its uses'", so the check lands
    in the window of the property that mentions it -- never at `1'b1`, where
    edge 1 checks nothing (spec/emet.md, "The trace starts at edge 1"). A
    unit-level `let`'s check is the unit's, `emet__range<k>`, never the
    using property's."""
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  reset clear;\n  in clear 1;\n"
        "  in a 4;\n  in b 4;\n  out y 1;\n  let d = a - b;\n}",
        "property ABC-XXX-001 { hold 4 after clear: d == 4'd0; }",
    )
    r = compile_one(tmp_path, md)
    assert window_of(r.compiled.verilog, "emet__range0") == "ABC_XXX_001_live"


def test_a_let_used_twice_is_one_check_over_both_windows(tmp_path):
    """"one operator is one check whatever its window: a subtraction inside a
    `let` used in two positions is one check, over the `||` of their
    windows". `k`'s own subtraction is declared first and so is `__range0`;
    the count's own `count >= 1` (sited at `hold`, after the declaration) is
    `__range1` -- a second check, but not a second check *of the reused
    subtraction*."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { let k = a - b; hold k after clear: k >= 4'd1; }",
    )
    v = r.compiled.verilog
    assert v.count("ABC_XXX_001__range0: assert") == 1
    assert "ABC_XXX_001__range2" not in v
    assert window_of(v, "ABC_XXX_001__range0") == \
        "(ABC_XXX_001_fire) || (ABC_XXX_001_live)"


def test_the_unit_resets_range_check_is_live_at_emet_started(tmp_path):
    """The row that "carries the highest stakes": an x in `emet_reset` makes
    every triggered window x, and only a check at `emet_started` still runs."""
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  reset (a - b) == 4'd0;\n"
        "  in a 4;\n  in b 4;\n  out y 1;\n}",
        "property ABC-XXX-001 { invariant y; }",
    )
    r = compile_one(tmp_path, md)
    assert window_of(r.compiled.verilog, "emet__range0") == "emet_started"


# ---- the reductions (PR #30 review round 3, blocking 3) ----
# "The three reductions `&a`, `|a`, `^a` are the only way to collapse a vector
# to one bit without comparing it, and are what "Conditions are one bit" sends
# a wider expression to."

@pytest.mark.parametrize("op", ["&", "|", "^"])
def test_reductions_are_one_bit_conditions(tmp_path, op):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant %sa; }" % op)
    assert f"({op}(a))" in r.compiled.verilog


def test_a_reduction_is_told_from_the_binary_operator_by_position(tmp_path):
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant (a & b) == 4'd0 && &a; }")
    v = r.compiled.verilog
    assert "((a) & (b))" in v      # binary
    assert "(&(a))" in v            # reduction


def test_a_reduction_of_a_wide_value_really_reduces(tmp_path):
    """`&a` with a = 15 is 1 and with a = 5 is 0; a monitor that dropped the
    reduction and compared `a != 0` would pass both."""
    assert run_monitor(tmp_path, "property ABC-XXX-001 { invariant &a; }", "4'd15", "4'd0")
    assert not run_monitor(tmp_path, "property ABC-XXX-001 { invariant &a; }", "4'd5", "4'd0")


# ---- widths are structural (PR #30 review round 3, blocking 4) ----

def test_replication_of_a_sum_keeps_the_sums_structural_width(tmp_path):
    """"A width is a property of an expression's shape and never of the values
    it can take": `a + 0` is 5 bits, so `{2{a + 0}}` is 10 and at a = 1 its
    value is 33. Sized from the value range instead, the two are 4 and 8 bits
    and the value is 17."""
    assert run_monitor(tmp_path, "property ABC-XXX-001 { invariant {2{a + 0}} == 33; }",
                       "4'd1", "4'd0")


def test_a_sample_keeps_its_expressions_structural_width(tmp_path):
    """The other half of the same divergence: `a + 0` is 5 bits, so `S[4]` is a
    bit the sample has (and is 0), not an out-of-range select."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample S = a + 0; hold 4 after clear: S[4] == 1'd0; }",
    )
    assert "reg [4:0] ABC_XXX_001_s_S;" in r.compiled.verilog


def test_concat_maximum_is_compositional(tmp_path):
    """"`{a, b}` is max_a * 2^wb + max_b" -- so a replication of a one-bit zero
    has maximum 0 and sizes `Wn` from the other operand alone."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { hold {2{1'b0}} + a after clear: y; }")
    # max = 0 + 15 = 15 -> 4 bits. The all-ones reading of {2{1'b0}} would make
    # it 3 + 15 = 18 -> 5.
    assert "reg [3:0] ABC_XXX_001_t = 0, ABC_XXX_001_n = 0;" in r.compiled.verilog


def test_implication_binds_looser_than_the_conditional(tmp_path):
    """"It binds looser than everything else", so `c ? a : b -> d` is
    `(c ? a : b) -> d` and not `c ? a : (b -> d)`."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { invariant y ? y : y -> y; }")
    assert "(!(((y) ? (y) : (y))))" in r.compiled.verilog


def test_a_select_on_a_sample_inside_a_count_is_legal_verilog(tmp_path):
    """A count substitutes a sample's defining expression (it is read at the
    firing edge, where the register holds the previous firing's value) -- and
    Verilog has no select on an expression, so the substituted text needs a
    name before `F[0]` can be taken from it."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample F = {1'b1, a}; "
        "hold 4 + F[0] after clear: y; }",
    )
    v = r.compiled.verilog
    assert "wire [4:0] emet_wide_1 = {1'd1, a};" in v
    assert "(emet_wide_1[0])" in v
    src = tmp_path / "emet_abc.v"
    src.write_text(v)
    subprocess.run(["iverilog", "-g2005-sv", "-tnull", str(src)], check=True)


# ---- `<OWNER>__range<k>`, numbered per block in site order (#70) ----
# spec/emet.md, "Range checks are numbered" / "The order is the order of the
# sites": the single `<LABEL>__range` this compiler used to emit could not
# be emitted twice in one module, so a block owing more than one of these
# checks now gets `<OWNER>__range0`, `<OWNER>__range1`, ... in source order.

def test_a_property_owing_two_range_checks_in_one_window(tmp_path):
    """"`at a - b after trig: c;` owes `count >= 1` and `a >= b`, both at the
    firing edge" -- two distinct labels, not one `__range` colliding with
    itself. `__range0` is the count's own check (sited at `at`, ahead of the
    count's own tokens); `__range1` is the subtraction inside it."""
    r = compile_prop(tmp_path, "property ABC-XXX-001 { at (a - b) after clear: y; }")
    v = r.compiled.verilog
    assert "ABC_XXX_001__range0: assert (!ABC_XXX_001_fire || ((ABC_XXX_001_count) >= 1));" in v
    assert "ABC_XXX_001__range1: assert (((a) >= (b)));" in v
    assert window_of(v, "ABC_XXX_001__range1") == "ABC_XXX_001_fire"
    assert "ABC_XXX_001__range2" not in v


def test_a_sample_mentioned_in_a_count_owes_no_second_check(tmp_path):
    """spec/emet.md's worked example, `SPI-BSY-003`: a `<count>` substitutes a
    sample's defining expression rather than reading its register, and "a
    sample whose defining expression a `<count>` substitutes ... owes nothing
    further" -- so the subtraction inside `N` is checked once, at the
    `sample` declaration (`__range0`), and the count's own check (`__range1`)
    is the only other one this property owes."""
    r = compile_prop(
        tmp_path, "property ABC-XXX-001 { sample N = a - b; at N after clear: y; }")
    v = r.compiled.verilog
    # Each check is emitted in both the EMET_SIM and the formal `ifdef`
    # branch, so one check's condition appears twice -- a second *check*
    # would need a third label, `ABC_XXX_001__range2`, ruled out below.
    assert v.count("(a) >= (b)") == 2
    assert window_of(v, "ABC_XXX_001__range0") == "ABC_XXX_001_fire"
    assert "ABC_XXX_001__range1: assert (!ABC_XXX_001_fire || ((ABC_XXX_001_count) >= 1));" in v
    assert "ABC_XXX_001__range2" not in v


def test_unit_reset_and_unit_level_let_each_own_a_numbered_check(tmp_path):
    """spec/emet.md's invented `unit SPI` example: `let span = hi - lo;`
    (`emet__range0`) before `reset clear || timer == limit - 1;`
    (`emet__range1`) -- two checks of the `unit` block, neither of any
    property, numbered in the order they are written."""
    md = unit_md(
        "unit SPI spi_host {\n  clock clock;\n  in hi 8;\n  in lo 8;\n"
        "  in timer 8;\n  in limit 8;\n  in clear 1;\n  out y 1;\n"
        "  let span = hi - lo;\n  reset clear || timer == limit - 1;\n}",
    )
    r = compile_one(tmp_path, md)
    v = r.compiled.verilog
    assert "emet__range0: assert (((hi) >= (lo)));" in v
    assert "emet__range1: assert (((limit) >= (1'd1)));" in v
    assert window_of(v, "emet__range0") == "emet_started"
    assert window_of(v, "emet__range1") == "emet_started"
    assert "emet__range2" not in v


# ---- forward references and `let` cycles (#70, "also from #69") ----
# spec/emet.md, "The unit block" / "The property block": a `let` may name
# another declared after it, in the `unit` block and in a property alike; a
# `sample` may name a `let` the same way but a `sample` only before it, and a
# reference cycle among `let`s is a compiler error.

def test_a_property_level_let_may_name_one_declared_after_it(tmp_path):
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { let p = q + 4'd1; let q = a - b; invariant p == 4'd0; }",
    )
    v = r.compiled.verilog
    assert "wire [3:0] ABC_XXX_001_let_q = ((a) - (b));" in v
    assert "wire [4:0] ABC_XXX_001_let_p = (({1'b0, ABC_XXX_001_let_q}) + (4'd1));" in v
    # `p`'s own `+` never underflows and owes no check; `q`'s `-` does, once,
    # at `q`'s own declaration -- `p` naming `q` before `q` is declared moves
    # neither the check nor its number.
    assert window_of(v, "ABC_XXX_001__range0") == "emet_started"


def test_a_unit_level_let_may_name_one_declared_after_it(tmp_path):
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  reset clear;\n  in clear 1;\n"
        "  in a 4;\n  in b 4;\n  out y 1;\n  let p = q + 4'd1;\n  let q = a - b;\n}",
    )
    r = compile_one(tmp_path, md)
    v = r.compiled.verilog
    assert "wire [3:0] emet_let_q = ((a) - (b));" in v
    assert "wire [4:0] emet_let_p = (({1'b0, emet_let_q}) + (4'd1));" in v


def test_a_sample_may_name_a_let_declared_after_it(tmp_path):
    """"The restriction is on samples alone": a sample may refer to a let "of
    either scope ... declared before it or after it"."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = k; let k = a - b; "
        "hold 4 after clear: s == 4'd0; }",
    )
    assert "ABC_XXX_001_s_s" in r.compiled.verilog


def test_a_sample_naming_a_later_sample_is_rejected(tmp_path):
    # `s1` names `s2`, declared after it; grammar alone would allow it ("a
    # sample may refer to ... a sample declared before it"), but every
    # sample-to-sample reference is rejected regardless of order (issue #88).
    with pytest.raises(EmetError, match="sample 's1'.*names 's2'.*depends on another sample"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { sample s1 = s2; sample s2 = a; "
            "hold 4 after clear: y; }",
        )


def test_a_sample_naming_an_earlier_sample_is_also_rejected(tmp_path):
    """emet.md, "The property block" permits `sample B = A + 1;` with `A`
    declared before `B`; the compiler cannot yet latch `B` from `A`'s *live*
    value (the one being latched into `A` this same firing edge, not `A`'s
    still-stale register), so this is rejected too (issue #88, README.md
    §6), not only the forward-reference case the ordering check already
    caught."""
    with pytest.raises(EmetError, match="sample 's2'.*names 's1'.*depends on another sample"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { sample s1 = a; sample s2 = s1 + 4'd1; "
            "hold 4 after clear: y; }",
        )


def test_a_count_named_by_a_let_that_depends_on_a_sample_is_rejected(tmp_path):
    """Sibling of test_sample_used_live_in_count_not_via_stale_register: the
    count substitutes a sample's defining expression only when the sample is
    named directly, not when it is reached through a `let`
    (`let w = 10 * s;` bakes in `s`'s stale register at `w`'s own
    declaration), so this is a diagnostic rather than a wire wired to a
    stale register (issue #88, README.md §6)."""
    with pytest.raises(EmetError, match=r"a <count>.*names 'w'.*depends on a sample"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { sample s = a; let w = 4'd10 * s; "
            "hold w after clear: y; }",
        )


def test_stables_subject_named_by_a_let_that_depends_on_a_sample_is_rejected(tmp_path):
    with pytest.raises(EmetError, match=r"stable.*<expr>.*names 'w'.*depends on a sample"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { sample s = a; let w = s + 4'd1; "
            "stable w after clear until y; }",
        )


def test_stables_subject_names_a_sample_live_not_via_stale_register(tmp_path):
    """A sample named directly in `stable`'s `<expr>` is still substituted:
    the latch (at the firing edge) uses the sample's live defining
    expression, and the ongoing comparison (at every live edge) uses its
    register, same split as the count's already-working case."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a; stable s after clear until y; }",
    )
    v = r.compiled.verilog
    assert "ABC_XXX_001_v <= (a);" in v
    assert "(ABC_XXX_001_s_s) == ABC_XXX_001_v" in v


def test_stables_subject_naming_a_sample_and_owing_a_range_check_is_rejected(tmp_path):
    """The one case the two-window split above cannot serve. `s - 4'd1`'s
    `__range` has a *different* left operand at each of its two windows -- `a`
    at the firing edge, `ABC_XXX_001_s_s` from then on -- so no single check
    covers both, and two would number one operator as two sites against
    emet.md's "One operator is one check". Rejected pending issue #119
    (README.md §6)."""
    with pytest.raises(EmetError, match=r"stable.*names a sample.*__range.*#119"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { sample s = a; stable s - 4'd1 after clear until y; }",
        )


def test_a_stable_subject_reaching_a_range_check_through_a_let_is_one_check(tmp_path):
    """The reject is only for an operator whose *text* differs between the two
    windows. One reached through a `let` that names no sample has the same text
    at both, so it is the ordinary multi-window case: one check over the `||`,
    which is what "One operator is one check, whatever its window and however
    many windows that is" asks for (issue #88 round 6, reviewer N1)."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a; let w = b - 4'd1; "
        "stable s | w after clear until y; }",
    )
    v = r.compiled.verilog
    assert v.count("ABC_XXX_001__range0:") == 1
    assert "ABC_XXX_001__range1" not in v
    assert window_of(v, "ABC_XXX_001__range0") == \
        "(emet_started && (clear)) || (ABC_XXX_001_live)"


def test_a_stable_subject_naming_a_sample_without_a_range_check_still_compiles(tmp_path):
    """The narrowing is only the combination -- a sample-naming subject with
    no `-`, `/` or `%` keeps the two-window split, which is every `stable` in
    `spec/` today."""
    r = compile_prop(
        tmp_path,
        "property ABC-XXX-001 { sample s = a; stable s + 4'd1 after clear until y; }",
    )
    v = r.compiled.verilog
    assert "ABC_XXX_001_v <= ((({1'b0, a}) + (4'd1)));" in v   # `a` live, not `_s_s`
    assert "((({1'b0, ABC_XXX_001_s_s}) + (4'd1))) == ABC_XXX_001_v" in v
    assert "__range" not in v


def test_a_property_level_let_ring_is_rejected(tmp_path):
    with pytest.raises(EmetError, match=r"defined from itself.*ring of `let`s"):
        compile_prop(
            tmp_path,
            "property ABC-XXX-001 { let p = q + 4'd1; let q = p + 4'd1; "
            "invariant p == 4'd0; }",
        )


def test_a_let_defined_from_itself_is_rejected(tmp_path):
    with pytest.raises(EmetError, match=r"'p' is defined from itself"):
        compile_prop(tmp_path, "property ABC-XXX-001 { let p = p + 4'd1; invariant y; }")


def test_a_unit_level_let_ring_is_rejected(tmp_path):
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  reset clear;\n  in clear 1;\n"
        "  in a 4;\n  out y 1;\n  let p = q + 4'd1;\n  let q = p + 4'd1;\n}",
    )
    with pytest.raises(EmetError, match=r"defined from itself.*ring of `let`s"):
        compile_one(tmp_path, md)


def test_reset_may_name_a_unit_level_let(tmp_path):
    """"the unit's `reset <expr>` may name a unit-level `let`" (#70, "also
    from #69")."""
    md = unit_md(
        "unit ABC dut {\n  clock clock;\n  in clear 1;\n  in a 4;\n  in b 4;\n"
        "  out y 1;\n  let span = a - b;\n  reset clear || span >= 4'd8;\n}",
    )
    r = compile_one(tmp_path, md)
    v = r.compiled.verilog
    assert "wire emet_reset = ((clear) || (((emet_let_span) >= (4'd8))));" in v
    assert "emet__range0: assert (((a) >= (b)));" in v
    assert window_of(v, "emet__range0") == "emet_started"
