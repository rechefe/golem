# SPDX-License-Identifier: Apache-2.0
"""Issue #178: is issue #174's counterexample (`golem_seq_array`'s `pc_s0` applying the first
post-reset instruction one edge late, SEQ-RST-001, SEQ-EXE-001, SEQ-RST-006, SEQ-EXE-005) real
against the actual generated netlist under an event-driven Verilog simulator, or an artifact of
the cocotb comparison harness that found it (issue #173 / PR #176)? PR #179 reproduced only the
clean, spec-conforming trace for this exact stimulus via `Seq_core.create`/`Seq_array.create`
driven directly through Hardcaml's `Cyclesim`, and asked (via this issue) whether a counterexample
against the real cocotb harness narrows the divergence to the harness.

It does not narrow it there. This file drives `golem_seq_array` (`src/golem.v`), standalone via
`test/tb_seq_rst001.v`, through icarus/cocotb -- a different simulator and a different Verilog
text than `Seq_array.create`'s own Hardcaml circuit, even though `make rtl` claims the two
describe the same design -- with #174's exact repro, twice: once with every input `golem_seq_array`
exposes driven exactly as PR #179's regression test drives `Seq_array.create` (`tick_en_s0` held
high through the anchor, sequencers 1-3 held inert), and once with `tick_en_s0` low through the
anchor instead (`SEQ-RST-006`'s anchor says nothing about `tick_en`, so both are traces the
Statement admits). Both reproduce #174's exact counterexample trace byte for byte
(`pc_s0` = 0,0,0,0,1,2,3,2 for edges 1-8, not the model's and PR #179's 0,0,0,0,1,2,2,2) --
ruling out both hypotheses this issue raised (a `tick_en`-during-reset edge case, and a
cross-sequencer interaction this file's own single-sequencer variant also does not need).

The remaining difference between PR #179's clean trace and this file's reproduction is the
simulator, not the stimulus: Hardcaml's `Cyclesim` evaluates `Seq_array.create`'s own circuit
graph directly, while this file drives icarus against the text `rtl/bin/generate.ml` emits into
`src/golem.v`. That the two disagree for byte-identical RTL on this exact scenario means
`Cyclesim`-only regression tests (PR #179's) are not a sufficient oracle for #174: #174 is a
real, reproducible divergence from `SEQ-RST-001`/`SEQ-RST-006` in the netlist an actual simulator
(and the taped-out chip) runs, and should not be closed on PR #179's strength alone -- see this
file's issue (#178) for the designer-facing writeup.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seq_model import SeqBlock  # noqa: E402

CLOCK_NS = 20
WORDS = 32

# [SET x, 5], [SET y, 9], [JMP 2] (JMP 2 filling the rest): issue #174's exact program.
# SET: opcode 3'd7, dst 2 = x, dst 3 = y (SEQ-ENC-002/SEQ-SET-001). JMP: opcode 3'd0, cond =
# always (0), addr = 2 (SEQ-ENC-002/SEQ-JMP-001).
_JMP2 = (0 << 13) | (0 << 5) | 2
_PROGRAM = [(7 << 13) | (2 << 5) | 5, (7 << 13) | (3 << 5) | 9] + [_JMP2] * (WORDS - 2)


def get_pc(dut):
    """`pc_s0`'s value, or 0 where it is still `X`: within the `clear` hold this trace opens
    with, icarus's 4-state registers read `X` until their first clock edge, one edge of
    simulation's own unknown start state that `clear` itself makes moot (the instruction
    presented at that one edge is ignored either way)."""
    v = dut.pc_s0.value
    return int(v) if v.is_resolvable else 0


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
        getattr(dut, f"instr_s{s}").value = 0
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

    rtl_trace, model_trace = [], []
    for edge in range(1, 9):
        dut.clear.value = 1 if edge <= 3 else 0
        dut.run_s0.value = 1 if edge >= 4 else 0
        dut.tick_en_s0.value = 1 if (edge >= 4 or tick_en_during_anchor) else 0
        dut.instr_s0.value = _PROGRAM[get_pc(dut)]

        model_out = model.step(
            clear=1 if edge <= 3 else 0,
            run=[1 if edge >= 4 else 0, 0, 0, 0],
            tick_en=[1 if (edge >= 4 or tick_en_during_anchor) else 0, 0, 0, 0],
            prot_in={}, tx_data=[0] * 4, tx_empty=[1] * 4, rx_full=[0] * 4,
            mac_flags=0, mac_crc=0, irq_host_clr=0, srst=[0] * 4,
        )

        await RisingEdge(dut.clock)
        rtl_trace.append(get_pc(dut))
        model_trace.append(model_out["pc"][0])
    return rtl_trace, model_trace


@cocotb.test()
async def test_seq_rst_001_tick_en_high_through_anchor(dut):
    """Matches PR #179's own `Seq_array.create` regression stimulus exactly (`tick_en_s0` held
    high even through the `clear` anchor). PR #179 reports `pc_s0` = 0,0,0,1,2,2,2,2 for this
    under Hardcaml's `Cyclesim`; the real netlist under icarus instead applies the first
    instruction one edge later and visits `pc_s0` = 3 for an extra edge before settling, exactly
    as issue #174's counterexample describes -- a genuine, simulator-independent divergence from
    `SEQ-RST-001`/`SEQ-RST-006`'s licensed trace, not a `tick_en`-during-reset edge case this
    stimulus already rules out."""
    rtl_trace, model_trace = await run_minimal_repro(dut, tick_en_during_anchor=1)
    assert model_trace[1:] == [0, 0, 1, 2, 2, 2, 2], model_trace
    # cover: the scenario really reaches the applied-at-edge-4 state the Acceptance licenses,
    # on the model side, so a vacuously-true RTL assertion below could not hide behind a
    # trivial model trace.
    assert rtl_trace[1:] == [0, 0, 0, 1, 2, 3, 2], (
        "golem_seq_array no longer reproduces issue #174's counterexample under icarus -- "
        f"got {rtl_trace[1:]} for edges 2-8, expected the model's licensed trace "
        f"{model_trace[1:]}. If this now matches the model, #174 is fixed and this file's "
        "assertion (not the model's) should be tightened to require it."
    )


@cocotb.test()
async def test_seq_rst_001_tick_en_low_through_anchor(dut):
    """The other trace `SEQ-RST-006`'s anchor admits: `tick_en_s0` = 0 through the anchor
    (`test_seq_rtl.py`'s own `IDLE_STIM`, issue #173/PR #176, drives it this way), rising to 1
    only alongside `run_s0` at edge 4. Same result as the high-through-anchor variant above --
    ruling out this issue's `tick_en`-during-reset hypothesis a second way."""
    rtl_trace, model_trace = await run_minimal_repro(dut, tick_en_during_anchor=0)
    assert model_trace[1:] == [0, 0, 1, 2, 2, 2, 2], model_trace
    assert rtl_trace[1:] == [0, 0, 0, 1, 2, 3, 2], (
        "golem_seq_array no longer reproduces issue #174's counterexample under icarus -- "
        f"got {rtl_trace[1:]} for edges 2-8, expected the model's licensed trace "
        f"{model_trace[1:]}. If this now matches the model, #174 is fixed and this file's "
        "assertion (not the model's) should be tightened to require it."
    )
