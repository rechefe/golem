"""WS2812 (NeoPixel) data output, 800 kbit/s on one push-pull pin, and a chain of LEDs.

The pin is `uo_out[1]` (output pin index 8): output only, so it needs no direction and is low
from reset (SEQ-PIN-014, TOP-RST-007). One cycle per tick at 48 MHz: every bit is 60 cycles
(1.25 us), high for 19 (0, 396 ns) or 38 (1, 792 ns). After a frame the line stays low for at
least 64 us before the next one, which covers the 50 us reset (parts that need 280 us need a
longer gap than this program has).

Host words, all on TX FIFO 0: for each frame the number of data bits less one (24 per LED),
then one word per LED, `G << 24 | R << 16 | B << 8`, sent MSB first; `frame_words` builds them.
The host has to keep the FIFO fed: a LED lasts 30 us, and if the FIFO runs dry inside a frame
the line rests low, out of tolerance at once and latched early after 50 us.
"""

from .assembler import assemble

DATA_PIN = 8
CLOCK_HZ = 48_000_000  # TOP-CLK-002

# Autopull at 24 bits (SEQ-REG-005) costs no tick, so a LED boundary is as long as any bit.
PROGRAM = assemble("""
.program ws2812
frame:                          ; OSR is empty from reset                     SEQ-RST-002
    out x, 32                   ; data bits in the frame, less one            SEQ-OUT-004
bit:
    out y, 1                    ; MSB first                                   SEQ-OUT-001
    set pins, 1         [18]    ; high for 19 ticks in either bit             SEQ-EXE-003
    mov pins, y         [18]    ; a 1 stays high for 19 more                  SEQ-MOV-003
    set pins, 0         [19]
    jmp x--, bit                ;                                             SEQ-JMP-003
    set x, 31                   ; reset gap: 32 passes of 96 ticks
gap:
    nop                 [31]
    nop                 [31]
    jmp x--, gap        [31]
    jmp frame
""", OUT_BASE=DATA_PIN, OUT_WIDTH=1, SET_BASE=DATA_PIN, SET_WIDTH=1, OSR_DIR=1,
    AUTOPULL=1, PULL_THRESH=24)


def frame_words(colours):
    """The TX words of one frame; `colours` is one (r, g, b) per LED, nearest LED first."""
    assert colours, "a frame has at least one LED"
    return [24 * len(colours) - 1] + [g << 24 | r << 16 | b << 8 for r, g, b in colours]


# WS2812B datasheet, ns: (minimum, maximum), each nominal +-150 ns.
HIGH_NS = {0: (250, 550), 1: (650, 950)}    # T0H 400, T1H 800
LOW_NS = {0: (700, 1000), 1: (300, 600)}    # T0L 850, T1L 450
RESET_NS = 50_000


class Led:
    """Keeps the first 24 bits after a reset and passes the rest on."""

    def __init__(self):
        self.bits = []
        self.colour = None      # (r, g, b) latched by the last reset

    def take(self, bit):
        """The bit this LED passes on to the next one, or None if it kept it."""
        if len(self.bits) < 24:
            self.bits.append(bit)
            return None
        return bit

    def latch(self):
        if len(self.bits) == 24:
            g, r, b = (int("".join(map(str, self.bits[k:k + 8])), 2) for k in (0, 8, 16))
            self.colour = (r, g, b)
        self.bits = []


class Ws2812Chain:
    """`n` LEDs on the data pin, decoding each bit by its high time. Every timing outside the
    datasheet's tolerance is recorded in `errors`; an out-of-range high time is still decoded,
    as whichever bit it is nearer to."""

    def __init__(self, n=3, *, clock_hz=CLOCK_HZ):
        self.leds = [Led() for _ in range(n)]
        self.cycle_ns = 1e9 / clock_hz
        self.errors = []
        self.frames = []        # the chain's colours after each reset
        self.passed_on = []     # bits that left the last LED's DOUT, over all frames
        self.highs = []         # (bit, high cycles)
        self.periods = []       # rise to rise, cycles, inside a frame
        self.resets = []        # low cycles ahead of each frame's first bit, after the first
        self.level = 0
        self.run = 0            # cycles the line has held `level`
        self.bit = None         # the last bit of the open frame
        self.now = 0
        self.rose = None

    def colours(self):
        return [led.colour for led in self.leds]

    def cycle(self, driven):
        level = driven[DATA_PIN]
        assert level is not None, "the data pin is push-pull and always driven"
        if level != self.level:
            if level:
                self._rise()
            else:
                self._fall()
            self.level, self.run = level, 0
        self.run += 1
        self.now += 1
        if not level and self.bit is not None and self.run * self.cycle_ns >= RESET_NS:
            self._latch()
        return {}

    def _check(self, what, cycles, limits):
        ns = cycles * self.cycle_ns
        if not limits[0] <= ns <= limits[1]:
            self.errors.append(f"cycle {self.now}: {what} of {ns:.0f} ns, not in {limits}")

    def _rise(self):
        if self.bit is not None:
            self._check(f"T{self.bit}L", self.run, LOW_NS[self.bit])
            self.periods.append(self.now - self.rose)
        elif self.frames:
            self.resets.append(self.run)
        self.rose = self.now

    def _fall(self):
        ns = self.run * self.cycle_ns
        bit = int(ns > (HIGH_NS[0][1] + HIGH_NS[1][0]) / 2)
        self._check(f"T{bit}H", self.run, HIGH_NS[bit])
        self.highs.append((bit, self.run))
        self.bit = bit
        for led in self.leds:
            bit = led.take(bit)
            if bit is None:
                return
        self.passed_on.append(bit)

    def _latch(self):
        for k, led in enumerate(self.leds):
            if len(led.bits) % 24:
                self.errors.append(f"cycle {self.now}: reset after {len(led.bits)} bits of LED {k}")
            led.latch()
        self.frames.append(self.colours())
        self.bit = None
