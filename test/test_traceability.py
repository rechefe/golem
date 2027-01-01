"""Tests of traceability.py (issue #324): python3 -m pytest test/test_traceability.py"""

import pytest

import traceability

IDS = {f"AB-CD-{n:03d}" for n in (1, 2, 3, 4, 7, 8)}


def test_matrix_is_current():
    assert (traceability.ROOT / traceability.OUTPUT).read_bytes() == traceability.render().encode(), \
        "stale matrix: run python3 test/traceability.py and commit test/traceability.md"


@pytest.mark.parametrize("text, numbers", [
    ("AB-CD-001", [1]),
    ("AB-CD-001/002/003", [1, 2, 3]),
    ("AB-CD-001, -002, -003 and -007", [1, 2, 3, 7]),
    ("AB-CD-001..004", [1, 2, 3, 4]),
    ("AB-CD-001 .. -003", [1, 2, 3]),
    ("AB-CD-002 to -004", [2, 3, 4]),
    ("`AB-CD-002`..`AB-CD-004`", [2, 3, 4, 4]),
    ("AB-CD-004..008", [4, 7, 8]),
    ("AB-CD-001,\n  // -002", [1, 2]),
    ("AB-CD-001, 100 edges", [1]),
    ("AB-CD-001 and 2 more", [1]),
    ("AB-CD-*", []),
])
def test_shorthand(text, numbers):
    assert [i for _, i in traceability.expand(text, IDS)] == [f"AB-CD-{n:03d}" for n in numbers]


def test_units_take_the_comment_above_and_skip_helpers():
    text = "x = 1\n\n# AB-CD-001\n@cocotb.test()\nasync def a(dut):\n    pass\n\ndef helper():\n    pass\n"
    assert traceability.units(text) == [(3, 6, "a")]


def test_emet_matrix_ids_are_the_specs():
    rows = (traceability.ROOT / traceability.EMET_MATRIX).read_text().splitlines()
    ids = {row.split("|")[1].strip() for row in rows if row.startswith("| ")} - {"Requirement"}
    assert ids == {i for i, (_, gone) in traceability.requirements().items() if not gone}
