"""JTAG host (IEEE 1149.1): one program that clocks the TAP, and a TAP for the far end.

TCK is `uo_out[5]`, the side-set; TDI `uo_out[6]` and TMS `uo_out[7]`, the `OUT` group; TDO
`ui_in[3]`. A bit is 4 ticks low and 4 high. TMS and TDI change one tick after TCK falls, and TDO
is read 3 ticks after the rise, so the target has `7 * tick - 3` cycles from a fall to put it out.

`PROGRAM`  TX: two bits per TCK, TDI in the low one and TMS in the high one, the first clock in
           bits 1..0. RX: TDO, one bit per TCK, the first clock in bit 0; a word per 32 clocks.

The program knows nothing of the TAP: the host computes TMS. `reset`, `shift_ir` and `shift_dr`
each return a `Scan` that ends in Run-Test/Idle, padded with idle clocks there to whole words.
TCK stops while the program waits for a TX word or for room in the RX FIFO.

Loaded with `Program.load_bursts` (HST-PGM-002, PMM-LD-001); words pass through the sequencer's
FIFOs, in order (FIF-MEM-001, FIF-MEM-002), and an empty one makes `out` wait (SEQ-OUT-004).
"""

from dataclasses import dataclass

from .assembler import assemble

TCK_PIN, TDI_PIN, TMS_PIN = 11, 12, 13      # output pin indices
TDO_PIN = 8                                 # input pin index
CLOCKS_PER_WORD = 32                        # TCKs per RX word, and per two TX words

PROGRAM = assemble("""
.program jtag
.side_set 1                             ; TCK                               SEQ-ENC-003
next:
    out pins, 2         side 0  [2]     ; TDI, TMS                          SEQ-OUT-001
    nop                 side 1  [2]     ; the target takes them on this rise
    in pins, 1          side 1          ; TDO                               SEQ-IN-001
    jmp next            side 0          ; TCK falls: the target moves TDO
""", OUT_BASE=TDI_PIN, OUT_WIDTH=2, IN_BASE=TDO_PIN, IN_WIDTH=1, SIDE_BASE=TCK_PIN,
    AUTOPULL=1, AUTOPUSH=1)


@dataclass(frozen=True)
class Scan:
    """The TX words of one TAP operation, and where its TDO bits are among the RX bits."""

    words: tuple[int, ...]
    start: int = 0
    width: int = 0

    @property
    def replies(self):
        return len(self.words) // 2

    def tdo(self, rx):
        """The value shifted out, from the scan's `replies` RX words."""
        assert len(rx) == self.replies
        bits = sum(word << CLOCKS_PER_WORD * k for k, word in enumerate(rx))
        return bits >> self.start & ((1 << self.width) - 1)


def _scan(clocks, start=0, width=0):
    """`clocks` is (TMS, TDI) per TCK, ending in Run-Test/Idle."""
    clocks = clocks + [(0, 0)] * (-len(clocks) % CLOCKS_PER_WORD)
    pairs = [tms << 1 | tdi for tms, tdi in clocks]
    words = tuple(sum(pair << 2 * k for k, pair in enumerate(pairs[i:i + 16]))
                  for i in range(0, len(pairs), 16))
    return Scan(words, start, width)


def reset():
    """Test-Logic-Reset from any state (five TCKs with TMS high), then Run-Test/Idle."""
    return _scan([(1, 0)] * 5 + [(0, 0)])


def _shift(select, value, width):
    assert width >= 1 and 0 <= value < 1 << width
    head = [(tms, 0) for tms in select + [0, 0]]            # Capture, then Shift
    data = [(int(k == width - 1), value >> k & 1) for k in range(width)]    # the last bit leaves
    return _scan(head + data + [(1, 0), (0, 0)], len(head), width)          # Update, Idle


def shift_ir(value, width):
    """From Run-Test/Idle, loads the instruction register and reads what it captured."""
    return _shift([1, 1], value, width)


def shift_dr(value, width):
    """From Run-Test/Idle, writes the selected data register and reads what it captured."""
    return _shift([1], value, width)


# IEEE 1149.1 figure 6-1: state -> (next on TMS = 0, next on TMS = 1).
STATES = {
    "Test-Logic-Reset": ("Run-Test/Idle", "Test-Logic-Reset"),
    "Run-Test/Idle": ("Run-Test/Idle", "Select-DR-Scan"),
    "Select-DR-Scan": ("Capture-DR", "Select-IR-Scan"),
    "Capture-DR": ("Shift-DR", "Exit1-DR"),
    "Shift-DR": ("Shift-DR", "Exit1-DR"),
    "Exit1-DR": ("Pause-DR", "Update-DR"),
    "Pause-DR": ("Pause-DR", "Exit2-DR"),
    "Exit2-DR": ("Shift-DR", "Update-DR"),
    "Update-DR": ("Run-Test/Idle", "Select-DR-Scan"),
    "Select-IR-Scan": ("Capture-IR", "Test-Logic-Reset"),
    "Capture-IR": ("Shift-IR", "Exit1-IR"),
    "Shift-IR": ("Shift-IR", "Exit1-IR"),
    "Exit1-IR": ("Pause-IR", "Update-IR"),
    "Pause-IR": ("Pause-IR", "Exit2-IR"),
    "Exit2-IR": ("Shift-IR", "Update-IR"),
    "Update-IR": ("Run-Test/Idle", "Select-DR-Scan"),
}

IR_WIDTH = 4
IDCODE, USER, BYPASS = 0b1110, 0b0010, 0b1111
IR_CAPTURE = 0b0001  # the standard fixes the two low bits at 01


class TapTarget:
    """A TAP with a 4-bit IR, a 32-bit IDCODE register, a 32-bit read/write USER register and
    BYPASS, which any other instruction selects too.

    It takes TMS and TDI on each TCK rise and changes TDO `t_co` cycles after a fall. TDO reads 1
    (pull-up) outside the Shift states."""

    def __init__(self, idcode=0x4BA00477, *, t_co=1, state="Test-Logic-Reset"):
        assert t_co >= 1, "TOP-LAT-003"
        assert idcode & 1, "an IDCODE has bit 0 set"
        self.idcode = idcode
        self.t_co = t_co
        self.state = state
        self.ir = IDCODE
        self.user = 0
        self.shift, self.width = 0, 1
        self.states = [state]   # every state entered
        self.updates = []       # (instruction, value) at each Update-DR
        self.shortest = {}      # shortest TCK "low" and "high", in cycles
        self.longest = {}
        self.rises = 0
        self.now = 0
        self.tck, self.tms_tdi = 0, (0, 0)
        self.edge = None        # cycle of the last TCK edge
        self.tdo = 1
        self.due = None         # (cycle, level) of TDO's next change

    def cycle(self, driven):
        tck, tms_tdi = driven[TCK_PIN], (driven[TMS_PIN], driven[TDI_PIN])
        if self.due is not None and self.now >= self.due[0]:
            self.tdo, self.due = self.due[1], None
        if tck != self.tck:
            if self.edge is not None:
                name = "low" if tck else "high"
                width = self.now - self.edge
                self.shortest[name] = min(width, self.shortest.get(name, width))
                self.longest[name] = max(width, self.longest.get(name, width))
            self.edge = self.now
            if tck:
                assert tms_tdi == self.tms_tdi, f"cycle {self.now}: TMS or TDI changed as TCK rose"
                self._rise(*tms_tdi)
            else:
                self._fall()
        elif tck:
            assert tms_tdi == self.tms_tdi, f"cycle {self.now}: TMS or TDI changed while TCK high"
        self.tck, self.tms_tdi = tck, tms_tdi
        self.now += 1
        return {TDO_PIN: self.tdo}

    def _rise(self, tms, tdi):
        self.rises += 1
        if self.state == "Capture-IR":
            self.shift, self.width = IR_CAPTURE, IR_WIDTH
        elif self.state == "Capture-DR":
            self.shift, self.width = {IDCODE: (self.idcode, 32),
                                      USER: (self.user, 32)}.get(self.ir, (0, 1))
        elif self.state in ("Shift-IR", "Shift-DR"):
            self.shift = self.shift >> 1 | tdi << (self.width - 1)
        self.state = STATES[self.state][tms]
        self.states.append(self.state)
        if self.state == "Test-Logic-Reset":
            self.ir = IDCODE

    def _fall(self):
        if self.state == "Update-IR":
            self.ir = self.shift
        elif self.state == "Update-DR":
            self.updates.append((self.ir, self.shift))
            if self.ir == USER:
                self.user = self.shift
        level = self.shift & 1 if self.state in ("Shift-IR", "Shift-DR") else 1
        self.due = (self.now + self.t_co, level)
