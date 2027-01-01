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


@pytest.mark.parametrize("name, cited", [
    ("test_ab_cd_001", "CD-001"),
    ("test_ab_cd_001_ab_cd_002", "CD-001 CD-002"),
    ("test_ab_cd_001_cd_002_ef_003_x", "CD-001 CD-002 EF-003"),
    ("test_ab_cd_001_002_003", "CD-001 CD-002 CD-003"),
    ("test_ab_cd_001_and_002_and_003", "CD-001 CD-002 CD-003"),
    ("test_ab_cd_001_through_004", "CD-001 CD-004"),
    ("test_ab_cd_001_to_007_reset", "CD-001 CD-007"),
    ("test_ab_cd_004_behaves_as_cd_002_and_003", "CD-004 CD-002 CD-003"),
    ("test_ab_cd_003_and_ab_ef_001", "CD-003 EF-001"),
    ("test_cd_001_without_a_block", ""),
    ("test_ab_cd_001_at_100_mhz_flag_7", "CD-001"),
])
def test_names(name, cited):
    ids = IDS | {"AB-EF-001", "AB-EF-003"}
    assert list(traceability.name_ids(name, ids)) == [f"AB-{i}" for i in cited.split()]


def test_rows_list_every_citing_file_and_model_only_counts_them(monkeypatch):
    ids = {f"AB-CD-{n:03d}": ("spec/ab.md", False) for n in (1, 2)}
    checks = {i: {"test/test_seq_model.py": {"t"}} for i in ids}
    mentions = {"AB-CD-001": {"formal/a.v", "test/test_seq_model.py"},
                "AB-CD-002": {"test/seq_model.py"}}
    monkeypatch.setattr(traceability, "requirements", lambda: ids)
    monkeypatch.setattr(traceability, "collect", lambda _: (checks, mentions))
    monkeypatch.setattr(traceability, "RESULTS", "test/no_such_results.json")
    text = traceability.render()
    assert "test/test_seq_model.py: `t`; also cited in formal/a.v | not measured |" in text
    model_only = text.split("only against the reference model")[1].split("## Withdrawn")[0]
    assert "- AB-CD-002" in model_only and "- AB-CD-001" not in model_only


def test_units_take_the_comment_above_and_skip_helpers():
    text = "x = 1\n\n# AB-CD-001\n@cocotb.test()\nasync def a(dut):\n    pass\n\ndef helper():\n    pass\n"
    assert traceability.units(text) == [(3, 6, "a")]


def test_emet_matrix_ids_are_the_specs():
    rows = (traceability.ROOT / traceability.EMET_MATRIX).read_text().splitlines()
    ids = {row.split("|")[1].strip() for row in rows if row.startswith("| ")} - {"Requirement"}
    assert ids == {i for i, (_, gone) in traceability.requirements().items() if not gone}
