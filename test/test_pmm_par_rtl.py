# SPDX-License-Identifier: Apache-2.0
"""RTL-vs-model comparison of `golem_pmm` wired to `golem_seq_array` (spec/pmm.md's
`PMM-PAR-002`, `PMM-PAR-003`, `PMM-PAR-004`), issue #191, driven through
`test/tb_pmm_seq.v`'s combined instantiation (see that file's docstring for why this pairing
needs both modules instead of `golem_pmm` alone -- `test_pmm_rtl.py`'s).

Only sequencer 0 ever runs; sequencers 1-3 stay inert throughout (`run_s1..3` = 0), the same
single-sequencer shape `test_seq_rst001_rtl.py` uses. `seq_model.py`'s `SeqBlock` is stepped
with the same stimulus every edge and compared against the RTL on `pc`, `stall` and `instr`
from edge 2 on (`SEQ-RST-006` excludes edge 1), the same edge convention
`test_seq_rst001_rtl.py` establishes (sample after `FallingEdge`, which is also when
`seq_model.py`'s `step` reports "architectural state after this edge").

This file is where `PMM-MEM-002`'s "the reference model of `SEQ-EXE-006`, which reads its
memory combinationally at the same edge, **agrees with the RTL** on `pc` and `instr` at every
edge" clause is discharged: `_step` drives both with identical stimulus and compares
`pc_s0` and `instr_s0` against the model at every edge it advances, the write edges of a
reload included. No model-only test can check that clause -- `test_seq_model.py`'s
`test_pmm_mem_002_*` checks the model's combinational read against an independently written
program, which is the Statement, not the agreement -- and no DUT-only test can either.
Sequencers 1-3's `instr` is deliberately left out of the comparison: their memories are never
written here, so the RTL reads `x` out of them (`PMM-RST-001`: no reset contents) while the
model reads its own zero-filled stub -- a difference `spec/pmm.md` expressly does not
constrain.

Reaching a chosen parked word is done by actually *running* the sequencer there through a
self-written program (words 0..6 a straight walk, word 7 a self-`jmp`), not by poking state
directly -- there is no RTL port for that -- so the run-up itself is also an edge-by-edge
check that the model and the RTL agree before any park-and-reload begins.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seq_model import SeqBlock, SeqConfig  # noqa: E402
from test_seq_rtl import decode_cfg_wdata, encode_cfg_wdata  # noqa: E402

CLOCK_NS = 20
N = 4
WORDS = 32

# Opcode encoders (SEQ-ENC-002's table), the same shapes test_seq_model.py's use.


def jmp(addr, cond=0):
    return (0 << 13) | (((cond & 0x7) << 5) | (addr & 0x1F))


def setop(dst, imm):
    return (7 << 13) | (((dst & 0x7) << 5) | (imm & 0x1F))


def irq(clear_bit, wait_bit, i):
    return (6 << 13) | (((clear_bit & 1) << 7) | ((wait_bit & 1) << 6) | ((i & 0x7) << 3))


def _pack(bits):
    return sum(b << i for i, b in enumerate(bits))


def _idle_other_sequencers(dut):
    for s in (1, 2, 3):
        getattr(dut, f"run_s{s}").value = 0
        getattr(dut, f"srst_s{s}").value = 0
        getattr(dut, f"tick_en_s{s}").value = 0
        getattr(dut, f"cfg_we_s{s}").value = 0
        getattr(dut, f"cfg_wdata_s{s}").value = 0
        getattr(dut, f"tx_data_s{s}").value = 0
        getattr(dut, f"tx_empty_s{s}").value = 1
        getattr(dut, f"rx_full_s{s}").value = 0
    dut.mac_flags.value = 0
    dut.mac_crc.value = 0
    dut.irq_host_clr.value = 0
    dut.prot_in.value = 0
    dut.pin_cfg_we.value = 0
    dut.pin_cfg_wdata.value = 0
    dut.cfg_we_s0.value = 0
    dut.cfg_wdata_s0.value = 0
    dut.tx_data_s0.value = 0
    dut.tx_empty_s0.value = 1
    dut.rx_full_s0.value = 0


async def _reset(dut):
    """Takes the DUT through `SEQ-RST-006`'s three `clear` edges with every input idle and
    returns a fresh model in the same state. Does **not** touch the clock, so a test that
    restarts the sequencer mid-run leaves the one clock driver `_start` installed running (two
    `cocotb.start_soon(Clock(...).start())` on one signal would be two drivers on it).
    Instruction memory survives `clear` on the DUT (`PMM-RST-001`) while the fresh model starts
    zero-filled, so the two agree on `instr` only from the first write edge of the next load
    on -- which is where `_write_program` resumes the comparison."""
    dut.clear.value = 1
    dut.run_s0.value = 0
    dut.srst_s0.value = 0
    dut.tick_en_s0.value = 0
    dut.pmem_waddr.value = 0
    dut.pmem_wdata.value = 0
    dut.pmem_we.value = 0
    _idle_other_sequencers(dut)
    model = SeqBlock()
    for _ in range(3):  # SEQ-RST-006's anchor: three clear edges before anything else.
        model.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={},
                   tx_data=[0] * N, tx_empty=[1] * N, rx_full=[0] * N,
                   mac_flags=0, mac_crc=0, irq_host_clr=0)
        await RisingEdge(dut.clock)
        await FallingEdge(dut.clock)
    dut.clear.value = 0
    return model


async def _start(dut):
    """`_reset` plus the one clock driver of the whole test."""
    cocotb.start_soon(Clock(dut.clock, CLOCK_NS, unit="ns").start())
    return await _reset(dut)


async def _step(dut, model, run0=0, tick_en0=0, srst0=0, pmem_waddr=0, pmem_we=0, pmem_wdata=0,
                cfg_wdata0=None):
    """Advances both the DUT and the model by one edge with identical stimulus on sequencer
    0 (sequencers 1-3 stay inert); returns `(pc, stall, model_out)` sampled/computed after the
    edge. `cfg_wdata0`, if given, is a configuration write to sequencer 0 at this edge.

    `PMM-MEM-002`: `pc_s0` and `instr_s0` are compared against the model here, at every edge,
    this suite being the only place the two can be compared at all (module docstring). The
    `instr` resolvability assertion that it resolves is not decoration: before sequencer 0's memory
    has ever been written the RTL reads `x` there, and `int()` of an `x` raises rather than
    compares, so a caller stepping outside a loaded window would hide the comparison instead of
    failing it."""
    dut.run_s0.value = run0
    dut.tick_en_s0.value = tick_en0
    dut.srst_s0.value = srst0
    dut.pmem_waddr.value = pmem_waddr
    dut.pmem_we.value = pmem_we
    dut.pmem_wdata.value = pmem_wdata
    dut.cfg_we_s0.value = int(cfg_wdata0 is not None)
    dut.cfg_wdata_s0.value = cfg_wdata0 or 0

    def write_cfg(block):
        block.cfg[0] = SeqConfig(**decode_cfg_wdata(cfg_wdata0))

    model_out = model.step(
        cfg_write=None if cfg_wdata0 is None else write_cfg,
        clear=0, run=[run0, 0, 0, 0], tick_en=[tick_en0, 0, 0, 0], srst=[srst0, 0, 0, 0],
        prot_in={}, tx_data=[0] * N, tx_empty=[1] * N, rx_full=[0] * N,
        mac_flags=0, mac_crc=0, irq_host_clr=0,
        pmem_waddr=pmem_waddr, pmem_we=pmem_we, pmem_wdata=pmem_wdata,
    )
    await RisingEdge(dut.clock)
    await FallingEdge(dut.clock)
    pc = int(dut.pc_s0.value)
    assert pc == model_out["pc"][0], f"PMM-MEM-002: pc_s0 = {pc}, model = {model_out['pc'][0]}"
    instr = dut.instr_s0.value
    assert instr.is_resolvable, (
        "instr_s0 is x: sequencer 0's memory has not been loaded, so this edge is outside the"
        " window PMM-MEM-002's RTL-vs-model agreement is defined over")
    assert int(instr) == model_out["instr"][0], (
        f"PMM-MEM-002: instr_s0 = {int(instr):#06x}, model = {model_out['instr'][0]:#06x}"
        f" at pc = {pc}")
    return pc, int(dut.stall_s0.value), model_out


async def _write_program(dut, model, prog):
    """Loads `prog` into sequencer 0's memory one write edge at a time, through the real load
    path on the DUT and through `step`'s own `pmem_*` arguments on the model -- the same write
    edge on both, so the two memories hold the same contents after every edge of the load and
    `_step`'s `instr` comparison holds throughout it (`PMM-MEM-002`, `PMM-LD-001`).
    `load_program`'s bulk form is deliberately *not* used here: it would put the whole program
    into the model at once while the DUT took it word by word, and the two would then genuinely
    disagree on `instr` for the length of every load window.

    PMM-RST-002: every test loads all 32 words of sequencer 0 through here before `run_s0` rises,
    which is its anchor. Sequencers 1-3 never run, so no word of theirs is read by an
    instruction."""
    for w, word in enumerate(prog):
        await _step(dut, model, pmem_waddr=w, pmem_we=1, pmem_wdata=word)


async def _run_to_parked_word(dut, model, parked_word):
    """Word 0..parked_word-1 walk straight through (`jmp always, w+1`), word `parked_word` is
    a self-`jmp` (the park spin, PMM-PAR-001's Note). Runs sequencer 0 from reset until it is
    spinning on `parked_word`, checking the DUT against the model at every edge of the
    run-up, then parks it (`run_s0` = 0) at the next edge."""
    prog = [jmp(w + 1) for w in range(WORDS)]
    prog[parked_word] = jmp(parked_word)
    await _write_program(dut, model, prog)
    for edge in range(parked_word + 1):
        pc, stall, model_out = await _step(dut, model, run0=1, tick_en0=1)
        assert pc == model_out["pc"][0], edge
        assert stall == model_out["stall"][0], edge
    assert pc == parked_word
    pc, stall, model_out = await _step(dut, model, run0=0, tick_en0=1)  # park.
    assert pc == parked_word == model_out["pc"][0]
    return prog


@cocotb.test()
async def test_pmm_par_002_reload_over_a_parked_sequencer_is_atomic(dut):
    """PMM-PAR-002: parked at word 7, reloaded with a full 32-word phase over a randomised
    burst/gap shape, `tick_en` = 1 throughout -- `pc` holds and `stall` is `4'b0000`
    (SEQ-EXE-004, SEQ-EXE-005) at every edge of the window, matching the model -- and the
    first instruction applied once `RUN[0]` rises again is a word of the reloaded phase."""
    model = await _start(dut)
    parked_word = 7
    await _run_to_parked_word(dut, model, parked_word)

    new_prog = [setop(2, k) for k in range(WORDS)]
    rng = random.Random(191002)
    w = 0
    while w < WORDS:
        burst = rng.randint(1, WORDS - w)
        for _ in range(burst):
            pc, stall, model_out = await _step(
                dut, model, tick_en0=1, pmem_waddr=w, pmem_we=1, pmem_wdata=new_prog[w])
            assert pc == parked_word == model_out["pc"][0], w
            assert stall == 0 and model_out["stall"][0] == 0, w
            w += 1
        for _ in range(rng.randint(0, 3)):
            pc, stall, model_out = await _step(dut, model, tick_en0=1)
            assert pc == parked_word == model_out["pc"][0]
            assert stall == 0 and model_out["stall"][0] == 0

    pc, stall, model_out = await _step(dut, model, run0=1, tick_en0=1)  # RUN[0] rises.
    assert pc == parked_word + 1 == model_out["pc"][0]  # word 7 of the *new* program applied.


@cocotb.test()
async def test_pmm_par_003_resume_address(dut):
    """PMM-PAR-003: parked at word 7 and reloaded, resumes at word 7 via `RUN` alone, and at
    word 0 via the `SRST[0]` = 1, load, `SRST[0]` = 0, `RUN[0]` = 1 sequence -- compared
    against the model on `pc` at every edge of both routes. Each reloaded program's word 7
    (respectively word 0) is an unconditional `jmp` to a distinctive target address (20, 21)
    that no other word jumps to, so the *one* post-resume edge at which `pc` lands there
    identifies which word was the first applied, directly -- `pc` itself is "architectural
    state after this edge" (`seq_model.py`'s `step` docstring), i.e. after that first applied
    instruction, not the PC it was applied *at*."""
    model = await _start(dut)
    await _run_to_parked_word(dut, model, 7)
    new_prog = [jmp(w) for w in range(WORDS)]  # every other word a harmless self-loop.
    new_prog[7] = jmp(20)
    await _write_program(dut, model, new_prog)
    pc, _, model_out = await _step(dut, model, run0=1, tick_en0=1)
    assert pc == 20 == model_out["pc"][0]  # RUN alone: resumed at 7, jumped to 20 from there.

    model2 = await _reset(dut)  # restart from reset without a second clock driver on `clock`.
    await _run_to_parked_word(dut, model2, 7)
    pc, _, model_out = await _step(dut, model2, srst0=1, tick_en0=1)
    # SEQ-RST-007: PC resets to 0 at the very first edge `srst[0]` = 1 is sampled -- the same
    # one-edge latency `clear` has -- so this edge already reports 0, not the parked 7.
    assert pc == 0 == model_out["pc"][0]
    new_prog2 = [jmp(w) for w in range(WORDS)]
    new_prog2[0] = jmp(21)
    for w, word in enumerate(new_prog2):  # the load, write edge by write edge on both (no bulk
        pc, _, model_out = await _step(   # `load_program`: see `_write_program`'s docstring).
            dut, model2, srst0=1, tick_en0=1, pmem_waddr=w, pmem_we=1, pmem_wdata=word)
    pc, _, model_out = await _step(dut, model2, srst0=0, tick_en0=1)
    assert pc == 0 == model_out["pc"][0]  # SEQ-RST-007 put PC at 0 while srst was sampled.
    pc, _, model_out = await _step(dut, model2, run0=1, tick_en0=1)
    assert pc == 21 == model_out["pc"][0]  # resumed at 0, jumped to 21 from there -- word 0,
    # not word 7, is the one applied first through this route.


async def _par_004_leg(dut, model, x, y):
    """One park, reload and resume of `PMM-PAR-004` with `X` = `x` and `Y` = `y` held across
    the reload, read back by `jmp x!=y, 25` at the parked word."""
    parked_word = 9
    set_pins, set_pindirs = 0b0011, 0b0101
    prog = [jmp(w + 1) for w in range(WORDS)]
    prog[1] = setop(3, y)  # y on the way to the park.
    prog[2] = setop(2, x)  # x on the way to the park.
    prog[3] = irq(0, 0, 2)  # irq_flags[2] <- 1 on the way to the park.
    prog[4] = setop(1, set_pindirs)  # pin_oe and pin_out non-zero on the way to the park.
    prog[5] = setop(0, set_pins)
    prog[parked_word] = jmp(parked_word)
    await _write_program(dut, model, prog)
    # SET_WIDTH resets to 0 (SEQ-RST-003), so the two `set`s above need a group configured.
    cfg = dict(vars(SeqConfig()), SET_BASE=0, SET_WIDTH=4)
    await _step(dut, model, cfg_wdata0=encode_cfg_wdata(cfg))
    for edge in range(parked_word + 1):
        pc, stall, model_out = await _step(dut, model, run0=1, tick_en0=1)
        assert pc == model_out["pc"][0], edge
    pc, _, model_out = await _step(dut, model, run0=0, tick_en0=1)  # park.
    assert pc == parked_word == model_out["pc"][0]
    irq_before, pin_out_before, pin_oe_before = (
        int(dut.irq_flags.value), int(dut.pin_out.value), int(dut.pin_oe.value))
    assert irq_before == _pack(model_out["irq_flags"]) == 1 << 2
    # Non-zero, so that the unchanged-across-the-reload checks below have something to hold.
    assert pin_out_before == model_out["pin_out"] == set_pins
    assert pin_oe_before == model_out["pin_oe"] == set_pindirs

    # The reloaded phase's *first applied* instruction is its word `parked_word`, not its word
    # 0 (PMM-PAR-003: resume is at the PC held while parked), and that is the word that reads
    # X and Y back. Word 25 is a self-`jmp`, so a taken branch sticks rather than washing out.
    new_prog = [setop(2, w) for w in range(WORDS)]
    new_prog[parked_word] = jmp(25, 4)
    new_prog[25] = jmp(25)
    await _write_program(dut, model, new_prog)
    assert int(dut.irq_flags.value) == irq_before
    assert int(dut.pin_out.value) == pin_out_before
    assert int(dut.pin_oe.value) == pin_oe_before

    first = 25 if x != y else parked_word + 1
    second = 25 if x != y else parked_word + 2
    pc, _, model_out = await _step(dut, model, run0=1, tick_en0=1)  # RUN[0] rises: word 9.
    assert pc == first == model_out["pc"][0], (x, y)
    pc, _, model_out = await _step(dut, model, run0=1, tick_en0=1)
    assert pc == second == model_out["pc"][0], (x, y)
    assert int(dut.irq_flags.value) == irq_before  # unaffected by the resumed program's own
    # instructions, since nothing in `new_prog` writes IRQ or a pin -- confirms the reload, not
    # merely the resume, left them alone.
    assert int(dut.pin_out.value) == pin_out_before
    assert int(dut.pin_oe.value) == pin_oe_before


@cocotb.test()
async def test_pmm_par_004_reload_writes_no_state_but_instruction_memory(dut):
    """PMM-PAR-004: a write edge changes one word of instruction memory and nothing else.
    `X` and `Y`, set on the way to the park, survive a full reload while parked and are read
    back by the reloaded phase's own first applied instruction -- a `jmp x!=y, 25`
    (`SEQ-JMP-002`'s `cond` = `3'd4`) placed at the parked word, which `pc_s0` reports
    directly (`X` and `Y` reach no port of `golem_seq_array`, so this is `PMM-PAR-004`'s "read
    back by the next phase's own instructions" in the one form `pc` can carry). Two legs: with
    `X` = `Y` the branch must *not* be taken, which a reload that moved either register would
    break; with `X` != `Y` it must be taken, which a reload that moved both to one value (both
    to 0, say) would break. `irq_flags`, `pin_out` and `pin_oe` -- direct outputs, all non-zero
    at the park -- are unchanged across the reload and across the resume too."""
    model = await _start(dut)
    await _par_004_leg(dut, model, 11, 11)
    model = await _reset(dut)
    await _par_004_leg(dut, model, 11, 22)
