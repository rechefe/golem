#!/usr/bin/env python3
"""Structural checks of spec/top.md on tt_um_rechefe_golem (issue #248), run by top.sby [struct].

elab.json   the generated Verilog after `proc; flatten`, nothing optimised (TOP-LAT-001)
synth.json  after `synth -flatten`
plain.json  synth.json after `dfflegalize` to plain D flip-flops, so an enable or a synchronous
            reset is a gate in front of D, as in a library with no such pin
hier.json   the top module with its blocks left as instances (the TOP-PIN-* connections)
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
    def __init__(self, path, name=TOP):
        module = json.loads(Path(path).read_text())["modules"][name]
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

    # The loop above is stricter than TOP-RST-006, on purpose: `clear` wired to a protocol pin's
    # chain stages, which that requirement allows, is a gate in front of D here and fails.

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


def rst_second_stage(net):
    """(bit, ok): the Q of the second flip-flop behind rst_n."""
    (bit,) = net.ports["rst_n"]["bits"]
    for _ in range(2):
        readers = net.readers.get(bit, [])
        if len(readers) != 1 or not net.is_ff_d(readers[0]):
            check(False, "TOP-RST-001/TOP-SYN-002", f"rst_n is not two flip-flops in a row: {readers}")
            return bit, False
        bit = net.pin(readers[0][0], "Q")
    return bit, True


def check_block_clears(hier_json):
    """TOP-RST-001: one `clear`, the second rst_n stage inverted, drives every block at any depth."""
    modules = json.loads(Path(hier_json).read_text())["modules"]
    top = Netlist(hier_json)
    stage, ok = rst_second_stage(top)
    if not ok:
        return
    readers = top.readers.get(stage, [])
    inverter = len(readers) == 1 and readers[0][0] is not None \
        and top.cells[readers[0][0]]["type"] in ("$not", "$logic_not") and readers[0][1] == "A"
    check(inverter, "TOP-RST-001", f"the second rst_n stage is read by {readers}, not by one inverter")
    if not inverter:
        return

    def visit(net, path, clear):
        for name, cell in net.cells.items():
            kind = cell["type"]
            if kind not in modules:
                continue
            got = cell["connections"].get("clear")
            check(got == [clear], "TOP-RST-001",
                  f"{path}{name} ({kind}): clear is {got}, not its parent's clear [{clear}]")
            if "clear" in modules[kind]["ports"]:
                (inner,) = modules[kind]["ports"]["clear"]["bits"]
                visit(Netlist(hier_json, kind), f"{path}{name}.", inner)

    visit(top, "", top.pin(readers[0][0], "Y"))


def check_no_stored_reset(plain):
    """TOP-RST-001, no second reset: no flip-flop stores a function of the synchronised rst_n alone."""
    stage, ok = rst_second_stage(plain)
    if not ok:
        return
    for ff in (c for c in plain.cells if plain.is_ff(c)):
        seen, todo, from_reset, other = set(), [plain.pin(ff, "D")], False, False
        while todo:
            bit = todo.pop()
            if bit == stage:
                from_reset = True
            elif not isinstance(bit, str) and bit not in seen:  # str: a constant
                seen.add(bit)
                driver = plain.drivers.get(bit)
                if driver is None or plain.is_ff(driver[0]):
                    other = True
                else:
                    cell = plain.cells[driver[0]]
                    todo += [b for p, bits in cell["connections"].items()
                             if cell["port_directions"][p] == "input" for b in bits]
        check(other or not from_reset, "TOP-RST-001", f"{ff} stores a delayed copy of the reset")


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


def check_wiring(hier):
    """The TOP-PIN-* clauses about which block a pin is connected to."""
    instances = {c["type"]: c["connections"] for c in hier.cells.values() if c["type"].startswith("golem_")}
    hst, array = instances["golem_hst"], instances["golem_seq_array"]
    port = {name: p["bits"] for name, p in hier.ports.items()}
    inside = {name for name, c in hier.cells.items() if c["type"].startswith("golem_")}

    def sources(bit):
        """The top's input port bits behind `bit`, through the top's own gates and flip-flops."""
        inputs = {b: f"{n}[{i}]" for n in ("ui_in", "uio_in") for i, b in enumerate(port[n])}
        seen, todo, found = set(), [bit], set()
        while todo:
            bit = todo.pop()
            if bit in seen:
                continue
            seen.add(bit)
            if bit in inputs:
                found.add(inputs[bit])
            driver = hier.drivers.get(bit)
            if driver and driver[0] not in inside:
                cell = hier.cells[driver[0]]
                todo += [b for p, bits in cell["connections"].items() if p != "CLK"
                         and cell["port_directions"][p] == "input" for b in bits]
        return found

    def sinks(bit):
        """The block inputs and top outputs that `bit` reaches through the top's own cells."""
        seen, todo, found = set(), [bit], set()
        while todo:
            bit = todo.pop()
            if bit in seen:
                continue
            seen.add(bit)
            for cell, name in hier.readers.get(bit, []):
                if cell is None:
                    found.add(name)
                elif cell in inside:
                    found.add(f"{hier.cells[cell]['type']}.{name}")
                else:
                    c = hier.cells[cell]
                    todo += [b for p, bits in c["connections"].items()
                             if c["port_directions"][p] == "output" for b in bits]
        return found

    for pin, name in enumerate(("csn", "sck", "mosi")):
        check(sources(hst[name][0]) == {f"ui_in[{pin}]"}, "TOP-PIN-002",
              f"golem_hst.{name} comes from {sources(hst[name][0])}")
        check(sinks(port["ui_in"][pin]) == {f"golem_hst.{name}"}, "TOP-PIN-002",
              f"ui_in[{pin}] reaches {sinks(port['ui_in'][pin])}")
    check(port["uo_out"][3] == hst["miso"][0], "TOP-PIN-002", "uo_out[3] is not golem_hst.miso")
    check(port["uo_out"][0] == hst["attn"][0], "TOP-PIN-003", "uo_out[0] is not golem_hst.attn")
    check(sinks(hst["attn"][0]) == {"uo_out"}, "TOP-PIN-003", f"attn reaches {sinks(hst['attn'][0])}")
    check(sum(b == hst["attn"][0] for n in ("uo_out", "uio_out", "uio_oe") for b in port[n]) == 1,
          "TOP-PIN-003", "attn is on several pins")

    check(port["uio_out"] == array["pin_out"][:8], "TOP-PIN-004", "uio_out is not the pin array's")
    check(port["uio_oe"] == array["pin_oe"], "TOP-PIN-004", "uio_oe is not the pin array's")
    check([port["uo_out"][i] for i in (1, 2, 4, 5, 6, 7)] == array["pin_out"][8:], "TOP-PIN-006",
          "uo_out[7:4],[2:1] are not pin array outputs 8..13")

    # Input pin space: 0..7 = uio_in[0..7], 8..12 = ui_in[3..7] (SEQ-PIN-001).
    pads = [f"uio_in[{i}]" for i in range(8)] + [f"ui_in[{i}]" for i in range(3, 8)]
    for index, (pad, bit) in enumerate(zip(pads, array["prot_in"], strict=True)):
        requirement = "TOP-PIN-004" if pad.startswith("uio") else "TOP-PIN-005"
        check(sources(bit) == {pad}, f"{requirement}/TOP-SYN-003",
              f"pin array input {index} comes from {sources(bit)}, not {pad}")
        name, i = pad[:-1].split("[")
        reached = sinks(port[name][int(i)])
        check(reached == {"golem_seq_array.prot_in"}, requirement, f"{pad} reaches {reached}")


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
    elab_json, synth_json, plain_json, hier_json, verilog, formal = sys.argv[1:]
    synth, plain = Netlist(synth_json), Netlist(plain_json)
    check_clocks(synth)
    check_synchronisers(plain, synth)
    check_registered_outputs(Netlist(elab_json))
    check_wiring(Netlist(hier_json))
    check_block_clears(hier_json)
    check_no_stored_reset(plain)
    check_ena(synth, Path(verilog).read_text())
    check_formal_jobs(Path(formal))
    for failure in FAILURES[:40]:
        print(f"FAIL {failure}")
    print(f"top_netlist: {len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
