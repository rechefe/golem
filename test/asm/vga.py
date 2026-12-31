"""VGA 640x480 test picture on four sequencers, and a monitor for the far end (issue #359).

A pixel is 2 clocks of the 48 MHz clock (TOP-CLK-002), 24 MHz instead of VGA's 25.175 MHz, so
the frame rate is 57.14 Hz. A line is 800 pixels (640 + 16 + 96 + 48), a frame 525 lines (480 +
10 + 2 + 33). Every clock is a tick, so the counts below are clock cycles (SEQ-EXE-001,
SEQ-EXE-003). Both syncs are negative.

Pins: HSYNC `uio[0]`, VSYNC `uio[1]`; `uio[2]` is the checkerboard band, which the chip reads
back itself; 2-bit colour on the six output-only pins, R = `uo_out[7:6]`, G = `uo_out[5:4]`,
B = `uo_out[2:1]`.

The picture is 64 bars of 10 pixels, one per colour, running 63..0 left to right in one band of
80 lines and 0..63 in the next.

`HSYNC`  sequencer 0: the line, and IRQ flag 0 three clocks before each HSYNC fall.
`VSYNC`  sequencer 1: counts lines on flag 0, drives VSYNC on the edge HSYNC falls, and raises
         flags 2 and 3 on each visible line (SEQ-IRQ-002, SEQ-WAI-002).
`PIXELS` sequencer 2: draws one line per flag 2, the bars forward or backward by `uio[2]`
         (SEQ-JMP-004).
`BANDS`  sequencer 3: toggles `uio[2]` every band of lines, counted on flag 3.

The counts that do not fit the 5-bit immediates (SEQ-SET-001) are one TX word per sequencer,
pushed once before RUN (`tx_words`, SEQ-FIO-003). They are the only thing a shorter frame
changes, so a short frame runs the same program words as the full one.

A real monitor is not in the loop: `Monitor` sees the pads only and measures them against the
numbers above.
"""

import struct
import zlib
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from .assembler import assemble

HSYNC_PIN, VSYNC_PIN, BAND_PIN = 0, 1, 2    # uio
COLOUR_BASE = 8                             # output pin indices 8..13
CLOCKS_PER_PIXEL = 2
BAR_PIXELS, BAND_LINES = 10, 80
OUTPUT = Path(__file__).parents[1] / "output"    # test/output, where the frames are saved

HSYNC = assemble("""
.program vga_hsync
    set pins, 1
    set pindirs, 1 [15]         ; the other three reach their first wait meanwhile
line:
    irq set 0 [2]               ; 3 clocks ahead, so VSYNC can move with HSYNC
    set pins, 0 [30]            ; HSYNC low for 192 clocks
    set x, 4
sync:
    jmp x--, sync [31]
    set pins, 1 [25]            ; and high for 1408
    set x, 31
first:
    jmp x--, first [31]
    set x, 10
rest:
    jmp x--, rest [31]
    jmp line
""", SET_BASE=HSYNC_PIN, SET_WIDTH=1)

VSYNC = assemble("""
.program vga_vsync
    set pins, 1
    set pindirs, 1
    pull block                  ; visible lines - 1
    mov y, osr
frame:
    mov x, y
visible:
    wait 1, irq 0
    irq clear 0
    irq set 2                   ; draw this line
    irq set 3                   ; count it
    jmp x--, visible
    set x, 9                    ; front porch, 10 lines
front:
    wait 1, irq 0
    irq clear 0
    jmp x--, front
    wait 1, irq 0
    irq clear 0
    set pins, 0                 ; VSYNC low for 2 lines
    wait 1, irq 0
    irq clear 0
    wait 1, irq 0
    irq clear 0
    set pins, 1                 ; back porch: this line and 32 more
    set x, 31
back:
    wait 1, irq 0
    irq clear 0
    jmp x--, back
    jmp frame
""", SET_BASE=VSYNC_PIN, SET_WIDTH=1)

PIXELS = assemble("""
.program vga_pixels
    pull block                  ; 63, the leftmost bar
    mov y, osr
line:
    wait 1, irq 2
    irq clear 2
    set x, 7
porch:
    jmp x--, porch [31]
    nop [25]
    mov x, y
    jmp pin 2, back             ; the first colour is 288 clocks after HSYNC falls
fore:
    mov pins, x [18]            ; 10 pixels
    jmp x--, fore
    mov pins, null              ; blank
    jmp line
back:
    mov pins, ~x [18]
    jmp x--, back
    mov pins, null
    jmp line
""", OUT_BASE=COLOUR_BASE, OUT_WIDTH=6)

BANDS = assemble("""
.program vga_bands
    set pins, 0
    set pindirs, 1
    pull block                  ; lines per band - 1
    mov y, osr
    mov x, y
even:
    wait 1, irq 3
    irq clear 3
    set pins, 0
    jmp x--, even
    mov x, y
odd:
    wait 1, irq 3
    irq clear 3
    set pins, 1
    jmp x--, odd
    mov x, y
    jmp even
""", SET_BASE=BAND_PIN, SET_WIDTH=1)

PROGRAMS = {0: HSYNC, 1: VSYNC, 2: PIXELS, 3: BANDS}


def tx_words(visible_lines=480, band_lines=BAND_LINES):
    """{sequencer: its one TX word}. `visible_lines` is whole pairs of bands."""
    assert visible_lines % (2 * band_lines) == 0
    return {1: visible_lines - 1, 2: 63, 3: band_lines - 1}


def pattern(x, y, band_lines=BAND_LINES):
    """The colour (R G B, 2 bits each) the picture has at pixel (x, y)."""
    bar = x // BAR_PIXELS
    return bar if (y // band_lines) % 2 else 63 - bar


@dataclass(frozen=True)
class Timing:
    """The numbers of issue #359, horizontal in pixels and vertical in lines."""

    h_visible: int = 640
    h_front: int = 16
    h_sync: int = 96
    h_back: int = 48
    v_visible: int = 480
    v_front: int = 10
    v_sync: int = 2
    v_back: int = 33

    @property
    def line(self):
        return (self.h_visible + self.h_front + self.h_sync + self.h_back) * CLOCKS_PER_PIXEL

    @property
    def lines(self):
        return self.v_visible + self.v_front + self.v_sync + self.v_back


# How far a measured period, pulse width or edge position may be from `Timing`, in clocks. The
# programs and the monitor share one clock, so the tolerance is none at all.
TOLERANCE = 0


class Monitor:
    """A VGA monitor on the pads. It is told the levels at every cycle at which they may have
    changed (`sample`) and judges the whole trace afterwards (`check`, `frame`). Colour off is
    all six pins low. A released sync pad reads 1, the pull-up's level."""

    def __init__(self, timing=Timing()):
        self.timing = timing
        self.now = 0
        self.changes = [(0, 1, 1, 0)]   # (cycle, hsync, vsync, colour)
        self.end = 0

    def cycle(self, driven):
        """The far-end interface of `bench.Bench` and `test_programs.Chip`."""
        hsync, vsync = (1 if driven[p] is None else driven[p] for p in (HSYNC_PIN, VSYNC_PIN))
        self.sample(self.now, hsync, vsync,
                    sum(driven[COLOUR_BASE + k] << k for k in range(6)))
        self.now += 1
        return {}

    def sample(self, cycle, hsync, vsync, colour):
        assert cycle >= self.end
        self.end = cycle + 1
        if (hsync, vsync, colour) != self.changes[-1][1:]:
            self.changes.append((cycle, hsync, vsync, colour))

    def edges(self, signal, level):
        """The cycles at which `signal` (1 = HSYNC, 2 = VSYNC) went to `level`."""
        return [now[0] for before, now in zip(self.changes, self.changes[1:])
                if before[signal] != now[signal] == level]

    def _pulses(self, signal, name, period, width):
        falls, rises = self.edges(signal, 0), self.edges(signal, 1)
        assert len(falls) >= 2, f"{name}: {len(falls)} pulses are too few to measure a period"
        for before, after in zip(falls, falls[1:]):
            assert abs(after - before - period) <= TOLERANCE, \
                f"{name} period {after - before} at cycle {before}, not {period}"
        for k, fall in enumerate(falls[:len(rises)]):
            assert abs(rises[k] - fall - width) <= TOLERANCE, \
                f"{name} pulse {rises[k] - fall} clocks at cycle {fall}, not {width}"
        assert len(falls) - len(rises) in (0, 1)
        return falls

    def check(self):
        """Periods and pulse widths of both syncs, VSYNC moving with HSYNC, colour off outside
        the visible window and changing only on a pixel boundary inside it. Returns the number
        of HSYNC and VSYNC pulses seen."""
        t = self.timing
        lines = self._pulses(1, "HSYNC", t.line, t.h_sync * CLOCKS_PER_PIXEL)
        frames = self._pulses(2, "VSYNC", t.lines * t.line, t.v_sync * t.line)
        for edge in frames + self.edges(2, 1):
            k = bisect_right(lines, edge + TOLERANCE) - 1
            assert k >= 0 and abs(edge - lines[k]) <= TOLERANCE, \
                f"VSYNC moved at cycle {edge}, not as HSYNC fell"

        first = (t.h_sync + t.h_back) * CLOCKS_PER_PIXEL
        last = first + t.h_visible * CLOCKS_PER_PIXEL
        # Line 0 of a frame is the first visible one, v_sync + v_back lines after VSYNC falls.
        top = frames[0] + (t.v_sync + t.v_back) * t.line
        ends = [change[0] for change in self.changes[1:]] + [self.end]
        before = 0
        for (start, _, _, colour), end in zip(self.changes, ends):
            changed, before = colour != before, colour
            if not (colour or changed):
                continue
            k = bisect_right(lines, start) - 1
            assert k >= 0, f"colour before the first HSYNC, cycle {start}"
            offset = start - lines[k]
            row = (lines[k] - top) // t.line % t.lines
            assert row < t.v_visible, f"colour in vertical blanking, cycle {start}, line {row}"
            assert not colour or (first - TOLERANCE <= offset
                                  and end - lines[k] <= last + TOLERANCE), \
                f"colour in horizontal blanking, cycles {offset}..{end - lines[k]} of line {row}"
            assert not changed or (offset - first) % CLOCKS_PER_PIXEL == 0, \
                f"colour changed inside a pixel, cycle {start}"
        return len(lines), len(frames)

    def frame(self, number=0):
        """Rows of colours of the `number`-th frame of which every visible line was seen."""
        t = self.timing
        lines, frames = self.edges(1, 0), self.edges(2, 0)
        top = frames[0] + (t.v_sync + t.v_back) * t.line
        tops = [y for y in range(top % (t.lines * t.line), self.end, t.lines * t.line)
                if y >= lines[0] and y + t.v_visible * t.line <= self.end]
        times = [change[0] for change in self.changes]
        first = (t.h_sync + t.h_back) * CLOCKS_PER_PIXEL

        def at(cycle):
            return self.changes[bisect_right(times, cycle) - 1][3]

        return [[at(tops[number] + row * t.line + first + CLOCKS_PER_PIXEL * x)
                 for x in range(t.h_visible)] for row in range(t.v_visible)]


def check_picture(monitor, band_lines, image):
    """After VSYNC has fallen twice: checks the signal, saves the first frame as `OUTPUT/image`
    and compares every pixel of both frames with `pattern`."""
    timing = monitor.timing
    lines, frames = monitor.check()
    assert frames == 2 and lines > timing.lines + timing.v_visible, (lines, frames)
    first, second = monitor.frame(0), monitor.frame(1)
    write_png(OUTPUT / image, first)
    wrong = [(x, y) for y, row in enumerate(first) for x, colour in enumerate(row)
             if colour != pattern(x, y, band_lines)]
    assert not wrong, f"{len(wrong)} wrong pixels, the first at {wrong[0]}"
    assert first == second, "the second frame differs from the first"


def run_cycles(timing):
    """Long enough from RUN for VSYNC to fall twice and both frames to be drawn."""
    return (timing.lines + timing.v_visible + timing.v_front + 3) * timing.line


def write_png(path, rows):
    """An 8-bit RGB PNG of rows of 6-bit colours."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = b"".join(
        b"\0" + bytes(85 * (colour >> shift & 3) for colour in row for shift in (4, 2, 0))
        for row in rows)
    header = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 2, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
