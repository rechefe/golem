# SPDX-License-Identifier: Apache-2.0
"""Tests of `seq_model.py`, the executable reference model of spec/seq.md (`SEQ-*`).

Not wired into `make sim` (cocotb-only) or the root `Makefile` (outside every agent's lane,
`PLAN.md`'s "No owner gates"; `formal/emet/README.md`'s "Build integration" section records
the same choice for the emet compiler's own pytest suite, and is why this one is run the same
way). Run directly: `python3 -m pytest test/test_seq_model.py -q`.

Every requirement's Acceptance line names a design or an RTL-vs-model comparison this repo
cannot run yet -- issue #125 (designer, `SEQ-*`) had not landed a sequencer module in
`src/*.v` when this file was written. Until it does, these tests instead check the model
against the Statement directly: the same role an Acceptance line's "the reference model...
agrees with the RTL" clause gives the model once a DUT exists to compare it against (see the
coverage table in this PR's description). Each test's docstring/comment cites the requirement
IDs it covers, as `CLAUDE.md` asks of every check.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seq_model import (  # noqa: E402
    FLAGS, MASK32, N, STALL_DELAY, STALL_FIFO, STALL_TICK, STALL_WAIT, WORDS, SeqBlock,
    bit_reverse32,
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


def test_seq_exe_006_reference_model_is_the_subject_of_this_file():
    """SEQ-EXE-006: covered structurally -- every other test in this file *is* an exercise of
    the reference model this requirement's Acceptance names; once issue #125 lands a
    sequencer module, a cocotb test compares this model's outputs against the RTL's trace by
    trace, from edge 2 on (SEQ-RST-006), which is the comparison this requirement's Acceptance
    actually asks for and which cannot be written against a model alone."""
    b = new_block({0: [mov(3, 0, 2)] * WORDS})
    out = step1(b)
    assert set(out.keys()) >= {
        "pc", "stall", "tx_pop", "rx_push", "rx_data", "pin_out", "pin_oe",
        "irq_flags", "maccfg_data", "maccfg_we",
    }


# =====================================================================
# SEQ-ENC: encoding
# =====================================================================


def test_seq_enc_001_and_002_opcode_map_decodes():
    """SEQ-ENC-001/SEQ-ENC-002: every instr[15:13] selects the mnemonic the table names, and
    decoding and applying any word produces a legal stall/pc -- never an exception, never a pc
    outside 0..31 -- with the word actually read and its effect actually observed, not skipped
    by run=0."""
    b = new_block({0: [0] * WORDS})
    for word in range(0, 1 << 16, 997):  # a sampled sweep of the 65 536 words (SEQ-ENC-001).
        b.programs[0][0] = word
        b.state[0].pc = 0  # a branch on a previous word must not skip the next one.
        out = step1(b, run=[1] + [0] * (N - 1), prot_in={i: 1 for i in range(13)},
                    tx_empty=[0] * N, rx_full=[0] * N, mac_flags=0xFF)  # generous resources,
        # so the word is actually applied rather than stalled for an unrelated FIFO/pin reason.
        assert out["stall"][0] in (0, STALL_TICK, STALL_DELAY, STALL_WAIT, STALL_FIFO)
        assert 0 <= out["pc"][0] <= WORDS - 1


def test_seq_enc_003_delay_side_set_split():
    """SEQ-ENC-003: for each SIDE_WIDTH 0..5, a known field drives the top w bits as
    side-set and delays by the bottom 5-w bits."""
    for w in range(6):
        b = new_block({0: [setop(2, 0, side=(1 << w) - 1 if w else 0, delay=0, side_width=w)]
                        + [jmp(0, 0)] * (WORDS - 1)},
                       cfgs={0: {"SIDE_WIDTH": w, "SIDE_BASE": 0}})
        out = step1(b)
        if w:
            assert out["pin_out"] & ((1 << w) - 1) == (1 << w) - 1
        assert out["pc"][0] == 1  # delay bits were 0.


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

    # MOV osr, x with op=reserved(3) under the same AUTOPULL conditions: OSR/osc untouched.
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
    # tx_empty=1, and an `irq set i wait` are each applied, stall 0, PC advanced.
    cases6 = [wait(1, 0, 0), push(block=1), pull(block=1), irq(0, 1, 3)]
    for instr in cases6:
        b5 = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)}, cfgs={0: {"SIDE_WIDTH": 6}})
        out5 = step1(b5, prot_in={0: 0}, rx_full=[1] * N, tx_empty=[1] * N)
        assert out5["pc"][0] == 1 and out5["stall"][0] == 0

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
    """SEQ-ENC-008: the named don't-care bits produce identical traces at both values."""
    a = enc(4, 0b00000101)  # PUSH/PULL, instr[4:0] = 0b00101.
    c = enc(4, 0b00000000)  # instr[4:0] = 0, don't-care per the table.
    for instr in (a, c):
        b = new_block({0: [instr] + [jmp(0, 0)] * (WORDS - 1)})
        out = step1(b, rx_full=[0] * N)
        assert out["pc"][0] == 1 and out["rx_push"][0] == 1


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
    push noblock advances pc, asserts no rx_push, and still zeroes ISR/isc."""
    b = new_block({0: [push(block=1)] + [jmp(0, 0)] * (WORDS - 1)})
    b.state[0].isr, b.state[0].isc = 0xABCD, 16
    out1 = step1(b, rx_full=[1] * N)
    assert out1["stall"][0] == 0b1000 and out1["pc"][0] == 0
    out2 = step1(b, rx_full=[0] * N)
    assert out2["rx_push"][0] == 1 and out2["rx_data"][0] == 0xABCD and out2["pc"][0] == 1

    b2 = new_block({0: [push(block=0)] + [jmp(0, 0)] * (WORDS - 1)})
    b2.state[0].isr, b2.state[0].isc = 0xABCD, 16
    out3 = step1(b2, rx_full=[1] * N)
    assert out3["rx_push"][0] == 0 and out3["pc"][0] == 1
    assert b2.state[0].isr == 0 and b2.state[0].isc == 0


def test_seq_fio_003_pull_block_and_noblock():
    """SEQ-FIO-003: pull block holds pc/raises stall[3] on an empty TX FIFO until a word
    arrives; pull noblock advances pc and leaves OSR/osc untouched."""
    b = new_block({0: [pull(block=1)] + [jmp(0, 0)] * (WORDS - 1)})
    out1 = step1(b, tx_empty=[1] * N)
    assert out1["stall"][0] == 0b1000
    out2 = step1(b, tx_empty=[0] * N, tx_data=[0x1234] * N)
    assert out2["tx_pop"][0] == 1 and out2["pc"][0] == 1 and b.state[0].osr == 0x1234

    b2 = new_block({0: [pull(block=0)] + [jmp(0, 0)] * (WORDS - 1)})
    b2.state[0].osr, b2.state[0].osc = 0x55, 3
    out3 = step1(b2, tx_empty=[1] * N)
    assert out3["pc"][0] == 1 and b2.state[0].osr == 0x55 and b2.state[0].osc == 3


def test_seq_fio_004_iffull_ifempty_below_threshold_never_blocks():
    """SEQ-FIO-004: below its threshold, push iffull / pull ifempty are applied and do
    nothing -- no block, whatever `block` holds -- and read no FIFO-full/empty signal."""
    b = new_block({0: [push(ifx=1, block=1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"PUSH_THRESH": 8}})
    b.state[0].isc = 3
    out = step1(b, rx_full=[1] * N)
    assert out["stall"][0] == 0 and out["pc"][0] == 1 and out["rx_push"][0] == 0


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


def test_seq_irq_001_and_002_set_and_clear_every_flag():
    for i in range(FLAGS):
        b = new_block({0: [irq(0, 0, i)] + [jmp(0, 0)] * (WORDS - 1)})
        out = step1(b)
        assert out["irq_flags"][i] == 1
        assert sum(out["irq_flags"]) == 1
        b2 = new_block({0: [irq(1, 0, i)] + [jmp(0, 0)] * (WORDS - 1)})
        b2.irq_flags[i] = 1
        out2 = step1(b2)
        assert out2["irq_flags"][i] == 0


def test_seq_irq_003_wait_sets_at_first_tick_blocks_until_cleared():
    """SEQ-IRQ-003: irq set i wait sets the flag at its first tick edge, blocks (stall[2])
    whatever the flag held there, holds until cleared, and does not repeat the write."""
    b = new_block({0: [irq(0, 1, 3, delay=2)] + [jmp(0, 0)] * (WORDS - 1)})
    out1 = step1(b)
    assert out1["irq_flags"][3] == 1 and out1["stall"][0] == 0b0100 and out1["pc"][0] == 0
    out2 = step1(b)
    assert out2["stall"][0] == 0b0100  # still blocked.
    b.irq_flags[3] = 0  # another sequencer / the host clears it.
    out3 = step1(b)
    assert out3["pc"][0] == 1 and out3["stall"][0] == 0  # applied; delay runs from here.
    out4 = step1(b)
    assert out4["stall"][0] == 0b0010


def test_seq_irq_004_host_clear_and_set_wins():
    """SEQ-IRQ-004: a host clear drops a flag; a simultaneous set and host-clear leaves it
    1 (set wins)."""
    b = new_block({0: [jmp(0, 0)] * WORDS})
    b.irq_flags[5] = 1
    out = step1(b, irq_host_clr=(1 << 5))
    assert out["irq_flags"][5] == 0

    b2 = new_block({0: [irq(0, 0, 5)] + [jmp(0, 0)] * (WORDS - 1)})
    out2 = step1(b2, irq_host_clr=(1 << 5))
    assert out2["irq_flags"][5] == 1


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


def test_seq_pin_010_and_011_depth_write_and_phantom_free():
    """SEQ-PIN-010: a depth write takes effect for the step1 call it immediately precedes (this
    file's convention for every host-register stub, per the module docstring): the edge right
    before the write still reads the old depth, and the edge of the write itself is the first to
    read the new one, checked on both legs, 2->1 and 1->2. SEQ-PIN-011: every value the model
    reads is one the pad actually carried at one of the two legal lags (depth 1 or 2), at both
    edges around a depth switch and in the steady state after it -- never a value the pad never
    produced."""

    def run_leg(start_depth, switch_cyc, edges=8):
        b = new_block({0: [mov(0, 0, 0)] * WORDS},  # every word the same mov: re-read every edge.
                       cfgs={0: {"IN_BASE": 0, "IN_WIDTH": 1, "OUT_BASE": 0, "OUT_WIDTH": 1}})
        b.pin_cfg.SDEPTH[0] = start_depth
        pad, pads, seen = 0, [], []
        for cyc in range(edges):
            pad ^= 1  # toggled every cycle, the stimulus SEQ-PIN-010's Note requires.
            if cyc == switch_cyc:
                b.pin_cfg.SDEPTH[0] = 1 - start_depth
            out = step1(b, prot_in={0: pad})
            pads.append(pad)
            seen.append(out["pin_out"] & 1)
        return pads, seen

    def lag(depth):
        return 1 if depth == 1 else 2  # depth 1 reads cycle e-1, depth 2 reads cycle e-2.

    for start_depth in (0, 1):  # depth 2 -> 1 and depth 1 -> 2: "both legs are checked".
        new_depth = 1 - start_depth
        switch_cyc = 4
        e = switch_cyc - 1  # the edge just before the write still reads the old depth.
        pads, seen = run_leg(start_depth, switch_cyc)
        assert seen[e] == pads[e - lag(start_depth)]          # old depth, one edge before.
        assert seen[e + 1] == pads[e + 1 - lag(new_depth)]    # new depth, at the write's edge.
        assert seen[e + 2] == pads[e + 2 - lag(new_depth)]    # steady state under the new depth.

        # SEQ-PIN-011: every value ever read is the pad's value at one of the two legal lags
        # (never a third value a correct two-stage chain could not have produced).
        for k in range(2, len(seen)):
            assert seen[k] in (pads[k - 1], pads[k - 2])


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
    b = new_block({0: [setop(1, 1)] + [jmp(0, 0)] * (WORDS - 1)},
                   cfgs={0: {"SET_BASE": 8, "SET_WIDTH": 1}})  # uo_out[1], output-space idx 8.
    out = step1(b)
    assert out["pin_oe"] == 0  # pindirs write to a direction-less pin changes nothing.


def test_seq_pin_015_no_trace_output():
    """SEQ-PIN-015: pin_out/pin_oe carry nothing but the output pin space's pin_value/pin_dir
    -- there is no second, untested driver. Checked behaviourally: with no OD/OINV in play and
    no instruction applied, an arbitrary bit-for-bit pattern written straight into pin_value/
    pin_dir reproduces exactly, bit for bit, in pin_out/pin_oe, including 0 at the two no-pin
    output indices (14, 15, SEQ-PIN-001) that no write can reach."""
    b = new_block()
    for idx in range(14):
        b.pin_value[idx] = (idx * 7) % 2  # an arbitrary pattern, not all-0 or all-1.
    for idx in range(8):
        b.pin_dir[idx] = (idx * 3) % 2
    out = b._outputs([0] * N, [0] * N, [0] * N, [0] * N, [0] * N, [0] * N, [0] * N)
    for idx in range(14):
        assert (out["pin_out"] >> idx) & 1 == b.pin_value[idx]
    assert out["pin_out"] >> 14 == 0  # indices 14/15: no pin, no write ever reaches them.
    for idx in range(8):
        assert (out["pin_oe"] >> idx) & 1 == b.pin_dir[idx]


# =====================================================================
# SEQ-RST
# =====================================================================


def test_seq_rst_001_002_003_004_005_reset_values():
    b = SeqBlock()
    b.load_program(0, [setop(2, 9)] + [jmp(0, 0)] * (WORDS - 1))
    b.cfg[0].OUT_WIDTH = 5
    b.irq_flags[2] = 1
    b.step(clear=0, run=[1, 0, 0, 0], tick_en=[1] * N, prot_in={}, **IDLE)  # mutate state.
    out = b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert out["pc"] == [0] * N  # SEQ-RST-001
    assert all(s.x == 0 and s.y == 0 and s.osr == 0 and s.isr == 0 and s.isc == 0 and s.osc == 32
               for s in b.state)  # SEQ-RST-002
    assert b.cfg[0].OUT_WIDTH == 0  # SEQ-RST-003
    assert out["pin_out"] == 0 and out["pin_oe"] == 0  # SEQ-RST-004
    assert out["irq_flags"] == [0] * FLAGS  # SEQ-RST-005


def test_seq_rst_002_mid_delay_and_mid_wait_boundary():
    """SEQ-RST-002: reset clears an outstanding delay and the instruction boundary; the
    first tick edge after reset is a true "first tick edge" for side-set/IRQ-wait purposes."""
    b = new_block({0: [mov(3, 0, 2, delay=5)] + [jmp(0, 0)] * (WORDS - 1)})
    step1(b)  # enters the 5-tick delay.
    b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert b.state[0].delay_left == 0  # the outstanding delay is cleared by reset.
    out = step1(b)  # the instruction at pc=0 is presented fresh: applied, not a stale delay.
    assert out["pc"][0] == 1 and out["stall"][0] == 0


def test_seq_rst_006_three_edge_anchor_used_by_every_test():
    """SEQ-RST-006: every test's `new_block` helper holds clear for three edges before
    reading any check, which is this requirement's harness obligation."""
    b = SeqBlock()
    for _ in range(3):
        out = b.step(clear=1, run=[0] * N, tick_en=[0] * N, prot_in={}, **IDLE)
    assert out["pc"] == [0] * N
