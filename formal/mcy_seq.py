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

# Seconds a proof may run on a mutant. Only a counterexample kills; UNDECIDED does not.
PROOF_TIMEOUT = 600

# Run before the mutants; report() writes no results unless each gives this verdict. The proof
# killers must pass the unmutated block, or their FAILs are not kills. The equivalence check must
# tell apart a block whose only difference is an inverted output bit that no simulation reads.
CONTROLS = {
    "ref_unmutated": ("ref", "mutate -mode none", "PASS"),
    "seq_unmutated": ("seq", "mutate -mode none", "PASS"),
    "eq_inverted_cfg_q": (
        "eq", "mutate -mode inv -module golem_seq_array -cell seq0 -port cfg_q -portbit 0", "NEQ"),
}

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
    sh(["make", "-f", str(TEST / "Makefile.seq"), f"VERILOG_SOURCES={here}/mutated.v {TEST}/tb_seq.v",
        f"COMPILE_ARGS={define}", f"SIM_BUILD={here}/sim_build",
        f"COCOTB_RESULTS_FILE={here}/results.xml"], "sim.log", 600, env)
    # No results file means the simulation did not run, which is no kill.
    if not Path("results.xml").exists():
        sys.exit("the simulation wrote no results: see sim.log")
    text = Path("results.xml").read_text()
    return "FAIL" if "<failure" in text or "<error" in text else "PASS"


def combinational_outputs(aig):
    """The output literals of a binary AIGER file with no latch and no AND, else None."""
    lines = Path(aig).read_bytes().split(b"\n")
    latches, outputs, ands = (int(n) for n in lines[0].split()[3:6])
    return None if latches or ands else lines[1:1 + outputs]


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
        "strash; write_aiger reduced.aig; pdr -T 60"], "abc.log", 300)
    log = re.sub(r"\x1b\[[0-9;]*m", "", Path("abc.log").read_text())
    if re.search(r"asserted in frame \d+", log):
        return "NEQ"
    # Signal correspondence can leave no logic at all, which pdr does not decide. Each output is
    # then a constant or an input, and only constant 0 means the two never differ.
    outputs = combinational_outputs("reduced.aig") if Path("reduced.aig").exists() else None
    if outputs is not None:
        return "EQ" if all(o == b"0" for o in outputs) else "NEQ"
    return "EQ" if "Property proved" in log else "UNDECIDED"


def sby_job(job):
    """formal/<job>.sby with mutated.il in place of src/golem.v, and a time limit."""
    text = (FORMAL / f"{job}.sby").read_text()
    text = text.replace("read -formal golem.v", "read_rtlil mutated.il")
    text = text.replace('"../test"', repr(str(TEST)))
    head, files = text.split("[files]\n")
    files = files.replace("../src/golem.v", "mutated.il").split()
    files = [f if f == "mutated.il" else str(FORMAL / f) for f in files]
    head = head.replace("[options]\n", f"[options]\ntimeout {PROOF_TIMEOUT}\n")
    return head + "[files]\n" + "\n".join(files) + "\n"


def test_proof(command, job):
    """The committed proof, with its own engine, on the mutated netlist."""
    yosys(mutated(command) + ["write_rtlil mutated.il"])
    Path("check.sby").write_text(sby_job(job))
    sh(["sby", "-f", "check.sby", "prove"], "sby.log", PROOF_TIMEOUT + 120)
    log = Path("sby.log").read_text()
    # sby can fail to replay abc's counterexample (rc 16); abc's own verdict is what counts.
    if re.search(r"was asserted in frame|Status returned by engine: FAIL|DONE \(FAIL", log):
        return "FAIL"
    if "DONE (PASS" in log:
        return "PASS"
    if "DONE (TIMEOUT" in log:
        return "UNDECIDED"
    sys.exit("sby neither passed nor failed: see sby.log")


def run_controls():
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONEXECUTABLE")}
    for name, (test, command, expect) in CONTROLS.items():
        task = WORK / "control" / name
        task.mkdir(parents=True)
        (task / "input.txt").write_text(f"0 {command}\n")
        subprocess.run(["python3", __file__, test], cwd=task, env=env, check=True)
        print(f"control {name}: {control_verdict(name)}, expected {expect}", flush=True)
        if control_verdict(name) != expect:
            sys.exit(f"control {name} failed: the run is not valid")


def control_verdict(name):
    output = WORK / "control" / name / "output.txt"
    return output.read_text().split()[1] if output.exists() else "MISSING"


def run():
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir()
    shutil.copy(FORMAL / "seq.mcy", WORK / "config.mcy")
    shutil.copy(ROOT / "src" / "golem.v", WORK / "golem.v")
    start = time.time()
    subprocess.run(["mcy", "init"], cwd=WORK, check=True)
    run_controls()
    subprocess.run(["mcy", "run", f"-j{os.cpu_count()}"], cwd=WORK, check=True)
    report(round((time.time() - start) / 60))


def report(minutes=None):
    db = sqlite3.connect(WORK / "database" / "db.sqlite3")
    tags = dict(db.execute("SELECT mutation_id, tag FROM tags"))
    mutations = dict(db.execute("SELECT mutation_id, mutation FROM mutations"))
    missing = sorted(set(mutations) - set(tags))
    if missing:
        sys.exit(f"the run is incomplete, no verdict for mutants {missing}")
    controls = {name: control_verdict(name) for name in CONTROLS}
    for name, (_, _, expect) in CONTROLS.items():
        if controls[name] != expect:
            sys.exit(f"control {name} gave {controls[name]}, not {expect}: the run is not valid")
    why = json.loads(EXPLANATIONS.read_text()) if EXPLANATIONS.exists() else {}
    # `mutate -none` is the unmutated block: it must survive, as equivalent, and is not counted.
    control = [i for i, m in mutations.items() if "-mode none" in m]
    for i in control:
        if tags[i] != "EQUIVALENT":
            sys.exit(f"the unmutated block was tagged {tags[i]}: the run is not valid")
    count = {}
    rows = []
    unexplained = []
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
                unexplained.append(i)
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
        "wall_clock_minutes": minutes, "cores": os.cpu_count(),
        "proof_timeout_seconds": PROOF_TIMEOUT,
    }
    RESULTS.write_text(json.dumps(
        {"summary": summary, "controls": controls, "mutants": rows}, indent=1) + "\n")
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
    if unexplained:
        sys.exit(f"survivors without an explanation: {unexplained}")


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
