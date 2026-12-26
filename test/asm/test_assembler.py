"""Tests of the assembler against spec/seq.md's encoding tables. Expected words are written out
by hand as opcode_delay-side_operand (SEQ-ENC-001); `decode` below is a second reading of the
tables that shares no constant with the assembler. seq_model.py is only a cross-check."""

import pytest

from seq_model import SeqBlock, SeqConfig

from .assembler import AsmError, Config, assemble


def one(line: str, header: str = "", **config) -> int:
    (word,) = assemble(f"{header}\n{line}", **config).words
    return word


def rejects(source: str, message: str):
    with pytest.raises(AsmError, match=message):
        assemble(source)


# SEQ-ENC-002's eight rows, every enumerated operand value once.
ENCODINGS = [
    ("jmp 0", 0b000_00000_000_00000),
    ("jmp 31", 0b000_00000_000_11111),
    ("jmp !x, 5", 0b000_00000_001_00101),
    ("jmp x--, 5", 0b000_00000_010_00101),
    ("jmp !y, 5", 0b000_00000_011_00101),
    ("jmp x!=y, 5", 0b000_00000_100_00101),
    ("jmp !osre, 5", 0b000_00000_101_00101),
    ("jmp pin 3, 5", 0b000_10011_110_00101),
    ("jmp !pin 3, 5", 0b000_00011_110_00101),
    ("jmp macflag 7, 9", 0b000_10111_111_01001),
    ("jmp !macflag 0, 9", 0b000_00000_111_01001),
    ("wait 0, pin 0", 0b001_00000_0_00_00000),
    ("wait 1, pin 15", 0b001_00000_1_00_01111),
    ("wait 1, irq 7", 0b001_00000_1_01_00111),
    ("wait 0, macflag 5", 0b001_00000_0_10_00101),
    ("in pins, 1", 0b010_00000_000_00001),
    ("in x, 8", 0b010_00000_001_01000),
    ("in y, 31", 0b010_00000_010_11111),
    ("in null, 32", 0b010_00000_011_00000),
    ("out pins, 1", 0b011_00000_000_00001),
    ("out pindirs, 2", 0b011_00000_001_00010),
    ("out x, 3", 0b011_00000_010_00011),
    ("out y, 4", 0b011_00000_011_00100),
    ("out null, 32", 0b011_00000_100_00000),
    ("out maccfg, 5", 0b011_00000_101_00101),
    ("push", 0b100_00000_0_0_1_00000),
    ("push block", 0b100_00000_0_0_1_00000),
    ("push noblock", 0b100_00000_0_0_0_00000),
    ("push iffull", 0b100_00000_0_1_1_00000),
    ("push iffull noblock", 0b100_00000_0_1_0_00000),
    ("pull", 0b100_00000_1_0_1_00000),
    ("pull noblock", 0b100_00000_1_0_0_00000),
    ("pull ifempty block", 0b100_00000_1_1_1_00000),
    ("pull ifempty noblock", 0b100_00000_1_1_0_00000),
    ("mov pins, pins", 0b101_00000_000_00_000),
    ("mov pindirs, x", 0b101_00000_001_00_001),
    ("mov x, y", 0b101_00000_010_00_010),
    ("mov y, isr", 0b101_00000_011_00_011),
    ("mov isr, osr", 0b101_00000_100_00_100),
    ("mov osr, crc", 0b101_00000_101_00_101),
    ("mov x, null", 0b101_00000_010_00_110),
    ("mov osr, ~osr", 0b101_00000_101_01_100),
    ("mov isr, ::isr", 0b101_00000_100_10_011),
    ("irq set 0", 0b110_00000_0_0_000_000),
    ("irq set 7 wait", 0b110_00000_0_1_111_000),
    ("irq clear 5", 0b110_00000_1_0_101_000),
    ("set pins, 0", 0b111_00000_000_00000),
    ("set pindirs, 0b11", 0b111_00000_001_00011),
    ("set x, 31", 0b111_00000_010_11111),
    ("set y, 0x10", 0b111_00000_011_10000),
    ("set null, 1", 0b111_00000_100_00001),
    ("set maccfg, 16", 0b111_00000_101_10000),
    ("nop", 0b000_00000_000_00001),
]


def test_seq_enc_001_field_positions():
    assert one("set x, 31 [31]") == 0b111_11111_010_11111 == 0xFF5F
    assert one("jmp 0") == 0


@pytest.mark.parametrize("line, word", ENCODINGS)
def test_seq_enc_002_encoding(line, word):
    assert one(line) == word


def decode(word: int, w: int) -> str | None:
    """Source for `word` under SIDE_WIDTH `w`, or None where the word is reserved
    (SEQ-ENC-007) or has a don't-care bit set (SEQ-ENC-008)."""
    opcode, field, arg = word >> 13, (word >> 8) & 31, word & 255
    top, low5 = arg >> 5, arg & 31
    if opcode == 0 and top >= 6:  # SEQ-ENC-006
        if field & 0b01000:
            return None
        neg = "" if field >> 4 else "!"
        return f"jmp {neg}{'pin' if top == 6 else 'macflag'} {field & 7}, {low5}"
    delay_bits = 5 - w
    side = f" side {field >> delay_bits}" if w else ""
    tail = f"{side} [{field % (1 << delay_bits)}]"
    dests = ["pins", "pindirs", "x", "y", "null", "maccfg", None, None]
    if opcode == 0:
        cond = ["", "!x, ", "x--, ", "!y, ", "x!=y, ", "!osre, "][top]
        return f"jmp {cond}{low5}{tail}"
    if opcode == 1:
        pol, src = arg >> 7, (arg >> 5) & 3
        if src == 3 or low5 >= (16 if src == 0 else 8):
            return None
        return f"wait {pol}, {['pin', 'irq', 'macflag'][src]} {low5}{tail}"
    if opcode == 2:
        return f"in {['pins', 'x', 'y', 'null'][top]}, {low5 or 32}{tail}" if top < 4 else None
    if opcode == 3:
        return f"out {dests[top]}, {low5 or 32}{tail}" if dests[top] else None
    if opcode == 4:
        if low5:
            return None
        direction, ifx, block = arg >> 7, (arg >> 6) & 1, (arg >> 5) & 1
        flag = (" ifempty" if direction else " iffull") if ifx else ""
        mode = " block" if block else " noblock"
        return f"{'pull' if direction else 'push'}{flag}{mode}{tail}"
    if opcode == 5:
        op, src = (arg >> 3) & 3, arg & 7
        if top >= 6 or op == 3 or src == 7:
            return None
        dst = ["pins", "pindirs", "x", "y", "isr", "osr"][top]
        source = ["pins", "x", "y", "isr", "osr", "crc", "null"][src]
        return f"mov {dst}, {['', '~', '::'][op]}{source}{tail}"
    if opcode == 6:
        clear, wait, i = arg >> 7, (arg >> 6) & 1, (arg >> 3) & 7
        if arg & 7 or (clear and wait):  # SEQ-IRQ-003: a clear ignores `wait`.
            return None
        return f"irq {'clear' if clear else 'set'} {i}{' wait' if wait else ''}{tail}"
    return f"set {dests[top]}, {low5}{tail}" if dests[top] else None


@pytest.mark.parametrize("w", range(6))
def test_seq_enc_002_every_canonical_word_is_assemblable(w):
    """The whole instruction set: each non-reserved word with its don't-care bits at 0 has a
    source line that assembles back to it."""
    canonical = [(word, line) for word in range(1 << 16) if (line := decode(word, w))]
    # Rows of SEQ-ENC-002: JMP, JMP pin/macflag, WAIT, IN, OUT, PUSH/PULL, MOV, IRQ, SET.
    assert len(canonical) == (6 * 32 * 32 + 2 * 16 * 32 + 2 * 32 * 32 + 4 * 32 * 32
                              + 6 * 32 * 32 + 8 * 32 + 6 * 3 * 7 * 32 + 3 * 8 * 32
                              + 6 * 32 * 32)
    header = f".side_set {w}" if w else ""
    for start in range(0, len(canonical), 32):
        chunk = canonical[start:start + 32]
        words = assemble("\n".join([header] + [line for _, line in chunk])).words
        assert list(words) == [word for word, _ in chunk]


@pytest.mark.parametrize("w", range(6))
def test_seq_enc_003_delay_side_set_split(w):
    side_max, delay_max = (1 << w) - 1, (1 << (5 - w)) - 1
    header = f".side_set {w}" if w else ""
    side = f" side {side_max}" if w else ""
    assert (one(f"set x, 0{side} [{delay_max}]", header) >> 8) & 31 == 31
    if w:
        # The side value is the top w bits, the delay the rest.
        assert one("set x, 0 side 1", header) == 0b111_00000_010_00000 | 1 << (13 - w)
        rejects(f"{header}\nset x, 0 side {side_max + 1}", "side value")
        rejects(f"{header}\nset x, 0 side -1", "side value")
    rejects(f"{header}\nset x, 0{side} [{delay_max + 1}]", "delay")
    rejects(f"{header}\nset x, 0{side} [-1]", "delay")


def test_seq_enc_003_side_and_delay_order_and_names():
    header = ".side_set 1\n.define T 3"
    want = 0b111_10011_000_00000
    assert one("set pins, 0 side 1 [T]", header) == want
    assert one("set pins, 0 [T] side 1", header) == want
    assert assemble(header + "\nnop side 0").config.SIDE_WIDTH == 1


@pytest.mark.parametrize("line, word", [
    (line, word) for line, word in ENCODINGS if not line.startswith(("jmp pin", "jmp !pin",
                                   "jmp macflag", "jmp !macflag"))])
def test_seq_enc_004_every_instruction_carries_delay_and_side_set(line, word):
    assert one(f"{line} side 1 [5]", ".side_set 1") == word | 0b10101 << 8


def test_seq_enc_005_no_optional_side_bit():
    for line in ["jmp 0", "wait 1, pin 0", "in pins, 1", "out pins, 1", "push", "pull",
                 "mov x, y", "irq set 0", "set pins, 0", "nop"]:
        rejects(f".side_set 1\n{line}", "missing `side`")
    rejects("nop side 0", "without a .side_set")
    rejects(".side_set 0\nnop side 0", "without a .side_set")


def test_seq_enc_006_pin_and_macflag_index_and_polarity():
    for kind, cond in (("pin", 0b110), ("macflag", 0b111)):
        for i in range(8):
            for neg, pol in (("", 1), ("!", 0)):
                # Neither needs `side` under .side_set, having no field for it.
                word = one(f"jmp {neg}{kind} {i}, 17", ".side_set 2")
                assert word == pol << 12 | i << 8 | cond << 5 | 17
        rejects(f"jmp {kind} 8, 0", "index")


@pytest.mark.parametrize("line", [
    "jmp pin 3, 0 [3]", "jmp pin 3, 0 side 1", "jmp !pin 3, 0 [0]", "jmp pin 3, 0 [3] side 1",
    "jmp macflag 3, 0 [1]", "jmp !macflag 3, 0 side 0",
])
def test_seq_enc_006_rejects_delay_and_side(line):
    rejects(f".side_set 1\n{line}", "neither a delay nor a side")


@pytest.mark.parametrize("source, message", [
    ("wait 1, gpio 0", "wait source"),  # WAIT src 3
    ("in isr, 1", "in source"),  # IN src 4..7
    ("in osr, 1", "in source"),
    ("out isr, 1", "out destination"),  # OUT/SET dst 6, 7
    ("set osr, 1", "set destination"),
    ("mov null, x", "mov destination"),  # MOV dst 6, 7
    ("mov crc, x", "mov destination"),
    ("mov x, maccfg", "mov source"),  # MOV src 7
    ("mov x, -y", "mov source"),  # MOV op 3
    ("mov x, ~::y", "mov source"),
    (".side_set 6\nnop side 0", "side_set"),  # SIDE_WIDTH 6, 7
    (".side_set 7\nnop side 0", "side_set"),
])
def test_seq_enc_007_reserved_fields_cannot_be_written(source, message):
    rejects(source, message)


def test_seq_enc_008_dont_care_bits_are_zero():
    assert one("push") & 31 == 0 and one("pull ifempty noblock") & 31 == 0
    assert one("irq set 7 wait") & 7 == 0 and one("irq clear 7") & 7 == 0
    assert one("jmp pin 7, 31") & 1 << 11 == 0 and one("jmp macflag 7, 31") & 1 << 11 == 0
    rejects("wait 1, pin 16", "wait pin index")  # idx[4]
    rejects("wait 1, irq 8", "wait irq index")  # idx[4:3]
    rejects("wait 1, macflag 8", "wait macflag index")


@pytest.mark.parametrize("line, message", [
    ("jmp 32", "jmp target"), ("jmp -1", "jmp target"), ("jmp nowhere", "jmp target"),
    ("jmp x, 0", "jmp condition"), ("wait 2, pin 0", "polarity"), ("in pins, 0", "bit count"),
    ("in pins, 33", "bit count"), ("out pins, 0", "bit count"), ("out pins, 33", "bit count"),
    ("set x, 32", "set value"), ("set x, -1", "set value"), ("irq set 8", "irq flag"),
    ("irq clear 1 wait", "irq set I"), ("push ifempty", "expected"), ("pull iffull", "expected"),
    ("push block noblock", "expected"), ("push iffull, block", "spaces"), ("set x", "operand"),
    ("nop 1", "operand"), ("frob x", "unknown mnemonic"), ("set x, 1 [1] [1]", "two delays"),
    ("set x, RX", "not a number"),
])
def test_seq_enc_002_out_of_range_operands_are_rejected(line, message):
    rejects(f"\n{line}", f"line 2: .*{message}")


def test_seq_enc_002_labels_names_and_nop():
    program = assemble("""
        .program demo           ; a comment
        .define RX 2
        start:  set x, 7
        loop:
                wait 0, pin RX
                jmp x--, loop
                jmp pin RX, end
                nop [2]
        end:    jmp start
    """)
    assert program.name == "demo"
    assert program.labels == {"start": 0, "loop": 1, "end": 5}
    assert program.words == (0xE047, 0x2002, 0x0041, 0x12C5, 0x0205, 0x0000)


def test_seq_enc_002_nop_wraps_at_the_last_word():
    assert assemble("nop\n" * 32).words[31] == 0


@pytest.mark.parametrize("source, message", [
    ("nop\n" * 33, "more than 32"),
    ("a: nop\na: nop", "defined twice"),
    (".define a 1\na: nop", "defined twice"),
    ("nop\nend:", "line 2: label 'end' has no instruction"),
    ("nop\n.side_set 1", "directive"),
    (".side_set 1\n.side_set 1", "directive"),
    (".side_set 1 opt", "directive"),
    (".program a\n.program b", "directive"),
    (".define a b", "not a number"),
    (".wrap", "directive"),
])
def test_seq_enc_002_malformed_programs_are_rejected(source, message):
    rejects(source, message)


def test_hst_map_004_config_register_bytes():
    program = assemble(".side_set 2 pindirs\nnop side 0", OUT_BASE=1, OUT_WIDTH=2, SET_BASE=3,
                       SET_WIDTH=4, IN_BASE=5, IN_WIDTH=6, SIDE_BASE=7, OSR_DIR=1,
                       PULL_THRESH=8, AUTOPUSH=1)
    address, data = program.load_bursts(2)[0]
    assert address == 0x30
    assert data == bytes([0x21, 0x43, 0x65, 0x80 | 2 << 4 | 7, 0x20 | 8, 0x40 | 0])
    assert assemble("nop").config.register_bytes() == bytes(6)  # the reset state


def test_hst_pgm_002_program_burst():
    program = assemble("set x, 1\njmp 0")
    assert program.load_bursts(3)[1] == (0x70, bytes([0x60, 0xE0, 0x41, 0x00, 0x00]))


@pytest.mark.parametrize("config", [
    {"OUT_BASE": 16}, {"OUT_WIDTH": -1}, {"IN_WIDTH": 16}, {"SIDE_BASE": 16}, {"OSR_DIR": 2},
    {"AUTOPULL": 2}, {"PULL_THRESH": 0}, {"PUSH_THRESH": 33}, {"SIDE_WIDTH": 1},
    {"SIDE_PINDIRS": 1}, {"OUT_BAES": 1},
])
def test_hst_map_004_bad_configuration_is_rejected(config):
    with pytest.raises(AsmError):
        assemble("nop", **config)


def test_hst_map_004_sequencer_index_is_checked():
    for s in (-1, 4):
        with pytest.raises(AsmError):
            assemble("nop").load_bursts(s)


def test_seq_enc_002_seq_model_runs_an_assembled_program():
    """Cross-check: seq_model shifts 0xA5 out of output index 8, least significant bit first,
    with the side-set on index 9 high for each bit's first instruction."""
    program = assemble("""
        .side_set 1
                pull block      side 0
                set x, 7        side 0
        bit:    out pins, 1     side 1
                jmp x--, bit    side 0
        stop:   jmp stop        side 0
    """, OUT_BASE=8, OUT_WIDTH=1, SIDE_BASE=9)
    assert Config().registers() == vars(SeqConfig())
    block = SeqBlock()
    block.cfg[0] = SeqConfig(**program.config.registers())
    block.load_program(0, list(program.words) + [0] * (32 - len(program.words)))
    bits, clocks = [], []
    for _ in range(20):
        out = block.step(0, [1, 0, 0, 0], [1] * 4, {}, [0xA5] * 4, [0] * 4, [0] * 4, 0, 0, 0)
        if (out["pin_out"] >> 9) & 1:
            bits.append((out["pin_out"] >> 8) & 1)
        clocks.append((out["pin_out"] >> 9) & 1)
    assert bits == [1, 0, 1, 0, 0, 1, 0, 1]
    assert clocks == [0, 0] + [1, 0] * 8 + [0, 0]
