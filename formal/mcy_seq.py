#!/usr/bin/env python3
"""The mutation run of golem_seq_array: its driver and its tests (seq.mcy says which, in order).

    python3 formal/mcy_seq.py run     # the whole run, then the results files
    python3 formal/mcy_seq.py report  # the results files again, from the last run's database

Needs the OSS CAD Suite on PATH, cocotb, and apt Icarus at /usr/bin (CLAUDE.md, Commands).
mcy calls `sim`, `eq`, `ref` and `seq` in a task directory holding input.txt.
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

FORMAL = Path(__file__).resolve().parent
ROOT = FORMAL.parent
TEST = ROOT / "test"
WORK = FORMAL / "mcy_seq"
RESULTS = FORMAL / "mcy_seq_results.json"
MATRIX_RESULTS = TEST / "mutation_results.json"
# Why each mutant that no check kills survives: {mutant number: text}.
EXPLANATIONS = FORMAL / "mcy_seq_survivors.json"

# Bounded check of the proofs' assertions: 3 edges of clear (SEQ-RST-006), then 9 free ones. A
# counterexample kills; a mutant with none is recorded as a survivor, never as proven.
DEPTH = 12

sys.path.insert(0, str(TEST))


def sh(cmd, log, timeout, env=None):
    with open(log, "w") as f:
        try:
            return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=timeout,
                                  env=env).returncode
        except subprocess.TimeoutExpired:
            f.write("\nTIMEOUT\n")
            return None


def mutation():
    """(mutant number in this task, its yosys command)."""
    index, command = Path("input.txt").read_text().split("\n")[0].split(" ", 1)
    return index, command


def yosys(lines):
    Path("run.ys").write_text("\n".join(lines) + "\n")
    if sh(["yosys", "-q", "-l", "yosys.log", "run.ys"], "yosys.out", 600) != 0:
        sys.exit("yosys failed: see yosys.log")


def mutated(command):
    return ["read_rtlil ../../database/design.il", command]


def test_sim(command):
    # Flip-flops start at 0, as in seq_ref.sby, and COCOTB_RESOLVE_X covers the testbench's
    # edge 1, before any clear: the netlist has no if/case to hide an unknown the way golem.v has.
    yosys(mutated(command) + ["pmuxtree", "setundef -zero", "setundef -init -zero",
                              "write_verilog -norename mutated.v"])
    here = Path.cwd()
    env = dict(os.environ, PATH="/usr/bin:" + os.environ["PATH"], PYTHONPATH=str(TEST),
               COCOTB_RESOLVE_X="zeros", PWD=str(here))
    from mac_ports import HAS_MAC
    define = "-DGOLEM_SEQ_MAC" if HAS_MAC else "-DGOLEM_SEQ_NO_MAC"
    # mcy's wrapper points Python at the OSS CAD Suite's, which cocotb cannot use.
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONEXECUTABLE", None)
    sh(["make", "-f", str(TEST / "Makefile.seq"),f"VERILOG_SOURCES={here}/mutated.v {TEST}/tb_seq.v",
        f"COMPILE_ARGS={define}", f"SIM_BUILD={here}/sim_build",
        f"COCOTB_RESULTS_FILE={here}/results.xml"], "sim.log", 600, env)
    # No results file means the simulation did not run, which is no kill.
    if not Path("results.xml").exists():
        sys.exit("the simulation wrote no results: see sim.log")
    text = Path("results.xml").read_text()
    return "FAIL" if "<failure" in text or "<error" in text else "PASS"


def test_eq(command):
    """Sequential equivalence at every port, from all flip-flops at 0, on a miter of both."""
    yosys(mutated(command) + [
        "flatten", "rename golem_seq_array gate", "design -stash gate",
        "read_rtlil ../../database/design.il", "flatten", "design -copy-from gate -as gate gate",
        "rename golem_seq_array gold", "miter -equiv -make_assert -flatten gold gate miter",
        "hierarchy -top miter", "memory_map", "setundef -zero", "setundef -init -zero",
        "opt -full", "techmap", "opt -fast", "dffunmap", "aigmap", "setundef -zero", "opt_clean",
        "write_aiger -I -B -zinit miter.aig"])
    sh(["yosys-abc", "-c", "read_aiger miter.aig; fold; strash; scorr -c -F 1 -C 3000; fold; "
        "strash; print_stats; pdr -T 60"], "abc.log", 300)
    log = re.sub(r"\x1b\[[0-9;]*m", "", Path("abc.log").read_text())
    # Signal correspondence can leave no logic at all, which pdr then calls "undecided".
    if "Property proved" in log or re.search(r"lat = +0 +and = +0 ", log):
        return "EQ"
    return "NEQ" if re.search(r"asserted in frame \d+", log) else "UNDECIDED"


def sby_job(job):
    """formal/<job>.sby as a bounded check of mutated.il in place of src/golem.v."""
    text = (FORMAL / f"{job}.sby").read_text()
    parts = dict(re.findall(r"^\[(\w+)\]\n(.*?)(?=^\[\w+\]|\Z)", text, re.M | re.S))
    script = parts["script"].replace("read -formal golem.v", "read_rtlil mutated.il")
    script = script.replace('"../test"', repr(str(TEST)))
    # The flatten, memory_map and zero start that the proof tasks use.
    script = re.sub(r"^prove_ones:.*\n", "", script, flags=re.M)
    script = re.sub(r"^(~cover|prove): ", "", script, flags=re.M)
    files = [f if f == "mutated.il" else str(FORMAL / f)
             for f in parts["files"].replace("../src/golem.v", "mutated.il").split()]
    return (f"[options]\nmode bmc\ndepth {DEPTH}\n\n[engines]\nabc bmc3\n\n[script]\n{script}\n"
            "[files]\n" + "\n".join(files) + "\n")


def test_proof(command, job):
    yosys(mutated(command) + ["write_rtlil mutated.il"])
    Path("check.sby").write_text(sby_job(job))
    sh(["sby", "-f", "check.sby"], "sby.log", 1500)
    log = Path("sby.log").read_text()
    # sby can fail to replay abc's counterexample (rc 16); abc's own verdict is what counts.
    if re.search(r"was asserted in frame|Status returned by engine: FAIL|DONE \(FAIL", log):
        return "FAIL"
    if "DONE (PASS" in log:
        return "PASS"
    sys.exit("sby neither passed nor failed: see sby.log")


def run():
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir()
    shutil.copy(FORMAL / "seq.mcy", WORK / "config.mcy")
    shutil.copy(ROOT / "src" / "golem.v", WORK / "golem.v")
    start = time.time()
    subprocess.run(["mcy", "init"], cwd=WORK, check=True)
    subprocess.run(["mcy", "run", f"-j{os.cpu_count()}"], cwd=WORK, check=True)
    report(round((time.time() - start) / 60))


def report(minutes=None):
    db = sqlite3.connect(WORK / "database" / "db.sqlite3")
    tags = dict(db.execute("SELECT mutation_id, tag FROM tags"))
    mutations = dict(db.execute("SELECT mutation_id, mutation FROM mutations"))
    missing = sorted(set(mutations) - set(tags))
    if missing:
        sys.exit(f"the run is incomplete, no verdict for mutants {missing}")
    why = json.loads(EXPLANATIONS.read_text()) if EXPLANATIONS.exists() else {}
    # `mutate -none` is the unmutated block: it must survive, as equivalent, and is not counted.
    control = [i for i, m in mutations.items() if " -mode " not in m]
    for i in control:
        if tags[i] != "EQUIVALENT":
            sys.exit(f"the unmutated block was tagged {tags[i]}: the run is not valid")
    count = {}
    rows = []
    for i in sorted(set(mutations) - set(control)):
        tag = tags[i]
        count[tag] = count.get(tag, 0) + 1
        row = {"mutant": i, "verdict": tag,
               "mutation": re.sub(r" -src \S+", "", mutations[i]),
               "source": sorted(set(re.findall(r"-src (?:\S*/)?(golem\.v:\d+)", mutations[i])))}
        if tag == "EQUIVALENT":
            row["explanation"] = ("equivalent: proven equal to the unmutated block at every "
                                  "port, so no test can tell them apart")
        elif tag == "SURVIVED":
            if str(i) not in why:
                print(f"survivor {i} has no explanation in {EXPLANATIONS.name}: {row['mutation']}")
            row["explanation"] = why.get(str(i), "UNEXPLAINED")
        rows.append(row)
    total = len(rows)
    equivalent = count.get("EQUIVALENT", 0)
    killed = total - equivalent - count.get("SURVIVED", 0)
    summary = {
        "block": "golem_seq_array",
        "golem_v_sha256": hashlib.sha256((WORK / "golem.v").read_bytes()).hexdigest(),
        "mutants": total, "killed": killed, "surviving": total - killed,
        "equivalent": equivalent, "survived_not_equivalent": count.get("SURVIVED", 0),
        "kill_rate_percent": round(100 * killed / total, 1),
        "kill_rate_non_equivalent_percent": round(100 * killed / (total - equivalent), 1),
        "verdicts": dict(sorted(count.items())),
        "wall_clock_minutes": minutes, "cores": os.cpu_count(), "bmc_depth": DEPTH,
    }
    RESULTS.write_text(json.dumps({"summary": summary, "mutants": rows}, indent=1) + "\n")
    import traceability
    status = (f"golem_seq_array: {killed}/{total - equivalent} non-equivalent mutants killed, "
              f"{equivalent} equivalent")
    ids = [i for i, (_, gone) in traceability.requirements().items()
           if i.startswith("SEQ-") and not gone]
    old = json.loads(MATRIX_RESULTS.read_text()) if MATRIX_RESULTS.exists() else {}
    old.update({i: status for i in ids})
    MATRIX_RESULTS.write_text(json.dumps(old, indent=1) + "\n")
    subprocess.run([sys.executable, str(TEST / "traceability.py")], check=True)
    print(json.dumps(summary, indent=1))


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "run":
        run()
    elif what == "report":
        minutes = None
        if RESULTS.exists():
            minutes = json.loads(RESULTS.read_text())["summary"]["wall_clock_minutes"]
        report(minutes)
    elif what in ("sim", "eq", "ref", "seq"):
        index, command = mutation()
        if what == "sim":
            result = test_sim(command)
        elif what == "eq":
            result = test_eq(command)
        else:
            result = test_proof(command, {"ref": "seq_ref", "seq": "seq"}[what])
        Path("output.txt").write_text(f"{index} {result}\n")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
