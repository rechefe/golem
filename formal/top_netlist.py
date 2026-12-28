#!/usr/bin/env python3
"""Structural checks of spec/top.md on tt_um_rechefe_golem (issue #248), run by top.sby [struct].

elab.json   the generated Verilog after `proc; flatten`, nothing optimised (TOP-LAT-001)
synth.json  after `synth -flatten`
plain.json  synth.json after `dfflegalize` to plain D flip-flops, so an enable or a synchronous
            reset is a gate in front of D, as in a library with no such pin
"""

import json
import re
import sys
from pathlib import Path

TOP = "tt_um_rechefe_golem"
FAILURES = []


def check(ok, requirement, message):
    if not ok:
        FAILURES.append(f"{requirement}: {message}")


class Netlist:
    def __init__(self, path):
        module = json.loads(Path(path).read_text())["modules"][TOP]
        self.ports = module["ports"]
        self.cells = {n: c for n, c in module["cells"].items() if c["type"] != "$scopeinfo"}
        self.drivers = {}  # net bit -> (cell, port)
        self.readers = {}  # net bit -> [(cell or None for an output port, port)]
        for name, cell in self.cells.items():
            for port, bits in cell["connections"].items():
                for bit in bits:
                    if cell["port_directions"][port] == "output":
                        self.drivers[bit] = (name, port)
                    else:
                        self.readers.setdefault(bit, []).append((name, port))
        for name, port in self.ports.items():
            if port["direction"] == "output":
                for bit in port["bits"]:
                    self.readers.setdefault(bit, []).append((None, name))

    def is_ff(self, cell):
        return re.search(r"ff|latch|\$_SR_", self.cells[cell]["type"], re.I) is not None

    def pin(self, cell, port):
        (bit,) = self.cells[cell]["connections"][port]
        return bit

    def is_ff_d(self, reader):
        cell, port = reader
        return cell is not None and port == "D" and self.is_ff(cell)

    def cone(self, bit):
        """Every net bit with a combinational path to `bit`, itself included."""
        seen, todo = set(), [bit]
        while todo:
            bit = todo.pop()
            if bit in seen:
                continue
            seen.add(bit)
            if bit in self.drivers and not self.is_ff(self.drivers[bit][0]):
                cell = self.cells[self.drivers[bit][0]]
                for port, bits in cell["connections"].items():
                    if cell["port_directions"][port] == "input":
                        todo.extend(bits)
        return seen


def external_bits(net):
    for name in ("ui_in", "uio_in", "rst_n"):
        for index, bit in enumerate(net.ports[name]["bits"]):
            yield f"{name}[{index}]", bit


def check_clocks(net):
    ffs = [c for c in net.cells if net.is_ff(c)]
    check(len(ffs) > 0, "TOP-CLK-001", "no flip-flop found")
    (clk,) = net.ports["clk"]["bits"]
    # Rising-edge D flip-flops with at most a synchronous reset and a clock enable.
    synchronous = re.compile(r"\$_(DFF_P|DFFE_P[PN]|SDFF_P[PN][01]|SDFF(E|CE)_P[PN][01][PN])_")
    for ff in ffs:
        kind = net.cells[ff]["type"]
        check(synchronous.fullmatch(kind) is not None, "TOP-CLK-001/TOP-CLK-003",
              f"{ff} is a {kind}: not a rising-edge flip-flop without asynchronous set/reset")
        check(net.cells[ff]["connections"].get("C") == [clk], "TOP-CLK-001",
              f"{ff} is not clocked by the clk port")
    for cell, port in net.readers.get(clk, []):
        check(cell is not None and port == "C" and net.is_ff(cell), "TOP-CLK-001",
              f"clk is read by {cell or 'an output port'}.{port}: a gated or derived clock")

    external = {bit: name for name, bit in external_bits(net)}
    controls = {net.pin(ff, p) for ff in ffs for p in ("C", "E", "R", "S")
                if p in net.cells[ff]["connections"]}
    for control in controls:
        for bit in net.cone(control) & external.keys():
            check(False, "TOP-CLK-003",
                  f"{external[bit]} reaches a flip-flop clock, enable or set/reset pin")


def check_synchronisers(net, synth):
    for ff in (c for c in net.cells if net.is_ff(c)):
        check(net.cells[ff]["type"] == "$_DFF_P_", "TOP-SYN-001",
              f"legalised netlist still holds a {net.cells[ff]['type']}")

    first_stage = {}
    for name, bit in external_bits(net):
        readers = net.readers.get(bit, [])
        check(len(readers) > 0, "TOP-SYN-001", f"{name} is read by nothing")
        for cell, port in readers:
            check(net.is_ff_d((cell, port)), "TOP-SYN-001/TOP-SYN-005",
                  f"{name} reaches {cell or 'an output port'}.{port} with no flip-flop D first")
        first_stage[name] = [cell for cell, port in readers if net.is_ff_d((cell, port))]

    # TOP-SYN-002: exactly two flip-flops, with nothing between them, then the first reader.
    for name in ("ui_in[0]", "ui_in[1]", "ui_in[2]", "rst_n[0]"):
        check(len(first_stage[name]) == 1, "TOP-SYN-002", f"{name} has {len(first_stage[name])} chains")
        for ff1 in first_stage[name]:
            after1 = net.readers.get(net.pin(ff1, "Q"), [])
            check(len(after1) == 1 and net.is_ff_d(after1[0]), "TOP-SYN-002",
                  f"{name}: the first stage's Q is read by {after1}, not by one second stage")
            for ff2, _ in filter(net.is_ff_d, after1):
                after2 = net.readers.get(net.pin(ff2, "Q"), [])
                check(any(cell is not None and not net.is_ff_d((cell, port)) for cell, port in after2),
                      "TOP-SYN-002", f"{name}: nothing combinational reads the second stage")
                if name == "rst_n[0]":
                    for ff in (ff1, ff2):
                        kind = synth.cells.get(ff, {}).get("type")
                        check(kind == "$_DFF_P_", "TOP-RST-006/TOP-RST-001",
                              f"rst_n synchroniser stage {ff} is {kind}: set, reset or enable")

    # TOP-SYN-005: on the depth-selectable pins too, the second stage takes the first one's Q as is.
    for name, ff1s in first_stage.items():
        if name.startswith(("uio_in", "ui_in")):
            for ff1 in ff1s:
                check(any(map(net.is_ff_d, net.readers.get(net.pin(ff1, "Q"), []))),
                      "TOP-SYN-005", f"{name}: a cell sits between the two synchroniser stages")


def check_registered_outputs(elab):
    for name in ("uo_out", "uio_out", "uio_oe"):
        for index, bit in enumerate(elab.ports[name]["bits"]):
            driver = elab.drivers.get(bit)
            check(driver is not None and driver[1] == "Q" and elab.is_ff(driver[0]), "TOP-LAT-001",
                  f"{name}[{index}] is not driven directly by a flip-flop: {driver or bit}")


def check_ena(synth, source):
    (bit,) = synth.ports["ena"]["bits"]
    check(not synth.readers.get(bit), "TOP-ENA-001", f"ena is read: {synth.readers.get(bit)}")
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", source, flags=re.S)
    header = re.search(rf"\bmodule\s+{TOP}\b[^;]*;", text)
    check(header is not None and re.search(r"\bena\b", header[0]) is not None, "TOP-ENA-001",
          f"ena is not in the port list of {TOP}")
    if header is not None:
        body = text[header.end():text.index("endmodule", header.end())]
        body = re.sub(r"\binput\s+(wire\s+)?ena\s*;", " ", body, count=1)
        rest = text[:header.start()] + body + text[text.index("endmodule", header.end()):]
        check(re.search(r"\bena\b", rest) is None, "TOP-ENA-001",
              "ena appears outside the top module's port list and declaration")


def check_formal_jobs(formal):
    """TOP-CLK-001: every assertion in formal/ is in a `mode prove` job, with one clock."""
    jobs = sorted(formal.glob("*.sby")) + sorted(formal.glob("emet/generated/*.sby"))
    check(len(jobs) > 0, "TOP-CLK-001", f"no .sby job under {formal.resolve()}")
    proven = set()
    for job in jobs:
        text = re.sub(r"#[^\n]*", "", job.read_text())
        check("multiclock" not in text, "TOP-CLK-001", f"{job.name} assumes several clocks")
        modes = set(re.findall(r"^(?:[\w~]+:\s*)?mode\s+(\w+)", text, re.M))
        check(modes <= {"prove", "cover", "prep"}, "TOP-CLK-001", f"{job.name} has modes {modes}")
        if "prove" in modes:
            files = text.split("[files]")[1].split()
            proven |= {(job.parent / f).resolve() for f in files}
    for source in sorted(formal.glob("*.v")) + sorted(formal.glob("emet/generated/*.v")):
        if re.search(r"\bassert\b", re.sub(r"/\*.*?\*/|//[^\n]*", " ", source.read_text(), flags=re.S)):
            check(source.resolve() in proven, "TOP-CLK-001",
                  f"{source.name} asserts, and no `mode prove` job reads it")


def main():
    elab_json, synth_json, plain_json, verilog, formal = sys.argv[1:]
    synth, plain = Netlist(synth_json), Netlist(plain_json)
    check_clocks(synth)
    check_synchronisers(plain, synth)
    check_registered_outputs(Netlist(elab_json))
    check_ena(synth, Path(verilog).read_text())
    check_formal_jobs(Path(formal))
    for failure in FAILURES[:40]:
        print(f"FAIL {failure}")
    print(f"top_netlist: {len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
