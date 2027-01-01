#!/usr/bin/env python3
"""Writes test/traceability.md: requirement ID -> properties and tests -> mutation-kill status.

    python3 test/traceability.py            # rewrite the matrix
    python3 test/traceability.py --check    # exit 1 if the committed matrix is stale

Requirements are the `### <ID> — <title>` headings of spec/*.md. A property is a labelled
assert/assume (or `REQ macro, or emet property) named after an ID; a test is a Python
`test_*`/`check_*` function, or cocotb test, that cites one in its name, body, docstring or
the comment block directly above it. Any other citation is listed by file only.
"""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = "test/traceability.md"
# Optional, {"<ID>": "<status>"}; absent until a mutation run writes it.
RESULTS = "test/mutation_results.json"
EMET_MATRIX = "formal/emet/generated/traceability.md"
NOT_SOURCES = {"test/traceability.py", "test/test_traceability.py"}
SUFFIXES = {".py", ".v", ".vh", ".sv", ".sby"}
# The reference model, its tests and the programs that run on it: no RTL in the citation.
MODEL_ONLY = re.compile(r"test/((test_)?seq_model\.py|asm/)")

HEADING = re.compile(r"^#{2,6} ([A-Z]{2,4}-[A-Z]{2,4}-\d{3})\b(.*)$")
CITATION = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2,4}-[A-Z]{2,4})-(\d{3})(?!\d)")
# Whitespace, backticks and a line wrap inside a comment.
GAP = r"(?:[ \t`]|\n[ \t]*(?:#|//)?)*"
LABEL = re.compile(
    r"(?<![A-Za-z0-9_])(([A-Z]{2,4})_([A-Z]{2,4})_(\d{3})\w*)\s*:\s*(?:assert|assume)\b")
MACRO = re.compile(r"`REQ\(\s*(([A-Z]{2,4})_([A-Z]{2,4})_(\d{3})\w*)")
NAME_ID = re.compile(r"(?<![a-z])(?:([a-z]{2,4})_)?([a-z]{2,4})_(\d{3})(?!\d)")
NAME_MORE = re.compile(r"_(?:(?:and|to|through)_)?(\d{3})(?!\d)")


def requirements():
    """{ID: (spec file, withdrawn)}, in spec file order."""
    found = {}
    for path in sorted((ROOT / "spec").glob("*.md")):
        fenced = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("```"):
                fenced = not fenced
            match = None if fenced else HEADING.match(line)
            if match:
                if match[1] in found:
                    raise SystemExit(f"{match[1]} is defined twice")
                found[match[1]] = (f"spec/{path.name}", "**Withdrawn" in match[2])
    return found


def expand(text, ids):
    """(offset, ID) for every citation, shorthand lists and ranges included.

    `P-001/002`, `P-001, -002 and -003` are lists; `P-001..004`, `P-001 .. -004`,
    `P-001 to -004` and `P-001`..`P-004` are ranges over the IDs the spec defines.
    """
    for match in CITATION.finditer(text):
        prefix, last = match[1], int(match[2])
        yield match.start(), f"{prefix}-{last:03d}"
        same = rf"(?:{prefix}-|-)"
        ranged = re.compile(
            rf"{GAP}(?:(?:\.\.\.|\.\.|…){GAP}{same}?|(?:–|to\b|through\b){GAP}{same})(\d{{3}})(?![\w%])")
        listed = re.compile(
            rf"{GAP}(?:/{GAP}-?|(?:,|\+|&|and\b|or\b){GAP}(?:(?:and|or)\b{GAP})?-)(\d{{3}})(?![\w%])")
        end = match.end()
        while True:
            step = ranged.match(text, end)
            if step:
                first, last = last, int(step[1])
                for number in range(first + 1, last):
                    if f"{prefix}-{number:03d}" in ids:
                        yield match.start(), f"{prefix}-{number:03d}"
            else:
                step = listed.match(text, end)
                if not step:
                    break
                last = int(step[1])
            yield match.start(), f"{prefix}-{last:03d}"
            end = step.end()


def name_ids(name, ids):
    """IDs a function name cites, in order.

    After the first, the block may be dropped (`fif_txq_002_sta_003`), or the group too
    (`seq_rst_001_002`, `seq_in_001_and_002`). A `to` or `through` range gives its two ends
    only: the docstring lists what lies between, and may leave some out.
    """
    blocks = {i.split("-")[0].lower() for i in ids}
    block = None
    for match in NAME_ID.finditer(name):
        if match[1] in blocks:
            block = match[1]
        if not block:
            continue
        numbers, end = [match[3]], match.end()
        while step := NAME_MORE.match(name, end):
            numbers.append(step[1])
            end = step.end()
        for number in numbers:
            requirement = f"{block}-{match[2]}-{number}".upper()
            if requirement in ids:
                yield requirement


def units(text):
    """[(first line, last line, name)] of the test and check functions of a Python file."""
    lines = text.splitlines()
    found = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorators = [ast.unparse(d) for d in node.decorator_list]
        if not (node.name.startswith(("test_", "check_"))
                or any(d.startswith("cocotb.test") for d in decorators)):
            continue
        first = min([node.lineno] + [d.lineno for d in node.decorator_list])
        while first > 1 and lines[first - 2].lstrip().startswith("#"):
            first -= 1
        found.append((first, node.end_lineno, node.name))
    return found


def sources():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
         "test", "formal"],
        cwd=ROOT, check=True, capture_output=True, text=True).stdout.split("\0")
    return sorted(
        name for name in set(listed)
        if Path(name).suffix in SUFFIXES and name not in NOT_SOURCES
        and not name.startswith("formal/emet/") and (ROOT / name).is_file())


def collect(ids):
    """(checks, mentions): {ID: {file: names}} and {ID: files}."""
    checks, mentions = {}, {}

    def check(requirement, file, name):
        checks.setdefault(requirement, {}).setdefault(file, set()).add(name)

    for file in sources():
        text = (ROOT / file).read_text(encoding="utf-8")
        spans = units(text) if file.endswith(".py") else []
        for offset, requirement in expand(text, ids):
            line = text.count("\n", 0, offset) + 1
            inside = [u for u in spans if u[0] <= line <= u[1]]
            if inside:
                check(requirement, file, max(inside)[2])
            else:
                mentions.setdefault(requirement, set()).add(file)
        for _, _, name in spans:
            for requirement in name_ids(name, ids):
                check(requirement, file, name)
        if file.endswith((".v", ".sv")):
            code = re.sub(r"//[^\n]*", "", text)
            for match in [*LABEL.finditer(code), *MACRO.finditer(code)]:
                name = re.sub(r"_s[0-3]$", "_s*", match[1])
                check(f"{match[2]}-{match[3]}-{match[4]}", file, name)

    for row in (ROOT / EMET_MATRIX).read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in row.split("|")]
        if len(cells) > 4 and CITATION.fullmatch(cells[1]):
            for name in re.findall(r"`(\w+)`", cells[3]):
                check(cells[1], EMET_MATRIX, name)
    return checks, mentions


def cell(files):
    return "; ".join(
        f"{file}: " + ", ".join(f"`{n}`" for n in sorted(names))
        for file, names in sorted(files.items()))


def bullets(lines):
    return [f"- {line}" for line in lines] or ["None."]


def render():
    ids = requirements()
    results_path = ROOT / RESULTS
    results = json.loads(results_path.read_text()) if results_path.exists() else {}
    unknown = sorted(set(results) - set(ids))
    if unknown:
        raise SystemExit(f"{RESULTS} names undefined requirements: {', '.join(unknown)}")
    checks, mentions = collect(set(ids))

    live = [i for i, (_, withdrawn) in ids.items() if not withdrawn]
    withdrawn = [i for i, (_, gone) in ids.items() if gone]
    unchecked = [i for i in live if i not in checks and i not in mentions]
    mentioned = [i for i in live if i not in checks and i in mentions]
    model_only = [i for i in live
                  if i in checks and all(map(MODEL_ONLY.match, [*checks[i], *mentions.get(i, ())]))]
    undefined = sorted((set(checks) | set(mentions)) - set(ids))

    rows = []
    for requirement, (spec, gone) in ids.items():
        if gone:
            cited = "withdrawn"
        elif requirement in checks:
            cited = cell(checks[requirement])
            others = mentions.get(requirement, set()) - set(checks[requirement])
            if others:
                cited += "; also cited in " + ", ".join(sorted(others))
        elif requirement in mentions:
            cited = "no property or test; cited in " + ", ".join(sorted(mentions[requirement]))
        else:
            cited = "**no check**"
        status = "withdrawn" if gone else results.get(requirement, "not measured")
        rows.append(f"| {requirement} | {spec} | {cited} | {status} |")

    def by_files(requirement):
        return f"{requirement}: {', '.join(sorted(mentions[requirement]))}"

    return "\n".join([
        "<!-- Generated by test/traceability.py. Do not edit. -->",
        "# Traceability matrix",
        "",
        "Requirement ID -> the properties and tests that cite it -> mutation-kill status.",
        "A citation says the check names the requirement, not that it covers all of it.",
        f"{len(ids)} requirements: {len(live)} live, {len(withdrawn)} withdrawn.",
        "",
        "## Live requirements with no check",
        "",
        "No file in `test/` or `formal/` cites these.",
        "",
        *bullets(unchecked),
        "",
        "## Live requirements with no named property or test",
        "",
        "Cited only elsewhere: a harness assumption or stimulus (which is how a trace anchor is",
        "covered, PLAN.md, Definition of done item 1), a model, or a comment. A reader decides.",
        "",
        *bullets(map(by_files, mentioned)),
        "",
        "## Live requirements checked only against the reference model",
        "",
        "Every citation of these is in `test/seq_model.py`, `test/test_seq_model.py` or `test/asm/`.",
        "",
        *bullets(model_only),
        "",
        "## Withdrawn requirements",
        "",
        *bullets(withdrawn),
        "",
        "## Cited IDs that no spec defines",
        "",
        *bullets(undefined),
        "",
        "## Matrix",
        "",
        "| Requirement | Spec | Properties and tests | Mutation-kill |",
        "|---|---|---|---|",
        *rows,
        "",
    ])


def main(argv):
    text = render()
    path = ROOT / OUTPUT
    if argv == ["--check"]:
        if not path.exists() or path.read_bytes() != text.encode():
            print(f"{OUTPUT} is stale: run python3 test/traceability.py and commit it")
            return 1
        return 0
    if argv:
        print(__doc__)
        return 2
    path.write_bytes(text.encode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
