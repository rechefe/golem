# SPDX-License-Identifier: Apache-2.0
"""Issue #178: is issue #174's counterexample (`golem_seq_array`'s `pc_s0` applying the first
post-reset instruction one edge late, SEQ-RST-001, SEQ-EXE-001, SEQ-RST-006, SEQ-EXE-005) real
against the actual generated netlist under an event-driven Verilog simulator, or an artifact of
the cocotb comparison harness that found it (issue #173 / PR #176)? PR #179 reproduced only the
clean, spec-conforming trace for this exact stimulus via `Seq_core.create`/`Seq_array.create`
driven directly through Hardcaml's `Cyclesim`, and asked (via this issue) whether a counterexample
against the real cocotb harness narrows the divergence to the harness.

It does narrow it there: it is a harness artifact, not a netlist bug. An earlier revision of
this file sampled `pc_s0` in the same delta as the clock edge that updates it and fed the next
instruction from that same read (`await RisingEdge(dut.clock)` immediately followed by a read),
reproducing #174's exact counterexample trace. That is exactly the sampling race issue #178
itself named as a hypothesis ("a sampling-time race between when the harness reads `pc_s0` and
drives the next `instr_sN`") and PR #176's `tb_seq.v`/`test_seq_rtl.py` harness shares the same
shape of read. Once `run_minimal_repro` instead samples `pc_s0` after the clocked update has
settled (`await FallingEdge(dut.clock)`, the same half-cycle-later point `test/test.py` samples
at) and feeds `instr_s0` from that settled value, `golem_seq_array` under icarus produces the
model's own licensed trace, not #174's -- for both `tick_en` variants this file drives. The
stale read, not the netlist, explains #174's "extra edge at `pc` = 3": at a one-address-stale
feed, the design executes a different opcode than the spec-licensed trace does, and recovers
from it exactly as the arithmetic in #178's own discussion predicts.

So: `golem_seq_array` (`src/golem.v`) is spec-conforming for this exact stimulus under icarus,
Hardcaml's `Cyclesim` (PR #179) and the Python reference model all agree on the same trace, and
#174's counterexample traces to a stale-read race in the comparison harness that produced it
(issue #173 / PR #176), not to the RTL. See this file's issue (#178) for the full derivation and
#174 for the designer-facing writeup.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mac_ports import HAS_MAC  # noqa: E402
from seq_model import SeqBlock  # noqa: E402

CLOCK_NS = 20
WORDS = 32

# [SET x, 5], [SET y, 9], [JMP 2] (JMP 2 filling the rest): issue #174's exact program.
# SET: opcode 3'd7, dst 2 = x, dst 3 = y (SEQ-ENC-002/SEQ-SET-001). JMP: opcode 3'd0, cond =
# always (0), addr = 2 (SEQ-ENC-002/SEQ-JMP-001).
_JMP2 = (0 << 13) | (0 << 5) | 2
_PROGRAM = [(7 << 13) | (2 << 5) | 5, (7 << 13) | (3 << 5) | 9] + [_JMP2] * (WORDS - 2)


def get_pc(dut):
    """`pc_s0`'s value, sampled after the clocked update has settled (see `run_minimal_repro`'s
    `FallingEdge` sample point), so by the time this is ever called `clear` has already forced
    a resolvable value onto the register (`SEQ-RST-006`)."""
    return int(dut.pc_s0.value)


async def run_minimal_repro(dut, tick_en_during_anchor: int):
    """Edges 1-3 hold `clear` = 1 (`SEQ-RST-006`'s anchor); `run_s0`/`tick_en_s0` rise at edge 4
    and hold through edge 8. Sequencers 1-3 stay inert throughout (`run_s1..3` = 0), matching
    PR #179's own single-sequencer regression test. Returns the `pc_s0` trace for edges 1-8 and
    the model's own trace for the same stimulus, for the caller to compare from edge 2 on
    (`SEQ-RST-006`): with two `@cocotb.test()`s sharing one simulation, `pc_s0`'s value at
    edge 1 can still be whatever the previous test left it as (its clock task is cancelled
    between tests, but the simulation's own register state is not reset) -- the same reason
    `SEQ-RST-006` itself excludes edge 1 from its own comparison."""
    model = SeqBlock()
    model.load_program(0, _PROGRAM)
    for s in range(1, 4):
        model.load_program(s, [_JMP2] * WORDS)

    cocotb.start_soon(Clock(dut.clock, CLOCK_NS, unit="ns").start())
    dut.instr_s0.value = 0
    for s in range(1, 4):
        getattr(dut, f"instr_s{s}").value = _JMP2
        getattr(dut, f"run_s{s}").value = 0
        getattr(dut, f"tick_en_s{s}").value = 0
        getattr(dut, f"srst_s{s}").value = 0
        getattr(dut, f"cfg_we_s{s}").value = 0
        getattr(dut, f"cfg_wdata_s{s}").value = 0
        getattr(dut, f"tx_data_s{s}").value = 0
        getattr(dut, f"tx_empty_s{s}").value = 1
        getattr(dut, f"rx_full_s{s}").value = 0
    dut.srst_s0.value = 0
    dut.cfg_we_s0.value = 0
    dut.cfg_wdata_s0.value = 0
    dut.tx_data_s0.value = 0
    dut.tx_empty_s0.value = 1
    dut.rx_full_s0.value = 0
    dut.mac_flags.value = 0
    dut.mac_crc.value = 0
    dut.irq_host_clr.value = 0
    dut.prot_in.value = 0
    dut.pin_cfg_we.value = 0
    dut.pin_cfg_wdata.value = 0
    # MAC inputs at their bypass values (SEQ-MAC-001), where the netlist has the ports.
    if HAS_MAC:
        dut.irq_set.value = 0
    for s in range(4) if HAS_MAC else ():
        for name in ("claim_ref", "stf_we", "trap", "trap_pc", "chn_out_pins_drv",
                     "chn_in_bit_drv"):
            getattr(dut, f"{name}_s{s}").value = 0
        getattr(dut, f"chn_bypass_s{s}").value = 1

    rtl_trace, model_trace = [], []
    pc = 0  # pre-edge-1 pc is X; SEQ-RST-006 excludes edge 1 from comparison either way.
    for edge in range(1, 9):
        dut.clear.value = 1 if edge <= 3 else 0
        dut.run_s0.value = 1 if edge >= 4 else 0
        dut.tick_en_s0.value = 1 if (edge >= 4 or tick_en_during_anchor) else 0
        dut.instr_s0.value = _PROGRAM[pc]

        model_out = model.step(
            clear=1 if edge <= 3 else 0,
            run=[1 if edge >= 4 else 0, 0, 0, 0],
            tick_en=[1 if (edge >= 4 or tick_en_during_anchor) else 0, 0, 0, 0],
            prot_in={}, tx_data=[0] * 4, tx_empty=[1] * 4, rx_full=[0] * 4,
            mac_flags=0, mac_crc=0, irq_host_clr=0, srst=[0] * 4,
        )

        await RisingEdge(dut.clock)
        await FallingEdge(dut.clock)
        pc = get_pc(dut)
        rtl_trace.append(pc)
        model_trace.append(model_out["pc"][0])
    return rtl_trace, model_trace


@cocotb.test()
async def test_seq_rst_001_tick_en_high_through_anchor(dut):
    """Matches PR #179's own `Seq_array.create` regression stimulus exactly (`tick_en_s0` held
    high even through the `clear` anchor). PR #179 reports `pc_s0` = 0,0,0,1,2,2,2,2 for this
    under Hardcaml's `Cyclesim`; sampled after the clocked update settles (not in the same delta
    as the edge that produces it), the real netlist under icarus agrees -- `SEQ-RST-001`'s first
    post-reset instruction applies at edge 4, and `SEQ-RST-006`'s anchor licenses no earlier
    effect. Issue #174's counterexample does not reproduce here; see this file's module
    docstring."""
    rtl_trace, model_trace = await run_minimal_repro(dut, tick_en_during_anchor=1)
    assert model_trace[1:] == [0, 0, 1, 2, 2, 2, 2], model_trace
    assert rtl_trace[1:] == model_trace[1:], (
        f"golem_seq_array's pc_s0 trace {rtl_trace[1:]} diverges from the model's licensed "
        f"trace {model_trace[1:]} for edges 2-8 -- this is issue #174's counterexample "
        "reproducing against the real netlist; reopen #174 with this trace."
    )


@cocotb.test()
async def test_seq_rst_001_tick_en_low_through_anchor(dut):
    """The other trace `SEQ-RST-006`'s anchor admits: `tick_en_s0` = 0 through the anchor
    (`test_seq_rtl.py`'s own `IDLE_STIM`, issue #173/PR #176, drives it this way), rising to 1
    only alongside `run_s0` at edge 4. Same result as the high-through-anchor variant above."""
    rtl_trace, model_trace = await run_minimal_repro(dut, tick_en_during_anchor=0)
    assert model_trace[1:] == [0, 0, 1, 2, 2, 2, 2], model_trace
    assert rtl_trace[1:] == model_trace[1:], (
        f"golem_seq_array's pc_s0 trace {rtl_trace[1:]} diverges from the model's licensed "
        f"trace {model_trace[1:]} for edges 2-8 -- this is issue #174's counterexample "
        "reproducing against the real netlist; reopen #174 with this trace."
    )
