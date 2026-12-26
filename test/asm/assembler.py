"""Assembler for the sequencer instruction set of spec/seq.md (SEQ-ENC-001 to SEQ-ENC-008).

spec/seq.md leaves mnemonics and directives open; these follow the listings of the workload
study. One instruction per line, `;` starts a comment, numbers are decimal, `0x` or `0b`.

    .program NAME               optional
    .side_set N [pindirs]       N in 0..5 becomes SIDE_WIDTH; `pindirs` sets SIDE_PINDIRS
    .define NAME VALUE          a name usable wherever a number is
    label:                      alone or in front of an instruction

    jmp [COND,] TARGET          COND: !x  x--  !y  x!=y  !osre  [!]pin I  [!]macflag I
    wait POL, pin|irq|macflag I
    in pins|x|y|null, N         N in 1..32
    out DST, N                  DST: pins pindirs x y null maccfg
    set DST, IMM                the same DST, IMM in 0..31
    push [iffull] [block|noblock]       blocks unless `noblock`
    pull [ifempty] [block|noblock]
    mov DST, [~|::]SRC          DST: pins pindirs x y isr osr; SRC: pins x y isr osr crc null
                                `~` inverts, `::` reverses the bits
    irq set I [wait]
    irq clear I
    nop                         `jmp` to the next word

Every instruction may end in `[DELAY]` and, under `.side_set N` with N > 0, must carry
`side VALUE`: SEQ-ENC-005 has no optional-side bit, so leaving it out would not leave the pins
alone. `jmp pin` and `jmp macflag` take neither (SEQ-ENC-006); `pin`/`macflag` branch on 1,
`!pin`/`!macflag` on 0. Don't-care bits are emitted as 0 (SEQ-ENC-008). Anything that does not
fit its field is an `AsmError`, never truncated.
"""

import re
from dataclasses import asdict, dataclass, fields

N_SEQUENCERS = 4
PROGRAM_WORDS = 32

# SEQ-ENC-002: instr[15:13].
JMP, WAIT, IN, OUT, FIFO, MOV, IRQ, SET = range(8)

# Operand fields. A value missing from these tables is reserved (SEQ-ENC-007).
JMP_CONDS = {"!x": 1, "x--": 2, "!y": 3, "x!=y": 4, "!osre": 5}  # SEQ-JMP-002; 0 = always.
JMP_INDEXED = {"pin": 6, "macflag": 7}  # SEQ-JMP-004, SEQ-JMP-005.
WAIT_SOURCES = {"pin": (0, 15), "irq": (1, 7), "macflag": (2, 7)}  # (src, highest index)
IN_SOURCES = {"pins": 0, "x": 1, "y": 2, "null": 3}
DESTINATIONS = {"pins": 0, "pindirs": 1, "x": 2, "y": 3, "null": 4, "maccfg": 5}  # OUT, SET
MOV_DESTINATIONS = {"pins": 0, "pindirs": 1, "x": 2, "y": 3, "isr": 4, "osr": 5}
MOV_SOURCES = {"pins": 0, "x": 1, "y": 2, "isr": 3, "osr": 4, "crc": 5, "null": 6}
MOV_OPS = {"~": 1, "::": 2}

_NAME = r"[A-Za-z_]\w*"


class AsmError(ValueError):
    pass


def _check_range(what: str, value, low: int, high: int) -> int:
    if not isinstance(value, int) or not low <= value <= high:
        raise AsmError(f"{what} {value!r} is outside {low}..{high}")
    return value


@dataclass(frozen=True)
class Config:
    """The per-sequencer configuration registers of spec/seq.md. Thresholds are given as
    1..32; every other field is the register's value. Defaults are the reset state."""

    OUT_BASE: int = 0
    OUT_WIDTH: int = 0
    SET_BASE: int = 0
    SET_WIDTH: int = 0
    IN_BASE: int = 0
    IN_WIDTH: int = 0
    SIDE_BASE: int = 0
    SIDE_WIDTH: int = 0
    SIDE_PINDIRS: int = 0
    OSR_DIR: int = 0
    ISR_DIR: int = 0
    PULL_THRESH: int = 32
    PUSH_THRESH: int = 32
    AUTOPULL: int = 0
    AUTOPUSH: int = 0

    def __post_init__(self):
        for f in fields(self):
            name = f.name
            if name.endswith("_THRESH"):
                low, high = 1, 32
            elif name == "SIDE_WIDTH":
                low, high = 0, 5  # 6 and 7 are reserved (SEQ-ENC-007).
            elif name.endswith(("_BASE", "_WIDTH")):
                low, high = 0, 15
            else:
                low, high = 0, 1
            _check_range(name, getattr(self, name), low, high)

    def registers(self) -> dict[str, int]:
        """Raw register values: a threshold of 32 is encoded as 0."""
        values = asdict(self)
        values["PULL_THRESH"] &= 31
        values["PUSH_THRESH"] &= 31
        return values

    def register_bytes(self) -> bytes:
        """PMAP_OUT, PMAP_SET, PMAP_IN, PMAP_SIDE, OSHIFT, ISHIFT (HST-MAP-004)."""
        r = self.registers()
        return bytes([
            r["OUT_BASE"] | r["OUT_WIDTH"] << 4,
            r["SET_BASE"] | r["SET_WIDTH"] << 4,
            r["IN_BASE"] | r["IN_WIDTH"] << 4,
            r["SIDE_BASE"] | r["SIDE_WIDTH"] << 4 | r["SIDE_PINDIRS"] << 7,
            r["PULL_THRESH"] | r["OSR_DIR"] << 5 | r["AUTOPULL"] << 6,
            r["PUSH_THRESH"] | r["ISR_DIR"] << 5 | r["AUTOPUSH"] << 6,
        ])


@dataclass(frozen=True)
class Program:
    words: tuple[int, ...]
    config: Config
    labels: dict[str, int]
    name: str | None = None

    def load_bursts(self, s: int) -> list[tuple[int, bytes]]:
        """The two host write bursts that load sequencer `s`, each (start address, data bytes):
        its configuration block, then PMEM_PTR followed by the PMEM_DATA window, high byte
        first (HST-PGM-001, HST-PGM-002). Parking and resetting `s` is the caller's."""
        _check_range("sequencer", s, 0, N_SEQUENCERS - 1)
        program = b"".join(word.to_bytes(2, "big") for word in self.words)
        return [
            (0x20 + 8 * s, self.config.register_bytes()),
            (0x70, bytes([s << 5]) + program),
        ]


class _Line:
    """One instruction's text, encoded against the program's labels, names and side-set."""

    def __init__(self, text, address, labels, defines, side_width):
        self.text = text
        self.address = address
        self.labels = labels
        self.defines = defines
        self.side_width = side_width

    def number(self, token: str, what: str, low: int, high: int) -> int:
        if token in self.defines:
            value = self.defines[token]
        else:
            try:
                value = int(token, 0)
            except ValueError:
                raise AsmError(f"{what}: {token!r} is not a number or a .define name") from None
        return _check_range(what, value, low, high)

    def encode(self) -> int:
        text, delay, side = self.text, None, None
        while True:
            if m := re.search(r"\[\s*([^\[\]]*?)\s*\]$", text):
                if delay is not None:
                    raise AsmError("two delays")
                delay = m[1]
            elif m := re.search(r"\s+side\s+(\S+)$", text):
                if side is not None:
                    raise AsmError("two side values")
                side = m[1]
            else:
                break
            text = text[:m.start()].rstrip()

        mnemonic, _, rest = text.partition(" ")
        handler = getattr(self, f"_op_{mnemonic}", None)
        if handler is None:
            raise AsmError(f"unknown mnemonic {mnemonic!r}")
        operands = [o.strip() for o in rest.split(",")] if rest.strip() else []
        opcode, operand, pin_field = handler(operands)

        if pin_field is not None:  # SEQ-ENC-006
            if delay is not None or side is not None:
                raise AsmError("jmp pin/macflag takes neither a delay nor a side value")
            field = pin_field
        else:
            field = self._delay_side(delay, side)
        return opcode << 13 | field << 8 | operand  # SEQ-ENC-001

    def _delay_side(self, delay, side) -> int:
        """SEQ-ENC-003: the side value takes the top SIDE_WIDTH bits of instr[12:8]."""
        width = self.side_width
        delay_bits = 5 - width
        d = 0 if delay is None else self.number(delay, "delay", 0, (1 << delay_bits) - 1)
        if width == 0:
            if side is not None:
                raise AsmError("side value without a .side_set of at least 1")
            return d
        if side is None:
            raise AsmError(f"missing `side`: .side_set {width} writes it on every instruction")
        return self.number(side, "side value", 0, (1 << width) - 1) << delay_bits | d

    @staticmethod
    def _expect(operands, count):
        if len(operands) != count:
            raise AsmError(f"expected {count} comma-separated operand(s), got {len(operands)}")
        return operands

    @staticmethod
    def _lookup(table, token, what):
        if token not in table:
            raise AsmError(f"{what} {token!r} is not one of {', '.join(table)}")
        return table[token]

    def _target(self, token):
        if token in self.labels:
            return self.labels[token]
        return self.number(token, "jmp target", 0, PROGRAM_WORDS - 1)

    def _op_jmp(self, operands):
        if len(operands) == 1:
            return JMP, self._target(operands[0]), None
        cond, target = self._expect(operands, 2)
        addr = self._target(target)
        words = cond.split()
        if len(words) == 2 and words[0].removeprefix("!") in JMP_INDEXED:
            code = JMP_INDEXED[words[0].removeprefix("!")]
            pol = 0 if words[0].startswith("!") else 1
            i = self.number(words[1], f"{words[0]} index", 0, 7)
            return JMP, code << 5 | addr, pol << 4 | i
        return JMP, self._lookup(JMP_CONDS, cond, "jmp condition") << 5 | addr, None

    def _op_nop(self, operands):
        self._expect(operands, 0)
        return JMP, (self.address + 1) % PROGRAM_WORDS, None

    def _op_wait(self, operands):
        pol, source = self._expect(operands, 2)
        words = source.split()
        if len(words) != 2:
            raise AsmError(f"wait source {source!r} is not `pin|irq|macflag INDEX`")
        src, highest = self._lookup(WAIT_SOURCES, words[0], "wait source")
        idx = self.number(words[1], f"wait {words[0]} index", 0, highest)
        return WAIT, self.number(pol, "wait polarity", 0, 1) << 7 | src << 5 | idx, None

    def _count(self, token):
        return self.number(token, "bit count", 1, 32) & 31  # 32 is encoded as 0.

    def _op_in(self, operands):
        source, n = self._expect(operands, 2)
        return IN, self._lookup(IN_SOURCES, source, "in source") << 5 | self._count(n), None

    def _op_out(self, operands):
        dst, n = self._expect(operands, 2)
        return OUT, self._lookup(DESTINATIONS, dst, "out destination") << 5 | self._count(n), None

    def _op_set(self, operands):
        dst, imm = self._expect(operands, 2)
        code = self._lookup(DESTINATIONS, dst, "set destination")
        return SET, code << 5 | self.number(imm, "set value", 0, 31), None

    def _fifo(self, operands, direction, if_flag):
        words = operands[0].split() if len(operands) == 1 else []
        if len(operands) > 1:
            raise AsmError("push/pull options are separated by spaces, not commas")
        ifx = int(words[:1] == [if_flag])
        words = words[ifx:]
        if words not in ([], ["block"], ["noblock"]):
            raise AsmError(f"expected [{if_flag}] [block|noblock], got {operands[0]!r}")
        block = int(words != ["noblock"])
        return FIFO, direction << 7 | ifx << 6 | block << 5, None

    def _op_push(self, operands):
        return self._fifo(operands, 0, "iffull")

    def _op_pull(self, operands):
        return self._fifo(operands, 1, "ifempty")

    def _op_mov(self, operands):
        dst, source = self._expect(operands, 2)
        op = 0
        for prefix, code in MOV_OPS.items():
            if source.startswith(prefix):
                op, source = code, source.removeprefix(prefix).strip()
                break
        d = self._lookup(MOV_DESTINATIONS, dst, "mov destination")
        return MOV, d << 5 | op << 3 | self._lookup(MOV_SOURCES, source, "mov source"), None

    def _op_irq(self, operands):
        words = operands[0].split() if len(operands) == 1 else []
        if len(words) == 3 and words[0] == "set" and words[2] == "wait":
            clear, wait = 0, 1
        elif len(words) == 2 and words[0] in ("set", "clear"):
            clear, wait = int(words[0] == "clear"), 0
        else:
            raise AsmError("expected `irq set I [wait]` or `irq clear I`")
        i = self.number(words[1], "irq flag", 0, 7)
        return IRQ, clear << 7 | wait << 6 | i << 3, None


def assemble(source: str, **config: int) -> Program:
    """Assembles one program. Keyword arguments are `Config` fields other than SIDE_WIDTH and
    SIDE_PINDIRS, which only `.side_set` states, so that they cannot disagree with the words."""
    unknown = set(config) - {f.name for f in fields(Config)}
    if unknown:
        raise AsmError(f"unknown configuration field(s): {', '.join(sorted(unknown))}")
    if {"SIDE_WIDTH", "SIDE_PINDIRS"} & set(config):
        raise AsmError("state SIDE_WIDTH and SIDE_PINDIRS with .side_set")

    name, side_set = None, None
    defines: dict[str, int] = {}
    labels: dict[str, int] = {}
    label_lines: dict[str, int] = {}
    lines: list[tuple[int, str]] = []  # (source line number, instruction text)
    number = 0
    try:
        for number, raw in enumerate(source.splitlines(), 1):
            text = " ".join(raw.split(";", 1)[0].split())
            while m := re.match(rf"({_NAME})\s*:(?!:)\s*", text):
                if m[1] in labels or m[1] in defines:
                    raise AsmError(f"{m[1]!r} is defined twice")
                labels[m[1]], label_lines[m[1]] = len(lines), number
                text = text[m.end():]
            if not text:
                continue
            if not text.startswith("."):
                if len(lines) == PROGRAM_WORDS:
                    raise AsmError(f"more than {PROGRAM_WORDS} instructions")
                lines.append((number, text))
                continue
            directive, *args = text.split()
            if directive == ".program" and len(args) == 1 and name is None:
                name = args[0]
            elif (directive == ".side_set" and side_set is None and not lines
                    and (len(args) == 1 or args[1:] == ["pindirs"])):
                width = _Line(text, 0, {}, defines, 0).number(args[0], ".side_set", 0, 5)
                side_set = (width, int(len(args) == 2))
            elif directive == ".define" and len(args) == 2 and re.fullmatch(_NAME, args[0]):
                if args[0] in defines or args[0] in labels:
                    raise AsmError(f"{args[0]!r} is defined twice")
                try:
                    defines[args[0]] = int(args[1], 0)
                except ValueError:
                    raise AsmError(f".define value {args[1]!r} is not a number") from None
            else:
                raise AsmError(f"bad, repeated or misplaced directive: {text!r}")

        for label, address in labels.items():
            if address >= len(lines):
                number = label_lines[label]
                raise AsmError(f"label {label!r} has no instruction after it")

        width, pindirs = side_set or (0, 0)
        words = []
        for address, (number, text) in enumerate(lines):
            words.append(_Line(text, address, labels, defines, width).encode())
    except AsmError as error:
        raise AsmError(f"line {number}: {error}") from None

    return Program(
        words=tuple(words),
        config=Config(SIDE_WIDTH=width, SIDE_PINDIRS=pindirs, **config),
        labels=labels,
        name=name,
    )
