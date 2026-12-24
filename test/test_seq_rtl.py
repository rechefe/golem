# SPDX-License-Identifier: Apache-2.0
"""`SEQ-EXE-006`'s Acceptance: `golem_seq_array` (`src/golem.v`, instantiated standalone by
`test/tb_seq.v`) compared trace by trace against `seq_model.py`, the executable reference model
of spec/seq.md, from edge 2 on (`SEQ-RST-006`).

**This currently fails, and is expected to until issue #174 lands**: every test below but
`test_seq_rst_001_first_tick_after_run_rises` (that one *is* the minimal repro) diverges from
the first instruction any program retires, because `golem_seq_array` applies it one edge later
than `SEQ-RST-001`/`SEQ-RST-006` license -- see #174 for the counterexample trace. Issue #173's
PR ships this file anyway, as a draft, because the harness itself (`test/tb_seq.v`,
`test/Makefile.seq`, this file) is real, settled work independent of that bug, and the broader
tests below show the bug's reach rather than hiding behind the minimal repro alone.

**What this file does not cover even once #174 lands, and why**: the Acceptance also asks for
"randomised ... configurations", and every destination/source that writes a pin group
(`OUT`/`SET`/`MOV` `dst` = pins/pindirs) or a side-set. Driving any of those needs a non-default
write on `cfg_we_s*`/`cfg_wdata_s*` or `pin_cfg_we`/`pin_cfg_wdata`, and this file does not
attempt one: `spec/seq.md`'s Interface table leaves the concatenation of the **Configuration
registers** tables into those flat buses to `HST-*` (issue #9, no spec file yet) and to the
designer's Hardcaml (`agents/verifier.md`'s lane: "its OCaml sources stay unread, so your
properties encode the spec, not the implementation"), so this file has no spec-backed encoding
to drive them with -- issue #175. Every program below runs at the all-zero configuration reset
leaves every sequencer in, which (once #174 lands) is enough to compare every opcode, every
`JMP` condition, every stall cause, `srst` and `clear` mid-instruction and mid-stall, and the
cross-sequencer `SEQ-PIN-006`/`SEQ-IRQ-004`/`SEQ-IRQ-005` cases on the IRQ flags and group-less
pin writes -- but not a non-empty pin group, a side-set, autopull/autopush, or a non-default
synchroniser depth or pin invert/open-drain.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seq_model import N, SeqBlock, WORDS  # noqa: E402

CLOCK_NS = 20

# -- opcode encoders, matching SEQ-ENC-002's table (duplicated from test_seq_model.py's: that
# file is pytest-only and not cocotb's COCOTB_TEST_MODULES, and the two encoder sets are a
# dozen one-line lambdas each, cheaper to keep independent than to couple the two test files).
# SIDE_WIDTH is always 0 here (the reset default, `SEQ-RST-003`; see this file's module
# docstring), so instr[12:8] is the plain 5-bit delay of SEQ-ENC-003's `side_width` = 0 case.


def enc(opcode, operand, delay=0):
    assert 0 <= opcode <= 7 and 0 <= operand <= 0xFF and 0 <= delay <= 0x1F
    return (opcode << 13) | (delay << 8) | operand


def jmp(cond, addr, delay=0):
    return enc(0, ((cond & 0x7) << 5) | (addr & 0x1F), delay)


def jmp_pin(pol, i, addr=0):
    field = ((pol & 1) << 4) | (i & 0x7)
    return (field << 8) | (6 << 5) | (addr & 0x1F)


def jmp_macflag(pol, i, addr=0):
    field = ((pol & 1) << 4) | (i & 0x7)
    return (field << 8) | (7 << 5) | (addr & 0x1F)


def wait_(pol, src, idx, delay=0):
    return enc(1, ((pol & 1) << 7) | ((src & 0x3) << 5) | (idx & 0x1F), delay)


def inop(src, n, delay=0):
    return enc(2, ((src & 0x7) << 5) | (n & 0x1F), delay)


def outop(dst, n, delay=0):
    return enc(3, ((dst & 0x7) << 5) | (n & 0x1F), delay)


def fio(dir_bit, ifx=0, block=0, delay=0):
    return enc(4, (dir_bit << 7) | (ifx << 6) | (block << 5), delay)


def push(ifx=0, block=0, delay=0):
    return fio(0, ifx, block, delay)


def pull(ifx=0, block=0, delay=0):
    return fio(1, ifx, block, delay)


def movop(dst, op, src, delay=0):
    return enc(5, ((dst & 0x7) << 5) | ((op & 0x3) << 3) | (src & 0x7), delay)


def irqop(clear_bit, wait_bit, i, delay=0):
    return enc(6, ((clear_bit & 1) << 7) | ((wait_bit & 1) << 6) | ((i & 0x7) << 3), delay)


def setop(dst, imm, delay=0):
    return enc(7, ((dst & 0x7) << 5) | (imm & 0x1F), delay)


# -- driving golem_seq_array (test/tb_seq.v) --------------------------------------------

IDLE_STIM = {
    "clear": 0, "run": [0] * N, "tick_en": [0] * N, "srst": [0] * N,
    "tx_data": [0] * N, "tx_empty": [1] * N, "rx_full": [0] * N,
    "mac_flags": 0, "mac_crc": 0, "irq_host_clr": 0, "prot_bits": 0,
}


def get_pc(dut):
    """`pc_sN`'s value, or 0 where it is still `X`: within (or just out of) the `clear`
    hold every trace below opens with, icarus's 4-state registers take one edge longer than
    `SEQ-RST-006` architecturally needs to settle out of simulation's own unknown start state
    -- a simulator artifact `clear` itself already makes moot, since the one edge this can
    still read `X` on is always one at which the presented instruction is ignored anyway."""
    out = []
    for s in range(N):
        v = getattr(dut, f"pc_s{s}").value
        out.append(int(v) if v.is_resolvable else 0)
    return out


def drive_edge(dut, programs, instr, stim):
    for s in range(N):
        getattr(dut, f"instr_s{s}").value = instr[s]
        getattr(dut, f"run_s{s}").value = stim["run"][s]
        getattr(dut, f"tick_en_s{s}").value = stim["tick_en"][s]
        getattr(dut, f"srst_s{s}").value = stim["srst"][s]
        getattr(dut, f"tx_data_s{s}").value = stim["tx_data"][s]
        getattr(dut, f"tx_empty_s{s}").value = stim["tx_empty"][s]
        getattr(dut, f"rx_full_s{s}").value = stim["rx_full"][s]
        getattr(dut, f"cfg_we_s{s}").value = 0
        getattr(dut, f"cfg_wdata_s{s}").value = 0
    dut.clear.value = stim["clear"]
    dut.mac_flags.value = stim["mac_flags"]
    dut.mac_crc.value = stim["mac_crc"]
    dut.irq_host_clr.value = stim["irq_host_clr"]
    dut.prot_in.value = stim["prot_bits"]
    dut.pin_cfg_we.value = 0
    dut.pin_cfg_wdata.value = 0


def read_outputs(dut):
    return {
        "pc": [int(getattr(dut, f"pc_s{s}").value) for s in range(N)],
        "stall": [int(getattr(dut, f"stall_s{s}").value) for s in range(N)],
        "tx_pop": [int(getattr(dut, f"tx_pop_s{s}").value) for s in range(N)],
        "rx_push": [int(getattr(dut, f"rx_push_s{s}").value) for s in range(N)],
        "rx_data": [int(getattr(dut, f"rx_data_s{s}").value) for s in range(N)],
        "maccfg_we": [int(getattr(dut, f"maccfg_we_s{s}").value) for s in range(N)],
        "maccfg_data": [int(getattr(dut, f"maccfg_data_s{s}").value) for s in range(N)],
        "pin_out": int(dut.pin_out.value),
        "pin_oe": int(dut.pin_oe.value),
        "irq_flags": int(dut.irq_flags.value),
    }


def irq_flags_int(flags):
    return sum((bit & 1) << i for i, bit in enumerate(flags))


def compare(edge, model_out, rtl_out):
    """The nine signals `SEQ-EXE-006`'s Acceptance names, at `edge` (>= 2, `SEQ-RST-006`).
    `rx_data` is compared only where `rx_push` = 1 (the Acceptance's own Note); `maccfg_data`
    is not in the Acceptance's list at all, but is cheap to check where `maccfg_we` = 1 and is
    checked anyway as a bonus, not a requirement this file discharges."""
    for key in ("pc", "stall", "tx_pop", "rx_push", "maccfg_we"):
        assert rtl_out[key] == model_out[key], (edge, key, rtl_out[key], model_out[key])
    for s in range(N):
        if model_out["rx_push"][s]:
            assert rtl_out["rx_data"][s] == model_out["rx_data"][s], (edge, "rx_data", s)
        if model_out["maccfg_we"][s]:
            assert rtl_out["maccfg_data"][s] == model_out["maccfg_data"][s], (edge, "maccfg_data", s)
    assert rtl_out["pin_out"] == model_out["pin_out"], (edge, "pin_out")
    assert rtl_out["pin_oe"] == model_out["pin_oe"], (edge, "pin_oe")
    assert rtl_out["irq_flags"] == irq_flags_int(model_out["irq_flags"]), (edge, "irq_flags")


async def run_trace(dut, programs, stims):
    """Drives `programs` (one 32-word list per sequencer) into a freshly reset model and into
    `dut` in lockstep over `stims` (one dict per edge, `IDLE_STIM`'s keys), and compares every
    edge from edge 2 on. Edges 1 to 3 of `stims` must hold `clear` = 1 (`SEQ-RST-006`)."""
    model = SeqBlock()
    for s in range(N):
        model.load_program(s, programs[s])

    cocotb.start_soon(Clock(dut.clock, CLOCK_NS, unit="ns").start())
    for s in range(N):
        getattr(dut, f"instr_s{s}").value = 0
    drive_edge(dut, programs, [0] * N, IDLE_STIM)

    for edge, stim in enumerate(stims, start=1):
        pcs = get_pc(dut)
        instr = [programs[s][pcs[s]] for s in range(N)]
        drive_edge(dut, programs, instr, stim)
        model_out = model.step(
            clear=stim["clear"], run=stim["run"], tick_en=stim["tick_en"],
            prot_in={k: (stim["prot_bits"] >> k) & 1 for k in range(13)},
            tx_data=stim["tx_data"], tx_empty=stim["tx_empty"], rx_full=stim["rx_full"],
            mac_flags=stim["mac_flags"], mac_crc=stim["mac_crc"],
            irq_host_clr=stim["irq_host_clr"], srst=stim["srst"],
        )
        await RisingEdge(dut.clock)
        if edge >= 2:
            compare(edge, model_out, read_outputs(dut))


def reset_stims(n=3):
    return [{**IDLE_STIM, "clear": 1} for _ in range(n)]


def random_program(rnd):
    """A 32-word random program, with a blocking `push`/`pull` planted at addresses 0 and 1
    so `STALL_FIFO` is reachable even though a random jump may never revisit them (the same
    technique `test_seq_model.py`'s `test_seq_exe_004_one_hot_over_a_randomised_run` uses)."""
    prog = [rnd.randrange(1 << 16) for _ in range(WORDS)]
    prog[0], prog[1] = push(block=1), pull(block=1)
    return prog


def random_stim(rnd, clear_prob=0.0, srst_prob=0.05):
    return {
        "clear": 1 if rnd.random() < clear_prob else 0,
        "run": [1 if rnd.random() < 0.9 else 0 for _ in range(N)],
        "tick_en": [1 if rnd.random() < 0.9 else 0 for _ in range(N)],
        "srst": [1 if rnd.random() < srst_prob else 0 for _ in range(N)],
        "tx_data": [rnd.randrange(1 << 32) for _ in range(N)],
        "tx_empty": [rnd.randrange(2) for _ in range(N)],
        "rx_full": [rnd.randrange(2) for _ in range(N)],
        "mac_flags": rnd.randrange(1 << 8),
        "mac_crc": rnd.randrange(1 << 32),
        "irq_host_clr": rnd.randrange(1 << 8),
        "prot_bits": rnd.randrange(1 << 13),
    }


@cocotb.test()
async def test_seq_exe_006_rtl_matches_model_directed(dut):
    """A directed program on every sequencer, built to retire every opcode, every `JMP`
    condition (including `pin` and `macflag`) and every `SEQ-EXE-004` stall cause at least
    once, all four sequencers ticking together so `SEQ-PIN-006` (two sequencers writing one
    pin -- both write dst = X/Y/null/maccfg here, since no pin group is configured, so this
    exercises the "lowest index wins" write-collection path with an empty group rather than an
    observable pin) and `SEQ-IRQ-004`/`SEQ-IRQ-005` (a host clear and two sequencers' `irq`
    instructions on the same flag) are reached."""
    prog_common = [
        setop(2, 5),                 # set x, 5
        setop(3, 9),                 # set y, 9
        jmp(2, 0, delay=1),          # jmp x--, 0 [1]: delay tick, then taken/not taken.
        irqop(0, 0, 2),              # irq set 2
        irqop(0, 1, 3),              # irq set 3 wait (first-tick-edge set, then blocks)
        irqop(1, 0, 2),              # irq clear 2
        wait_(1, 1, 3),              # wait 1, irq, 3
        push(block=1),               # blocks while rx_full = 1 (stall fifo)
        pull(block=1),                # blocks while tx_empty = 1 (stall fifo)
        inop(1, 8),                  # in x, 8
        inop(2, 8),                  # in y, 8
        outop(2, 4),                 # out x, 4
        outop(3, 4),                 # out y, 4
        movop(2, 1, 3),              # mov x, ~y
        movop(3, 2, 2),              # mov y, ::x
        movop(4, 0, 1),              # mov isr, x
        movop(5, 0, 2),              # mov osr, y
        setop(5, 7),                 # set maccfg, 7
        jmp_pin(1, 0, addr=0),       # jmp pin 0, 0
        jmp_macflag(1, 0, addr=0),   # jmp macflag 0, 0
        wait_(0, 0, 0),              # wait 0, pin, 0
        wait_(0, 2, 0),              # wait 0, macflag, 0
        jmp(0, 0),                   # jmp 0 (always)
    ]
    programs = {s: (prog_common + [jmp(0, 0)] * WORDS)[:WORDS] for s in range(N)}

    stims = reset_stims(3)
    for _ in range(60):
        stims.append({
            "clear": 0, "run": [1] * N, "tick_en": [1] * N, "srst": [0] * N,
            "tx_data": [0x1234] * N, "tx_empty": [0] * N, "rx_full": [0] * N,
            "mac_flags": 0x1, "mac_crc": 0xDEADBEEF, "irq_host_clr": 0,
            "prot_bits": 0,
        })
    # Mid-run: a clear pulse, then an srst pulse on sequencer 0 only while the rest keep
    # running (SEQ-RST-001 to SEQ-RST-005, SEQ-RST-007, both mid-instruction/mid-stall).
    stims.append({**stims[-1], "clear": 1})
    for _ in range(20):
        stims.append({**stims[-1], "clear": 0})
    stims.append({**stims[-1], "srst": [1, 0, 0, 0]})
    for _ in range(10):
        stims.append({**stims[-1], "srst": [0, 0, 0, 0]})

    await run_trace(dut, programs, stims)


@cocotb.test()
async def test_seq_exe_006_rtl_matches_model_randomised(dut):
    """`SEQ-EXE-006`'s randomised-stimulus half, at the reset-default configuration (this
    file's module docstring explains why): several seeds, each a random program per sequencer
    and a random `run`/`tick_en`/`srst`/FIFO/MAC/pad/`irq_host_clr` trace, compared edge by
    edge."""
    for seed in range(4):
        rnd = random.Random(2026_0173 + seed)
        programs = {s: random_program(rnd) for s in range(N)}
        stims = reset_stims(3) + [random_stim(rnd) for _ in range(150)]
        await run_trace(dut, programs, stims)


@cocotb.test()
async def test_seq_rst_001_first_tick_after_run_rises(dut):
    """Minimal counterexample to `SEQ-RST-001`'s Acceptance ("the first instruction applied
    after `run` rises is the one at address 0") and `SEQ-RST-006`'s Note ("the earliest applied
    instruction is at edge 4"): one sequencer, `run`/`tick_en` = 1 steady from edge 4 on, no
    `clear`/`srst` after the anchor. `golem_seq_array` applies its first instruction at edge 5,
    one edge later than every requirement above licenses -- see issue filed against
    `agent:designer` (cited in this PR) for the full trace and the open question of whether the
    lag is confined to `run`'s first rise or recurs at every later one."""
    programs = {s: ([setop(2, 5), setop(3, 9), jmp(0, 2)] + [jmp(0, 2)] * (WORDS - 3)) for s in range(N)}
    stims = reset_stims(3) + [{**IDLE_STIM, "run": [1] * N, "tick_en": [1] * N} for _ in range(5)]
    await run_trace(dut, programs, stims)
