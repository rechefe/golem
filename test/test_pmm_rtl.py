# SPDX-License-Identifier: Apache-2.0
"""RTL-level cocotb tests of `golem_pmm` (spec/pmm.md, `PMM-*`), issue #191, driven through
`test/tb_pmm.v`'s standalone instantiation (see that file's docstring for why).

These drive and read only the ports `spec/pmm.md`'s Interface table names -- `pc_s0..3`,
`instr_s0..3`, `pmem_waddr`, `pmem_wdata`, `pmem_we`, `clear` -- and never the module's
internals, per this role's lane (`agents/verifier.md`: "In `src/*.v` read only module
headers"). `PMM-LD-003`'s and `PMM-PAR-*`'s composition with a *running* sequencer --
something this standalone module has no port to express, since it has no `run`/`srst` of its
own (`spec/pmm.md`'s Interface, second Note) -- is `test_pmm_par_rtl.py`'s, against
`golem_pmm` wired to `golem_seq_array`.

Every test samples after `FallingEdge`, the settled point `test/test.py` and
`test_seq_rst001_rtl.py` already sample at.

Two conventions these tests share, both consequences of driving this module alone:

- A word is read back by **driving `pc_sN` directly**, where `PMM-MEM-001`'s isolation clause
  says "read back by running each of those three before and after it". `golem_pmm` has no
  sequencer attached here and no `run` of its own, so driving `pc` is the only read this
  module offers -- and it is the stronger one for the clause in question, reaching any word in
  any order rather than only the ones a program happens to walk. The run-the-sequencer reading
  is `test_pmm_par_rtl.py`'s, where a sequencer is wired up.
- The tests in this module **share one memory**: cocotb runs them against a single
  elaboration, `clear` writes no word (`PMM-RST-001`) and the module has no other reset, so
  whatever an earlier test wrote is still there. Each test below therefore writes every word
  it reads before reading it, rather than assuming a blank memory. Those write edges are
  `PMM-RST-002`'s anchor.
"""

from __future__ import annotations

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

N = 4
WORDS = 32
CLOCK_NS = 20


def _idle(dut):
    dut.clear.value = 0
    dut.pc_s0.value = 0
    dut.pc_s1.value = 0
    dut.pc_s2.value = 0
    dut.pc_s3.value = 0
    dut.pmem_waddr.value = 0
    dut.pmem_wdata.value = 0
    dut.pmem_we.value = 0


async def _edge(dut):
    """One clock edge, sampled settled (`FallingEdge`) as every other RTL test in this
    directory does."""
    await RisingEdge(dut.clock)
    await FallingEdge(dut.clock)


def _instr(dut, s):
    return int(getattr(dut, f"instr_s{s}").value)


def _write(dut, s, w, data):
    dut.pmem_waddr.value = (s << 5) | w
    dut.pmem_wdata.value = data
    dut.pmem_we.value = 1


async def _start(dut):
    cocotb.start_soon(Clock(dut.clock, CLOCK_NS, unit="ns").start())
    _idle(dut)
    await _edge(dut)  # settle the testbench's initial X values before any check.


@cocotb.test()
async def test_pmm_mem_001_independent_memories_no_cross_talk(dut):
    """PMM-MEM-001: a different program in each of the four memories, read back
    independently through each sequencer's own `pc`; then a 32-word reload of sequencer 1's
    memory, read back on sequencers 0, 2 and 3 before and after, showing no word of theirs
    moved."""
    await _start(dut)

    programs = {s: [(0x1000 * (s + 1) + w) & 0xFFFF for w in range(WORDS)] for s in range(N)}
    for s in range(N):
        for w in range(WORDS):
            _write(dut, s, w, programs[s][w])
            await _edge(dut)
    dut.pmem_we.value = 0

    for s in range(N):
        for w in (0, 1, WORDS - 1, 17):
            getattr(dut, f"pc_s{s}").value = w
            await Timer(1, unit="ns")  # PMM-MEM-002: combinational, no edge needed.
            assert _instr(dut, s) == programs[s][w], (s, w)

    before = {s: [programs[s][w] for w in (0, 5, 31)] for s in (0, 2, 3)}
    for w in range(WORDS):
        _write(dut, 1, w, 0xBEEF ^ w)
        await _edge(dut)
    dut.pmem_we.value = 0
    for s in (0, 2, 3):
        for i, w in enumerate((0, 5, 31)):
            getattr(dut, f"pc_s{s}").value = w
            await Timer(1, unit="ns")
            assert _instr(dut, s) == before[s][i], (s, w)


@cocotb.test()
async def test_pmm_mem_002_read_is_combinational(dut):
    """PMM-MEM-002: `instr_s0` tracks `pc_s0` within the same cycle, with no clock edge
    between a `pc` change and the updated `instr` -- the memory's read path has no flip-flop
    on it."""
    await _start(dut)
    program = [(0xA000 + w) & 0xFFFF for w in range(WORDS)]
    for w in range(WORDS):
        _write(dut, 0, w, program[w])
        await _edge(dut)
    dut.pmem_we.value = 0

    for pc in (0, 1, 0, 1, 31, 0):
        dut.pc_s0.value = pc  # no RisingEdge between this and the read below.
        await Timer(1, unit="ns")
        assert _instr(dut, 0) == program[pc]


@cocotb.test()
async def test_pmm_ld_001_write_edge_writes_one_whole_word(dut):
    """PMM-LD-001: one write edge changes exactly word (s, w) and no other word of any of the
    four memories; the write lands at the *next* edge, not the one it is sampled at (read
    combinationally beforehand still shows the old word, `PMM-MEM-002`'s last Note); and a
    32-word burst's words read back 0..31 in order."""
    await _start(dut)
    for s in range(N):
        for w in range(WORDS):
            _write(dut, s, w, 0x1111 * (s + 1))
            await _edge(dut)
    dut.pmem_we.value = 0

    dut.pc_s0.value = 5
    await Timer(1, unit="ns")
    old = _instr(dut, 0)
    _write(dut, 0, 5, 0xA53C)
    await Timer(1, unit="ns")
    assert _instr(dut, 0) == old  # not forwarded: still the old word this same cycle.
    await _edge(dut)
    dut.pmem_we.value = 0
    await Timer(1, unit="ns")
    assert _instr(dut, 0) == 0xA53C  # lands at the next edge.

    for w in (4, 6):
        dut.pc_s0.value = w
        await Timer(1, unit="ns")
        assert _instr(dut, 0) == 0x1111
    for s in (1, 2, 3):
        getattr(dut, f"pc_s{s}").value = 5
        await Timer(1, unit="ns")
        assert _instr(dut, s) == 0x1111 * (s + 1)

    burst = [(0x2000 + w) & 0xFFFF for w in range(WORDS)]
    for w in range(WORDS):
        _write(dut, 2, w, burst[w])
        await _edge(dut)
    dut.pmem_we.value = 0
    for w in range(WORDS):
        dut.pc_s2.value = w
        await Timer(1, unit="ns")
        assert _instr(dut, 2) == burst[w]


@cocotb.test()
async def test_pmm_ld_002_invalid_sequencer_index_reaches_no_memory(dut):
    """PMM-LD-002: a write naming a sequencer index at or above N (4..7, the full range
    `pmem_waddr[7:5]` can carry) changes no word of any of the four real memories."""
    await _start(dut)
    programs = {s: [0x3000 * (s + 1) + w for w in range(WORDS)] for s in range(N)}
    for s in range(N):
        for w in range(WORDS):
            _write(dut, s, w, programs[s][w])
            await _edge(dut)
    dut.pmem_we.value = 0

    for bad_s in range(N, 8):
        for w in (0, 17, 31):
            dut.pmem_waddr.value = (bad_s << 5) | w
            dut.pmem_wdata.value = 0xFFFF
            dut.pmem_we.value = 1
            await _edge(dut)
    dut.pmem_we.value = 0

    for s in range(N):
        for w in range(WORDS):
            getattr(dut, f"pc_s{s}").value = w
            await Timer(1, unit="ns")
            assert _instr(dut, s) == programs[s][w], (s, w)


@cocotb.test()
async def test_pmm_rst_001_clear_writes_no_word(dut):
    """PMM-RST-001: `clear` sampled 1 writes no word -- read back unchanged over several such
    edges -- and a write edge at which `clear` = 1 is also sampled still lands, the two being
    independent channels. That second clause is the one round 2 of this work filed issue #208
    on and PR #209 settled, by excepting the coincident edge's word from the Statement's hold;
    this test checks the amended text."""
    await _start(dut)
    program = [0x4000 + w for w in range(WORDS)]
    for w in range(WORDS):
        _write(dut, 0, w, program[w])
        await _edge(dut)
    dut.pmem_we.value = 0

    dut.clear.value = 1
    for _ in range(3):
        await _edge(dut)
    dut.clear.value = 0
    for w in (0, 5, 31):
        dut.pc_s0.value = w
        await Timer(1, unit="ns")
        assert _instr(dut, 0) == program[w]

    dut.clear.value = 1
    _write(dut, 0, 9, 0x1234)
    await _edge(dut)
    dut.pmem_we.value = 0
    dut.clear.value = 0
    dut.pc_s0.value = 9
    await Timer(1, unit="ns")
    assert _instr(dut, 0) == 0x1234


@cocotb.test()
async def test_pmm_ld_002_random_invalid_indices(dut):
    """PMM-LD-002, randomised: a seeded sequence of writes at sequencer indices 4..7 and
    arbitrary word/data, interleaved with valid writes, changes only the words the valid
    writes name."""
    await _start(dut)
    rng = random.Random(191)
    program = [0] * WORDS
    for w in range(WORDS):  # known contents first -- other tests in this run share the DUT's
        _write(dut, 0, w, 0)  # memory state, with no reset between cocotb tests.
        await _edge(dut)
    for _ in range(40):
        if rng.random() < 0.5:
            w, data = rng.randrange(WORDS), rng.randrange(0x10000)
            _write(dut, 0, w, data)
            program[w] = data
        else:
            dut.pmem_waddr.value = (rng.randrange(N, 8) << 5) | rng.randrange(WORDS)
            dut.pmem_wdata.value = rng.randrange(0x10000)
            dut.pmem_we.value = 1
        await _edge(dut)
    dut.pmem_we.value = 0
    for w in range(WORDS):
        dut.pc_s0.value = w
        await Timer(1, unit="ns")
        assert _instr(dut, 0) == program[w], w
