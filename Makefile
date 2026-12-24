# Golem top-level build. Every target here is what CI runs; see CLAUDE.md.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

GENERATED := src/golem.v
SBY_JOBS  := $(wildcard formal/*.sby)

.PHONY: all ci rtl unit sim formal check-generated clean emet emet-test check-emet-generated seq-model-test

all: ci

ci: rtl unit check-generated emet check-emet-generated seq-model-test sim formal emet-test

# Build the Hardcaml design and regenerate the Verilog Tiny Tapeout consumes.
rtl:
	cd rtl && dune build @install bin/generate.exe
	cd rtl && dune exec --no-build bin/generate.exe -- ../$(GENERATED)

# Designer's Hardcaml expect tests.
unit:
	cd rtl && dune test

# Fails when src/*.v differs from what the OCaml generates (hand edits or a stale commit).
check-generated: rtl
	@if ! git diff --quiet -- $(GENERATED); then \
	  echo "error: $(GENERATED) is stale or hand-edited; run 'make rtl' and commit." >&2; \
	  git --no-pager diff --stat -- $(GENERATED) >&2; exit 1; \
	fi

# cocotb tests on the generated Verilog (RTL simulation).
sim:
	cd test && $(MAKE) clean && $(MAKE)
	@! grep -q failure test/results.xml || { echo "error: cocotb failures, see test/results.xml" >&2; exit 1; }

# emet (issue #50): compile spec/ to formal/emet/generated/, then fail if that left the committed
# tree different. `git status --porcelain`, not `git diff`, so a monitor for a new unit (an
# untracked file) counts too. Runs before sim and formal, which both read the generated files.
EMET_GEN := formal/emet/generated

emet:
	python3 formal/emet/compile.py

# The status is read on its own line, so a git error fails the check rather than reading as clean.
check-emet-generated: emet
	@out=$$(git status --porcelain -- $(EMET_GEN)); \
	if [ -n "$$out" ]; then \
	  echo "$$out"; \
	  echo "error: $(EMET_GEN) is stale; run make emet and commit the result" >&2; exit 1; \
	fi

# The emet compiler's own tests. Three of test_compiler.py's iverilog calls compile without
# EMET_SIM (the labelled assertions), which apt Icarus 12.0 rejects and the OSS CAD Suite's
# accepts, so CI runs this in the formal job. Last in `ci`, so a local run under apt Icarus
# fails only here, after everything else has run.
emet-test:
	python3 -m pytest formal/emet/test -q

# The executable reference model of spec/seq.md (issue #161) and its tests, pure Python. Until
# the model test/seq_model.py is on main this prints and passes; from the commit that adds the
# model, its tests are required, so deleting or renaming test/test_seq_model.py turns CI red.
# Once the model is on main, the owner drops the first branch of this `if`.
seq-model-test:
	@if [ ! -f test/seq_model.py ]; then echo "seq-model-test: test/seq_model.py is not on main yet"; \
	elif [ -f test/test_seq_model.py ]; then python3 -m pytest test/test_seq_model.py -q; \
	else echo "error: test/seq_model.py has no test/test_seq_model.py" >&2; exit 1; fi

# Every SymbiYosys job; each .sby lists its own tasks (prove, cover, ...).
formal:
	@for job in $(SBY_JOBS); do \
	  echo "== $$job"; \
	  (cd formal && sby -f $$(basename $$job)) || exit 1; \
	done

# Keeps formal/emet/ (the compiler, its tests and its committed output) and sweeps only the
# SymbiYosys work directories, including the generated jobs' (the committed output has none).
clean:
	cd rtl && dune clean
	cd test && $(MAKE) clean || true
	find formal -mindepth 1 -maxdepth 1 -type d ! -name emet -exec rm -rf {} +
	[ ! -d formal/emet/generated ] || find formal/emet/generated -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +
