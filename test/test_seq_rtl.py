# SPDX-License-Identifier: Apache-2.0
"""`SEQ-EXE-006`'s Acceptance: `golem_seq_array` (`src/golem.v`, instantiated standalone by
`test/tb_seq.v`) compared trace by trace against `seq_model.py`, the executable reference model
of spec/seq.md, from edge 2 on (`SEQ-RST-006`).

Issue #174's counterexample (every test here originally failed against it) is resolved: it
traced to a sampling race in this file's own harness, not to the RTL (issue #178/PR #185 --
`get_pc` was read in the same delta as the `RisingEdge` that updates `pc`, then fed as the next
edge's instruction). `run_trace` below samples `pc`, `pin_out`, `pin_oe` and `irq_flags` only
after `await FallingEdge`, once the clocked update has settled, matching PR #185's fix and
`test/test.py`'s own convention.

Issue #207's counterexample (`stall[1]` apparently raised one tick edge early) was the same
shape of harness artifact, one level subtler: `seq_model.py`'s `step()` docstring says its
returned dict mixes two edge conventions, "this edge's decision" (`stall`, `tx_pop`, `rx_push`,
`rx_data`, `maccfg_we`/`maccfg_data`) and "architectural state after this edge" (`pc` et al.).
Sampling every signal at the same point -- after the edge, once registers have already moved --
gives the second group's correct "after this edge" value but the *first* group's value for the
*next* edge instead of this one, since those outputs are driven combinationally from the
now-already-updated registers. That is invisible for every "this edge" cause but delay
(`tx_pop` et al.'s inputs don't move as a side effect of the edge they describe, so sampling
before or after agrees), which is exactly why it showed up only in `test_seq_exe_003_delay_tick_stall_timing`
and not elsewhere, and is resolved the same way issue #174 was: by sampling the `stall`,
`tx_pop`, `rx_push`, `rx_data` and `maccfg_we`/`maccfg_data` group at the point that actually
matches "this edge" -- after `drive_edge` has presented this edge's inputs but *before*
`await RisingEdge`, while the registers still hold the previous edge's state. See issue #212
for the derivation from `spec/README.md`'s "value at edge e" and `SEQ-RST-002`'s last Note, and
#207 (closed as not-a-bug) for the counterexample this traces to.

Every opcode, every `JMP` condition, every stall cause, `srst` and `clear` mid-instruction and
mid-stall, and the cross-sequencer `SEQ-PIN-006`/`SEQ-IRQ-004`/`SEQ-IRQ-005` cases on the IRQ
flags and group-less pin writes are covered at the reset-default configuration, by the directed
and randomised tests below. A non-empty pin group, a side-set, autopull/autopush, and a
non-default synchroniser depth or pin invert/open-drain are covered separately, at a random
non-default configuration, by `test_seq_exe_006_rtl_matches_model_randomised_configs`: now that
issue #175/PR #177 documents `cfg_wdata`'s and `pin_cfg_wdata`'s bit layout in `src/golem.v`'s
module header comments, this file has a spec-adjacent encoding to drive them with
(`encode_cfg_wdata`, `encode_pin_cfg_wdata`).

The MAC inputs are inputs of both sides (`SEQ-EXE-006`), driven within `SEQ-MAC-001`'s two
bounds; the directed `test_seq_mac_*`, `test_seq_jmp_005_*` and `test_seq_irq_004_*` tests at
the end each assert, from the model's own trace, that they reached the case they are named for.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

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
    "cfg_we": [0] * N, "cfg_wdata": [0] * N, "pin_cfg_we": 0, "pin_cfg_wdata": 0,
    # The MAC inputs at their bypass values (SEQ-MAC-001): `chn_bypass` makes tb_seq.v drive
    # chn_out_pins = {0, chn_out_bit} and chn_in_bit = chn_in_pin.
    "claim_ref": [0] * N, "chn_bypass": [1] * N, "chn_out_pins": [0] * N, "chn_in_bit": [0] * N,
    "stf_we": [0] * N, "trap": [0] * N, "trap_pc": [0] * N, "irq_set": 0,
}

MAC_PER_SEQ = (
    ("claim_ref", "claim_ref"), ("chn_bypass", "chn_bypass"),
    ("chn_out_pins", "chn_out_pins_drv"), ("chn_in_bit", "chn_in_bit_drv"), ("stf_we", "stf_we"),
    ("trap", "trap"), ("trap_pc", "trap_pc"),
)


def encode_cfg_wdata(cfg: dict) -> int:
    """Packs one sequencer's Configuration registers into `cfg_wdata`'s 46-bit layout,
    matching `src/golem.v`'s `golem_seq_core` module header comment (`seq_core.ml`'s `Cfg`)."""
    return (
        (cfg["OUT_BASE"] & 0xF) << 0 | (cfg["OUT_WIDTH"] & 0xF) << 4
        | (cfg["SET_BASE"] & 0xF) << 8 | (cfg["SET_WIDTH"] & 0xF) << 12
        | (cfg["IN_BASE"] & 0xF) << 16 | (cfg["IN_WIDTH"] & 0xF) << 20
        | (cfg["SIDE_BASE"] & 0xF) << 24 | (cfg["SIDE_WIDTH"] & 0x7) << 28
        | (cfg["SIDE_PINDIRS"] & 0x1) << 31
        | (cfg["OSR_DIR"] & 0x1) << 32 | (cfg["ISR_DIR"] & 0x1) << 33
        | (cfg["PULL_THRESH"] & 0x1F) << 34 | (cfg["PUSH_THRESH"] & 0x1F) << 39
        | (cfg["AUTOPULL"] & 0x1) << 44 | (cfg["AUTOPUSH"] & 0x1) << 45
    )


def decode_cfg_wdata(v: int) -> dict:
    """Inverse of `encode_cfg_wdata`: the model is fed the same bits the RTL was driven with,
    not the dict that produced them, so this test stays a black-box comparison of the two
    readings of one bus rather than a comparison that shares Python state between them."""
    return {
        "OUT_BASE": (v >> 0) & 0xF, "OUT_WIDTH": (v >> 4) & 0xF,
        "SET_BASE": (v >> 8) & 0xF, "SET_WIDTH": (v >> 12) & 0xF,
        "IN_BASE": (v >> 16) & 0xF, "IN_WIDTH": (v >> 20) & 0xF,
        "SIDE_BASE": (v >> 24) & 0xF, "SIDE_WIDTH": (v >> 28) & 0x7,
        "SIDE_PINDIRS": (v >> 31) & 0x1,
        "OSR_DIR": (v >> 32) & 0x1, "ISR_DIR": (v >> 33) & 0x1,
        "PULL_THRESH": (v >> 34) & 0x1F, "PUSH_THRESH": (v >> 39) & 0x1F,
        "AUTOPULL": (v >> 44) & 0x1, "AUTOPUSH": (v >> 45) & 0x1,
    }


def encode_pin_cfg_wdata(pin_cfg: dict) -> int:
    """Packs the per-pin Configuration registers into `pin_cfg_wdata`'s 48-bit layout,
    matching `src/golem.v`'s `golem_seq_array` module header comment (`seq_pins.ml`'s
    `Pin_cfg`)."""
    v = 0
    for i, b in enumerate(pin_cfg["OD"]):
        v |= (b & 1) << i
    for i, b in enumerate(pin_cfg["OINV"]):
        v |= (b & 1) << (8 + i)
    for i, b in enumerate(pin_cfg["IINV"]):
        v |= (b & 1) << (22 + i)
    for i, b in enumerate(pin_cfg["SDEPTH"]):
        v |= (b & 1) << (35 + i)
    return v


def decode_pin_cfg_wdata(v: int) -> dict:
    """Inverse of `encode_pin_cfg_wdata`, for the same black-box reason `decode_cfg_wdata`
    gives."""
    return {
        "OD": [(v >> i) & 1 for i in range(8)],
        "OINV": [(v >> (8 + i)) & 1 for i in range(14)],
        "IINV": [(v >> (22 + i)) & 1 for i in range(13)],
        "SDEPTH": [(v >> (35 + i)) & 1 for i in range(13)],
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
    cfg_we = stim.get("cfg_we", [0] * N)
    cfg_wdata = stim.get("cfg_wdata", [0] * N)
    for s in range(N):
        getattr(dut, f"instr_s{s}").value = instr[s]
        getattr(dut, f"run_s{s}").value = stim["run"][s]
        getattr(dut, f"tick_en_s{s}").value = stim["tick_en"][s]
        getattr(dut, f"srst_s{s}").value = stim["srst"][s]
        getattr(dut, f"tx_data_s{s}").value = stim["tx_data"][s]
        getattr(dut, f"tx_empty_s{s}").value = stim["tx_empty"][s]
        getattr(dut, f"rx_full_s{s}").value = stim["rx_full"][s]
        getattr(dut, f"cfg_we_s{s}").value = cfg_we[s]
        getattr(dut, f"cfg_wdata_s{s}").value = cfg_wdata[s]
        for key, port in MAC_PER_SEQ:
            getattr(dut, f"{port}_s{s}").value = stim[key][s]
    dut.irq_set.value = stim["irq_set"]
    dut.clear.value = stim["clear"]
    dut.mac_flags.value = stim["mac_flags"]
    dut.mac_crc.value = stim["mac_crc"]
    dut.irq_host_clr.value = stim["irq_host_clr"]
    dut.prot_in.value = stim["prot_bits"]
    dut.pin_cfg_we.value = stim.get("pin_cfg_we", 0)
    dut.pin_cfg_wdata.value = stim.get("pin_cfg_wdata", 0)


def cfg_write_for(stim):
    """Builds the `cfg_write` callable `seq_model.py`'s `step()` takes from this edge's
    `cfg_we`/`cfg_wdata`/`pin_cfg_we`/`pin_cfg_wdata`, decoding the same bits `drive_edge` fed
    the RTL rather than sharing the dict that produced them (see `decode_cfg_wdata`). Returns
    `None` on an edge that writes no configuration, which is every edge but the ones the
    randomised-configuration test below drives."""
    cfg_we = stim.get("cfg_we", [0] * N)
    pin_cfg_we = stim.get("pin_cfg_we", 0)
    if not any(cfg_we) and not pin_cfg_we:
        return None
    cfg_wdata = stim.get("cfg_wdata", [0] * N)
    pin_cfg_wdata = stim.get("pin_cfg_wdata", 0)

    def cfg_write(model):
        for s in range(N):
            if cfg_we[s]:
                for k, v in decode_cfg_wdata(cfg_wdata[s]).items():
                    setattr(model.cfg[s], k, v)
        if pin_cfg_we:
            for k, v in decode_pin_cfg_wdata(pin_cfg_wdata).items():
                setattr(model.pin_cfg, k, v)

    return cfg_write


def read_this_edge_outputs(dut):
    """`stall`, `tx_pop`, `rx_push`, `rx_data` and `maccfg_we`/`maccfg_data`: `seq_model.py`'s
    `step()` docstring's "this edge's decision" group, driven combinationally from registers
    the edge they describe has not yet moved. Sampled after `drive_edge` presents the edge's
    inputs but before `await RisingEdge` (issue #212) -- the "value at edge e" `spec/README.md`
    and `SEQ-RST-002`'s last Note define, not the next edge's, which is what the same signals
    read after the edge would be wherever a register they are driven from moves at that edge."""
    return {
        "stall": [int(getattr(dut, f"stall_s{s}").value) for s in range(N)],
        "tx_pop": [int(getattr(dut, f"tx_pop_s{s}").value) for s in range(N)],
        "rx_push": [int(getattr(dut, f"rx_push_s{s}").value) for s in range(N)],
        "rx_data": [int(getattr(dut, f"rx_data_s{s}").value) for s in range(N)],
        "maccfg_we": [int(getattr(dut, f"maccfg_we_s{s}").value) for s in range(N)],
        "maccfg_data": [int(getattr(dut, f"maccfg_data_s{s}").value) for s in range(N)],
        "chn_out": [int(getattr(dut, f"chn_out_s{s}").value) for s in range(N)],
        "chn_in": [int(getattr(dut, f"chn_in_s{s}").value) for s in range(N)],
        # These three carry OSR or the synchroniser chains, X until reset has reached them.
        "chn_out_bit": [resolved(getattr(dut, f"chn_out_bit_s{s}")) for s in range(N)],
        "chn_in_pin": [resolved(getattr(dut, f"chn_in_pin_s{s}")) for s in range(N)],
        "pin_in": resolved(dut.pin_in),
    }


def resolved(signal):
    v = signal.value
    return int(v) if v.is_resolvable else None


def read_after_edge_outputs(dut):
    """`pc`, `pin_out`, `pin_oe` and `irq_flags`: `step()`'s "architectural state after this
    edge" group, registers the edge updates. Sampled after `await FallingEdge`, once the
    clocked update has settled (issue #178/PR #185)."""
    return {
        "pc": [int(getattr(dut, f"pc_s{s}").value) for s in range(N)],
        "pin_out": int(dut.pin_out.value),
        "pin_oe": int(dut.pin_oe.value),
        "irq_flags": int(dut.irq_flags.value),
    }


def irq_flags_int(flags):
    return sum((bit & 1) << i for i, bit in enumerate(flags))


def compare(edge, model_out, rtl_out, chain_settled):
    """The signals `SEQ-EXE-006`'s Acceptance names, at `edge` (>= 2, `SEQ-RST-006`).
    `rx_data` is compared only where `rx_push` = 1 (the Acceptance's own Note); `maccfg_data`
    is not in the Acceptance's list at all, but is cheap to check where `maccfg_we` = 1 and is
    checked anyway as a bonus, not a requirement this file discharges. `chn_out_bit` is compared
    only where `chn_out` = 1, and `pin_in`/`chn_in_pin` not in the two edges after a `clear`
    edge (`chain_settled`), as that Acceptance has it."""
    for key in ("pc", "stall", "tx_pop", "rx_push", "maccfg_we", "chn_out", "chn_in"):
        assert rtl_out[key] == model_out[key], (edge, key, rtl_out[key], model_out[key])
    for s in range(N):
        if model_out["rx_push"][s]:
            assert rtl_out["rx_data"][s] == model_out["rx_data"][s], (edge, "rx_data", s)
        if model_out["maccfg_we"][s]:
            assert rtl_out["maccfg_data"][s] == model_out["maccfg_data"][s], (edge, "maccfg_data", s)
        if model_out["chn_out"][s]:
            assert rtl_out["chn_out_bit"][s] == model_out["chn_out_bit"][s], (edge, "chn_out_bit", s)
    if chain_settled:
        for key in ("pin_in", "chn_in_pin"):
            assert rtl_out[key] == model_out[key], (edge, key, rtl_out[key], model_out[key])
    assert rtl_out["pin_out"] == model_out["pin_out"], (edge, "pin_out")
    assert rtl_out["pin_oe"] == model_out["pin_oe"], (edge, "pin_oe")
    assert rtl_out["irq_flags"] == irq_flags_int(model_out["irq_flags"]), (edge, "irq_flags")


async def run_trace(dut, programs, stims):
    """Drives `programs` (one 32-word list per sequencer) into a freshly reset model and into
    `dut` in lockstep over `stims` (one dict per edge, `IDLE_STIM`'s keys), and compares every
    edge from edge 2 on. Edges 1 to 3 of `stims` must hold `clear` = 1 (`SEQ-RST-006`). A stim
    may omit any key of `IDLE_STIM`. Returns the model's outputs, one dict per edge.

    Each edge's `pc` -- fed back as the next edge's `instr` -- and the "architectural state
    after this edge" signals `compare` checks are sampled only after `await FallingEdge`, once
    the edge's clocked update has settled, not in the same delta `await RisingEdge` fires in:
    sampling there reads a stale value and feeds the wrong instruction next, the sampling race
    issue #178/PR #185 traced issue #174's counterexample to (same shape of read, this file's
    own harness). The "this edge's decision" signals (`read_this_edge_outputs`) are sampled at
    the opposite point instead -- after `drive_edge`, before `await RisingEdge` -- or they read
    one edge late wherever a register driving them moves as a side effect of the very edge they
    describe (issue #212, counterexample at #207)."""
    model = SeqBlock()
    for s in range(N):
        model.load_program(s, programs[s])

    cocotb.start_soon(Clock(dut.clock, CLOCK_NS, unit="ns").start())
    for s in range(N):
        getattr(dut, f"instr_s{s}").value = 0
    drive_edge(dut, programs, [0] * N, IDLE_STIM)

    pcs = [0] * N
    clear_edges = set()
    model_outs = []
    for edge, stim in enumerate(stims, start=1):
        stim = {**IDLE_STIM, **stim}
        if stim["clear"]:
            clear_edges.add(edge)
        bypass = stim["chn_bypass"]
        instr = [programs[s][pcs[s]] for s in range(N)]
        drive_edge(dut, programs, instr, stim)
        await ReadOnly()
        this_edge_out = read_this_edge_outputs(dut)
        model_out = model.step(
            clear=stim["clear"], run=stim["run"], tick_en=stim["tick_en"],
            prot_in={k: (stim["prot_bits"] >> k) & 1 for k in range(13)},
            tx_data=stim["tx_data"], tx_empty=stim["tx_empty"], rx_full=stim["rx_full"],
            mac_flags=stim["mac_flags"], mac_crc=stim["mac_crc"],
            irq_host_clr=stim["irq_host_clr"], srst=stim["srst"],
            cfg_write=None if stim["clear"] else cfg_write_for(stim),
            claim_ref=stim["claim_ref"], stf_we=stim["stf_we"], trap=stim["trap"],
            trap_pc=stim["trap_pc"], irq_set=stim["irq_set"],
            chn_out_pins=[None if bypass[s] else stim["chn_out_pins"][s] for s in range(N)],
            chn_in_bit=[None if bypass[s] else stim["chn_in_bit"][s] for s in range(N)],
        )
        model_outs.append(model_out)
        await RisingEdge(dut.clock)
        await FallingEdge(dut.clock)
        pcs = get_pc(dut)
        if edge >= 2:
            compare(edge, model_out, {**this_edge_out, **read_after_edge_outputs(dut)},
                    chain_settled=not clear_edges & {edge - 1, edge - 2})
    return model_outs


def reset_stims(n=3):
    return [{**IDLE_STIM, "clear": 1} for _ in range(n)]


def random_program(rnd):
    """A 32-word random program, with a blocking `push`/`pull` planted at addresses 0 and 1
    so `STALL_FIFO` is reachable even though a random jump may never revisit them (the same
    technique `test_seq_model.py`'s `test_seq_exe_004_one_hot_over_a_randomised_run` uses)."""
    prog = [rnd.randrange(1 << 16) for _ in range(WORDS)]
    prog[0], prog[1] = push(block=1), pull(block=1)
    prog[2], prog[3] = outop(0, 1), inop(0, 1)  # SEQ-MAC-002/003: through the chain.
    return prog


def with_mac_inputs(rnd, stim, trap_prob=0.04, stf_prob=0.08):
    """`stim` with random MAC inputs, over every value `SEQ-MAC-001` admits: `trap` and
    `stf_we` come with `tick_en` = 0, and `stf_we` only at `clear` = 0, `srst` = 0, `run` = 1.
    Where `stf_we` is set, `chn_out_pins` is driven rather than bypassed (the bypass value
    follows `chn_out_bit`, unconstrained there)."""
    trap = [int(rnd.random() < trap_prob) for _ in range(N)]
    stf_we = [int(rnd.random() < stf_prob and not stim["clear"] and not stim["srst"][s]
                  and stim["run"][s]) for s in range(N)]
    return {
        **stim,
        "tick_en": [0 if trap[s] or stf_we[s] else stim["tick_en"][s] for s in range(N)],
        "trap": trap, "stf_we": stf_we,
        "trap_pc": [rnd.randrange(WORDS) for _ in range(N)],
        "claim_ref": [rnd.randrange(2) for _ in range(N)],
        "chn_bypass": [int(not stf_we[s] and rnd.random() < 0.3) for s in range(N)],
        "chn_out_pins": [rnd.randrange(4) for _ in range(N)],
        "chn_in_bit": [rnd.randrange(2) for _ in range(N)],
        "irq_set": rnd.randrange(1 << 8) if rnd.random() < 0.2 else 0,
    }


def random_stim(rnd, clear_prob=0.0, srst_prob=0.05):
    return with_mac_inputs(rnd, {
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
    })


def random_cfg(rnd):
    """A random, non-default **Configuration registers** row for one sequencer (every base/
    width in a pin group, every direction/threshold/autopull/autopush bit). `SIDE_WIDTH` is
    drawn from 0-5 only: 6 and 7 are `SEQ-ENC-008`'s reserved row, a separate, narrower claim
    this file does not attempt."""
    return {
        "OUT_BASE": rnd.randrange(16), "OUT_WIDTH": rnd.randrange(16),
        "SET_BASE": rnd.randrange(16), "SET_WIDTH": rnd.randrange(16),
        "IN_BASE": rnd.randrange(16), "IN_WIDTH": rnd.randrange(16),
        "SIDE_BASE": rnd.randrange(16), "SIDE_WIDTH": rnd.randrange(6),
        "SIDE_PINDIRS": rnd.randrange(2),
        "OSR_DIR": rnd.randrange(2), "ISR_DIR": rnd.randrange(2),
        "PULL_THRESH": rnd.randrange(32), "PUSH_THRESH": rnd.randrange(32),
        "AUTOPULL": rnd.randrange(2), "AUTOPUSH": rnd.randrange(2),
    }


def random_pin_cfg(rnd):
    """A random, non-default per-pin configuration row (`SEQ-PIN-007..010`): open drain,
    output/input invert and synchroniser depth, one bit per pin."""
    return {
        "OD": [rnd.randrange(2) for _ in range(8)],
        "OINV": [rnd.randrange(2) for _ in range(14)],
        "IINV": [rnd.randrange(2) for _ in range(13)],
        "SDEPTH": [rnd.randrange(2) for _ in range(13)],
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
        jmp(2, 2, delay=1),          # jmp x--, 2 [1]: self-loop, 5 taken passes then not taken.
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
    edge.

    Seed index 1 is #214's counterexample: a non-blocking `PULL` applying with `tx_empty` = 1
    must still strobe `tx_pop` (`SEQ-FIO-003`)."""
    for seed in range(4):
        rnd = random.Random(2026_0173 + seed)
        programs = {s: random_program(rnd) for s in range(N)}
        stims = reset_stims(3) + [random_stim(rnd) for _ in range(150)]
        await run_trace(dut, programs, stims)


@cocotb.test()
async def test_seq_exe_006_rtl_matches_model_randomised_configs(dut):
    """`SEQ-EXE-006`'s Acceptance also asks for randomised *configurations*, which the two
    tests above do not attempt (this file's module docstring explains why they are limited to
    the reset default). One edge after the reset anchor closes -- `run`/`tick_en` held low, so
    no instruction executes on it -- every sequencer's `cfg_we_s*`/`cfg_wdata_s*` and the
    shared `pin_cfg_we`/`pin_cfg_wdata` each take a random, non-default write (`random_cfg`,
    `random_pin_cfg`), landing after the anchor because a write sampled alongside `clear`
    is not a case `SEQ-RST-003` settles (`seq_model.py`'s `step()` refuses one). A random
    program then runs under that configuration, exercising every pin-group/side-set
    destination and source, every `SDEPTH`/invert combination and non-default autopull/
    autopush thresholds across these seeds -- the coverage the reset-default programs above
    cannot reach."""
    for seed in range(4):
        rnd = random.Random(2026_0173_1 + seed)
        programs = {s: random_program(rnd) for s in range(N)}
        cfg_edge = {
            **IDLE_STIM,
            "cfg_we": [1] * N,
            "cfg_wdata": [encode_cfg_wdata(random_cfg(rnd)) for _ in range(N)],
            "pin_cfg_we": 1,
            "pin_cfg_wdata": encode_pin_cfg_wdata(random_pin_cfg(rnd)),
        }
        stims = reset_stims(3) + [cfg_edge] + [random_stim(rnd) for _ in range(150)]
        await run_trace(dut, programs, stims)


OTHER_IDLE = {"run": 0, "tick_en": 0, "tx_empty": 1, "rx_full": 0}


def _fio_one_shot(instr0, rx_full2, tx_empty2):
    """Shared by the two tests below: one sequencer (2), one instruction, zero delay, zero
    preceding history -- sequencers 0, 1 and 3 held at `run` = 0 throughout, so a failure here
    is not a cross-sequencer artifact of `golem_seq_array`'s own wiring."""
    programs = {s: ([instr0, jmp(0, 0)] + [jmp(0, 0)] * (WORDS - 2)) for s in range(N)}
    stim = {
        **IDLE_STIM,
        "run": [OTHER_IDLE["run"], OTHER_IDLE["run"], 1, OTHER_IDLE["run"]],
        "tick_en": [OTHER_IDLE["tick_en"], OTHER_IDLE["tick_en"], 1, OTHER_IDLE["tick_en"]],
        "tx_empty": [OTHER_IDLE["tx_empty"]] * 2 + [tx_empty2, OTHER_IDLE["tx_empty"]],
        "rx_full": [OTHER_IDLE["rx_full"]] * 2 + [rx_full2, OTHER_IDLE["rx_full"]],
    }
    return programs, reset_stims(3) + [stim]


@cocotb.test()
async def test_seq_fio_003_pull_strobe_while_empty(dut):
    """`SEQ-FIO-003`: a non-blocking `PULL` at an empty TX FIFO strobes `tx_pop` at the edge it
    applies (edge 4 here, the first tick after reset); `tx_empty` decides only whether `OSR`
    loads, never the strobe. Minimal regression for #214/#216."""
    programs, stims = _fio_one_shot(pull(ifx=0, block=0, delay=0), rx_full2=0, tx_empty2=1)
    await run_trace(dut, programs, stims)


@cocotb.test()
async def test_seq_fio_002_push_strobe_while_full(dut):
    """`SEQ-FIO-002`'s counterpart to the `PULL` case above: same minimal shape, a non-blocking
    `PUSH` applying with `rx_full` = 1 at the applying edge must still strobe `rx_push`."""
    programs, stims = _fio_one_shot(push(ifx=0, block=0, delay=0), rx_full2=1, tx_empty2=1)
    await run_trace(dut, programs, stims)


@cocotb.test()
async def test_seq_exe_003_delay_tick_stall_timing(dut):
    """Minimal regression for `SEQ-EXE-003`'s Acceptance ("`stall[1]` is 1 at exactly the `d`
    tick edges between" an instruction's application and the next one's) and `SEQ-EXE-004`'s
    Statement ("at every edge at which an instruction is applied ... `stall` = 4'b0000"): one
    sequencer, `set x, 5` then `set y, 9 [1]` then `set maccfg, 1`, `run`/`tick_en` = 1 steady
    from edge 4. `set y, 9 [1]` applies at edge 5 (`PC` advances there, to 2, same as the
    model) and the one genuine delay tick is edge 6, before `set maccfg, 1` applies at edge 7.

    Issue #207 read this trace as `golem_seq_array` raising `stall_s0` one edge early (at edge
    5, not 6); issue #212 traced that to this file's own harness instead -- `stall` sampled the
    same way `pc` is, after the edge, reads the *next* edge's decision once `delay_ctr` has
    already moved, the one stall cause whose own register does that at the edge it is applied
    on. `run_trace`'s two sample points (`read_this_edge_outputs`/`read_after_edge_outputs`)
    fix it; #207 is closed as not-a-bug."""
    programs = {s: ([setop(2, 5), setop(3, 9, delay=1), setop(5, 1), jmp(0, 3)] + [jmp(0, 3)] * (WORDS - 4)) for s in range(N)}
    stims = reset_stims(3) + [{**IDLE_STIM, "run": [1] * N, "tick_en": [1] * N} for _ in range(5)]
    await run_trace(dut, programs, stims)


@cocotb.test()
async def test_seq_rst_001_first_tick_after_run_rises(dut):
    """Minimal repro that issue #174 raised against `SEQ-RST-001`'s Acceptance ("the first
    instruction applied after `run` rises is the one at address 0") and `SEQ-RST-006`'s Note
    ("the earliest applied instruction is at edge 4"): one sequencer, `run`/`tick_en` = 1
    steady from edge 4 on, no `clear`/`srst` after the anchor. Resolved (issue #178/PR #185):
    the counterexample traced to this file's own sampling race (fixed in `run_trace` above,
    matching PR #185's fix), not to the RTL -- `golem_seq_array` applies its first instruction
    at edge 4, as licensed, and this test now asserts that trace rather than the lag."""
    programs = {s: ([setop(2, 5), setop(3, 9), jmp(0, 2)] + [jmp(0, 2)] * (WORDS - 3)) for s in range(N)}
    stims = reset_stims(3) + [{**IDLE_STIM, "run": [1] * N, "tick_en": [1] * N} for _ in range(5)]
    await run_trace(dut, programs, stims)


# -- SEQ-MAC-*: directed traces through the MAC ports -----------------------------------


def fill(words):
    """One program per sequencer from `words`, the rest of each a self-loop at its own end."""
    prog = words + [jmp(0, len(words))] * (WORDS - len(words))
    return {s: list(prog) for s in range(N)}


def running(**stim):
    return {"run": [1] * N, "tick_en": [1] * N, **stim}


def config_edge(cfg, pin_cfg=None):
    """The configuration write that follows the reset anchor, the same for every sequencer."""
    zero = dict.fromkeys(random_cfg(random.Random(0)), 0)
    stim = {"cfg_we": [1] * N, "cfg_wdata": [encode_cfg_wdata({**zero, **cfg})] * N}
    if pin_cfg is not None:
        stim.update(pin_cfg_we=1, pin_cfg_wdata=encode_pin_cfg_wdata(pin_cfg))
    return stim


@cocotb.test()
async def test_seq_mac_002_to_005_chain_pins_and_stuffer(dut):
    """`SEQ-MAC-002`..`SEQ-MAC-005`, `SEQ-PIN-006`, `SEQ-PIN-012`: a program that mixes the two
    chain instructions with their near misses (`n` = 2, `SET`, `MOV`, `IN x`), all sequencers
    on one `OUT` group, with random pads, chain inputs and stuffer writes."""
    programs = fill([
        outop(0, 1), inop(0, 1), outop(0, 2), inop(0, 2), setop(0, 5), movop(0, 0, 2),
        inop(1, 1), outop(2, 1), outop(0, 1, delay=2), inop(0, 1, delay=1), jmp(0, 0),
    ])
    cfg = {"OUT_WIDTH": 3, "SET_WIDTH": 3, "IN_BASE": 2, "IN_WIDTH": 2, "AUTOPULL": 1,
           "AUTOPUSH": 1, "PULL_THRESH": 4, "PUSH_THRESH": 3}
    for seed, width in enumerate((3, 1, 0, 3)):
        rnd = random.Random(2026_0297 + seed)
        stims = reset_stims(3) + [config_edge({**cfg, "OUT_WIDTH": width}, random_pin_cfg(rnd))]
        for _ in range(200):
            stim = random_stim(rnd, srst_prob=0.01)
            stims.append(with_mac_inputs(rnd, {**stim, **running(
                srst=stim["srst"], tx_empty=[int(rnd.random() < 0.2) for _ in range(N)],
                rx_full=[int(rnd.random() < 0.2) for _ in range(N)])}, trap_prob=0.0,
                stf_prob=0.15))
        outs = await run_trace(dut, programs, stims)
        for s in range(N):
            assert {o["chn_out_bit"][s] for o in outs if o["chn_out"][s]} == {0, 1}, s
            assert any(o["chn_in"][s] for o in outs), s
            assert any(st.get("stf_we", [0] * N)[s] for st in stims), s
            assert {o["chn_in_pin"][s] for o in outs} == {0, 1}, s
        assert any(sum(st.get("stf_we", [0] * N)) >= 2 for st in stims)  # SEQ-PIN-006.

    # SEQ-MAC-005 under a reserved SIDE_WIDTH: no instruction drives the chain, the stuffer
    # still writes its pins.
    stims = reset_stims(3) + [config_edge({**cfg, "SIDE_WIDTH": 6})]
    stims += [running(tick_en=[0] * N, stf_we=[1, 0, 0, 0], chn_bypass=[0] * N,
                      chn_out_pins=[v, 0, 0, 0]) for v in (3, 0, 2)]
    stims += [running()] * 4
    outs = await run_trace(dut, programs, stims)
    assert not any(sum(o["chn_out"]) + sum(o["chn_in"]) for o in outs)
    assert [o["pin_out"] & 3 for o in outs[4:7]] == [3, 0, 2]


@cocotb.test()
async def test_seq_mac_006_trap_from_every_blocked_state(dut):
    """`SEQ-MAC-006`: each sequencer is trapped out of a blocked `WAIT`, `PUSH`, `PULL` and
    `irq set k wait` (to its own address and on), out of a delay and between two ticks; then
    with `run` = 0 and with `srst` = 1."""
    programs = fill([
        wait_(1, 0, 0), push(block=1), pull(block=1), irqop(0, 1, 3),
        setop(2, 1, delay=20), setop(3, 2), inop(2, 8),
    ])
    blocked = running(rx_full=[1] * N, tx_empty=[1] * N)

    def trap(to, **kw):
        return {**blocked, "tick_en": [0] * N, "trap": [1] * N, "trap_pc": [to] * N, **kw}

    stims = reset_stims(3)
    trap_edges = []
    # (address trapped to, the stall the sequencers show before it, extra inputs at the trap)
    for to, stall, extra in ((1, 4, {}), (2, 8, {}), (3, 8, {}), (3, 4, {"irq_host_clr": 8}),
                             (4, 4, {}), (5, 2, {}), (6, None, {}), (0, 0, {})):
        if stall is None:
            stims.append({**blocked, "tick_en": [0] * N})  # between ticks, nothing applied.
        else:
            stims += [blocked] * 3
        trap_edges.append((len(stims), stall))
        stims.append(trap(to, **extra))
    stims += [blocked] * 2
    stims += [trap(5, run=[0] * N)] * 3 + [trap(5)]
    stims += [blocked] * 2
    stims += [trap(5, srst=[1] * N)] + [blocked] * 3
    outs = await run_trace(dut, programs, stims)
    for edge, stall in trap_edges:
        before = outs[edge - 1]["stall"][0]
        assert before == (1 if stall is None else stall), (edge, before)
        assert outs[edge]["pc"] == [stims[edge]["trap_pc"][0]] * N, edge


@cocotb.test()
async def test_seq_jmp_005_wai_001_macflag_7_is_claim_ref(dut):
    """`SEQ-JMP-005`, `SEQ-WAI-001`: `mac_flags[7]` held at 1 releases nobody, and each
    sequencer's own `claim_ref` releases its `WAIT` and takes its `JMP` alone."""
    programs = fill([wait_(1, 2, 7), jmp_macflag(1, 7, addr=4), jmp(0, 2), jmp(0, 3),
                     wait_(1, 2, 6)])
    for s in range(N):
        mine = [int(k == s) for k in range(N)]
        stims = reset_stims(3) + [running(mac_flags=0x80)] * 4
        stims += [running(mac_flags=0x80, claim_ref=mine)] * 3 + [running(mac_flags=0x40)] * 2
        outs = await run_trace(dut, programs, stims)
        assert outs[6]["stall"] == [4] * N, s
        assert outs[7]["stall"][s] == 0 and outs[7]["stall"].count(4) == N - 1, s
        assert outs[8]["pc"][s] == 4, s
        assert outs[10]["pc"][s] == 5, s


@cocotb.test()
async def test_seq_irq_004_005_irq_set(dut):
    """`SEQ-IRQ-004`, `SEQ-IRQ-005`: `irq_set` sets each flag against a host clear and against
    an `irq clear k` applied at the same edge, releases a `WAIT` on it, and loses to reset."""
    programs = fill([irqop(1, 0, k) for k in range(8)] + [wait_(1, 1, 5), jmp(0, 0)])
    stims = reset_stims(3)
    stims += [running(irq_set=1 << k, irq_host_clr=0xFF) for k in range(8)]
    stims += [running()] * 3 + [running(irq_set=1 << 5)] + [running()] * 2
    stims += [running(irq_set=0xFF, clear=1)] + [running()] * 2
    outs = await run_trace(dut, programs, stims)
    for k in range(8):
        assert outs[3 + k]["pc"][0] == k + 1 and outs[3 + k]["irq_flags"][k] == 1, k
    assert outs[11]["stall"][0] == 4 and outs[15]["stall"][0] == 0
    assert outs[17]["irq_flags"] == [0] * 8
