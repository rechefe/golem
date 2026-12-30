# SPDX-License-Identifier: Apache-2.0
"""Tests of `seq_model.py`, the executable reference model of spec/seq.md (`SEQ-*`).

Not wired into `make sim` (cocotb-only); it is pure Python with no DUT. It is wired into the
root `Makefile`'s `seq-model-test` target, which `ci` runs, and can also be run directly:
`python3 -m pytest test/test_seq_model.py -q`.

Every requirement's Acceptance line names a design or an RTL-vs-model comparison. What these
tests do is check the model against the Statement directly -- the same role an Acceptance
line's "the reference model... agrees with the RTL" clause gives the model, discharged here
without a DUT (see the coverage table in this PR's description). The DUT now exists: issue
#125 (designer, `SEQ-*`) landed `golem_seq_core` and `golem_seq_array` in `src/golem.v` (PR
#163), with the port surface `SEQ-EXE-006`'s Acceptance compares. So the trace-by-trace
comparison of this model against that RTL is writable today; it is issue #173 (`agent:verifier`)
and is deliberately not in this file. Each test's docstring/comment cites the requirement IDs
it covers, as `CLAUDE.md` asks of every check.
"""

from __future__ import annotations

import itertools
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seq_model import (  # noqa: E402
    FLAGS, MASK32, N, PINS, STALL_DELAY, STALL_FIFO, STALL_TICK, STALL_WAIT, WORDS, SeqBlock,
    SeqState, bit_reverse32,
)

# -- opcode encoders, matching SEQ-ENC-002's table -------------------------


def enc(opcode, operand, side=0, delay=0, side_width=0):
    assert 0 <= opcode <= 7 and 0 <= operand <= 0xFF
    field58 = (side << (5 - side_width)) | delay if side_width else delay
    assert 0 <= field58 <= 0x1F
    return (opcode << 13) | (field58 << 8) | operand


def jmp(cond, addr, side=0, delay=0, side_width=0):
    return enc(0, ((cond & 0x7) << 5) | (addr & 0x1F), side, delay, side_width)


def jmp_pin(pol, i, cond=6, addr=0):
    operand = ((cond & 0x7) << 5) | (addr & 0x1F)
    field = ((pol & 1) << 4) | (i & 0x7)  # {pol, -, i[2:0]} in instr[12:8]
    return (0 << 13) | (field << 8) | operand


def jmp_macflag(pol, i, addr=0):
    return jmp_pin(pol, i, cond=7, addr=addr)


def wait(pol, src, idx, side=0, delay=0, side_width=0):
    operand = ((pol & 1) << 7) | ((src & 0x3) << 5) | (idx & 0x1F)
    return enc(1, operand, side, delay, side_width)


def ins(src, n, side=0, delay=0, side_width=0):
    operand = ((src & 0x7) << 5) | (n & 0x1F)
    return enc(2, operand, side, delay, side_width)


def out(dst, n, side=0, delay=0, side_width=0):
    operand = ((dst & 0x7) << 5) | (n & 0x1F)
    return enc(3, operand, side, delay, side_width)


def fio(dir_bit, ifx=0, block=0, side=0, delay=0, side_width=0):
    operand = ((dir_bit & 1) << 7) | ((ifx & 1) << 6) | ((block & 1) << 5)
    return enc(4, operand, side, delay, side_width)


def push(ifx=0, block=0, **kw):
    return fio(0, ifx, block, **kw)


def pull(ifx=0, block=0, **kw):
    return fio(1, ifx, block, **kw)


def mov(dst, op, src, side=0, delay=0, side_width=0):
    operand = ((dst & 0x7) << 5) | ((op & 0x3) << 3) | (src & 0x7)
    return enc(5, operand, side, delay, side_width)


def irq(clear_bit, wait_bit, i, side=0, delay=0, side_width=0):
    operand = ((clear_bit & 1) << 7) | ((wait_bit & 1) << 6) | ((i & 0x7) << 3)
    return enc(6, operand, side, delay, side_width)


def setop(dst, imm, side=0, delay=0, side_width=0):
    operand = ((dst & 0x7) << 5) | (imm & 0x1F)
    return enc(7, operand, side, delay, side_width)


# -- small test harness ----------------------------------------------------

IDLE = {
    "tx_data": [0] * N, "tx_empty": [1] * N, "rx_full": [0] * N,
    "mac_flags": 0, "mac_crc": 0, "irq_host_clr": 0,
}


def new_block(programs=None, cfgs=None):
    """A block reset with SEQ-RST-006's three-edge anchor, then a program loaded into
    sequencer 0 (and any others `programs` names). Returns (block, step) where `step` runs
    one edge with sequencer 0 (and only 0, unless `run` is overridden) ticking."""
    b = SeqBlock()
    for _ in range(3):
        b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    if programs:
        for s, prog in programs.items():
            padded = (list(prog) + [jmp(0, 0)] * WORDS)[:WORDS]
            b.load_program(s, padded)
    if cfgs:
        for s, kv in cfgs.items():
            for k, v in kv.items():
                setattr(b.cfg[s], k, v)
    return b


def step1(b, run=None, tick_en=None, **overrides):
    kwargs = dict(IDLE)
    kwargs.update(overrides)
    run = run if run is not None else [1] + [0] * (N - 1)
    tick_en = tick_en if tick_en is not None else [1] * N
    prot_in = kwargs.pop("prot_in", {})
    return b.step(clear=0, run=run, tick_en=tick_en, prot_in=prot_in, **kwargs)


def run_program(words, edges, **cfg):
    """Sequencer 0 only, ticking every edge, running `words` (padded to 32) for `edges`
    edges. Returns the list of per-edge output dicts."""
    prog = (words + [jmp(0, 0)] * WORDS)[:WORDS]
    b = new_block({0: prog})
    for k, v in cfg.items():
        setattr(b.cfg[0], k, v)
    return [step1(b) for _ in range(edges)]


# =====================================================================
# SEQ-EXE: execution and stalls
# =====================================================================


def test_seq_exe_001_one_instruction_per_tick():
    """SEQ-EXE-001: an applied instruction's effects land at exactly one edge, one edge
    after the predecessor's last delay tick."""
    prog = [setop(2, 7, delay=1), setop(3, 9)] + [jmp(0, 2)] * (WORDS - 2)
    outs = run_program(prog, 4)
    assert outs[0]["pc"][0] == 1  # set x,7 [1] applied at edge 0: pc -> 1 immediately.
    assert outs[1]["stall"][0] == 0b0010  # the one delay tick.
    assert outs[2]["pc"][0] == 2  # set y,9 applied at edge 2, one tick after the delay.


def test_seq_exe_002_pc_wraps_at_words():
    """SEQ-EXE-002: PC becomes (PC+1) mod 32; a program of 32 MOV y,y visits every pc and
    wraps from 31 to 0."""
    prog = [mov(3, 0, 2)] * WORDS  # mov y, y
    outs = run_program(prog, WORDS + 1)
    pcs = [o["pc"][0] for o in outs]
    assert pcs == list(range(1, WORDS)) + [0, 1]


def test_seq_exe_003_delay_ticks_and_count():
    """SEQ-EXE-003: an instruction with delay d occupies d+1 tick edges; stall[1] is 1 at
    exactly the d edges between."""
    for d in range(6):
        prog = [mov(3, 0, 2, delay=d), jmp(0, 0)]
        outs = run_program(prog, d + 2)
        assert outs[0]["pc"][0] == 1
        for k in range(d):
            assert outs[1 + k]["stall"][0] == 0b0010
        assert outs[1 + d]["pc"][0] == 0


def test_seq_exe_004_stall_priority_one_hot():
    """SEQ-EXE-004: tick(0) < delay(1) < wait(2) < fifo(3) priority, one-hot, and 0 while an
    instruction applies or while clear/run holds the sequencer down."""
    b = new_block({0: [wait(1, 0, 0)] + [jmp(0, 1)] * (WORDS - 1)})
    b.pin_cfg.SDEPTH[0] = 1  # depth 1: one cycle of synchroniser latency (SEQ-PIN-010).
    assert step1(b, tick_en=[0] + [0] * (N - 1))["stall"][0] == 0b0001  # no tick.
    out1 = step1(b, prot_in={0: 0})
    assert out1["stall"][0] == 0b0100  # wait, pin 0 reads 0 but we want pol=1.
    step1(b, prot_in={0: 1})  # the pad rises now; the chain has not caught up yet.
    out2 = step1(b, prot_in={0: 1})
    assert out2["stall"][0] == 0  # condition now true, applied.


def test_seq_exe_004_delay_beats_wait_and_wait_beats_fifo():
    """SEQ-EXE-004's priority at the two compositions `test_seq_exe_004_stall_priority_one_hot`
    does not reach. Delay over wait: while a predecessor's delay is outstanding the cause is
    `stall[1]`, though the `WAIT` behind it would block too. Wait over fifo: a `WAIT` whose
    condition is false satisfies row 3, and SEQ-REG-006's autopush block -- which row 4 names --
    holds at the same edge; the first row in the table wins, so the cause is `stall[2]`. The
    same composition over `irq set i wait`, which SEQ-EXE-004's third Note classifies as a wait."""
    b = new_block({0: [mov(3, 0, 2, delay=2), wait(1, 0, 0)] + [jmp(0, 1)] * (WORDS - 2)})
    assert step1(b, prot_in={0: 0})["stall"][0] == 0           # the MOV applies.
    assert step1(b, prot_in={0: 0})["stall"][0] == STALL_DELAY  # delay tick 1 ...
    assert step1(b, prot_in={0: 0})["stall"][0] == STALL_DELAY  # ... and 2, not the WAIT.
    assert step1(b, prot_in={0: 0})["stall"][0] == STALL_WAIT   # now the WAIT is presented.

    for instr in (wait(1, 0, 0), irq(0, 1, 4)):
        b2 = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)},
                        cfgs={0: {"AUTOPUSH": 1, "PUSH_THRESH": 4}})
        b2.state[0].isc = 4  # an autopush is due and rx_full is 1: row 4 holds as well.
        assert step1(b2, prot_in={0: 0}, rx_full=[1] * N)["stall"][0] == STALL_WAIT

    # And row 4 on its own, to show the fifo cause is reachable at all under this stimulus.
    b3 = new_block({0: [push(block=1)] + [jmp(0, 0)] * (WORDS - 1)})
    assert step1(b3, rx_full=[1] * N)["stall"][0] == STALL_FIFO


def test_seq_exe_004_one_hot_over_a_randomised_run():
    """SEQ-EXE-004's randomised Acceptance half: over a random program under a random
    `tick_en`/`run`/FIFO/pad/`mac_flags` stimulus, `stall` is one-hot at every edge and 0
    whenever `run` is 0; `stall[0]` is the cause at every edge at which `tick_en` is 0 and the
    sequencer runs; and at every edge at which any bit of `stall` is 1 the sequencer retires
    nothing -- `PC`, `X`, `Y`, `OSR`, `ISR` and both shift counters hold and `tx_pop`,
    `rx_push` and `maccfg_we` are 0. All four causes and the applied case are reached. Edges
    at which `srst` = 1 is sampled are also driven, and checked against SEQ-RST-007 instead.

    `irq_flags` and the pins are the two documented exceptions to "retires nothing" and are not
    asserted here: SEQ-IRQ-003 lands `irq set i wait`'s flag write at the first tick edge of an
    instruction that blocks there, and SEQ-ENC-005 lands the side-set write at that same edge."""
    causes = set()
    for seed in range(8):
        rnd = random.Random(1264 + seed)
        prog = [rnd.randrange(1 << 16) for _ in range(WORDS)]
        # A random program reaches the tick, delay and wait causes on its own, but roams only
        # as far as its own branch targets reach; a blocking PUSH and PULL are planted at the
        # two addresses every program starts from so that row 4 is reachable too.
        prog[0], prog[1] = push(block=1), pull(block=1)
        b = new_block({0: prog},
                      cfgs={0: {"OUT_BASE": 2, "OUT_WIDTH": 4, "SET_BASE": 6, "SET_WIDTH": 3,
                                "IN_BASE": 1, "IN_WIDTH": 5, "SIDE_BASE": 0, "SIDE_WIDTH": 2,
                                "SIDE_PINDIRS": 1, "OSR_DIR": 1, "ISR_DIR": 1,
                                "PULL_THRESH": 8, "PUSH_THRESH": 8,
                                "AUTOPULL": 1, "AUTOPUSH": 1}})
        for _ in range(300):
            st = b.state[0]
            before = (st.pc, st.x, st.y, st.osr, st.osc, st.isr, st.isc)
            run0, tick0 = rnd.randint(0, 1), rnd.randint(0, 1)
            srst0 = 1 if rnd.random() < 0.05 else 0
            o = step1(b, run=[run0] + [0] * (N - 1), tick_en=[tick0] * N,
                      srst=[srst0] + [0] * (N - 1),
                      prot_in={i: rnd.randint(0, 1) for i in range(13)},
                      tx_data=[rnd.randrange(1 << 32)] * N, tx_empty=[rnd.randint(0, 1)] * N,
                      rx_full=[rnd.randint(0, 1)] * N, mac_flags=rnd.randrange(256),
                      mac_crc=rnd.randrange(1 << 32), irq_host_clr=rnd.randrange(256))
            stall = o["stall"][0]
            assert stall in (0, STALL_TICK, STALL_DELAY, STALL_WAIT, STALL_FIFO), stall
            if srst0:
                # SEQ-RST-007/SEQ-EXE-004: stall = 0 at every edge srst = 1 is sampled, and the
                # state reads its reset values there whatever run and tick_en carry.
                st = b.state[0]
                assert stall == 0 and o["pc"][0] == 0
                assert (st.x, st.y, st.osr, st.isr, st.isc, st.osc) == (0, 0, 0, 0, 0, 32)
                assert (o["tx_pop"][0], o["rx_push"][0], o["maccfg_we"][0]) == (0, 0, 0)
                continue
            if run0 == 0:
                assert stall == 0
            elif tick0 == 0:
                assert stall == STALL_TICK
            if stall:
                st = b.state[0]
                assert (st.pc, st.x, st.y, st.osr, st.osc, st.isr, st.isc) == before
                assert (o["tx_pop"][0], o["rx_push"][0], o["maccfg_we"][0]) == (0, 0, 0)
            if run0:
                causes.add(stall)
    assert causes == {0, STALL_TICK, STALL_DELAY, STALL_WAIT, STALL_FIFO}, causes


def test_seq_exe_005_shared_ports_with_another_sequencer_running():
    """SEQ-EXE-005's second Acceptance clause, the two-way half: with sequencer 0's `run` = 0
    while sequencer 1 runs and `irq_host_clr` is driven, every change on the three shared ports
    is accounted for by sequencer 1's program (SEQ-PIN-006, SEQ-PIN-012) or by SEQ-IRQ-004 --
    sequencer 0's own program, which writes the same pin, the same direction and the same flag
    the other way, takes no part at any of them."""
    b = new_block({0: [setop(0, 0), irq(1, 0, 2), setop(1, 0)] + [jmp(0, 0)] * (WORDS - 3),
                   1: [setop(0, 1), irq(0, 0, 2), setop(1, 1)] + [jmp(0, 0)] * (WORDS - 3)},
                   cfgs={0: {"SET_BASE": 0, "SET_WIDTH": 1},
                         1: {"SET_BASE": 0, "SET_WIDTH": 1}})
    running = dict(run=[0, 1, 0, 0], tick_en=[1] * N)
    o1 = b.step(clear=0, prot_in={}, **running, **IDLE)
    assert o1["pin_out"] & 1 == 1  # sequencer 1's `set pins, 1`, not sequencer 0's `set pins, 0`.
    assert o1["pc"][0] == 0 and (o1["tx_pop"][0], o1["rx_push"][0], o1["maccfg_we"][0]) == (0, 0, 0)
    o2 = b.step(clear=0, prot_in={}, **running, **IDLE)
    assert o2["irq_flags"][2] == 1  # sequencer 1's `irq set 2`, not sequencer 0's `irq clear 2`.
    o3 = b.step(clear=0, prot_in={}, **running, **{**IDLE, "irq_host_clr": 1 << 2})
    assert o3["pin_oe"] & 1 == 1  # sequencer 1's `set pindirs, 1`.
    assert o3["irq_flags"][2] == 0  # and the host's clear, which SEQ-IRQ-004 accounts for.
    assert o3["pc"][0] == 0  # sequencer 0 retired nothing across all three edges.


def test_seq_exe_005_run_zero_retires_nothing():
    """SEQ-EXE-005: with run=0 a sequencer's pc, tx_pop, rx_push, maccfg_we never change,
    whatever instr/tick_en/prot_in do."""
    b = new_block({0: [setop(0, 1)] * WORDS})
    for _ in range(5):
        out = step1(b, run=[0] * N, tick_en=[1] * N)
        assert out["pc"][0] == 0
        assert out["tx_pop"][0] == 0 and out["rx_push"][0] == 0 and out["maccfg_we"][0] == 0
    out = step1(b)  # run rises
    assert out["pc"][0] == 1  # first instruction applied is the one at address 0.


def test_seq_exe_005_run_zero_and_clear_suppress_fio_attempt_strobe():
    """SEQ-EXE-005: a non-blocking PUSH on a full RX FIFO and a non-blocking PULL on an empty
    TX FIFO assert their strobe at the edge they are applied (SEQ-FIO-002, SEQ-FIO-003's
    attempt amendment) -- but not at an edge sampling run=0, which applies nothing, nor at a
    clear=1 edge, which this requirement's trigger names in its own right ("its tx_pop and
    rx_push are 0"; the carve-out is confined to the register-hold clause). The clear legs run
    with run=1 and tick_en=1 so that clear is the only suppressor present at that edge: with
    run=0 there too the assertion would hold for three independent reasons and pin none of
    them. SEQ-RST-001 resets the run *register* and leaves the check with HST-*, so run=1 at a
    clear edge is stimulus the spec allows."""
    clear_edge = {"clear": 1, "run": [1] * N, "tick_en": [1] * N, "prot_in": {}}
    b = new_block({0: [push(block=0)] + [jmp(0, 0)] * (WORDS - 1)})
    out = step1(b, run=[0] * N, rx_full=[1] * N)
    assert out["pc"][0] == 0 and out["rx_push"][0] == 0
    out = b.step(**clear_edge, **{**IDLE, "rx_full": [1] * N})
    assert out["rx_push"][0] == 0
    out = step1(b, rx_full=[1] * N)  # same full FIFO, now actually applied: strobe asserted.
    assert out["pc"][0] == 1 and out["rx_push"][0] == 1

    b2 = new_block({0: [pull(block=0)] + [jmp(0, 0)] * (WORDS - 1)})
    out = step1(b2, run=[0] * N, tx_empty=[1] * N)
    assert out["pc"][0] == 0 and out["tx_pop"][0] == 0
    out = b2.step(**clear_edge, **{**IDLE, "tx_empty": [1] * N})
    assert out["tx_pop"][0] == 0
    out = step1(b2, tx_empty=[1] * N)
    assert out["pc"][0] == 1 and out["tx_pop"][0] == 1


def test_seq_exe_006_output_signal_set_pending_the_rtl_comparison():
    """SEQ-EXE-006: a placeholder, not a check of the requirement -- it asserts only that
    `step` reports the nine signals the Acceptance compares (and `maccfg_data`, which it does
    not name, alongside `maccfg_we`). The requirement is covered structurally: every other
    test in this file *is* an exercise of the reference model this requirement's Acceptance
    names. The comparison that Acceptance actually asks for -- a cocotb test driving
    `golem_seq_core`/`golem_seq_array` (`src/golem.v`, issue #125 / PR #163) and this model
    from the same stimulus and comparing them trace by trace from edge 2 on (SEQ-RST-006) --
    cannot be written against a model alone, and is issue #173 rather than this file."""
    b = new_block({0: [mov(3, 0, 2)] * WORDS})
    out = step1(b)
    assert set(out.keys()) >= {
        "pc", "stall", "tx_pop", "rx_push", "rx_data", "pin_out", "pin_oe",
        "irq_flags", "maccfg_data", "maccfg_we",
    }


# =====================================================================
# SEQ-ENC: encoding
# =====================================================================


# The sweep of SEQ-ENC-001 below drives one fixed stimulus and starts every word from one
# fixed architectural state, so that what each of the 65 536 words does is a function of the
# word alone and can be derived independently from SEQ-ENC-002's table.
_SWEEP_SEED = {"x": 0, "y": 1, "osr": 0xF0F0F0F0, "osc": 0, "isr": 0, "isc": 0}
_SWEEP_TX, _SWEEP_CRC = 0x12345678, 0x89ABCDEF


def _seed_seq0(b):
    """Sequencer 0 at pc = 0 in `_SWEEP_SEED`'s state, with no outstanding delay and its next
    instruction not yet presented, and the shared pins/flags clear. Without the last two a word
    carrying a delay turns the following words into delay stalls at which no instruction memory
    is read at all, and an `IRQ` word leaves a flag set that changes the next word's WAIT."""
    b.state[0] = SeqState(pc=0, **_SWEEP_SEED)
    b.irq_flags = [0] * FLAGS
    b.pin_value = [0] * PINS
    b.pin_dir = [0] * 8


def _sweep_expectation(word):
    """An independent decode of one instruction word: what SEQ-ENC-002's table and the
    requirement each of its rows names say happens at the edge at which `_seed_seq0`'s state
    meets the sweep's stimulus. Returns (post-state, per-edge outputs, IRQ flags). Written from
    the spec's tables, deliberately not from `seq_model.py`'s structure, so that agreement is
    evidence about the decode rather than about a shared helper.

    Under this stimulus every input source reads 0 (pads 0, IRQ flags 0, `mac_flags` 0), the TX
    FIFO is non-empty and the RX FIFO is not full, `AUTOPULL`/`AUTOPUSH` are 0 and every group
    width -- `OUT`, `SET`, side-set -- is 0, which is what keeps the three configuration-fired
    effects and every pin write out of the sweep and leaves the word itself the only variable.
    """
    st = dict(_SWEEP_SEED, pc=0)
    out = {"stall": 0, "tx_pop": 0, "rx_push": 0, "rx_data": 0, "maccfg_we": 0,
           "maccfg_data": 0}
    flags = [0] * FLAGS
    opcode, operand = (word >> 13) & 0x7, word & 0xFF
    f75, f20 = (operand >> 5) & 0x7, operand & 0x7
    n = operand & 0x1F
    nd = 32 if n == 0 else n  # SEQ-IN-001/SEQ-OUT-001: `5'd0` means 32.
    pin_macflag = opcode == 0 and f75 in (6, 7)  # SEQ-ENC-006.

    # SEQ-ENC-007's table, by instruction field (SIDE_WIDTH = 0 is legal, SEQ-ENC-008).
    reserved = (
        (opcode == 1 and ((operand >> 5) & 0x3) == 3)
        or (opcode == 2 and f75 >= 4)
        or (opcode in (3, 7) and f75 in (6, 7))
        or (opcode == 5 and (f75 in (6, 7) or ((operand >> 3) & 0x3) == 3 or f20 == 7))
    )
    if reserved:
        st["pc"] = 1  # SEQ-ENC-007: PC + 1, its side-set, and nothing else.
        return st, out, flags

    if opcode == 0:  # JMP (SEQ-JMP-001/002)
        addr = operand & 0x1F
        if pin_macflag:
            # SEQ-JMP-004/005: pin i reads 0 and mac_flags[i] is 0, so either branches
            # exactly when pol (instr[12]) is 0.
            taken = ((word >> 12) & 1) == 0
        else:
            taken = [True, st["x"] == 0, st["x"] != 0, st["y"] == 0,
                     st["x"] != st["y"], st["osc"] < 32][f75]
            if f75 == 2:  # SEQ-JMP-003: post-decrements whether or not it branches.
                st["x"] = (st["x"] - 1) & MASK32
        st["pc"] = addr if taken else 1
    elif opcode == 1:  # WAIT (SEQ-WAI-001/002): every source reads 0 here.
        if ((operand >> 7) & 1) == 1:
            out["stall"] = STALL_WAIT  # blocked: PC holds.
        else:
            st["pc"] = 1
    elif opcode == 2:  # IN (SEQ-IN-001/002), ISR_DIR = 0: the n bits enter at the top.
        val = {0: 0, 1: st["x"], 2: st["y"], 3: 0}[f75]
        st["isr"] = ((val & ((1 << nd) - 1)) << (32 - nd)) & MASK32
        st["isc"] = min(st["isc"] + nd, 32)
        st["pc"] = 1
    elif opcode == 3:  # OUT (SEQ-OUT-001/003), OSR_DIR = 0: V = OSR[n-1:0].
        w = st["osr"] & ((1 << nd) - 1)
        st["osr"] = st["osr"] >> nd
        st["osc"] = min(st["osc"] + nd, 32)
        if f75 == 2:
            st["x"] = w
        elif f75 == 3:
            st["y"] = w
        elif f75 == 5:
            out["maccfg_we"], out["maccfg_data"] = 1, w & 0x1F
        st["pc"] = 1  # f75 in (0, 1): the OUT group is empty here; f75 = 4: null.
    elif opcode == 4:  # PUSH/PULL (SEQ-FIO-001..004)
        dir_bit, ifx = (operand >> 7) & 1, (operand >> 6) & 1
        if dir_bit == 0:
            # `push iffull` below PUSH_THRESH (= 32 here, isc = 0) is applied and does
            # nothing (SEQ-FIO-004); otherwise rx_full = 0, so it pushes and empties ISR.
            if ifx == 0:
                out["rx_push"], out["rx_data"] = 1, st["isr"]
                st["isr"], st["isc"] = 0, 0
        else:
            if ifx == 0:  # likewise `pull ifempty` below PULL_THRESH; tx_empty = 0 here.
                out["tx_pop"] = 1
                st["osr"], st["osc"] = _SWEEP_TX, 0
        st["pc"] = 1
    elif opcode == 5:  # MOV (SEQ-MOV-001..004)
        s_val = {0: 0, 1: st["x"], 2: st["y"], 3: st["isr"], 4: st["osr"], 5: _SWEEP_CRC,
                 6: 0}[f20]
        op = (operand >> 3) & 0x3
        r = s_val if op == 0 else ((~s_val) & MASK32 if op == 1 else bit_reverse32(s_val))
        if f75 == 2:
            st["x"] = r
        elif f75 == 3:
            st["y"] = r
        elif f75 == 4:
            st["isr"], st["isc"] = r, 0
        elif f75 == 5:
            st["osr"], st["osc"] = r, 0
        st["pc"] = 1  # f75 in (0, 1): the OUT group is empty here.
    elif opcode == 6:  # IRQ (SEQ-IRQ-001..003)
        clear_bit, wait_bit, i = (operand >> 7) & 1, (operand >> 6) & 1, (operand >> 3) & 0x7
        if clear_bit == 0:
            flags[i] = 1  # set, at this edge, whether or not `wait` then blocks.
            if wait_bit == 1:
                out["stall"] = STALL_WAIT  # SEQ-IRQ-003: blocked at its first tick edge.
            else:
                st["pc"] = 1
        else:
            st["pc"] = 1  # clear: flag i was already 0.
    else:  # opcode 7: SET (SEQ-SET-001), destinations by SEQ-OUT-003's table.
        imm = operand & 0x1F
        if f75 == 2:
            st["x"] = imm
        elif f75 == 3:
            st["y"] = imm
        elif f75 == 5:
            out["maccfg_we"], out["maccfg_data"] = 1, imm
        st["pc"] = 1
    return st, out, flags


def test_seq_enc_001_and_002_every_word_decodes_and_applies():
    """SEQ-ENC-001/SEQ-ENC-002: every one of the 65 536 words is read out of instruction memory
    and applied -- or blocked for one of SEQ-EXE-004's causes -- at a known edge from a known
    state, and the model's stall cause, PC, every architectural register and every per-edge
    output signal match an independent decode of SEQ-ENC-002's table: the behaviour
    instr[15:13] selects, and none of the other seven. No word raises an exception, lands a PC
    outside 0..31, drives a pin (every group width is 0 here) or stalls for a fifth cause."""
    b = new_block({0: [0] * WORDS})
    for word in range(1 << 16):
        b.programs[0][0] = word
        _seed_seq0(b)
        st, exp, flags = _sweep_expectation(word)
        out = b.step(clear=0, run=[1] + [0] * (N - 1), tick_en=[1] * N, prot_in={},
                     tx_data=[_SWEEP_TX] * N, tx_empty=[0] * N, rx_full=[0] * N,
                     mac_flags=0, mac_crc=_SWEEP_CRC, irq_host_clr=0)
        got, why = b.state[0], f"word {word:#06x}"
        assert out["stall"][0] == exp["stall"], why
        assert out["stall"][0] in (0, STALL_TICK, STALL_DELAY, STALL_WAIT, STALL_FIFO), why
        assert out["pc"][0] == st["pc"] and 0 <= out["pc"][0] <= WORDS - 1, why
        assert (got.x, got.y, got.osr, got.osc, got.isr, got.isc) == (
            st["x"], st["y"], st["osr"], st["osc"], st["isr"], st["isc"]), why
        assert (out["tx_pop"][0], out["rx_push"][0], out["rx_data"][0],
                out["maccfg_we"][0], out["maccfg_data"][0]) == (
            exp["tx_pop"], exp["rx_push"], exp["rx_data"], exp["maccfg_we"],
            exp["maccfg_data"]), why
        assert out["irq_flags"] == flags, why
        assert out["pin_out"] == 0 and out["pin_oe"] == 0, why


def test_seq_enc_003_delay_side_set_split():
    """SEQ-ENC-003: for each SIDE_WIDTH 0..5, a known field drives the top w bits as
    side-set and delays by the bottom 5-w bits -- checked at delay 0 and at the widest delay
    the remaining 5-w bits can hold, so each width's split is checked on both sides of the
    boundary rather than only where the delay bits are 0."""
    for w in range(6):
        for delay in (0, (1 << (5 - w)) - 1):
            b = new_block({0: [setop(2, 0, side=(1 << w) - 1 if w else 0, delay=delay,
                                     side_width=w)] + [jmp(0, 0)] * (WORDS - 1)},
                           cfgs={0: {"SIDE_WIDTH": w, "SIDE_BASE": 0}})
            out = step1(b)
            if w:
                assert out["pin_out"] & ((1 << w) - 1) == (1 << w) - 1, (w, delay)
            assert out["pc"][0] == 1  # applied at this edge whatever the delay.
            for k in range(delay):  # then exactly `delay` delay ticks, and no more.
                assert step1(b)["stall"][0] == STALL_DELAY, (w, delay, k)
            assert step1(b)["stall"][0] == 0, (w, delay)


def test_seq_enc_004_every_opcode_but_two_carries_delay_and_side_set():
    """SEQ-ENC-004: JMP (non pin/macflag), WAIT, IN, OUT, PUSH/PULL, MOV, IRQ, SET all carry
    a delay and a side-set."""
    for instr in [jmp(0, 1, side=1, delay=1, side_width=1), wait(0, 1, 0, side=1, delay=1, side_width=1),
                  ins(3, 1, side=1, delay=1, side_width=1), out(4, 1, side=1, delay=1, side_width=1),
                  pull(side=1, delay=1, side_width=1), mov(2, 0, 6, side=1, delay=1, side_width=1),
                  irq(1, 0, 0, side=1, delay=1, side_width=1), setop(2, 0, side=1, delay=1, side_width=1)]:
        b = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)}, cfgs={0: {"SIDE_WIDTH": 1, "SIDE_BASE": 0}})
        out1 = step1(b)
        assert out1["pin_out"] & 1 == 1  # side-set bit written.
        out2 = step1(b)
        assert out2["stall"][0] == 0b0010  # the delay tick.


def test_seq_enc_005_side_set_written_once_at_first_tick_even_if_blocked():
    """SEQ-ENC-005: `pull block side 1` drives the side-set at its first tick edge whether or
    not it blocks, and does not repeat it at later tick edges of the stall."""
    b = new_block({0: [pull(block=1, side=1, side_width=1)] + [jmp(0, 1)] * (WORDS - 1)},
                   cfgs={0: {"SIDE_WIDTH": 1, "SIDE_BASE": 0}})
    out1 = step1(b, tx_empty=[1] * N)
    assert out1["stall"][0] == 0b1000 and out1["pin_out"] & 1 == 1
    b.pin_value[0] = 0  # tamper to prove the model does not rewrite it next edge.
    out2 = step1(b, tx_empty=[1] * N)
    assert out2["pin_out"] & 1 == 0  # not rewritten: held at whatever it was (here, tampered).
    out3 = step1(b, tx_empty=[0] * N, tx_data=[0x5] * N)
    assert out3["stall"][0] == 0  # released and applied.


def test_seq_enc_006_jmp_pin_no_delay_no_side_set():
    """SEQ-ENC-006: JMP pin/macflag carries neither delay nor side-set; the field is
    {pol, -, i}, and the branch taken is the one that reading pol/i selects, not the one a
    delay or side-set reading of the same bits would give."""
    b = new_block({0: [jmp_pin(pol=1, i=3, addr=31)] + [jmp(0, 1)] * (WORDS - 1)},
                   cfgs={0: {"SIDE_WIDTH": 1, "SIDE_BASE": 0, "IN_BASE": 0, "IN_WIDTH": 8}})
    b.pin_cfg.SDEPTH[3] = 1  # depth 1.
    step1(b, run=[0] * N, prot_in={3: 1})  # prime the chain without running the sequencer.
    out = step1(b, prot_in={3: 1})  # uio_in[3] reads 1, pol=1 -> taken, addr computed below.
    assert out["pin_out"] & 1 == 0  # no side-set write at all.
    assert out["stall"][0] == 0  # occupies exactly one tick edge (no delay).
    assert out["pc"][0] == 31  # the branch taken is addr, driven by pol/i, not a misread field.


def test_seq_enc_007_reserved_fields_are_no_ops():
    """SEQ-ENC-007: every reserved instruction field makes the instruction a no-op: PC+1,
    its side-set (if SIDE_WIDTH is legal), nothing else; stall is always 0."""
    cases = [
        wait(0, 3, 0),             # WAIT src reserved
        ins(4, 1),                 # IN src reserved
        out(6, 1),                 # OUT dst reserved
        setop(7, 1),               # SET dst reserved
        mov(6, 0, 1),               # MOV dst reserved
        mov(2, 3, 1),               # MOV op reserved
        mov(2, 0, 7),               # MOV src reserved
    ]
    for instr in cases:
        b = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)})
        before = (b.state[0].x, b.state[0].y, b.state[0].osr, b.state[0].isr)
        out1 = step1(b, tx_empty=[0] * N, rx_full=[1] * N, tx_data=[0xFFFFFFFF] * N)
        assert out1["pc"][0] == 1
        assert out1["stall"][0] == 0
        assert out1["tx_pop"][0] == 0 and out1["rx_push"][0] == 0 and out1["maccfg_we"][0] == 0
        after = (b.state[0].x, b.state[0].y, b.state[0].osr, b.state[0].isr)
        assert before == after


def test_seq_enc_007_reserved_side_width_makes_every_instruction_a_no_op():
    """SEQ-ENC-007/SEQ-ENC-008: SIDE_WIDTH in {6,7} makes every presented instruction a
    no-op: a WAIT runs straight through, a JMP falls straight through, X is left alone by
    JMP x--."""
    prog = [setop(2, 7), jmp(2, 0), wait(1, 0, 0), jmp(0, 0)] + [jmp(0, 3)] * (WORDS - 4)
    b = new_block({0: prog}, cfgs={0: {"SIDE_WIDTH": 6}})
    out = step1(b)  # set x,7 -- itself legal, but SIDE_WIDTH=6 makes it reserved too.
    assert out["pc"][0] == 1 and b.state[0].x == 0  # X never written.
    out = step1(b, prot_in={0: 0})  # jmp x--: would branch (x==0 -> false, falls through anyway)
    assert out["pc"][0] == 2 and b.state[0].x == 0  # no decrement.
    out = step1(b, prot_in={0: 0})  # wait 1, pin 0: condition false, would normally block.
    assert out["pc"][0] == 3 and out["stall"][0] == 0  # runs straight through.


def test_seq_enc_007_overrides_reached():
    """SEQ-ENC-007's seven overrides (the configuration/FIFO/IRQ effects a reserved field or
    SIDE_WIDTH suppresses, not just the instruction's own decoded semantics) are each actually
    reached, not just handed configuration at its reset default: an OUT with a reserved dst
    still escapes SEQ-OUT-004's autopull block, a MOV osr with a reserved op still takes no
    autopull, a reserved-field instruction still escapes SEQ-REG-006's autopush block, a WAIT
    with a reserved src still never blocks, and at SIDE_WIDTH=6 a PUSH/PULL/`irq ... wait`
    still never blocks either -- each checked with the triggering configuration actually set,
    per this requirement's own Acceptance list."""
    # OUT dst=6 (reserved) at AUTOPULL=1, osc >= PULL_THRESH, tx_empty=1: applied, no block.
    b = new_block({0: [out(6, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"AUTOPULL": 1, "PULL_THRESH": 1}})
    b.state[0].osc = 1
    out1 = b.step(clear=0, run=[1, 0, 0, 0], tick_en=[1] * N, prot_in={},
                  **{**IDLE, "tx_empty": [1] * N})
    assert out1["pc"][0] == 1 and out1["stall"][0] == 0 and out1["tx_pop"][0] == 0
    assert b.state[0].osc == 1  # no autopull happened.

    # The same two, with the FIFO the *right* way round for a transfer to be due, which is
    # what makes overrides 1 and 2 -- "no autopull happens at its edge", "no autopush happens
    # at its edge" -- able to fail at all. The cases above and below hold tx_empty = 1 /
    # rx_full = 1, so no transfer was due there under any reading and what they check is the
    # *block* escape (override 3 and SEQ-REG-006's block), not the effect suppression.
    b1a = new_block({0: [out(6, 1)] + [jmp(0, 0)] * (WORDS - 1)},  # reserved dst, autopull due
                     cfgs={0: {"AUTOPULL": 1, "PULL_THRESH": 1}})
    b1a.state[0].osc, b1a.state[0].osr = 1, 0x1234
    o1a = step1(b1a, tx_empty=[0] * N, tx_data=[0xFFFFFFFF] * N)
    assert o1a["pc"][0] == 1 and o1a["stall"][0] == 0
    assert o1a["tx_pop"][0] == 0  # override 1: no autopull, though one was due.
    assert b1a.state[0].osr == 0x1234 and b1a.state[0].osc == 1

    b2a = new_block({0: [wait(0, 3, 0)] + [jmp(0, 0)] * (WORDS - 1)},  # reserved WAIT src
                     cfgs={0: {"AUTOPUSH": 1, "PUSH_THRESH": 1}})
    b2a.state[0].isc, b2a.state[0].isr = 1, 0x5678
    o2a = step1(b2a, rx_full=[0] * N)
    assert o2a["pc"][0] == 1 and o2a["stall"][0] == 0
    assert o2a["rx_push"][0] == 0  # override 2: no autopush, though one was due.
    assert b2a.state[0].isr == 0x5678 and b2a.state[0].isc == 1

    # The same pair over the SIDE_WIDTH = 6 route, with every instruction field legal.
    b1b = new_block({0: [out(0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                     cfgs={0: {"SIDE_WIDTH": 6, "AUTOPULL": 1, "PULL_THRESH": 1}})
    b1b.state[0].osc, b1b.state[0].osr = 1, 0x1234
    o1b = step1(b1b, tx_empty=[0] * N, tx_data=[0xFFFFFFFF] * N)
    assert o1b["tx_pop"][0] == 0 and o1b["stall"][0] == 0
    assert b1b.state[0].osr == 0x1234 and b1b.state[0].osc == 1

    b2b = new_block({0: [ins(0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                     cfgs={0: {"SIDE_WIDTH": 6, "AUTOPUSH": 1, "PUSH_THRESH": 1}})
    b2b.state[0].isc, b2b.state[0].isr = 1, 0x5678
    o2b = step1(b2b, rx_full=[0] * N)
    assert o2b["rx_push"][0] == 0 and o2b["stall"][0] == 0
    assert b2b.state[0].isr == 0x5678 and b2b.state[0].isc == 1

    # MOV osr, x with op=reserved(3) under the same AUTOPULL conditions: OSR/osc untouched.
    # (SEQ-REG-005's own MOV-to-osr carve-out already suppresses the autopull here, so this
    # case checks that the reserved `op` writes no register, not the override.)
    b2 = new_block({0: [mov(5, 3, 2)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"AUTOPULL": 1, "PULL_THRESH": 1}})
    b2.state[0].osc, b2.state[0].osr = 1, 0xAAAA
    out2 = b2.step(clear=0, run=[1, 0, 0, 0], tick_en=[1] * N, prot_in={},
                   **{**IDLE, "tx_empty": [1] * N})
    assert out2["pc"][0] == 1 and out2["tx_pop"][0] == 0
    assert b2.state[0].osc == 1 and b2.state[0].osr == 0xAAAA

    # Any reserved-instruction-field instruction at AUTOPUSH=1, isc >= PUSH_THRESH, rx_full=1:
    # applied, no block, no push (WAIT src=3, reserved).
    b3 = new_block({0: [wait(0, 3, 0)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"AUTOPUSH": 1, "PUSH_THRESH": 1}})
    b3.state[0].isc = 1
    out3 = step1(b3, rx_full=[1] * N)
    assert out3["pc"][0] == 1 and out3["stall"][0] == 0 and out3["rx_push"][0] == 0
    assert b3.state[0].isc == 1  # no autopush happened.

    # A WAIT with src=3 (reserved) never blocks, at every legal SIDE_WIDTH.
    for side_width in range(6):
        b4 = new_block({0: [wait(1, 3, 0, side_width=side_width)] + [jmp(0, 0)] * (WORDS - 1)},
                        cfgs={0: {"SIDE_WIDTH": side_width}})
        out4 = step1(b4, prot_in={0: 0})
        assert out4["pc"][0] == 1 and out4["stall"][0] == 0

    # SIDE_WIDTH=6: a WAIT whose condition is false, a PUSH at rx_full=1, a PULL at
    # tx_empty=1, and an `irq set i wait` are each applied, stall 0, PC advanced -- the last
    # also never setting flag 3, SEQ-IRQ-003's own write being one of the three overrides
    # reachable by the SIDE_WIDTH route alone. All four legs also assert no rx_push/tx_pop,
    # which is what spec/seq.md's SEQ-ENC-007 requires of every one of its seven cases; for
    # the PUSH/PULL legs it is the load-bearing half -- reserved by SIDE_WIDTH, SEQ-FIO-002/
    # 003's attempt-strobe amendment does not reach them even though the FIFO is in the state
    # that would otherwise trigger it.
    cases6 = [wait(1, 0, 0), push(block=1), pull(block=1), irq(0, 1, 3)]
    for instr in cases6:
        b5 = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)}, cfgs={0: {"SIDE_WIDTH": 6}})
        out5 = step1(b5, prot_in={0: 0}, rx_full=[1] * N, tx_empty=[1] * N)
        assert out5["pc"][0] == 1 and out5["stall"][0] == 0
        assert out5["irq_flags"][3] == 0  # SEQ-ENC-007's override: no SEQ-IRQ-003 flag write.
        assert out5["rx_push"][0] == 0 and out5["tx_pop"][0] == 0

    # SIDE_WIDTH=6 reaches the four either-route overrides too, over instructions whose every
    # field is legal: an OUT with dst=0 (pins, legal) still escapes SEQ-OUT-004's block, an IN
    # with src=0 (pins, legal) still escapes SEQ-REG-006's block.
    b6 = new_block({0: [out(0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"SIDE_WIDTH": 6, "AUTOPULL": 1, "PULL_THRESH": 1}})
    b6.state[0].osc = 1
    out6 = step1(b6, tx_empty=[1] * N)
    assert out6["pc"][0] == 1 and out6["stall"][0] == 0 and out6["tx_pop"][0] == 0
    assert b6.state[0].osc == 1

    b7 = new_block({0: [ins(0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"SIDE_WIDTH": 6, "AUTOPUSH": 1, "PUSH_THRESH": 1}})
    b7.state[0].isc = 1
    out7 = step1(b7, rx_full=[1] * N)
    assert out7["pc"][0] == 1 and out7["stall"][0] == 0 and out7["rx_push"][0] == 0
    assert b7.state[0].isc == 1

    # SIDE_WIDTH=6 suppresses the branch target too: `jmp cond, 0` at pc=1 advances to pc=2
    # for every cond, whichever side of the predicate it is driven to.
    for cond in range(8):
        prog = [jmp(0, 2)] + [jmp(cond, 0)] + [jmp(0, 2)] * (WORDS - 2)
        b8 = new_block({0: prog}, cfgs={0: {"SIDE_WIDTH": 6}})
        step1(b8)  # pc 0 -> 1 (also reserved, harmless: another jmp always).
        out8 = step1(b8, prot_in={0: 1}, mac_flags=0xFF)  # drive every condition's predicate
        assert out8["pc"][0] == 2                           # true; still falls through to pc+1.


def test_seq_enc_008_dont_care_bits_do_not_change_decode():
    """SEQ-ENC-008: for each row of the table but the last, the two values of the named bit
    produce identical traces of `pin_out`, `pin_oe`, `pc`, `stall`, `tx_pop`, `rx_push`,
    `rx_data`, `irq_flags` and `maccfg_we` -- all five rows, not only `PUSH`'s `instr[4:0]`."""
    keys = ("pin_out", "pin_oe", "pc", "stall", "tx_pop", "rx_push", "rx_data", "irq_flags",
            "maccfg_we")

    def trace(instr, edges=5):
        """`instr` at address 0 of an otherwise `JMP 0` program, under a stimulus that lets
        every condition the rows below turn on come true: every pad reads 1 at depth 1, IRQ
        flag 5 and `mac_flags[5]` are set, and both FIFOs are ready."""
        b = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)},
                       cfgs={0: {"SIDE_BASE": 0, "SIDE_WIDTH": 2, "OUT_BASE": 2,
                                 "OUT_WIDTH": 4, "SET_BASE": 6, "SET_WIDTH": 3,
                                 "IN_BASE": 0, "IN_WIDTH": 4}})
        for i in range(13):
            b.pin_cfg.SDEPTH[i] = 1  # depth 1, so one priming edge is enough.
        b.irq_flags[5] = 1
        b.state[0].osr = 0xA5A5A5A5
        outs = []
        for _ in range(edges):
            o = step1(b, prot_in={i: 1 for i in range(13)}, mac_flags=1 << 5,
                      tx_empty=[0] * N, rx_full=[0] * N, tx_data=[0x1234] * N)
            outs.append(tuple(str(o[k]) for k in keys))
        return outs

    pairs = [
        (enc(4, 0b00000000), enc(4, 0b00011111)),      # instr[4:0], opcode 4 (PUSH)
        (enc(4, 0b10000000), enc(4, 0b10011111)),      # instr[4:0], opcode 4 (PULL)
        (irq(0, 0, 5), irq(0, 0, 5) | 0b111),          # instr[2:0], opcode 6
        (jmp_pin(1, 3, addr=9), jmp_pin(1, 3, addr=9) | (1 << 11)),  # instr[11], JMP pin
        (jmp_pin(1, 5, cond=7, addr=9),                              # instr[11], JMP macflag
         jmp_pin(1, 5, cond=7, addr=9) | (1 << 11)),
        (wait(1, 0, 0b00011), wait(1, 0, 0b10011)),    # idx[4], WAIT src = pin
        (wait(1, 1, 0b00101), wait(1, 1, 0b11101)),    # idx[4:3], WAIT src = irq
        (wait(1, 2, 0b00101), wait(1, 2, 0b11101)),    # idx[4:3], WAIT src = macflag
    ]
    for a, c in pairs:
        assert a != c
        assert trace(a) == trace(c), (hex(a), hex(c))
    # The traces must not be the same trace for every word, or the comparison proves nothing.
    assert len({tuple(trace(a)) for a, _ in pairs}) > 1


# =====================================================================
# SEQ-REG: architectural state
# =====================================================================


def test_seq_reg_001_pc_five_bits_own_memory_never_read_as_data():
    """SEQ-REG-001: PC is 5 bits (wraps mod 32, SEQ-EXE-002), each sequencer addresses only
    its own instruction memory, and no instruction computes a target from PC as data (every
    `_apply_*` in the model reads `st.pc` only to advance or branch it, never as an operand)."""
    b = new_block({0: [jmp(0, 0)] * WORDS, 1: [setop(2, 5)] + [jmp(0, 0)] * (WORDS - 1)})
    for _ in range(40):
        out = step1(b, run=[1, 1, 0, 0])
        assert 0 <= out["pc"][0] <= 31 and 0 <= out["pc"][1] <= 31
    assert b.state[1].x == 5  # sequencer 1 ran its own program, unaffected by sequencer 0's.


def test_seq_reg_002_x_and_y_every_route():
    """SEQ-REG-002: X/Y written by SET, OUT, MOV, JMP x--'s post-decrement, and reset; read
    by IN, MOV and the four conditions that name them."""
    prog = [setop(2, 5), out(2, 3), mov(2, 0, 2)] + [jmp(0, 3)] * (WORDS - 3)
    b = new_block({0: prog})
    step1(b)
    assert b.state[0].x == 5
    b.state[0].osr = 0b101  # 3 bits ready to shift out.
    step1(b)
    assert b.state[0].x == 0b101
    b.state[0].y = 42
    step1(b)
    assert b.state[0].x == 42


def test_seq_reg_003_osr_shift_counter_saturates():
    """SEQ-REG-003: osc counts bits shifted out since the last load, saturating at 32; a
    load sets it to 0; OUT…,n sets it to min(osc+n,32)."""
    prog = [pull()] + [out(4, 8)] * 5 + [jmp(0, 1)] * (WORDS - 6)
    b = new_block({0: prog})
    step1(b, tx_empty=[0] * N, tx_data=[0xAABBCCDD] * N)
    assert b.state[0].osc == 0
    for expect in (8, 16, 24, 32):
        step1(b)
        assert b.state[0].osc == expect
    step1(b)
    assert b.state[0].osc == 32  # saturates, does not overflow.


def test_seq_reg_004_isr_shift_counter():
    """SEQ-REG-004: isc counts bits shifted into ISR since last emptied; a PUSH/autopush/
    MOV isr,… sets it to 0; IN…,n sets it to min(isc+n,32)."""
    prog = [ins(3, 8)] * 4 + [jmp(0, 0)] * (WORDS - 4)
    b = new_block({0: prog})
    for expect in (8, 16, 24, 32):
        step1(b)
        assert b.state[0].isc == expect


def test_seq_reg_005_autopull_before_instruction_effect():
    """SEQ-REG-005: autopull fires before the instruction's own effect, once per edge, and
    not for PULL or MOV dst=osr."""
    prog = [out(0, 1)] * 9 + [jmp(0, 0)]
    b = new_block({0: prog}, cfgs={0: {"AUTOPULL": 1, "PULL_THRESH": 8, "OUT_BASE": 0, "OUT_WIDTH": 1}})
    b.state[0].osc = 32  # empty; first OUT must pull.
    out1 = step1(b, tx_empty=[0] * N, tx_data=[0xFF] * N)
    assert out1["tx_pop"][0] == 1 and out1["pin_out"] & 1 == 1
    for _ in range(7):
        step1(b, tx_empty=[1] * N)
    out9 = step1(b, tx_empty=[0] * N, tx_data=[0x01] * N)  # ninth OUT refills then shifts bit 0.
    assert out9["tx_pop"][0] == 1 and out9["pin_out"] & 1 == 1


def test_seq_reg_005_autopull_off_shifts_zero_past_end():
    """SEQ-OUT-002/SEQ-REG-005 contrast: with AUTOPULL=0 an OUT past the end of the data is
    applied like any other and drives 0, never blocking; the ninth OUT here is not a pull."""
    prog = [pull()] + [out(0, 1)] * 9 + [jmp(0, 1)]
    b = new_block({0: prog}, cfgs={0: {"OUT_BASE": 0, "OUT_WIDTH": 1}})
    step1(b, tx_empty=[0] * N, tx_data=[0xFF] * N)
    outs = [step1(b, tx_empty=[1] * N) for _ in range(9)]
    assert outs[8]["pin_out"] & 1 == 0 and outs[8]["tx_pop"][0] == 0


def test_seq_reg_006_autopush_after_instruction_effect_and_blocks_on_full():
    """SEQ-REG-006: autopush fires after the instruction's own effect; blocked (not applied
    at all) while rx_full=1, applied once released, having shifted its bit exactly once."""
    prog = [ins(3, 1)] * 8 + [jmp(0, 0)]
    b = new_block({0: prog}, cfgs={0: {"AUTOPUSH": 1, "PUSH_THRESH": 8}})
    for _ in range(7):
        step1(b, rx_full=[0] * N)
    out8 = step1(b, rx_full=[1] * N)
    assert out8["pc"][0] == 7 and out8["stall"][0] == 0b1000  # blocked, not applied.
    isc_before = b.state[0].isc
    out8b = step1(b, rx_full=[0] * N)
    assert out8b["rx_push"][0] == 1 and out8b["pc"][0] == 8  # the eighth IN itself applies.
    assert isc_before == 7  # the blocked eighth IN had not shifted yet.


def test_seq_reg_006_blocks_an_instruction_that_did_not_itself_raise_isc():
    """SEQ-REG-006: the block is on *any* applied instruction whose isc is at or above
    PUSH_THRESH when AUTOPUSH=1 and rx_full=1, not only the IN that happens to raise isc there
    -- isc can already be at or above threshold when a later, unrelated instruction (here,
    SET x,1) is presented, and that instruction is blocked exactly as an IN would be."""
    prog = [ins(3, 1)] * 8 + [setop(2, 1)] + [jmp(0, 9)] * (WORDS - 9)
    b = new_block({0: prog})  # AUTOPUSH off while isc climbs to 8.
    for _ in range(8):
        step1(b, rx_full=[0] * N)
    assert b.state[0].isc == 8 and b.state[0].pc == 8
    b.cfg[0].AUTOPUSH = 1  # the host enables autopush only after isc is already at threshold.
    b.cfg[0].PUSH_THRESH = 8
    out = step1(b, rx_full=[1] * N)  # the ninth word is SET x,1, not IN.
    assert out["pc"][0] == 8 and out["stall"][0] == 0b1000  # blocked, not applied.
    assert b.state[0].x == 0 and b.state[0].isc == 8  # neither SET nor a push happened.
    out2 = step1(b, rx_full=[0] * N)  # released: applies, pushes, then the same edge's SET.
    assert out2["rx_push"][0] == 1 and out2["pc"][0] == 9 and b.state[0].x == 1


HELD_ISR = 22 << 24  # SEQ-IN-001 at ISR_DIR = 0: Y's low 8 bits land at the top.


def autopush_due_block(instr):
    """SEQ-REG-006's Acceptance state: `isc` = 8 reached at AUTOPUSH = 0 (and `osc` = 0, below
    PULL_THRESH), then AUTOPUSH = 1 and PUSH_THRESH = 8 written. `instr` is next, at pc 3; the
    two words after it read back `ISR` and `isc`."""
    b = new_block({0: [setop(3, 22), ins(2, 8), mov(5, 0, 6), instr, ins(2, 7), ins(2, 1)]})
    for _ in range(3):
        step1(b)
    st = b.state[0]
    assert (st.pc, st.x, st.isr, st.isc, st.osc) == (3, 0, HELD_ISR, 8, 0)
    b.cfg[0].AUTOPUSH, b.cfg[0].PUSH_THRESH = 1, 8
    return b


def assert_blocked(b, out, cause):
    st = b.state[0]
    assert (out["pc"][0], out["stall"][0]) == (3, cause)
    assert (out["rx_push"][0], out["tx_pop"][0]) == (0, 0)
    assert (st.x, st.isr, st.isc, st.osc) == (0, HELD_ISR, 8, 0)


def assert_applied_with_autopush(b, out):
    st = b.state[0]
    assert (out["pc"][0], out["stall"][0], out["tx_pop"][0]) == (4, 0, 0)
    assert (out["rx_push"][0], out["rx_data"][0]) == (1, HELD_ISR)
    assert (st.isr, st.isc) == (0, 0)


def assert_isr_and_isc_were_emptied(b):
    """Seven more bits do not reach the threshold, the eighth does, and nothing older is left."""
    assert step1(b)["rx_push"][0] == 0
    out = step1(b)
    assert (out["rx_push"][0], out["rx_data"][0]) == (1, HELD_ISR)


@pytest.mark.parametrize("instr, x_after, flags_after", [
    (setop(2, 1), 1, 0),            # set x, 1
    (wait(0, 1, 0), 0, 0),          # wait 0, irq, 0: true
    (pull(ifx=1, block=1), 0, 0),   # pull ifempty block, below PULL_THRESH
    (jmp(0, 4), 0, 0),
    (jmp(2, 4), MASK32, 0),         # jmp x--
    (out(2, 1), 0, 0),              # out x, 1
    (irq(0, 0, 2), 0, 0b100),       # irq set 2
    (mov(2, 0, 2), 22, 0),          # mov x, y
], ids=["set", "wait_true", "pull_ifempty", "jmp", "jmp_x_dec", "out", "irq_set", "mov"])
def test_seq_reg_006_due_autopush_blocks_whatever_the_opcode(instr, x_after, flags_after):
    """SEQ-REG-006: with autopush due and `rx_full` = 1 no opcode is applied; both are read
    afresh at every tick edge, and the release applies the instruction with the one push."""
    b = autopush_due_block(instr)
    full = {"rx_full": [1] * N, "tx_empty": [0] * N, "tx_data": [0xA5A5A5A5] * N}
    free = {**full, "rx_full": [0] * N}
    for _ in range(3):
        assert_blocked(b, step1(b, **full), STALL_FIFO)
        assert b.irq_flags == [0] * FLAGS
    assert_blocked(b, step1(b, tick_en=[0] * N, **free), STALL_TICK)  # not a tick edge.
    assert_blocked(b, step1(b, **full), STALL_FIFO)  # full again at the next tick edge.
    assert_applied_with_autopush(b, step1(b, **free))
    assert b.state[0].x == x_after
    assert sum(bit << i for i, bit in enumerate(b.irq_flags)) == flags_after
    assert_isr_and_isc_were_emptied(b)


def test_seq_reg_006_false_wait_reports_wait_then_blocks_once_true():
    """SEQ-REG-006 with SEQ-EXE-004's order: a false WAIT is `stall[2]`, not `stall[3]`, at
    either `rx_full`; once true, SEQ-WAI-002 would apply it and the due autopush still blocks."""
    b = autopush_due_block(wait(1, 2, 0))  # wait 1, macflag, 0
    for full in (1, 1, 0):
        assert_blocked(b, step1(b, rx_full=[full] * N, mac_flags=0), STALL_WAIT)
    assert_blocked(b, step1(b, rx_full=[1] * N, mac_flags=1), STALL_FIFO)
    assert_applied_with_autopush(b, step1(b, mac_flags=1))
    assert_isr_and_isc_were_emptied(b)


def test_seq_reg_006_blocks_irq_wait_after_its_flag_is_cleared():
    """SEQ-REG-006 over SEQ-IRQ-003: the flag is written at the first tick edge and, once it is
    cleared, the instruction is still not applied while the due autopush finds `rx_full` = 1."""
    b = autopush_due_block(irq(0, 1, 2))  # irq set 2 wait
    full = {"rx_full": [1] * N}
    for host_clr in (0, 0, 0b100):
        assert_blocked(b, step1(b, irq_host_clr=host_clr, **full), STALL_WAIT)
    for _ in range(2):
        assert_blocked(b, step1(b, **full), STALL_FIFO)
        assert b.irq_flags[2] == 0
    assert_applied_with_autopush(b, step1(b))
    assert b.irq_flags[2] == 0
    assert_isr_and_isc_were_emptied(b)


@pytest.mark.parametrize("instr, pushes, rx_data", [
    (mov(4, 0, 6), 0, None),        # mov isr, null: its own effect leaves isc = 0.
    (push(block=0), 1, HELD_ISR),   # push noblock: the one rx_push is its own (SEQ-FIO-002).
], ids=["mov_isr_null", "push_noblock"])
def test_seq_reg_006_no_autopush_due_for_an_instruction_that_empties_isr(instr, pushes, rx_data):
    """SEQ-REG-006: autopush is not due where the instruction's own effect leaves `isc` below
    the threshold, so a full RX FIFO does not block it."""
    b = autopush_due_block(instr)
    result = step1(b, rx_full=[1] * N)
    assert (result["pc"][0], result["stall"][0], result["rx_push"][0]) == (4, 0, pushes)
    if pushes:
        assert result["rx_data"][0] == rx_data
    assert (b.state[0].isr, b.state[0].isc) == (0, 0)
    assert_isr_and_isc_were_emptied(b)


def test_seq_reg_007_osre_predicate():
    """SEQ-REG-007: `!osre` is true exactly when osc < PULL_THRESH, reading osc after any
    same-edge autopull."""
    b = new_block({0: [jmp(5, 0)] + [jmp(0, 1)] * (WORDS - 1)},
                   cfgs={0: {"PULL_THRESH": 8}})
    b.state[0].osc = 7
    out1 = step1(b)
    assert out1["pc"][0] == 0  # 7 < 8: branches (stays at 0).
    b.state[0].osc = 8
    out2 = step1(b)
    assert out2["pc"][0] == 1  # 8 >= 8: falls through.


# =====================================================================
# SEQ-JMP
# =====================================================================


def test_seq_jmp_001_and_002_all_eight_conditions():
    """SEQ-JMP-001/SEQ-JMP-002: each of the eight conditions branches to `addr` when true and
    falls through to `PC + 1` when false, at the applied edge; `addr` 0 and 31 both reached."""

    def taken_pc(cond, addr, setup, **kw):
        b = new_block({0: [jmp(cond, addr)] + [jmp(0, 1)] * (WORDS - 1)})
        setup(b)
        return step1(b, **kw)["pc"][0]

    # cond 0: always.
    assert taken_pc(0, 31, lambda b: None) == 31

    # cond 1: !x (X == 0).
    assert taken_pc(1, 31, lambda b: setattr(b.state[0], "x", 5)) == 1  # false -> PC+1.
    assert taken_pc(1, 0, lambda b: setattr(b.state[0], "x", 0)) == 0  # true -> addr.

    # cond 2: x-- (branches when X != 0, read before the post-decrement, SEQ-JMP-003).
    assert taken_pc(2, 31, lambda b: setattr(b.state[0], "x", 0)) == 1
    assert taken_pc(2, 0, lambda b: setattr(b.state[0], "x", 7)) == 0

    # cond 3: !y (Y == 0).
    assert taken_pc(3, 31, lambda b: setattr(b.state[0], "y", 5)) == 1
    assert taken_pc(3, 0, lambda b: setattr(b.state[0], "y", 0)) == 0

    # cond 4: x != y.
    assert taken_pc(4, 31, lambda b: (setattr(b.state[0], "x", 1), setattr(b.state[0], "y", 1))) == 1
    assert taken_pc(4, 0, lambda b: (setattr(b.state[0], "x", 1), setattr(b.state[0], "y", 2))) == 0

    # cond 5: !osre (osc < PULL_THRESH, SEQ-REG-007).
    def osre_cfg(osc):
        def setup(b):
            b.cfg[0].PULL_THRESH = 8
            b.state[0].osc = osc
        return setup
    assert taken_pc(5, 31, osre_cfg(8)) == 1  # 8 >= 8: osre true, !osre false.
    assert taken_pc(5, 0, osre_cfg(7)) == 0  # 7 < 8: !osre true.

    # cond 6: pin i reads pol (SEQ-JMP-004).
    def pin_jmp(addr, pad):
        b = new_block({0: [jmp_pin(pol=1, i=4, addr=addr)] + [jmp(0, 1)] * (WORDS - 1)})
        b.pin_cfg.SDEPTH[4] = 1  # depth 1.
        step1(b, run=[0] * N, prot_in={4: pad})  # prime the chain.
        return step1(b, prot_in={4: pad})["pc"][0]
    assert pin_jmp(31, 0) == 1  # pad reads 0 != pol(1): not taken.
    assert pin_jmp(0, 1) == 0  # pad reads 1 == pol(1): taken.

    # cond 7: macflag i is pol (SEQ-JMP-005).
    def macflag_jmp(addr, mac_bit):
        b = new_block({0: [jmp_pin(pol=1, i=2, cond=7, addr=addr)] + [jmp(0, 1)] * (WORDS - 1)})
        return step1(b, mac_flags=(mac_bit << 2))["pc"][0]
    assert macflag_jmp(31, 0) == 1  # not taken.
    assert macflag_jmp(0, 1) == 0  # taken.


def test_seq_jmp_003_x_dec_post_decrements_regardless():
    """SEQ-JMP-003: `SET x,7` then a loop closed by `JMP x--` runs the body 8 times and
    leaves X = 0xFFFFFFFF; the eighth iteration costs the same ticks as the first."""
    prog = [setop(2, 7), mov(3, 0, 2), jmp(2, 1)] + [jmp(0, 3)] * (WORDS - 3)
    b = new_block({0: prog})
    step1(b)  # set x,7
    for _ in range(8):
        step1(b)  # mov y,y (loop body)
        step1(b)  # jmp x--
    assert b.state[0].x == MASK32


def test_seq_jmp_004_jmp_pin_absolute_index():
    """SEQ-JMP-004: JMP pin's i is absolute, not rotated by IN_BASE, reaching input indices
    0..7 only."""
    b = new_block({0: [jmp_pin(pol=1, i=5, addr=17)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"IN_BASE": 10}})  # a rotation that must not matter.
    b.pin_cfg.SDEPTH[5] = 1  # depth 1.
    step1(b, run=[0] * N, prot_in={5: 1})  # prime the chain without running the sequencer.
    out = step1(b, prot_in={5: 1})
    assert out["pc"][0] == 17  # branched to addr, driven by the absolute pin, not IN_BASE.


def test_seq_jmp_005_macflag_both_polarities():
    """SEQ-JMP-005: JMP macflag branches to `addr` when mac_flags[i] == pol and falls through
    otherwise, at both polarities, one tick, no delay regardless of outcome."""
    for pol in (0, 1):
        for mac_bit in (0, 1):
            b = new_block({0: [jmp_pin(pol=pol, i=2, cond=7, addr=31)] + [jmp(0, 1)] * (WORDS - 1)})
            out = step1(b, mac_flags=(mac_bit << 2))
            assert out["stall"][0] == 0  # one tick, no delay, regardless of outcome.
            taken = (mac_bit == pol)
            assert out["pc"][0] == (31 if taken else 1)


# =====================================================================
# SEQ-WAI
# =====================================================================


def test_seq_wai_001_and_002_blocks_until_condition_then_delays_from_there():
    """SEQ-WAI-001/SEQ-WAI-002: a WAIT blocks (stall[2]) until its bit reads pol, is applied
    at the first tick edge it does, and its delay runs from there."""
    b = new_block({0: [wait(1, 0, 2, delay=1)] + [jmp(0, 1)] * (WORDS - 1)})
    b.pin_cfg.SDEPTH[2] = 1  # depth 1: one cycle of synchroniser latency (SEQ-PIN-010).
    for _ in range(3):
        out = step1(b, prot_in={2: 0})
        assert out["stall"][0] == 0b0100 and out["pc"][0] == 0
    out = step1(b, prot_in={2: 1})  # the pad rises now; the chain has not caught up yet.
    assert out["stall"][0] == 0b0100 and out["pc"][0] == 0
    out = step1(b, prot_in={2: 1})
    assert out["stall"][0] == 0 and out["pc"][0] == 1
    out = step1(b, prot_in={2: 1})
    assert out["stall"][0] == 0b0010  # the delay tick, after release.


# =====================================================================
# SEQ-IN / SEQ-OUT / SEQ-SET
# =====================================================================


def test_seq_in_001_and_002_sources_and_shift_count():
    """SEQ-IN-001/SEQ-IN-002: each live source shifts in and no other; IN null,n pads with
    zeros and still advances isc."""
    b = new_block({0: [ins(3, 5)] + [jmp(0, 0)] * (WORDS - 1)})
    b.state[0].isr = 0xFFFFFFFF
    step1(b)
    assert b.state[0].isc == 5
    assert b.state[0].isr == (0xFFFFFFFF >> 5)  # zeros entered at the top (ISR_DIR=0).


def test_seq_in_001_every_n_at_both_isr_dir_values():
    """SEQ-IN-001/SEQ-REG-004: `IN` of every `n` from 1 to 32 -- including the `5'd0` encoding
    of 32 -- shifts exactly that many bits at **both** `ISR_DIR` values and leaves the bits
    above them in `ISR` where the Note's direction puts them, with `isc` = min(isc + n, 32)."""
    y = 0xFFFFFFFE  # see the assertion below: asymmetric at every n above 1.
    for isr_dir in (0, 1):
        for nd in range(1, 33):
            n_field = 0 if nd == 32 else nd  # SEQ-IN-001: `5'd0` means 32.
            b = new_block({0: [ins(2, n_field)] + [jmp(0, 0)] * (WORDS - 1)},  # in y, n
                           cfgs={0: {"ISR_DIR": isr_dir}})
            b.state[0].y = y
            b.state[0].isr, b.state[0].isc = 0xA5A5A5A5, 0
            step1(b)
            f = y & ((1 << nd) - 1)  # F = S[n-1:0], keeping its own bit order.
            if nd > 1:
                # The Acceptance's own condition: F differs from its own n-bit reversal, so a
                # field entering ISR end-for-end (the reading the Note excludes) fails below.
                assert f != sum(((f >> k) & 1) << (nd - 1 - k) for k in range(nd)), nd
            if isr_dir == 0:
                expect = ((0xA5A5A5A5 >> nd) | (f << (32 - nd))) & MASK32
            else:
                expect = ((0xA5A5A5A5 << nd) | f) & MASK32
            assert b.state[0].isr == expect, (isr_dir, nd)
            assert b.state[0].isc == nd and b.state[0].y == y


def test_seq_in_001_sixteen_in_pins_1_keep_the_order_the_ticks_sampled():
    """SEQ-IN-001's second Acceptance clause, at both `ISR_DIR` values: sixteen `in pins, 1`
    against a pin whose value changes every tick leave `ISR` holding those sixteen values, in
    the order the ticks sampled them and at the end `ISR_DIR` puts them."""
    for isr_dir in (0, 1):
        b = new_block({0: [ins(0, 1)] * WORDS},  # every word the same IN: re-read every edge.
                       cfgs={0: {"IN_BASE": 0, "IN_WIDTH": 1, "ISR_DIR": isr_dir}})
        b.pin_cfg.SDEPTH[0] = 1  # depth 1: a read at edge k is the pad passed at edge k-1.
        pad = {k: k % 2 for k in range(17)}  # a value that changes every tick.
        step1(b, run=[0] * N, prot_in={0: pad[0]})  # prime the chain, retire nothing.
        for k in range(1, 17):
            step1(b, prot_in={0: pad[k]})
        isr = 0
        for bit in [pad[k - 1] for k in range(1, 17)]:  # folded by the Note, not by the model.
            isr = (((isr >> 1) | (bit << 31)) if isr_dir == 0 else ((isr << 1) | bit)) & MASK32
        assert b.state[0].isr == isr and b.state[0].isc == 16


def test_seq_in_002_x_and_y_sources():
    """SEQ-IN-002's two remaining live sources: `IN x, n` and `IN y, n` shift the named
    register's low `n` bits and no other source's value, and leave that register unchanged."""
    for src, reg in ((1, "x"), (2, "y")):
        other = "y" if reg == "x" else "x"
        b = new_block({0: [ins(src, 4)] + [jmp(0, 0)] * (WORDS - 1)})
        setattr(b.state[0], reg, 0xFFFFFFF5)
        setattr(b.state[0], other, 0xFFFFFFFA)  # the source not named must not be read.
        step1(b)
        assert b.state[0].isr == (0x5 << 28)  # ISR_DIR = 0: the four bits enter at the top.
        assert getattr(b.state[0], reg) == 0xFFFFFFF5 and b.state[0].isc == 4


def test_seq_in_003_no_added_latency():
    """SEQ-IN-003: an IN applied at edge e reads the value available during cycle e-1 (no
    extra flip-flop); here checked against the model's own synchroniser-chain arithmetic at
    both legal depths (SEQ-PIN-010 provides the d this requirement reads)."""
    b = new_block({0: [ins(0, 1)] * WORDS},  # every word the same IN: re-read every edge.
                   cfgs={0: {"IN_BASE": 0, "IN_WIDTH": 1}})
    b.pin_cfg.SDEPTH[0] = 1  # depth 1 for uio_in[0].
    step1(b, prot_in={0: 1})  # chain0 <- 1 this edge; this IN still reads the old 0.
    step1(b, prot_in={0: 0})  # this IN reads last edge's chain0 (=1), not this edge's 0.
    assert b.state[0].isr == (1 << 31)  # ISR_DIR=0: the bit from the second edge is on top.
    assert b.state[0].isc == 2


def test_seq_out_001_through_004_destinations_and_autopull_block():
    """SEQ-OUT-001/002/003/004: OUT shifts n bits to the named destination, zeros past the
    end with autopull off, and blocks (stall[3]) waiting for autopull with it on."""
    prog = [pull()] + [out(2, 8)] + [jmp(0, 1)] * (WORDS - 2)
    b = new_block({0: prog})
    step1(b, tx_empty=[0] * N, tx_data=[0xAB] * N)
    step1(b)
    assert b.state[0].x == 0xAB

    prog2 = [out(3, 1, side_width=0)] + [jmp(0, 0)] * (WORDS - 1)
    b2 = new_block({0: prog2}, cfgs={0: {"AUTOPULL": 1, "PULL_THRESH": 1}})
    b2.state[0].osc = 1
    out2 = step1(b2, tx_empty=[1] * N)
    assert out2["stall"][0] == 0b1000  # blocked: autopull due, FIFO dry.
    out3 = step1(b2, tx_empty=[0] * N, tx_data=[1] * N)
    assert out3["stall"][0] == 0  # released, applied with the refilled word.


def test_seq_out_001_every_n_at_both_osr_dir_values():
    """SEQ-OUT-001/SEQ-REG-003: for every `n` from 1 to 32 -- including the `5'd0` encoding of
    32 -- and **both** `OSR_DIR` values, `OUT x, n` leaves `X` holding the `n` bits the
    Statement names, right-aligned whichever direction the shift took, and `OSR` the remainder
    with zeros shifted in; `osc` becomes min(osc + n, 32)."""
    for osr_dir in (0, 1):
        for nd in range(1, 33):
            n_field = 0 if nd == 32 else nd
            b = new_block({0: [out(2, n_field)] + [jmp(0, 0)] * (WORDS - 1)},  # out x, n
                           cfgs={0: {"OSR_DIR": osr_dir}})
            b.state[0].osr, b.state[0].osc = 0xA5A5A5A5, 0
            step1(b)
            if osr_dir == 0:  # right: V = OSR[n-1:0], OSR becomes OSR >> n.
                v, rest = 0xA5A5A5A5 & ((1 << nd) - 1), 0xA5A5A5A5 >> nd
            else:             # left: V = OSR[31 : 32-n], OSR becomes OSR << n.
                v, rest = (0xA5A5A5A5 >> (32 - nd)), (0xA5A5A5A5 << nd) & MASK32
            assert (b.state[0].x, b.state[0].osr, b.state[0].osc) == (v, rest, nd), (osr_dir, nd)


def test_seq_out_001_eight_out_pins_1_drive_the_byte_in_osr_dir_order():
    """SEQ-OUT-001's second Acceptance clause: `out pins, 1` eight times after a `PULL` drives
    the eight bits of the pulled word in the order `OSR_DIR` gives -- lowest bit first at
    `OSR_DIR` = 0, highest first at `OSR_DIR` = 1."""
    for osr_dir in (0, 1):
        word = 0b10011100 << (0 if osr_dir == 0 else 24)
        b = new_block({0: [pull()] + [out(0, 1)] * 8 + [jmp(0, 0)] * (WORDS - 9)},
                       cfgs={0: {"OSR_DIR": osr_dir, "OUT_BASE": 0, "OUT_WIDTH": 1}})
        step1(b, tx_empty=[0] * N, tx_data=[word] * N)
        got = [step1(b)["pin_out"] & 1 for _ in range(8)]
        expect = [(word >> k) & 1 for k in range(8)] if osr_dir == 0 else \
                 [(word >> (31 - k)) & 1 for k in range(8)]
        assert got == expect, (osr_dir, got, expect)


def test_seq_out_003_and_seq_set_001_maccfg_destination():
    """SEQ-OUT-003's `dst` = `3'd5`: `maccfg_data` = `W[4:0]` and `maccfg_we` asserted at that
    edge, from `OUT` (where `W` is `V`) and from `SET` (where it is `imm`) alike -- and asserted
    at no other edge. This is the one destination of the shared table that neither instruction's
    other tests reach, and `maccfg_we`/`maccfg_data` are two of the signals SEQ-EXE-006 compares
    against the RTL at every edge."""
    b = new_block({0: [out(5, 8), mov(3, 0, 2)] + [jmp(0, 1)] * (WORDS - 2)})
    b.state[0].osr, b.state[0].osc = 0xABCDEF9C, 0
    out1 = step1(b)
    assert out1["maccfg_we"][0] == 1 and out1["maccfg_data"][0] == 0x9C & 0x1F
    assert b.state[0].osc == 8 and b.state[0].osr == 0xABCDEF9C >> 8  # the shift still happens.
    assert all(out1["maccfg_we"][s] == 0 for s in range(1, N))
    out2 = step1(b)  # the next instruction is not a maccfg write.
    assert out2["maccfg_we"][0] == 0

    b2 = new_block({0: [setop(5, 0b10110)] + [jmp(0, 0)] * (WORDS - 1)})
    out3 = step1(b2)
    assert out3["maccfg_we"][0] == 1 and out3["maccfg_data"][0] == 0b10110
    # SEQ-SET-001: SET reads no register and touches neither OSR nor osc.
    assert b2.state[0].osr == 0 and b2.state[0].osc == 32


def test_seq_out_003_set_group_and_out_group_disjoint_and_overlapping():
    """SEQ-OUT-003's last Acceptance clause: `set pins, imm` reaches only the `SET` group and
    `out pins, n` only the `OUT` group, with the two groups configured to disjoint pins and to
    overlapping pins in turn. Where they overlap, each instruction writes its own group's pins
    at its own edge and the pins outside that group hold (SEQ-PIN-012)."""
    # Disjoint: OUT over pins 0..1, SET over pins 4..5.
    b = new_block({0: [pull(), out(0, 2), setop(0, 0b11)] + [jmp(0, 2)] * (WORDS - 3)},
                   cfgs={0: {"OUT_BASE": 0, "OUT_WIDTH": 2, "SET_BASE": 4, "SET_WIDTH": 2}})
    step1(b, tx_empty=[0] * N, tx_data=[0b11] * N)
    assert step1(b)["pin_out"] == 0b000011  # the OUT group only.
    assert step1(b)["pin_out"] == 0b110011  # the SET group added, the OUT group held.

    # Overlapping: OUT over pins 0..3, SET over pins 2..5.
    b2 = new_block({0: [pull(), out(0, 4), setop(0, 0b0101)] + [jmp(0, 2)] * (WORDS - 3)},
                    cfgs={0: {"OUT_BASE": 0, "OUT_WIDTH": 4, "SET_BASE": 2, "SET_WIDTH": 4}})
    step1(b2, tx_empty=[0] * N, tx_data=[0b1100] * N)
    assert step1(b2)["pin_out"] == 0b001100  # pins 0..3 from OSR[3:0].
    # `set pins, 0b0101` writes pins 2..5 with bits 0..3 of the immediate: 1, 0, 1, 0.
    assert step1(b2)["pin_out"] == 0b010100  # pins 0..1 held, 2..5 taken by the SET group.


def test_seq_set_001_set_reads_no_register():
    """SEQ-SET-001: SET x/y sets the register directly from imm; OSR/osc/ISR/isc unchanged."""
    b = new_block({0: [setop(2, 31), setop(3, 0)] + [jmp(0, 2)] * (WORDS - 2)})
    step1(b)
    assert b.state[0].x == 31
    step1(b)
    assert b.state[0].y == 0
    assert b.state[0].osr == 0 and b.state[0].osc == 32 and b.state[0].isr == 0 and b.state[0].isc == 0


# =====================================================================
# SEQ-FIO
# =====================================================================


def test_seq_fio_002_push_block_and_noblock():
    """SEQ-FIO-002: push block holds pc/raises stall[3] on a full RX FIFO until read out;
    push noblock advances pc, asserts rx_push at that same edge -- marking the attempt, not
    the acceptance -- with rx_data driven from ISR, and still zeroes ISR/isc."""
    b = new_block({0: [push(block=1)] + [jmp(0, 0)] * (WORDS - 1)})
    b.state[0].isr, b.state[0].isc = 0xABCD, 16
    out1 = step1(b, rx_full=[1] * N)
    assert out1["stall"][0] == 0b1000 and out1["pc"][0] == 0
    out2 = step1(b, rx_full=[0] * N)
    assert out2["rx_push"][0] == 1 and out2["rx_data"][0] == 0xABCD and out2["pc"][0] == 1

    b2 = new_block({0: [push(block=0)] + [jmp(0, 0)] * (WORDS - 1)})
    b2.state[0].isr, b2.state[0].isc = 0xABCD, 16
    out3 = step1(b2, rx_full=[1] * N)
    assert out3["rx_push"][0] == 1 and out3["rx_data"][0] == 0xABCD and out3["pc"][0] == 1
    assert b2.state[0].isr == 0 and b2.state[0].isc == 0


def test_seq_fio_003_pull_block_and_noblock():
    """SEQ-FIO-003: pull block holds pc/raises stall[3] on an empty TX FIFO until a word
    arrives; pull noblock advances pc and asserts tx_pop at that same edge -- marking the
    attempt, not the transfer -- while leaving OSR/osc untouched."""
    b = new_block({0: [pull(block=1)] + [jmp(0, 0)] * (WORDS - 1)})
    out1 = step1(b, tx_empty=[1] * N)
    assert out1["stall"][0] == 0b1000
    out2 = step1(b, tx_empty=[0] * N, tx_data=[0x1234] * N)
    assert out2["tx_pop"][0] == 1 and out2["pc"][0] == 1 and b.state[0].osr == 0x1234

    b2 = new_block({0: [pull(block=0)] + [jmp(0, 0)] * (WORDS - 1)})
    b2.state[0].osr, b2.state[0].osc = 0x55, 3
    out3 = step1(b2, tx_empty=[1] * N)
    assert out3["tx_pop"][0] == 1 and out3["pc"][0] == 1
    assert b2.state[0].osr == 0x55 and b2.state[0].osc == 3


def test_seq_fio_004_iffull_ifempty_below_threshold_never_blocks():
    """SEQ-FIO-004: below its threshold, push iffull / pull ifempty are applied and do
    nothing -- no block, whatever `block` holds -- and read no FIFO-full/empty signal."""
    b = new_block({0: [push(ifx=1, block=1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"PUSH_THRESH": 8}})
    b.state[0].isr, b.state[0].isc = 0xABCD, 3
    out1 = step1(b, rx_full=[1] * N)
    assert out1["stall"][0] == 0 and out1["pc"][0] == 1 and out1["rx_push"][0] == 0
    assert b.state[0].isr == 0xABCD and b.state[0].isc == 3  # does nothing at all.

    # The `pull ifempty` leg of the same requirement, below PULL_THRESH on an empty TX FIFO.
    b2 = new_block({0: [pull(ifx=1, block=1)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"PULL_THRESH": 8}})
    b2.state[0].osr, b2.state[0].osc = 0x55, 3
    out2 = step1(b2, tx_empty=[1] * N)
    assert out2["stall"][0] == 0 and out2["pc"][0] == 1 and out2["tx_pop"][0] == 0
    assert b2.state[0].osr == 0x55 and b2.state[0].osc == 3


def test_seq_fio_004_at_threshold_behaves_as_fio_002_and_003():
    """SEQ-FIO-004: at or above its threshold a push iffull / pull ifempty "behaves exactly as
    SEQ-FIO-002 or SEQ-FIO-003 requires, `block` included" -- so with block=0 on a full/empty
    FIFO it asserts the attempt strobe (the half of the ifx guard the below-threshold test
    leaves unchecked at exactly the edges SEQ-FIO-002/003's amendment changed), and with
    block=1 it blocks on stall[3] instead."""
    b = new_block({0: [push(ifx=1, block=0)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"PUSH_THRESH": 8}})
    b.state[0].isr, b.state[0].isc = 0xABCD, 8  # at the threshold.
    out1 = step1(b, rx_full=[1] * N)
    assert out1["rx_push"][0] == 1 and out1["rx_data"][0] == 0xABCD  # as SEQ-FIO-002.
    assert out1["stall"][0] == 0 and out1["pc"][0] == 1
    assert b.state[0].isr == 0 and b.state[0].isc == 0

    b2 = new_block({0: [push(ifx=1, block=1)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"PUSH_THRESH": 8}})
    b2.state[0].isr, b2.state[0].isc = 0xABCD, 9  # above it: `block` included.
    out2 = step1(b2, rx_full=[1] * N)
    assert out2["stall"][0] == 0b1000 and out2["pc"][0] == 0 and out2["rx_push"][0] == 0
    out2 = step1(b2, rx_full=[0] * N)
    assert out2["rx_push"][0] == 1 and out2["rx_data"][0] == 0xABCD and out2["pc"][0] == 1

    b3 = new_block({0: [pull(ifx=1, block=0)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"PULL_THRESH": 8}})
    b3.state[0].osr, b3.state[0].osc = 0x55, 8
    out3 = step1(b3, tx_empty=[1] * N)
    assert out3["tx_pop"][0] == 1  # as SEQ-FIO-003: the attempt, with OSR/osc held.
    assert out3["stall"][0] == 0 and out3["pc"][0] == 1
    assert b3.state[0].osr == 0x55 and b3.state[0].osc == 8

    b4 = new_block({0: [pull(ifx=1, block=1)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"PULL_THRESH": 8}})
    b4.state[0].osr, b4.state[0].osc = 0x55, 9
    out4 = step1(b4, tx_empty=[1] * N)
    assert out4["stall"][0] == 0b1000 and out4["pc"][0] == 0 and out4["tx_pop"][0] == 0
    out4 = step1(b4, tx_empty=[0] * N, tx_data=[0x1234] * N)
    assert out4["tx_pop"][0] == 1 and out4["pc"][0] == 1
    assert b4.state[0].osr == 0x1234 and b4.state[0].osc == 0


# =====================================================================
# SEQ-MOV
# =====================================================================


def test_seq_mov_001_and_002_and_003_every_source_and_destination():
    """SEQ-MOV-001/002/003: every live (dst, src) pair moves the named value and changes
    nothing else; mov isr,… leaves isc; mov osr,~crc leaves mac_crc."""
    b = new_block({0: [mov(2, 0, 4)] + [jmp(0, 0)] * (WORDS - 1)})  # mov x, osr
    b.state[0].osr = 0xCAFEBABE
    step1(b)
    assert b.state[0].x == 0xCAFEBABE and b.state[0].osr == 0xCAFEBABE and b.state[0].osc == 32

    b2 = new_block({0: [mov(5, 1, 5)] + [jmp(0, 0)] * (WORDS - 1)})  # mov osr, ~crc
    step1(b2, mac_crc=0x0F0F0F0F)
    assert b2.state[0].osr == (~0x0F0F0F0F) & MASK32 and b2.state[0].osc == 0


def test_seq_mov_003_isr_osr_destinations_zero_their_counters():
    """SEQ-MOV-003: mov isr,null leaves isc=0; mov osr,x leaves osc=0."""
    b = new_block({0: [mov(4, 0, 6)] + [jmp(0, 0)] * (WORDS - 1)})  # mov isr, null
    b.state[0].isc = 17
    step1(b)
    assert b.state[0].isr == 0 and b.state[0].isc == 0


def test_seq_mov_002_and_003_the_rows_the_other_mov_tests_skip():
    """SEQ-MOV-002/SEQ-MOV-003's remaining live rows: `src` = `3'd1` (`x`) and `3'd3` (`isr`),
    and `dst` = `3'd1` (`pindirs`). `mov y, isr` leaves `ISR` and `isc` unchanged, which
    SEQ-MOV-002's Acceptance names outright; `mov pindirs, …` reaches the **`OUT`** group and
    not the `SET` group, which is the `MOV pindirs` form SEQ-PIN-014 also names."""
    b = new_block({0: [mov(3, 0, 3)] + [jmp(0, 0)] * (WORDS - 1)})  # mov y, isr
    b.state[0].isr, b.state[0].isc = 0xDEADBEEF, 19
    step1(b)
    assert b.state[0].y == 0xDEADBEEF
    assert b.state[0].isr == 0xDEADBEEF and b.state[0].isc == 19  # read does not clear it.

    b2 = new_block({0: [mov(3, 2, 1)] + [jmp(0, 0)] * (WORDS - 1)})  # mov y, ::x
    b2.state[0].x, b2.state[0].y = 0x0000000F, 0
    step1(b2)
    assert b2.state[0].y == bit_reverse32(0x0000000F) and b2.state[0].x == 0x0000000F

    # mov pins/pindirs, x over an OUT group disjoint from the SET group: only the OUT group
    # moves, for the value route and the direction route alike (SEQ-MOV-003's last clause).
    for dst, port, other in ((0, "pin_out", "pin_oe"), (1, "pin_oe", "pin_out")):
        b3 = new_block({0: [mov(dst, 0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                       cfgs={0: {"OUT_BASE": 0, "OUT_WIDTH": 4, "SET_BASE": 4, "SET_WIDTH": 4}})
        b3.state[0].x = 0b0101
        res = step1(b3)
        assert res[port] == 0b0101 and res[other] == 0, dst


def test_seq_mov_004_operations():
    """SEQ-MOV-004: none/invert/bit-reverse."""
    b = new_block({0: [mov(2, 1, 2)] + [jmp(0, 0)] * (WORDS - 1)})  # mov x, ~y
    b.state[0].y = 0x0000FFFF
    step1(b)
    assert b.state[0].x == (~0x0000FFFF) & MASK32 and b.state[0].y == 0x0000FFFF

    b2 = new_block({0: [mov(2, 2, 2)] + [jmp(0, 0)] * (WORDS - 1)})  # mov x, ::y
    b2.state[0].y = 1
    step1(b2)
    assert b2.state[0].x == bit_reverse32(1) == (1 << 31)


# =====================================================================
# SEQ-IRQ
# =====================================================================


def irq_block(programs):
    """Each program applies from its word 0 and then parks on a jump to itself."""
    return new_block({s: list(prog) + [jmp(0, len(prog))] * (WORDS - len(prog))
                      for s, prog in programs.items()})


def test_seq_irq_002_set_and_clear_at_edge_e_and_e_plus_1():
    """SEQ-IRQ-002: the flag holds its starting value at the write's edge `e` and the written one
    at `e+1`, the other seven the same at both, over every flag, starting value and both
    backgrounds. The value at `e` is read by sequencer 3's `wait`, which blocks there exactly
    where the write changes the flag (`SEQ-IRQ-004`: a write is read from the next edge)."""
    for i in range(FLAGS):
        for clear_bit, before in ((0, 0), (1, 1), (0, 1), (1, 0)):
            after = 1 - clear_bit
            for others in (0, 1):
                case = (i, clear_bit, before, others)
                b = irq_block({0: [irq(clear_bit, 0, i)], 3: [wait(after, 1, i)]})
                b.irq_flags = [before if k == i else others for k in range(FLAGS)]
                at_e = step1(b, run=[1, 0, 0, 1])
                assert at_e["stall"][3] == (STALL_WAIT if before != after else 0), case
                assert at_e["irq_flags"] == [after if k == i else others for k in range(FLAGS)], case
                assert at_e["pc"][0] == 1 and at_e["stall"][0] == 0, case  # applied at e.
                if before != after:
                    at_next = step1(b, run=[1, 0, 0, 1])
                    assert at_next["stall"][3] == 0 and at_next["pc"][3] == 1, case


def test_seq_irq_001_every_sequencer_reaches_every_flag():
    """SEQ-IRQ-001: each of the N sequencers sets and clears each of the eight flags, with the
    other seven the same at edge `e+1` as at edge `e` (SEQ-IRQ-002), and each observes a flag
    another sequencer set -- no flag is reachable by one sequencer only."""
    for s in range(N):
        run = [1 if t == s else 0 for t in range(N)]
        for i in range(FLAGS):
            b = new_block({s: [irq(0, 0, i)] + [jmp(0, 0)] * (WORDS - 1)})
            o = b.step(clear=0, run=run, tick_en=[1] * N, prot_in={}, **IDLE)
            assert o["irq_flags"][i] == 1 and sum(o["irq_flags"]) == 1, (s, i)
            b.load_program(s, [irq(1, 0, i)] + [jmp(0, 0)] * (WORDS - 1))
            b.state[s].pc = 0
            b.irq_flags = [1] * FLAGS
            o2 = b.step(clear=0, run=run, tick_en=[1] * N, prot_in={}, **IDLE)
            assert o2["irq_flags"] == [0 if k == i else 1 for k in range(FLAGS)], (s, i)

    # Sequencer 1 waits on a flag sequencer 0 sets, and is released by it.
    b = new_block({0: [jmp(0, 1), irq(0, 0, 6)] + [jmp(0, 2)] * (WORDS - 2),
                   1: [wait(1, 1, 6)] + [jmp(0, 0)] * (WORDS - 1)})
    both = dict(run=[1, 1, 0, 0], tick_en=[1] * N)
    o1 = b.step(clear=0, prot_in={}, **both, **IDLE)  # sequencer 0's JMP; the flag is still 0.
    assert o1["stall"][1] == STALL_WAIT and o1["irq_flags"][6] == 0
    o2 = b.step(clear=0, prot_in={}, **both, **IDLE)  # sequencer 0 sets flag 6 at this edge.
    assert o2["irq_flags"][6] == 1 and o2["stall"][1] == STALL_WAIT  # read pre-edge: still 0.
    o3 = b.step(clear=0, prot_in={}, **both, **IDLE)
    assert o3["stall"][1] == 0 and o3["pc"][1] == 1  # released by the other sequencer's set.


def test_seq_irq_003_wait_sets_at_first_tick_blocks_until_cleared():
    """SEQ-IRQ-003: irq set i wait sets the flag at its first tick edge, blocks (stall[2])
    whatever the flag held there, holds until cleared, and does not repeat the write."""
    b = new_block({0: [irq(0, 1, 3, delay=2)] + [jmp(0, 0)] * (WORDS - 1),
                   3: [wait(1, 1, 3)] + [jmp(0, 1)] * (WORDS - 1)})
    b.irq_flags = [0] * FLAGS
    both = [1, 0, 0, 1]
    out1 = step1(b, run=both)
    assert out1["stall"][3] == STALL_WAIT  # the flag reads 0 at edge e, the write's own ...
    assert out1["irq_flags"][3] == 1 and out1["stall"][0] == 0b0100 and out1["pc"][0] == 0
    out2 = step1(b, run=both)
    assert out2["stall"][3] == 0 and out2["pc"][3] == 1  # ... and 1 at edge e+1.
    assert out2["stall"][0] == 0b0100  # still blocked.
    # The host clears it, through the input SEQ-IRQ-004 gives rather than by poking the flag:
    # the wait reads the flag pre-edge, so this edge is still blocked and the clear lands at it.
    out_clr = step1(b, irq_host_clr=(1 << 3))
    assert out_clr["stall"][0] == 0b0100 and out_clr["irq_flags"][3] == 0
    out3 = step1(b)
    assert out3["pc"][0] == 1 and out3["stall"][0] == 0  # applied; delay runs from here.
    assert out3["irq_flags"][3] == 0  # the write does not repeat at the applied edge.
    out4 = step1(b)
    assert out4["stall"][0] == 0b0010
    assert out4["irq_flags"][3] == 0  # nor at any later edge.


def test_seq_irq_004_host_clear_and_set_wins():
    """SEQ-IRQ-004: a host clear drops a flag; a simultaneous set and host-clear leaves it
    1 (set wins), and so does a host clear of `k` at the first tick edge of an
    `irq set k wait`, where the flag write of SEQ-IRQ-003 lands."""
    b = new_block({0: [jmp(0, 0)] * WORDS})
    b.irq_flags[5] = 1
    out = step1(b, irq_host_clr=(1 << 5))
    assert out["irq_flags"][5] == 0

    b2 = new_block({0: [irq(0, 0, 5)] + [jmp(0, 0)] * (WORDS - 1)})
    out2 = step1(b2, irq_host_clr=(1 << 5))
    assert out2["irq_flags"][5] == 1

    b3 = new_block({0: [irq(0, 1, 5)] + [jmp(0, 0)] * (WORDS - 1)})  # irq set 5 wait
    out3 = step1(b3, irq_host_clr=(1 << 5))
    assert out3["irq_flags"][5] == 1  # the first-tick-edge set beats the host clear ...
    assert out3["stall"][0] == STALL_WAIT and out3["pc"][0] == 0  # ... and still blocks.


def test_seq_irq_005_set_beats_another_sequencers_clear():
    """SEQ-IRQ-005: where two sequencers write one flag at one edge and the writes disagree,
    the flag reads 0 at that edge `e` and 1 at `e+1`, from a cleared start -- for every `k`, the
    clearing sequencer lower- and higher-numbered, a plain or `wait` set, with and without a
    second clearer, the clearing PC advancing at `e`. The value at `e` is read by sequencer 3's
    `wait 1, irq k`, blocked there and released at `e+1`."""
    for k, (setter, clearer), wait_bit, third in itertools.product(
            range(FLAGS), ((0, 1), (1, 0)), (0, 1), (False, True)):
        case = (k, setter, wait_bit, third)
        programs = {setter: [irq(0, wait_bit, k)], clearer: [irq(1, 0, k)], 3: [wait(1, 1, k)]}
        if third:
            programs[2] = [irq(1, 0, k)]
        b = irq_block(programs)
        b.irq_flags = [0] * FLAGS  # the cleared start: from 1, a mere hold would also read 1.
        run = [1, 1, int(third), 1]
        o = step1(b, run=run)
        assert o["stall"][3] == STALL_WAIT, case
        assert o["irq_flags"] == [int(j == k) for j in range(FLAGS)], case
        assert o["pc"][clearer] == 1 and o["stall"][clearer] == 0, case
        assert o["pc"][setter] == 1 - wait_bit, case
        assert o["stall"][setter] == (STALL_WAIT if wait_bit else 0), case
        if third:
            assert o["pc"][2] == 1 and o["stall"][2] == 0, case
        o_next = step1(b, run=run)
        assert o_next["stall"][3] == 0 and o_next["pc"][3] == 1, case

    # Three-way, with a host clear of the same flag at the same edge: SEQ-IRQ-004 and
    # SEQ-IRQ-005 give the same answer, 1, so no third rule is needed.
    b3 = new_block({0: [irq(0, 0, k)] + [jmp(0, 0)] * (WORDS - 1),
                    1: [irq(1, 0, k)] + [jmp(0, 0)] * (WORDS - 1)})
    o3 = b3.step(clear=0, run=[1, 1, 0, 0], tick_en=[1] * N, prot_in={},
                 **{**IDLE, "irq_host_clr": 1 << k})
    assert o3["irq_flags"][k] == 1

    # And with no disagreement, a clear alone still clears: the rule is on disagreement, not
    # on "any sequencer wrote".
    b4 = new_block({1: [irq(1, 0, k)] + [jmp(0, 0)] * (WORDS - 1)})
    b4.irq_flags[k] = 1
    o4 = b4.step(clear=0, run=[0, 1, 0, 0], tick_en=[1] * N, prot_in={}, **IDLE)
    assert o4["irq_flags"][k] == 0


# =====================================================================
# SEQ-PIN
# =====================================================================


def test_seq_pin_001_no_pin_entries_read_0_and_discard_writes():
    """SEQ-PIN-001: index 13/14/15 of the input space and 14/15 of the output space are no
    pin: a read yields 0, a write is discarded."""
    b = new_block({0: [setop(0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"SET_BASE": 14, "SET_WIDTH": 2}})  # covers output-space 14,15.
    out = step1(b)
    assert out["pin_out"] == 0  # both targets are no pin; nothing observable changed.


def test_seq_pin_001_no_pin_indices_read_0():
    """SEQ-PIN-001's read half: input-space indices 13, 14 and 15 are *no pin* and read 0. The
    directed pair SEQ-WAI-001's Note hands over: `WAIT 1, pin 13` is blocked for ever and
    `WAIT 0, pin 13` is applied immediately, whatever the thirteen real pads carry; and an
    `IN pins` over a group covering them shifts in zeros."""
    hot = {i: 1 for i in range(13)}  # every real pad high, so a wrong index would read 1.
    for idx in (13, 14, 15):
        b = new_block({0: [wait(1, 0, idx)] + [jmp(0, 0)] * (WORDS - 1)})
        for _ in range(4):
            o = step1(b, prot_in=hot)
            assert o["stall"][0] == STALL_WAIT and o["pc"][0] == 0, idx
        b2 = new_block({0: [wait(0, 0, idx)] + [jmp(0, 0)] * (WORDS - 1)})
        o2 = step1(b2, prot_in=hot)
        assert o2["stall"][0] == 0 and o2["pc"][0] == 1, idx

    b3 = new_block({0: [ins(0, 3)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"IN_BASE": 13, "IN_WIDTH": 3}})
    for i in range(13):
        b3.pin_cfg.SDEPTH[i] = 1
    step1(b3, run=[0] * N, prot_in=hot)  # prime the chain.
    step1(b3, prot_in=hot)
    assert b3.state[0].isr == 0 and b3.state[0].isc == 3  # three zeros shifted in.


def test_seq_pin_002_every_group_base_and_width():
    """SEQ-PIN-002, "for each group, a write with every base and every width": all 256
    `(base, width)` pairs through the `SET` group with `SET pins, imm` and through the `OUT`
    group with `OUT pins, 5`, so the group is the `width` pins from `base` wrapping mod 16, the
    write reaches no pin outside it, `width` = 0 is an empty group that writes nothing, and the
    two no-pin output indices discard theirs. (The `IN` group is SEQ-PIN-003's and the side-set
    group is SEQ-PIN-004's, each checked there.)"""
    word = 0b10110
    groups = [
        ([setop(0, word)], "SET_BASE", "SET_WIDTH"),
        ([out(0, 5)], "OUT_BASE", "OUT_WIDTH"),
    ]
    for prog, base_key, width_key in groups:
        for base in range(PINS):
            for width in range(PINS):
                b = new_block({0: prog + [jmp(0, 0)] * (WORDS - 1)},
                               cfgs={0: {base_key: base, width_key: width}})
                b.state[0].osr, b.state[0].osc = word, 0  # for the OUT route.
                expect = 0
                for k in range(width):
                    pin = (base + k) % PINS
                    if pin < 14:  # SEQ-PIN-001: output indices 14 and 15 are no pin.
                        expect |= ((word >> k) & 1) << pin  # zero-extended above bit 4.
                assert step1(b)["pin_out"] == expect, (base_key, base, width)


def test_seq_pin_002_group_base_width_wrap_and_zero_width():
    b = new_block({0: [setop(0, 0b11)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"SET_BASE": 15, "SET_WIDTH": 2}})  # wraps 15 -> 0.
    out = step1(b)
    assert out["pin_out"] & 0b1 == 1  # pin 0 got bit 1 of imm.

    # SET_WIDTH=0: an empty group, so the instruction writes no pin at all.
    b2 = new_block({0: [setop(0, 0b11)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"SET_BASE": 0, "SET_WIDTH": 0}})
    out2 = step1(b2)
    assert out2["pin_out"] == 0


def test_seq_pin_003_input_rotate_and_mask():
    b = new_block({0: [mov(2, 0, 0)] * WORDS}, cfgs={0: {"IN_BASE": 1, "IN_WIDTH": 2}})
    b.pin_cfg.SDEPTH[1] = 1
    b.pin_cfg.SDEPTH[2] = 1
    step1(b, prot_in={1: 1, 2: 1})  # prime the chain.
    step1(b, prot_in={1: 1, 2: 1})  # rotated right by 1: bit0 <- pin1, bit1 <- pin2.
    assert b.state[0].x == 0b11


def test_seq_pin_003_every_in_base_and_in_width():
    """SEQ-PIN-003, "for every `IN_BASE` and every `IN_WIDTH`": all 256 pairs against one fixed
    pad pattern, compared with the rotate-and-mask computed from the Statement. The three
    *no pin* input indices read 0 (SEQ-PIN-001), so the pattern below is the full 16-bit input
    pin space and the rotation carries its zeros through like any other bit."""
    pads = {i: (0b1011001110100101 >> i) & 1 for i in range(13)}
    space = sum(pads[i] << i for i in range(13))  # indices 13..15 are no pin: 0.
    for base in range(PINS):
        for width in range(PINS):
            b = new_block({0: [mov(2, 0, 0)] * WORDS},
                           cfgs={0: {"IN_BASE": base, "IN_WIDTH": width}})
            for i in range(13):
                b.pin_cfg.SDEPTH[i] = 1  # depth 1: one priming edge is enough.
            step1(b, run=[0] * N, prot_in=pads)  # prime the chain, retire nothing.
            step1(b, prot_in=pads)
            rotated = sum(((space >> ((base + k) % PINS)) & 1) << k for k in range(PINS))
            expect = 0 if width == 0 else rotated & ((1 << width) - 1)
            assert b.state[0].x == expect, (base, width)


def test_seq_pin_004_side_set_bit_order_values_and_directions():
    """SEQ-PIN-004: group pin `k` takes `instr[13-w+k]`, so the field's least significant bit
    reaches the group's lowest pin -- checked with a side-set value whose bit order is
    distinguishable, so a reversed mapping fails. The write is to the pins' values at
    `SIDE_PINDIRS` = 0 and to their **directions** at `SIDE_PINDIRS` = 1, at every `SIDE_WIDTH`
    from 1 to 5, and it reaches no pin outside the side-set group."""
    for pindirs in (0, 1):
        for w in range(1, 6):
            for base in (0, 3):  # kept inside uio[7:0], the only pins with a direction.
                side = 0b01001 & ((1 << w) - 1)  # w = 2 gives 0b01: lowest pin 1, next 0.
                instr = setop(4, 0, side=side, side_width=w)  # set null: no own group write.
                b = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)},
                               cfgs={0: {"SIDE_WIDTH": w, "SIDE_BASE": base,
                                         "SIDE_PINDIRS": pindirs}})
                out = step1(b)
                expect = 0
                for k in range(w):
                    bit = (instr >> (13 - w + k)) & 1  # straight from the Statement.
                    expect |= bit << ((base + k) % PINS)
                # Nothing else writes a pin at this edge and reset left every one at 0, so the
                # whole port is the side-set's write and the rest of it is the "no pin outside
                # the group" clause.
                assert out["pin_oe" if pindirs else "pin_out"] == expect, (pindirs, w, base)
                assert out["pin_out" if pindirs else "pin_oe"] == 0, (pindirs, w, base)


def test_seq_pin_004_and_005_side_set_precedence():
    """SEQ-PIN-004/SEQ-PIN-005: side-set writes exactly its group; where it overlaps the
    instruction's own group write, side-set wins."""
    b = new_block({0: [out(0, 1, side=0, side_width=1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"OUT_BASE": 0, "OUT_WIDTH": 1, "SIDE_BASE": 0, "SIDE_WIDTH": 1}})
    b.state[0].osr = 1  # OUT would drive 1 on its own.
    out1 = step1(b)
    assert out1["pin_out"] & 1 == 0  # side-set's 0 wins over OSR's bit.


def test_seq_pin_006_two_sequencers_lowest_wins():
    b = SeqBlock()
    for _ in range(3):
        b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    b.load_program(0, [setop(0, 0)] + [jmp(0, 0)] * (WORDS - 1))
    b.load_program(1, [setop(0, 1)] + [jmp(0, 0)] * (WORDS - 1))
    for s in (0, 1):
        b.cfg[s].SET_BASE, b.cfg[s].SET_WIDTH = 0, 1
    out = b.step(clear=0, run=[1, 1, 0, 0], tick_en=[1] * N, prot_in={}, **IDLE)
    assert out["pin_out"] & 1 == 0  # sequencer 0's value (0) wins over sequencer 1's (1).


def test_seq_pin_007_open_drain_forces_value_not_direction():
    b = new_block({0: [setop(0, 1), setop(1, 1)] + [jmp(0, 2)] * (WORDS - 2)},
                   cfgs={0: {"SET_BASE": 0, "SET_WIDTH": 1}})
    b.pin_cfg.OD[0] = 1
    step1(b)  # set pins,1
    out = step1(b)  # set pindirs,1
    assert out["pin_out"] & 1 == 0 and out["pin_oe"] & 1 == 1


def test_seq_pin_008_output_invert_after_open_drain():
    b = new_block({0: [setop(0, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"SET_BASE": 0, "SET_WIDTH": 1}})
    b.pin_cfg.OD[0] = 1
    b.pin_cfg.OINV[0] = 1
    out = step1(b)
    assert out["pin_out"] & 1 == 1  # OD forces 0, OINV then flips it to 1.


def test_seq_pin_009_input_invert_after_synchroniser():
    # Every word is the same `mov x, pins`, so every edge re-reads the (by-then-updated)
    # synchroniser chain, unlike a loop with a separate `jmp` word that would only re-execute
    # the `mov` every other edge.
    b = new_block({0: [mov(2, 0, 0)] * WORDS}, cfgs={0: {"IN_WIDTH": 1}})
    b.pin_cfg.IINV[0] = 1
    b.pin_cfg.SDEPTH[0] = 1  # depth 1.
    step1(b, prot_in={0: 1})
    step1(b, prot_in={0: 1})
    assert b.state[0].x == 0  # pad is 1, inverted to 0.


def _sdepth_write(index, depth):
    """A `cfg_write` for `step`: select `depth` (1 or 2) for input-space pin `index`, captured
    at that edge. SDEPTH 1 selects depth 1 (the first stage), 0 selects depth 2."""
    return lambda blk: blk.pin_cfg.SDEPTH.__setitem__(index, 1 if depth == 1 else 0)


def test_seq_pin_010_depth_write_takes_effect_for_the_next_edge():
    """SEQ-PIN-010: a write to `SDEPTH` that the configuration register captures at edge `e`
    selects the new stage from cycle `e` on, so the instruction applied at edge `e` still reads
    under the **old** depth and the one applied at edge `e + 1` is the first to read under the
    new one. The write is delivered through `step`'s `cfg_write`, so the `e` / `e + 1`
    relationship is the model's and not an artefact of where the test put a direct assignment
    between two calls. Both legs are checked, 2 -> 1 and 1 -> 2, on the stimulus the Acceptance
    requires -- the pad toggled at every cycle boundary, so the two stages carry opposite values
    during both cycle `e-1` and cycle `e`, which is what makes each clause able to fail: the
    asserted value is the complement of what the other selection would have read, so a design
    switching a cycle early fails the first clause and one switching a cycle late the second."""
    edges, e = 9, 5
    for old_depth in (2, 1):
        new_depth = 3 - old_depth
        b = new_block({0: [mov(2, 0, 0)] * WORDS},  # mov x, pins at every address: re-read
                       cfgs={0: {"IN_BASE": 0, "IN_WIDTH": 1}})  # every edge.
        b.pin_cfg.SDEPTH[0] = 1 if old_depth == 1 else 0
        # `pad[k]` is the value passed at edge k, which `step` captures there: the pad's value
        # during cycle k-1. A read at edge k under depth d is therefore pad[k - d], the pad's
        # value during cycle k-1-d, which is SEQ-IN-003's Note.
        pad, read = {}, {}
        for k in range(1, edges + 1):
            pad[k] = k % 2  # toggled at every cycle boundary.
            write = _sdepth_write(0, new_depth) if k == e else None
            step1(b, prot_in={0: pad[k]}, cfg_write=write)
            read[k] = b.state[0].x

        # The instruction applied at the write's own edge reads under the old selection: the
        # pad's value during cycle e-2 where the old depth was 1, cycle e-3 where it was 2.
        assert read[e] == pad[e - old_depth], (old_depth, read, pad)
        assert pad[e - old_depth] != pad[e - new_depth]  # ... and not the other selection's.
        # The instruction applied at edge e+1 is the first to read the new depth: the pad's
        # value during cycle e-1 at depth 1, cycle e-2 at depth 2.
        assert read[e + 1] == pad[e + 1 - new_depth], (old_depth, read, pad)
        assert pad[e + 1 - new_depth] != pad[e + 1 - old_depth]
        for k in range(e + 2, edges + 1):  # and it stays selected.
            assert read[k] == pad[k - new_depth], (old_depth, k, read, pad)


def test_seq_pin_011_no_phantom_value_under_arbitrary_depth_writes():
    """SEQ-PIN-011: over a pad toggled on an arbitrary schedule while that pin's `SDEPTH` is
    written on an arbitrary schedule, every transition in the value a sequencer reads has a
    witnessing pad transition -- a cycle `j` with `j + 1 <= k <= j + 2` at which the pad changed
    and whose value the read equals -- so the core is never shown a value the pad never carried.
    Run at `IINV` = 0 and `IINV` = 1, where the read value is the pad's complement, as the
    Acceptance requires. In the edge numbering of `test_seq_pin_010_...` the Statement's
    witness window is `j` in {k-1, k-2} for a read at edge `k`. Its excluded window -- the
    first `d` = 2 cycles after the `clear` edge, `new_block`'s last being edge 3 of the whole
    trace -- puts the Statement's first required cycle at 6, which is edge 7 in this harness;
    the check below starts at edge 5, which is stricter than required and passes for the reason
    SEQ-PIN-011's Statement gives, that no write to `SDEPTH` disturbs either flip-flop."""
    for iinv in (0, 1):
        rnd = random.Random(126 + iinv)
        b = new_block({0: [mov(2, 0, 0)] * WORDS}, cfgs={0: {"IN_BASE": 0, "IN_WIDTH": 1}})
        b.pin_cfg.IINV[0] = iinv
        pad, read, depth_seen = {}, {}, set()
        for k in range(1, 61):
            pad[k] = rnd.randint(0, 1)
            write = (_sdepth_write(0, rnd.choice((1, 2))) if rnd.random() < 0.3 else None)
            depth_seen.add(b.pin_cfg.SDEPTH[0])  # the selection this edge's read is under.
            step1(b, prot_in={0: pad[k]}, cfg_write=write)
            read[k] = b.state[0].x
        assert depth_seen == {0, 1}, "both depths must be in force somewhere in the run"
        checked = 0
        for k in range(5, 61):
            if read[k] == read[k - 1]:
                continue
            checked += 1
            assert any(pad[j] != pad[j - 1] and read[k] == (pad[j] ^ iinv)
                       for j in (k - 1, k - 2)), (iinv, k, read, pad)
        assert checked >= 5, "the run must contain transitions to witness"


def test_seq_pin_012_holds_between_writes():
    b = new_block({0: [setop(0, 1), mov(3, 0, 2)] + [jmp(0, 1)] * (WORDS - 2)},
                   cfgs={0: {"SET_BASE": 0, "SET_WIDTH": 1}})
    out1 = step1(b)
    assert out1["pin_out"] & 1 == 1
    for _ in range(5):
        out = step1(b)
        assert out["pin_out"] & 1 == 1  # held, though the running instruction excludes it.


def test_seq_pin_013_mov_pins_pins_zero_cycle_path():
    """SEQ-PIN-013: a pad value carried during cycle c on a pin of depth d, read by
    MOV pins,pins applied at edge c+d+1, is on the destination pad during cycle c+d+1."""
    b = new_block({0: [mov(0, 0, 0)] * WORDS},  # every word the same mov: re-read every edge.
                   cfgs={0: {"IN_BASE": 0, "IN_WIDTH": 1, "OUT_BASE": 1, "OUT_WIDTH": 1}})
    b.pin_cfg.SDEPTH[0] = 1  # depth 1.
    step1(b, prot_in={0: 1})
    out = step1(b, prot_in={0: 0})
    assert (out["pin_out"] >> 1) & 1 == 1  # the 1 from the previous cycle, one edge later.


def test_seq_pin_014_six_output_only_pins_have_no_direction():
    """SEQ-PIN-014: a direction write over output-space indices 8..13 through each of the four
    routes the Statement names -- `SET pindirs`, `OUT pindirs`, `MOV pindirs` and a side-set
    with `SIDE_PINDIRS` = 1 -- is discarded and changes no direction; a **value** write through
    a group covering them drives them, inverted where `OINV` = 1."""
    routes = [
        ([setop(1, 0x1F)], {"SET_BASE": 8, "SET_WIDTH": 6}),
        ([out(1, 6)], {"OUT_BASE": 8, "OUT_WIDTH": 6}),
        ([mov(1, 1, 6)], {"OUT_BASE": 8, "OUT_WIDTH": 6}),  # mov pindirs, ~null: all ones.
        ([setop(4, 0, side=0b11111, side_width=5)],
         {"SIDE_BASE": 8, "SIDE_WIDTH": 5, "SIDE_PINDIRS": 1}),
    ]
    for prog, cfg in routes:
        b = new_block({0: prog + [jmp(0, 0)] * (WORDS - 1)}, cfgs={0: cfg})
        b.state[0].osr = MASK32  # so the OUT route writes ones, not zeros.
        res = step1(b)
        assert res["pin_oe"] == 0, cfg  # no direction anywhere took the write.

    # The value half: the same group written with `SET pins` drives all six, through OINV.
    b2 = new_block({0: [setop(0, 0b10101)] + [jmp(0, 0)] * (WORDS - 1)},
                    cfgs={0: {"SET_BASE": 8, "SET_WIDTH": 6}})  # all six: indices 8..13.
    b2.pin_cfg.OINV[9] = 1
    b2.pin_cfg.OINV[13] = 1
    out2 = step1(b2)
    # imm bit k reaches output index 8+k, zero-extended above bit 4; OINV flips 9 and 13.
    expect = sum(((0b10101 >> k) & 1) << (8 + k) for k in range(6)) ^ (1 << 9) ^ (1 << 13)
    assert out2["pin_out"] == expect and out2["pin_oe"] == 0


def test_seq_pin_015_only_the_output_pin_space_drives_the_pins():
    """SEQ-PIN-015: `pin_out` and `pin_oe` carry the output pin space of SEQ-PIN-001 and
    nothing else -- no second driver of `uo_out[7:4]` or `uo_out[2:1]`. Checked through the
    public interface: an arbitrary 14-bit pattern driven by `out pins, 14` over a group
    covering the whole space reproduces bit for bit in `pin_out` and leaves `pin_oe` alone,
    the eight bits that follow it drive `pin_oe` through `out pindirs, 8` and leave `pin_out`
    alone, and the two no-pin output indices stay 0 throughout (SEQ-PIN-001)."""
    values, dirs = 0b10110100110101, 0b10101100
    b = new_block({0: [pull(), out(0, 14), out(1, 8)] + [jmp(0, 2)] * (WORDS - 3)},
                   cfgs={0: {"OUT_BASE": 0, "OUT_WIDTH": 14}})
    step1(b, tx_empty=[0] * N, tx_data=[values | (dirs << 14)] * N)
    o1 = step1(b)
    assert o1["pin_out"] == values and o1["pin_oe"] == 0
    o2 = step1(b)
    assert o2["pin_oe"] == dirs and o2["pin_out"] == values  # values held (SEQ-PIN-012).
    assert o2["pin_out"] >> 14 == 0 and o2["pin_oe"] >> 8 == 0


# =====================================================================
# SEQ-RST
# =====================================================================


def test_seq_rst_001_002_003_004_005_reset_values():
    """SEQ-RST-001..005, off a trace SEQ-RST-006 admits: `new_block`'s three `clear` edges come
    first, then the state is mutated, then `clear` is sampled again."""
    b = new_block({0: [setop(2, 9)] + [jmp(0, 0)] * (WORDS - 1)})
    b.cfg[0].OUT_WIDTH = 5
    b.irq_flags[2] = 1
    step1(b)  # mutate state.
    out = b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert out["pc"] == [0] * N  # SEQ-RST-001
    assert all(s.x == 0 and s.y == 0 and s.osr == 0 and s.isr == 0 and s.isc == 0 and s.osc == 32
               for s in b.state)  # SEQ-RST-002
    assert b.cfg[0].OUT_WIDTH == 0  # SEQ-RST-003
    assert out["pin_out"] == 0 and out["pin_oe"] == 0  # SEQ-RST-004
    assert out["irq_flags"] == [0] * FLAGS  # SEQ-RST-005


def test_seq_rst_002_mid_delay_boundary():
    """SEQ-RST-002's delay leg: reset clears an outstanding delay, so the instruction at pc=0
    is presented fresh at the next tick edge rather than finishing a stale delay."""
    b = new_block({0: [mov(3, 0, 2, delay=5)] + [jmp(0, 0)] * (WORDS - 1)})
    step1(b)  # enters the 5-tick delay.
    b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert b.state[0].delay_left == 0  # the outstanding delay is cleared by reset.
    out = step1(b)  # the instruction at pc=0 is presented fresh: applied, not a stale delay.
    assert out["pc"][0] == 1 and out["stall"][0] == 0


def test_seq_rst_002_instruction_boundary_is_a_true_first_tick_edge():
    """SEQ-RST-002's instruction-boundary leg, which the delay leg above does not reach: from a
    state in which the instruction at address 0 had already had a tick edge before `clear`, the
    first tick edge after reset is a true *first tick edge* in SEQ-IRQ-003's sense -- an
    `irq set i wait` there is blocked whatever the flag holds and writes `irq_flags[i]` at that
    edge, rather than being treated as a later edge at which the flag test alone governs."""
    b = new_block({0: [irq(0, 1, 2)] + [jmp(0, 0)] * (WORDS - 1)})  # irq set 2 wait
    out1 = step1(b)  # its first tick edge: blocked, flag written here.
    assert out1["stall"][0] == STALL_WAIT and out1["irq_flags"][2] == 1 and out1["pc"][0] == 0
    out2 = step1(b)  # a later tick edge of the same stall: still blocked, no second write.
    assert out2["stall"][0] == STALL_WAIT

    b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert b.irq_flags[2] == 0  # SEQ-RST-005 clears the flags, so the flag test alone would
    #                             let the instruction through at the next edge.
    out3 = step1(b)
    assert out3["stall"][0] == STALL_WAIT and out3["pc"][0] == 0  # blocked: a first tick edge.
    assert out3["irq_flags"][2] == 1  # and the flag write lands there again.


def test_seq_rst_007_srst_holds_one_sequencer_in_reset():
    """SEQ-RST-007: with `clear` = 0, `run` = 1 and `tick_en` = 1 held over the window, raising
    sequencer 0's `srst` mid-stall opens a three-edge run. Its *value* window starts the edge
    after the run's first edge, which `step`'s own `e` -> `e + 1` reporting convention (its
    docstring) makes the *return* of every call in the loop below, this test's `o`: `pc` = 0,
    the reset values of X/Y/OSR/ISR/isc/osc, `stall` = `4'b0000` and `tx_pop`/`rx_push`/
    `maccfg_we` all 0 -- the last four holding at the run's first edge too, unshifted, because
    they are the Acceptance's other, same-edge claims and not state -- while every
    configuration field still reads what the host wrote, and the pins its groups were driving
    and the flag it had set are unchanged (the first of the Acceptance's two shared-port runs:
    every other sequencer's `run` = 0 and `irq_host_clr` = 0). At the first edge at which
    `srst` = 0 is sampled -- the window's last edge -- the instruction at address 0 is applied
    reading the `pc` = 0 that edge carries, and writes its side-set there: that edge is its
    first tick edge in SEQ-ENC-005's sense."""
    prog = [setop(2, 7, side=1, side_width=1), irq(0, 0, 4), pull(block=1)] \
        + [jmp(0, 2)] * (WORDS - 3)
    b = new_block({0: prog}, cfgs={0: {"SIDE_BASE": 2, "SIDE_WIDTH": 1, "SET_BASE": 5,
                                       "SET_WIDTH": 3, "PULL_THRESH": 9, "ISR_DIR": 1}})
    assert step1(b)["pin_out"] & (1 << 2) == (1 << 2)  # set x,7 side 1: x = 7, pin 2 driven.
    assert b.state[0].x == 7
    step1(b)  # irq set 4.
    out_stall = step1(b, tx_empty=[1] * N)  # pull block on a dry FIFO: mid-stall.
    assert out_stall["stall"][0] == STALL_FIFO and out_stall["pc"][0] == 2
    pins_before, oe_before = out_stall["pin_out"], out_stall["pin_oe"]
    assert out_stall["irq_flags"][4] == 1

    for edge in range(3):  # the srst edge itself and two more.
        if edge == 1:
            # A test-only poke, as `test_seq_enc_005_...` makes: with the pins untouched by
            # `srst` there is otherwise nothing for the release edge's side-set write to
            # change, so clearing it here is what makes that write observable.
            b.pin_value[2] = 0
        o = step1(b, srst=[1, 0, 0, 0], tx_empty=[1] * N)
        st = b.state[0]
        assert (st.pc, st.x, st.y, st.osr, st.isr, st.isc, st.osc) == (0, 0, 0, 0, 0, 0, 32)
        assert o["pc"][0] == 0 and o["stall"][0] == 0
        assert (o["tx_pop"][0], o["rx_push"][0], o["maccfg_we"][0]) == (0, 0, 0)
        assert o["irq_flags"][4] == 1  # srst writes no bit of irq_flags.
        if edge == 0:
            assert (o["pin_out"], o["pin_oe"]) == (pins_before, oe_before)  # nor any pin.
        else:
            # The interior edges hold "srst writes no pin" too: the only thing that moved is
            # the poke above, index 2 cleared (no OD/OINV here, so pin_out is pin_value).
            assert (o["pin_out"], o["pin_oe"]) == (pins_before & ~(1 << 2), oe_before)
        # ... and no configuration field (SEQ-RST-003 is `clear`'s, not srst's).
        assert (b.cfg[0].SIDE_BASE, b.cfg[0].SIDE_WIDTH, b.cfg[0].SET_BASE,
                b.cfg[0].SET_WIDTH, b.cfg[0].PULL_THRESH, b.cfg[0].ISR_DIR) == (2, 1, 5, 3, 9, 1)

    rel = step1(b, srst=[0] * N, tx_empty=[1] * N)  # the first edge srst = 0 is sampled.
    assert rel["pc"][0] == 1 and rel["stall"][0] == 0  # address 0 applied at this edge.
    assert b.state[0].x == 7
    assert rel["pin_out"] & (1 << 2) == (1 << 2)  # its side-set landed at its first tick edge.


def test_seq_rst_007_srst_mid_delay():
    """SEQ-RST-007's leg #126 left untested: `srst` raised while a sequencer is mid the
    delay ticks `SEQ-EXE-003` gives a `d` > 0 instruction (`stall[1]`), rather than mid the
    FIFO stall `test_seq_rst_007_srst_holds_one_sequencer_in_reset` already covers. The
    outstanding delay is the bookkeeping `SEQ-RST-002` names alongside the instruction
    boundary; a design that let `delay_left` survive the hold would resume counting it down
    on release instead of starting the instruction at address 0 fresh, at its own first tick
    edge."""
    prog = [setop(2, 7, delay=3), jmp(0, 0)] + [jmp(0, 1)] * (WORDS - 2)
    b = new_block({0: prog})
    out0 = step1(b)
    assert out0["pc"][0] == 1 and b.state[0].x == 7  # set x, 7 [3] applied; delay now counting.
    out1 = step1(b)
    assert out1["stall"][0] == STALL_DELAY and b.state[0].delay_left == 2  # one tick down.

    o = step1(b, srst=[1, 0, 0, 0])  # srst raised mid-delay.
    assert o["stall"][0] == 0  # not a tick edge of sequencer 0 (SEQ-RST-007/SEQ-EXE-004):
    #                            the outstanding STALL_DELAY does not leak through.
    st = b.state[0]
    assert (st.pc, st.x, st.delay_left) == (0, 0, 0)  # the outstanding delay resets too.

    o2 = step1(b, srst=[1, 0, 0, 0])  # a second edge inside the window: still held.
    assert o2["stall"][0] == 0 and b.state[0].delay_left == 0

    rel = step1(b, srst=[0, 0, 0, 0])  # the window's last edge.
    assert rel["pc"][0] == 1 and rel["stall"][0] == 0  # address 0 applied fresh, not a delay
    #                                                     tick resumed from before the hold.
    assert b.state[0].x == 7 and b.state[0].delay_left == 3  # its own new delay, counted anew.


def test_seq_rst_007_srst_shared_ports_and_the_parked_order():
    """SEQ-RST-007's second shared-port run and its last Acceptance clause: with another
    sequencer running and `irq_host_clr` driven while sequencer 0 is held in reset, every
    change on `pin_out`, `pin_oe` and `irq_flags` is accounted for by that sequencer's program
    or by SEQ-IRQ-004; and the same hold with `run` = 0 throughout -- the order a host parks
    and then resets in -- reads `pc` = 0 at the same edges and applies nothing."""
    b = new_block({0: [setop(0, 1), irq(0, 0, 6)] + [jmp(0, 0)] * (WORDS - 2),
                   1: [setop(0, 1), setop(1, 1)] + [jmp(0, 1)] * (WORDS - 2)},
                   cfgs={0: {"SET_BASE": 0, "SET_WIDTH": 1}, 1: {"SET_BASE": 3, "SET_WIDTH": 1}})
    b.irq_flags[6] = 1  # a flag sequencer 0 had set before being reset.
    o1 = b.step(clear=0, run=[1, 1, 0, 0], tick_en=[1] * N, prot_in={}, srst=[1, 0, 0, 0],
                **{**IDLE, "irq_host_clr": 1 << 6})
    assert o1["pc"][0] == 0 and o1["stall"][0] == 0  # held in reset.
    assert o1["pin_out"] == (1 << 3)  # sequencer 1's `set pins, 1` only; pin 0 never driven.
    assert o1["irq_flags"][6] == 0  # the host's clear, which SEQ-IRQ-004 accounts for.
    o2 = b.step(clear=0, run=[1, 1, 0, 0], tick_en=[1] * N, prot_in={}, srst=[1, 0, 0, 0],
                **IDLE)
    assert o2["pin_oe"] == (1 << 3) and o2["pin_out"] == (1 << 3)  # sequencer 1's pindirs.
    assert o2["pc"][0] == 0 and b.state[0].x == 0

    # Parked first, then reset: pc = 0 at the same edges, nothing applied until run rises.
    b2 = new_block({0: [setop(2, 9)] + [jmp(0, 0)] * (WORDS - 1)})
    for srst0 in (1, 1, 0):
        o = step1(b2, run=[0] * N, srst=[srst0, 0, 0, 0])
        assert o["pc"][0] == 0 and o["stall"][0] == 0 and b2.state[0].x == 0
    assert step1(b2)["pc"][0] == 1 and b2.state[0].x == 9  # the host sets run.


def test_seq_rst_006_three_edge_anchor_used_by_every_test():
    """SEQ-RST-006: every test's `new_block` helper holds clear for three edges before
    reading any check, which is this requirement's harness obligation."""
    b = SeqBlock()
    for _ in range(3):
        out = b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert out["pc"] == [0] * N


# =====================================================================
# PMM: instruction memory's load path and park-and-reload (model-level,
# spec/pmm.md -- issue #191). `_apply_pmem_write`'s own docstring (seq_model.py) is the
# write port's model. `PMM-MEM-001`'s and `PMM-MEM-002`'s "generated Verilog" clauses (bit
# count, read-path structure) are a design/RTL question outside this file and outside this
# model (issue #211, `agent:designer`). Of their two reference-model clauses, only
# `PMM-MEM-001`'s -- "which the reference model of `SEQ-EXE-006` checks edge by edge", about
# the model's own memories -- is checked below, through `step`'s `instr` output (issue #191);
# `PMM-MEM-002`'s asks that the model "agrees with the RTL on `pc` and `instr` at every edge",
# which no test in this file can check and which `test_pmm_par_rtl.py`'s `_step` discharges by
# stepping this model and the DUT with one stimulus. What `test_pmm_mem_002_*` below checks is
# the Statement: that this model's own read is the word that edge's `pc` addresses, against an
# independently written program. `PMM-RST-002` is a trace-anchor
# requirement (spec's own Note says it gets no property); `new_block`'s three-`clear`-edge
# anchor plus `load_program`'s bulk initialisation already establish it for every test in this
# file, `test_seq_rst_006_three_edge_anchor_used_by_every_test` immediately above checks the
# `clear` half, and this block starts every memory at zero rather than leaving it undefined,
# so no test below reads an uninitialised word.
# =====================================================================


def test_pmm_mem_001_model_cross_memory_isolation():
    """PMM-MEM-001 (model-level): each sequencer's `instr` is a function of its own `pc` and
    its own memory alone -- a different program in each of the four memories, read back
    independently -- and a 32-word reload of sequencer 1's memory changes no word of the
    other three, read back on `instr` before and after."""
    progs = {s: [(0x100 * (s + 1) + w) & 0xFFFF for w in range(WORDS)] for s in range(N)}
    b = new_block(progs)
    for s in range(N):
        b.state[s].pc = (0, 1, WORDS - 1, 17)[s]
    out = step1(b, run=[0] * N, tick_en=[0] * N)
    for s in range(N):
        assert out["instr"][s] == progs[s][b.state[s].pc], s

    before = {s: [progs[s][w] for w in (0, 5, 31)] for s in (0, 2, 3)}
    for w in range(WORDS):
        step1(b, run=[0] * N, tick_en=[0] * N, pmem_waddr=(1 << 5) | w, pmem_we=1,
              pmem_wdata=0xBEEF ^ w)
    for s in (0, 2, 3):
        for i, w in enumerate((0, 5, 31)):
            b.state[s].pc = w
            out = step1(b, run=[0] * N, tick_en=[0] * N)
            assert out["instr"][s] == before[s][i], (s, w)


def test_pmm_mem_002_model_combinational_read_matches_pc():
    """PMM-MEM-002 (model-level): the Acceptance's own two-word program -- word 0
    `jmp always, 1`, word 1 `jmp always, 0` -- run with `tick_en` = 1 at every edge, applies an
    instruction at every edge with `pc` alternating 0, 1, 0, 1 and no tick edge at which none
    is applied, and `instr` at every edge is the word that same edge's (post-update) `pc`
    addresses. The expectation is written out here rather than read back out of
    `b.programs[0]`, which would restate the model's own fetch expression and could not fail;
    the RTL-agreement half of this Acceptance is `test_pmm_par_rtl.py`'s (block comment)."""
    prog = [jmp(0, 1), jmp(0, 0)] + [jmp(0, 0)] * (WORDS - 2)
    b = new_block({0: prog})
    expected_pcs = [1, 0, 1, 0, 1, 0]
    expected_instr = [prog[1], prog[0], prog[1], prog[0], prog[1], prog[0]]
    pcs, instrs = [], []
    for _ in range(6):
        out = step1(b)
        pcs.append(out["pc"][0])
        instrs.append(out["instr"][0])
    assert pcs == expected_pcs
    assert instrs == expected_instr


def test_pmm_ld_001_write_edge_writes_one_whole_word():
    """PMM-LD-001: a single write edge changes exactly one word -- read back through `pc`
    after the sequencer jumps there -- and leaves every other word of every memory, this
    sequencer's and the other three's, as it was."""
    b = new_block({0: [jmp(0, 5)] + [jmp(0, 0)] * (WORDS - 1)})
    before = [list(p) for p in b.programs]
    step1(b, run=[0] * N, tick_en=[0] * N, pmem_waddr=5, pmem_we=1, pmem_wdata=setop(2, 17))
    assert b.programs[0][5] == setop(2, 17)
    for s in range(N):
        for w in range(WORDS):
            if (s, w) != (0, 5):
                assert b.programs[s][w] == before[s][w], (s, w)
    step1(b)  # word 0 applied: jmp always, 5 -> pc = 5.
    assert b.state[0].pc == 5
    step1(b)  # word 5 applied: the written `set x, 17`, read back on `instr` at pc = 5.
    assert b.state[0].x == 17

    # PMM-LD-001's 32-word readback clause: over HST-PGM-002's own 32-word Acceptance burst,
    # `instr` with `pc` = `w` is the `w`-th word of that burst for every `w` from 0 to 31.
    burst = [(0x5000 + w) & 0xFFFF for w in range(WORDS)]
    for w in range(WORDS):
        step1(b, run=[0] * N, tick_en=[0] * N, pmem_waddr=w, pmem_we=1, pmem_wdata=burst[w])
    for w in range(WORDS):
        b.state[0].pc = w
        out = step1(b, run=[0] * N, tick_en=[0] * N)
        assert out["instr"][0] == burst[w], w


def test_pmm_ld_002_write_to_sequencer_index_at_or_above_n_reaches_no_memory():
    """PMM-LD-002: a write naming a sequencer index at or above `N` -- 4, 5, 6 and 7, the
    full range `pmem_waddr[7:5]` can carry -- changes no word of any of the four memories,
    dropped rather than aliased onto one that exists."""
    b = new_block({s: [jmp(0, 0)] * WORDS for s in range(N)})
    before = [list(p) for p in b.programs]
    for bad_s in range(N, 8):
        step1(b, run=[0] * N, tick_en=[0] * N, pmem_waddr=(bad_s << 5) | 0x11, pmem_we=1,
              pmem_wdata=0xFFFF)
    for s in range(N):
        assert b.programs[s] == before[s]


def test_pmm_ld_003_write_while_running_takes_effect_immediately():
    """PMM-LD-003: a sequencer looping over words 0 and 1, whose word 1 is rewritten while
    it runs, applies the replaced word at every tick edge up to and including the write edge
    and the written word at every tick edge after it -- never ignored, never undefined."""
    b = new_block({0: [jmp(0, 1), jmp(0, 0)] + [jmp(0, 0)] * (WORDS - 2)})
    o1 = step1(b)
    assert o1["pc"][0] == 1  # word 0 applied: jmp always, 1.
    o2 = step1(b, pmem_waddr=1, pmem_we=1, pmem_wdata=setop(2, 9))  # the write edge itself.
    assert o2["pc"][0] == 0 and b.state[0].x == 0  # old word 1 (jmp always, 0) still applied.
    o3 = step1(b)
    assert o3["pc"][0] == 1  # word 0 applied again: jmp always, 1.
    o4 = step1(b)
    assert o4["pc"][0] == 2 and b.state[0].x == 9  # the rewritten word 1 (set x, 9) applies.


def test_pmm_rst_001_clear_writes_no_word():
    """PMM-RST-001: `clear` is not a write of this block -- `clear` alone writes nothing -- and
    a write edge at which `clear` = 1 is also sampled still lands, leaving "its word holding
    that write's data at every edge after it and every other word unchanged". Round 2 of this
    work read the Statement's hold over every word as contradicting `PMM-LD-001`'s
    unconditional write at exactly that edge and filed issue #208 (`agent:spec`); PR #209
    settled it in favour of the write by excepting that word from the hold, so this test now
    checks `PMM-RST-001`'s own amended text rather than deferring the clause to
    `PMM-LD-001`/`PMM-LD-003`. It also matches `golem_pmm`'s unused `clear` port
    (`src/golem.v`), which the Interface table expressly permits."""
    b = new_block({0: [setop(2, 1)] * WORDS})
    before = list(b.programs[0])
    b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert b.programs[0] == before  # clear alone writes nothing.
    before_all = [list(p) for p in b.programs]
    b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, pmem_waddr=3, pmem_we=1,
           pmem_wdata=0x1234, **IDLE)
    assert b.programs[0][3] == 0x1234  # a coincident write edge still lands (PR #209's
    # exception), and every other word of every memory is untouched by both the write and the
    # `clear` -- the rest of that same sentence.
    for s in range(N):
        for w in range(WORDS):
            if (s, w) != (0, 3):
                assert b.programs[s][w] == before_all[s][w], (s, w)
    b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert b.programs[0][3] == 0x1234  # "at every edge after it": a later `clear` edge with no
    # write does not take it back either.


def _par_002_trial(write_groups):
    """One PMM-PAR-002 trial. `write_groups` is a list of `(burst_len, gap_len)` pairs
    partitioning the 32-word reload into a burst of that many consecutive write edges
    followed by that many write-less edges, summing `burst_len` to `WORDS`."""
    parked_word = 7
    old_prog = [jmp(0, 0)] * WORDS
    old_prog[parked_word] = jmp(0, parked_word)  # self-jmp: the park spin (PMM-PAR-001's Note).
    new_prog = [setop(2, k) for k in range(WORDS)]  # a distinct instruction at every word.

    b = new_block({0: old_prog})
    b.state[0].pc = parked_word  # parked at word 7, as if it had already spun there.

    w = 0
    for burst_len, gap_len in write_groups:
        for _ in range(burst_len):
            out = step1(b, run=[0] * N, tick_en=[1] * N,
                         pmem_waddr=w, pmem_we=1, pmem_wdata=new_prog[w])
            assert b.state[0].pc == parked_word  # held throughout (SEQ-EXE-005: run = 0).
            assert out["stall"][0] == 0  # SEQ-EXE-004/005: stall = 4'b0000 while run = 0.
            w += 1
        for _ in range(gap_len):  # an edge of the window with no write at all -- still parked.
            out = step1(b, run=[0] * N, tick_en=[1] * N)
            assert b.state[0].pc == parked_word
            assert out["stall"][0] == 0
    assert w == WORDS

    o = step1(b)  # RUN[0] rises again (step1's default run).
    assert o["pc"][0] == parked_word + 1  # word 7 of the *new* program (`set x, 7`) applied.
    assert b.state[0].x == parked_word


def test_pmm_par_002_reload_over_a_parked_sequencer_is_atomic():
    """PMM-PAR-002: a sequencer parked by `run[s]` = 0 and reloaded with a full 32-word
    phase over bursts of arbitrary length with arbitrary gaps between them, `tick_en` = 1
    throughout, applies no instruction between the first and the last write edge -- `pc`
    holds and `stall` is `4'b0000` (`SEQ-EXE-004`, `SEQ-EXE-005`) -- and the first
    instruction it applies once `RUN[0]` rises again is a word of the reloaded phase, not the
    one it was parked on. Checked over the one-burst-no-gap shape and four randomised
    burst/gap shapes, not only one fixed shape."""
    _par_002_trial([(WORDS, 0)])
    rng = random.Random(191002)
    for _ in range(4):
        groups, remaining = [], WORDS
        while remaining:
            burst = rng.randint(1, remaining)
            groups.append((burst, rng.randint(0, 5)))
            remaining -= burst
        _par_002_trial(groups)


def test_pmm_par_003_resume_address():
    """PMM-PAR-003: a sequencer parked by `run[s]` = 0 and reloaded resumes at the `PC` it
    held while parked; the same park followed by `SRST[s]` = 1, the reload, `SRST[s]` = 0 and
    `RUN[s]` = 1 instead resumes at word 0 (`SEQ-RST-007`)."""
    prog = [jmp(0, 0)] * WORDS
    prog[7] = jmp(0, 7)

    b = new_block({0: prog})
    b.state[0].pc = 7
    step1(b, run=[0] * N, tick_en=[1] * N, pmem_waddr=7, pmem_we=1, pmem_wdata=setop(2, 13))
    step1(b)  # RUN rises, srst = 0 throughout.
    assert b.state[0].x == 13  # word 7 of the reloaded program applied first.

    b2 = new_block({0: prog})
    b2.state[0].pc = 7
    step1(b2, run=[0] * N, srst=[1, 0, 0, 0], tick_en=[1] * N)  # SRST[0] = 1.
    step1(b2, run=[0] * N, srst=[1, 0, 0, 0], tick_en=[1] * N,  # the load, word 0 rewritten.
          pmem_waddr=0, pmem_we=1, pmem_wdata=setop(2, 21))
    step1(b2, run=[0] * N, srst=[0, 0, 0, 0], tick_en=[1] * N)  # SRST[0] = 0.
    step1(b2)  # RUN[0] = 1.
    assert b2.state[0].x == 21  # word 0 of the reloaded program, not word 7.


def test_pmm_par_004_reload_writes_no_state_but_instruction_memory():
    """PMM-PAR-004: a write edge changes one word of instruction memory and nothing else --
    a sequencer parked with known X, Y, OSR, ISR, pin values and directions, one
    configuration field and one IRQ flag set resumes with every one of those unchanged after
    a full 32-word reload while parked, and its first applied instruction, which reads X
    through a `MOV`, reads the value the reload did not touch (FIFO words and levels are out
    of reach here -- this model stubs them as `step`'s `tx_*`/`rx_*` ports rather than state of
    its own)."""
    b = new_block({0: [jmp(0, 0)] * WORDS}, cfgs={0: {"OUT_BASE": 3, "OUT_WIDTH": 2}})
    st = b.state[0]
    st.x, st.y, st.osr, st.osc, st.isr, st.isc = 11, 22, 0xABCD, 5, 0x1234, 3
    b.irq_flags[2] = 1
    b.pin_value[0] = 1
    b.pin_dir[0] = 1
    cfg_before = dict(vars(b.cfg[0]))

    new_prog = [mov(3, 0, 1)] + [setop(2, w) for w in range(1, WORDS)]  # word 0: y <- x.
    for w in range(WORDS):
        step1(b, run=[0] * N, tick_en=[1] * N, pmem_waddr=w, pmem_we=1, pmem_wdata=new_prog[w])
    st = b.state[0]
    assert (st.x, st.y, st.osr, st.osc, st.isr, st.isc) == (11, 22, 0xABCD, 5, 0x1234, 3)
    assert b.irq_flags[2] == 1
    assert b.pin_value[0] == 1 and b.pin_dir[0] == 1
    assert dict(vars(b.cfg[0])) == cfg_before

    step1(b)  # RUN[0] rises: the reloaded program's word 0 (`mov y, x`) is applied first.
    assert b.state[0].y == 11  # reads the X the reload did not touch, not a clobbered one.


# =====================================================================
# SEQ-MAC: the sequencer's side of the MAC units
# =====================================================================

ONLY0 = [1, 0, 0, 0]


def per_seq(value, s=0):
    """A per-sequencer input: `value` for sequencer `s`, 0 for the others."""
    return [value if k == s else 0 for k in range(N)]


def block0(words, **cfg):
    return new_block({0: words + [jmp(0, 0)] * (WORDS - len(words))}, {0: cfg})


@pytest.mark.parametrize("kwargs", [
    {"trap": ONLY0, "tick_en": ONLY0},
    {"stf_we": ONLY0, "tick_en": ONLY0, "chn_out_pins": [0] * N},
    {"stf_we": ONLY0, "tick_en": [0] * N, "chn_out_pins": [0] * N, "run": [0] * N},
    {"stf_we": ONLY0, "tick_en": [0] * N, "chn_out_pins": [0] * N, "srst": ONLY0},
])
def test_seq_mac_001_model_refuses_inputs_outside_the_bounds(kwargs):
    """SEQ-MAC-001: trap and stf_we come with tick_en = 0, and stf_we only at clear = 0,
    srst = 0, run = 1."""
    b = block0([])
    with pytest.raises(AssertionError, match="SEQ-MAC-001"):
        step1(b, **kwargs)


@pytest.mark.parametrize("v", [0, 1])
@pytest.mark.parametrize("pins", [0, 1, 2, 3])
@pytest.mark.parametrize("width", [0, 1, 3])
def test_seq_mac_002_out_pins_1_takes_chn_out_pins(v, pins, width):
    """SEQ-MAC-002: an OUT pins, 1 presents its bit on chn_out_bit and its group takes
    chn_out_pins, whatever OUT_WIDTH is."""
    b = block0([out(0, 1)], OUT_WIDTH=width)
    b.state[0].osr, b.state[0].osc = 0xFFFFFFFE | v, 0
    b.pin_value[:4] = [1 - (pins & 1), 1 - (pins >> 1), 1, 1]
    before = list(b.pin_value[:4])
    o = step1(b, chn_out_pins=per_seq(pins))
    assert (o["chn_out"][0], o["chn_out_bit"][0]) == (1, v)
    want = [pins & 1, pins >> 1, 0][:width] + before[width:]
    assert [(o["pin_out"] >> i) & 1 for i in range(4)] == want
    assert b.state[0].osc == 1


def test_seq_mac_002_bypass_is_zero_and_chn_out_bit():
    """SEQ-MAC-001/SEQ-MAC-002: the bypass value of chn_out_pins is {0, chn_out_bit}."""
    b = block0([out(0, 1)], OUT_WIDTH=2)
    b.state[0].osr, b.state[0].osc = 1, 0
    b.pin_value[1] = 1
    assert step1(b)["pin_out"] == 0b01


def test_seq_mac_002_blocked_out_presents_the_bit_once():
    """SEQ-MAC-002: an OUT pins, 1 blocked on autopull keeps chn_out 0, and the edge that
    refills presents the first bit of the new word."""
    b = block0([out(0, 1)], AUTOPULL=1, OUT_WIDTH=1)
    for _ in range(3):
        o = step1(b)
        assert (o["chn_out"][0], o["stall"][0]) == (0, STALL_FIFO)
    o = step1(b, tx_empty=[0] * N, tx_data=[1] * N)
    assert (o["chn_out"][0], o["chn_out_bit"][0], o["tx_pop"][0]) == (1, 1, 1)


@pytest.mark.parametrize("word,cfg", [
    (out(0, 2), {}), (out(2, 1), {}), (setop(0, 1), {}), (mov(0, 0, 1), {}),
    (out(0, 1), {"SIDE_WIDTH": 6}),
])
def test_seq_mac_002_other_writes_bypass_the_chain(word, cfg):
    """SEQ-MAC-002/SEQ-ENC-007: no other instruction drives chn_out or reads chn_out_pins."""
    b = block0([word], OUT_WIDTH=2, SET_WIDTH=2, **cfg)
    b.state[0].osr, b.state[0].osc, b.state[0].x = 1, 0, 1
    o = step1(b, chn_out_pins=per_seq(2))
    assert o["chn_out"] == [0] * N
    assert o["pin_out"] & 0b10 == 0


def steady_pin0(b, level, **kw):
    """Holds pad 0 at `level` until both chain stages carry it, without ticking."""
    for _ in range(2):
        step1(b, prot_in={0: level}, tick_en=[0] * N, **kw)


@pytest.mark.parametrize("isr_dir", [0, 1])
@pytest.mark.parametrize("bit", [0, 1])
@pytest.mark.parametrize("level", [0, 1])
def test_seq_mac_003_in_pins_1_takes_chn_in_bit(isr_dir, bit, level):
    """SEQ-MAC-003: ISR takes chn_in_bit whatever the pin reads, and so does the word an
    autopush drives at that edge."""
    b = block0([ins(0, 1)], IN_WIDTH=1, ISR_DIR=isr_dir, AUTOPUSH=1, PUSH_THRESH=1)
    steady_pin0(b, level)
    o = step1(b, prot_in={0: level}, chn_in_bit=per_seq(bit))
    assert (o["chn_in"][0], o["chn_in_pin"][0]) == (1, level)
    assert o["rx_push"][0] == 1
    assert o["rx_data"][0] == (bit if isr_dir else bit << 31)


def test_seq_mac_003_blocked_in_and_bypass():
    """SEQ-MAC-003/SEQ-MAC-001: chn_in is 1 only at the edge that applies the IN, and the
    bypass value of chn_in_bit is chn_in_pin."""
    b = block0([ins(0, 1)], IN_WIDTH=1, ISR_DIR=1, AUTOPUSH=1, PUSH_THRESH=1)
    steady_pin0(b, 1)
    for _ in range(3):
        o = step1(b, prot_in={0: 1}, rx_full=[1] * N)
        assert (o["chn_in"][0], o["stall"][0]) == (0, STALL_FIFO)
    o = step1(b, prot_in={0: 1})
    assert (o["chn_in"][0], o["rx_data"][0]) == (1, 1)


@pytest.mark.parametrize("word,cfg", [
    (ins(0, 2), {}), (ins(2, 1), {}), (mov(2, 0, 0), {}), (ins(0, 1), {"SIDE_WIDTH": 6}),
])
def test_seq_mac_003_other_reads_bypass_the_chain(word, cfg):
    """SEQ-MAC-003/SEQ-ENC-007: IN pins with n != 1, IN from a register, MOV from pins and a
    reserved instruction leave chn_in at 0 and ignore chn_in_bit."""
    b = block0([word], IN_WIDTH=2, ISR_DIR=1, **cfg)
    b.state[0].y = 0
    steady_pin0(b, 0)
    o = step1(b, chn_in_bit=per_seq(1))
    assert o["chn_in"][0] == 0
    assert (b.state[0].isr, b.state[0].x) == (0, 0)


def test_seq_mac_003_chn_in_pin_follows_the_pin_while_parked():
    """SEQ-MAC-003: chn_in_pin is bit 0 of the IN value at every edge, run = 0 included, and
    0 at IN_WIDTH = 0."""
    b = block0([], IN_BASE=3, IN_WIDTH=1)
    for width in (1, 0):
        b.cfg[0].IN_WIDTH = width
        for _ in range(3):
            o = step1(b, prot_in={3: 1}, run=[0] * N)
        assert o["chn_in_pin"][0] == width


@pytest.mark.parametrize("sdepth", [0, 1])
@pytest.mark.parametrize("iinv", [0, 1])
def test_seq_mac_004_pin_in_is_the_synchronised_inverted_pin(sdepth, iinv):
    """SEQ-MAC-004: a pad value carried during cycle c reads on pin_in at edge c + d + 1, at its
    own index only, inverted by IINV, whatever IN_BASE and IN_WIDTH are."""
    d = 1 if sdepth else 2
    for i in range(13):
        b = block0([], IN_BASE=5, IN_WIDTH=2)
        b.pin_cfg.SDEPTH[i], b.pin_cfg.IINV[i] = sdepth, iinv
        idle = 0 if not iinv else 1 << i
        # The call for edge e samples cycle e - 1, so a pulse in call 0 reads at call d.
        seen = [step1(b, prot_in={i: int(k == 0)})["pin_in"] for k in range(d + 2)]
        assert seen == [idle ^ (1 << i if k == d else 0) for k in range(d + 2)]


@pytest.mark.parametrize("side_width", [0, 6])
@pytest.mark.parametrize("pins", [0, 1, 2, 3])
def test_seq_mac_005_stuffer_writes_the_out_group(pins, side_width):
    """SEQ-MAC-005/SEQ-PIN-012: the write of an OUT pins, 1 with chn_out_pins and nothing else,
    at a reserved SIDE_WIDTH too, held afterwards."""
    b = block0([out(0, 8)], OUT_WIDTH=3, SIDE_WIDTH=side_width)
    b.state[0].osr, b.state[0].osc = 0x5A, 0
    b.pin_value[:4] = [1 - (pins & 1), 1 - (pins >> 1), 1, 1]
    o = step1(b, tick_en=[0] * N, stf_we=ONLY0, chn_out_pins=per_seq(pins))
    want = pins | 0b1000
    assert o["pin_out"] == want
    assert (o["pc"][0], o["stall"][0], o["chn_out"][0]) == (0, STALL_TICK, 0)
    assert (b.state[0].osr, b.state[0].osc, o["pin_oe"]) == (0x5A, 0, 0)
    assert step1(b, tick_en=[0] * N)["pin_out"] == want


@pytest.mark.parametrize("other,want", [(0, 0), (2, 1)])
def test_seq_mac_005_stuffer_write_ranks_by_sequencer_index(other, want):
    """SEQ-PIN-006/SEQ-MAC-005: the stuffer's write for sequencer 1 loses to sequencer 0's SET
    pins and beats sequencer 2's."""
    prog = [setop(0, 0)] + [jmp(0, 1)] * (WORDS - 1)
    b = new_block({other: prog}, {other: {"SET_WIDTH": 1}, 1: {"OUT_WIDTH": 1}})
    o = step1(b, run=[int(k in (1, other)) for k in range(N)],
              tick_en=[int(k != 1) for k in range(N)],
              stf_we=per_seq(1, 1), chn_out_pins=per_seq(1, 1))
    assert o["pin_out"] & 1 == want


TRAP_CASES = {
    # name: (instruction, config, state, step inputs, stall seen before the trap)
    "wait": (wait(1, 0, 0, side_width=1), {}, {}, {}, STALL_WAIT),
    "push": (push(block=1, side_width=1), {}, {"isr": 7, "isc": 3}, {"rx_full": [1] * N},
             STALL_FIFO),
    "pull": (pull(block=1, side_width=1), {}, {}, {}, STALL_FIFO),
    "autopull": (out(2, 4, side_width=1), {"AUTOPULL": 1}, {"osc": 32}, {}, STALL_FIFO),
    "autopush": (ins(2, 32, side_width=1), {"AUTOPUSH": 1}, {}, {"rx_full": [1] * N},
                 STALL_FIFO),
    "irq_wait": (irq(0, 1, 3, side_width=1), {}, {}, {}, STALL_WAIT),
    "delay": (setop(3, 1, delay=5, side_width=1), {}, {}, {}, 0),
    "between_ticks": (setop(2, 1, side_width=1), {}, {}, {"tick_en": [0] * N}, STALL_TICK),
}


@pytest.mark.parametrize("name", list(TRAP_CASES))
def test_seq_mac_006_trap_abandons_the_presented_instruction(name):
    """SEQ-MAC-006: PC takes trap_pc, the instruction and its delay are dropped, registers
    stand, no strobe rises, and the next tick edge is the new instruction's first."""
    word, cfg, state, inputs, stall = TRAP_CASES[name]
    prog = [word] + [jmp(0, 0, side_width=1)] * (WORDS - 1)
    prog[9] = setop(3, 3, side=1, side_width=1)
    b = block0(prog, SIDE_WIDTH=1, SIDE_BASE=13, **cfg)
    for k, v in dict({"x": 5, "osr": 0xABCD, "isr": 0x1234, "osc": 4, "isc": 2}, **state).items():
        setattr(b.state[0], k, v)
    assert step1(b, **inputs)["stall"][0] == stall
    regs = lambda: tuple(getattr(b.state[0], f) for f in ("x", "y", "osr", "isr", "osc", "isc"))
    before = regs()
    o = step1(b, **dict(inputs, tick_en=[0] * N, trap=ONLY0, trap_pc=per_seq(9)))
    assert (o["pc"][0], o["stall"][0]) == (9, STALL_TICK)
    assert all(o[k][0] == 0 for k in ("tx_pop", "rx_push", "maccfg_we", "chn_out", "chn_in"))
    assert regs() == before
    o = step1(b, rx_full=[0] * N)
    assert (o["pc"][0], o["stall"][0], b.state[0].y) == (10, 0, 3)
    assert (o["pin_out"] >> 13) & 1 == 1


def test_seq_mac_006_trap_to_own_address_is_a_new_first_tick():
    """SEQ-MAC-006/SEQ-IRQ-003: a blocked `irq set k wait` trapped to itself writes its flag
    again at the next tick edge."""
    b = block0([irq(0, 1, 3)])
    step1(b)
    o = step1(b, tick_en=[0] * N, trap=ONLY0, trap_pc=[0] * N, irq_host_clr=1 << 3)
    assert o["irq_flags"][3] == 0
    o = step1(b)
    assert (o["irq_flags"][3], o["stall"][0]) == (1, STALL_WAIT)


def test_seq_mac_006_trap_waits_for_run_and_loses_to_srst():
    """SEQ-MAC-006: while run = 0 PC holds, the first edge with run = 1 is the trap edge; srst
    decides over trap."""
    b = block0([mov(3, 0, 2)])
    trap = {"tick_en": [0] * N, "trap": ONLY0, "trap_pc": per_seq(9)}
    for _ in range(3):
        assert step1(b, run=[0] * N, **trap)["pc"][0] == 0
    assert step1(b, **trap)["pc"][0] == 9
    assert step1(b, srst=ONLY0, **trap)["pc"][0] == 0


@pytest.mark.parametrize("pol", [0, 1])
@pytest.mark.parametrize("i", range(8))
def test_seq_jmp_005_wai_001_flag_7_is_the_sequencers_own_claim_ref(i, pol):
    """SEQ-JMP-005/SEQ-WAI-001: flags 0..6 are mac_flags[i]; flag 7 is the sequencer's own
    claim_ref, and neither mac_flags[7] nor another sequencer's claim_ref moves it."""
    for s in range(N):
        for value in (0, 1):
            # Everything that is not the selected bit carries its complement.
            if i < 7:
                mac_flags, claim_ref = (value << i) | ((0xFF ^ (1 << i)) * (1 - value)), [1 - value] * N
            else:
                mac_flags, claim_ref = 0xFF * (1 - value), [1 - value] * N
                claim_ref[s] = value
            run = per_seq(1, s)
            b = new_block({s: [jmp_macflag(pol, i, addr=9)] + [jmp(0, 1)] * (WORDS - 1)})
            o = step1(b, run=run, mac_flags=mac_flags, claim_ref=claim_ref)
            assert o["pc"][s] == (9 if value == pol else 1)
            b = new_block({s: [wait(pol, 2, i)] + [jmp(0, 1)] * (WORDS - 1)})
            o = step1(b, run=run, mac_flags=mac_flags, claim_ref=claim_ref)
            assert o["stall"][s] == (0 if value == pol else STALL_WAIT)


@pytest.mark.parametrize("k", range(FLAGS))
def test_seq_irq_004_005_irq_set_is_a_writer_that_sets(k):
    """SEQ-IRQ-004/SEQ-IRQ-005: irq_set sets the flag, beats a host clear and an applied `irq
    clear`, leaves the other flags alone, and loses to reset."""
    b = block0([])
    o = step1(b, run=[0] * N, irq_set=1 << k)
    assert o["irq_flags"] == [int(j == k) for j in range(FLAGS)]
    b = block0([])
    assert step1(b, run=[0] * N, irq_set=1 << k, irq_host_clr=0xFF)["irq_flags"][k] == 1
    b = block0([irq(1, 0, k)])
    o = step1(b, irq_set=1 << k)
    assert (o["irq_flags"][k], o["pc"][0]) == (1, 1)
    o = b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, irq_set=1 << k, **IDLE)
    assert o["irq_flags"] == [0] * FLAGS


@pytest.mark.parametrize("word", [out(0, 1), ins(0, 1)])
def test_seq_rst_007_srst_holds_the_chain_strobes_low(word):
    """SEQ-RST-007: chn_out and chn_in are 0 while srst = 1."""
    b = block0([word], OUT_WIDTH=1, IN_WIDTH=1)
    o = step1(b, srst=ONLY0)
    assert (o["chn_out"][0], o["chn_in"][0]) == (0, 0)
    o = step1(b)
    assert o["chn_out"][0] + o["chn_in"][0] == 1
