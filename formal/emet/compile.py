#!/usr/bin/env python3
"""The emet compiler CLI: `python3 formal/emet/compile.py` regenerates
everything under formal/emet/generated/ from the emet blocks in spec/*.md.

There is no `make emet` target yet -- `Makefile` is outside every agent's lane,
and the targets that should wrap this are tracked for the owner on issue #50
(README.md section 2).

See spec/emet.md for the language and formal/emet/README.md for the
compiler's own design decisions.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emet import output
from emet.driver import compile_spec
from emet.errors import EmetError


def main():
    repo_root = Path(__file__).resolve().parents[2]
    generated = repo_root / "formal" / "emet" / "generated"
    generated.mkdir(parents=True, exist_ok=True)

    # Compile first, write second. Unlinking the old tree up front would leave a
    # spec typo with the committed generated/ files deleted and the worktree
    # dirty, so README.md section 2's check-emet-generated would report the wrong
    # failure -- a diff against a tree that is not there -- instead of the
    # diagnostic the author needs to read (issue #88 round 5, reviewer NB4).
    try:
        results = compile_spec(repo_root)
    except EmetError as e:
        print(e, file=sys.stderr)
        return 1

    for old in generated.iterdir():
        if old.is_file():
            old.unlink()

    for r in results:
        if r.compiled is None:
            continue
        # spec/emet.md, "Counter encoding": "the compiler reports the
        # encoding it chose for each property" -- one line per counted
        # property, `pair` or `flat`, since a near miss can be in the count
        # itself (`T * 10`) as easily as in a `$t`, and either way what the
        # author needs to read is that this property got the flat counter.
        for label, encoding in sorted(r.compiled.encodings.items()):
            print(f"emet: {r.compiled.module_name}.{label}: {encoding} encoding")
        output.write_monitor(generated, r.compiled)
        (generated / f"{r.compiled.module_name}_formal.v").write_text(
            output.formal_harness(r.unit, r.compiled, r.spec_file)
        )
        (generated / f"{r.compiled.module_name}.sby").write_text(
            output.sby_job(r.unit, r.compiled, r.spec_file)
        )

    (generated / "tb_emet.vh").write_text(output.tb_include(results))
    (generated / "sim_sources.mk").write_text(output.sim_sources_mk(results))
    (generated / "covers.py").write_text(output.covers_py(results))
    (generated / "traceability.md").write_text(output.traceability_md(results))

    n_units = sum(1 for r in results if r.compiled is not None)
    n_props = sum(len(r.compiled.properties) for r in results if r.compiled is not None)
    print(f"emet: compiled {n_units} unit(s), {n_props} requirement(s) with properties")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
