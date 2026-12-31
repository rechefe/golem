"""The VGA programs against the monitor, on the reference model (test/seq_model.py)."""

import pytest

from . import vga
from .bench import Bench


def run(visible_lines, band_lines):
    """Runs the four programs until VSYNC has fallen twice, and returns the monitor."""
    monitor = vga.Monitor(vga.Timing(v_visible=visible_lines))
    b = Bench(vga.PROGRAMS, monitor)
    for s, word in vga.tx_words(visible_lines, band_lines).items():
        b.tx[s].append(word)
    b.cycle_for(vga.run_cycles(monitor.timing))
    assert not any(b.tx) and b.irq_flags == 0
    return monitor


@pytest.mark.parametrize("visible_lines, band_lines, image", [
    (8, 2, "vga_short_frame_model.png"),
    (480, vga.BAND_LINES, "vga_frame_model.png"),
], ids=["8_lines", "640x480"])
def test_timing_blanking_and_picture(visible_lines, band_lines, image):
    """TOP-CLK-002, SEQ-EXE-001, SEQ-EXE-003, SEQ-WAI-002, SEQ-IRQ-002, SEQ-JMP-003,
    SEQ-JMP-004, SEQ-ENC-006, SEQ-FIO-003, SEQ-MOV-003, SEQ-MOV-004, SEQ-OUT-003, SEQ-PIN-012,
    SEQ-PIN-014: HSYNC and VSYNC to the cycle, colour off in blanking, and the frame rebuilt from
    the six colour pins equal to the picture, twice."""
    vga.check_picture(run(visible_lines, band_lines), band_lines, image)


def test_the_programs_fit():
    """PMM-MEM-001: each program is at most a sequencer's 32 words."""
    assert all(len(program.words) <= 32 for program in vga.PROGRAMS.values())


# A small raster for testing the monitor itself: an ideal signal passes, each fault fails.
TINY = vga.Timing(h_visible=4, h_front=2, h_sync=3, h_back=2,
                  v_visible=3, v_front=2, v_sync=2, v_back=2)
LEAD = 5                                        # idle cycles before the first line
FIRST = (TINY.h_sync + TINY.h_back) * vga.CLOCKS_PER_PIXEL
TOP = TINY.v_sync + TINY.v_back                 # the first visible line


def ideal():
    """[hsync, vsync, colour] per cycle: two frames and one more line."""
    trace = [[1, 1, 0] for _ in range(LEAD)]
    for n in range(2 * TINY.lines + 1):
        line = n % TINY.lines
        for c in range(TINY.line):
            x = (c - FIRST) // vga.CLOCKS_PER_PIXEL
            on = 0 <= line - TOP < TINY.v_visible and 0 <= x < TINY.h_visible
            trace.append([int(c >= TINY.h_sync * vga.CLOCKS_PER_PIXEL),
                          int(line >= TINY.v_sync), x + 1 if on else 0])
    return trace


def at(line, clock):
    return LEAD + line * TINY.line + clock


def judge(trace):
    monitor = vga.Monitor(TINY)
    for cycle, levels in enumerate(trace):
        monitor.sample(cycle, *levels)
    return monitor, monitor.check()


def test_the_monitor_passes_an_ideal_signal():
    monitor, seen = judge(ideal())
    assert seen == (2 * TINY.lines + 1, 3)
    assert monitor.frame(1) == [[1, 2, 3, 4]] * TINY.v_visible


def long_line(trace):
    trace.insert(at(3, TINY.line - 1), list(trace[at(3, TINY.line - 1)]))


def short_hsync(trace):
    trace[at(3, TINY.h_sync * vga.CLOCKS_PER_PIXEL - 1)][0] = 1


def long_frame(trace):
    line = at(TINY.lines - 1, 0)
    trace[line:line] = [list(levels) for levels in trace[line:line + TINY.line]]


def short_vsync(trace):
    for start in (0, TINY.lines):
        for cycle in range(at(start + 1, 0), at(start + 2, 0)):
            trace[cycle][1] = 1


def late_vsync(trace):
    for cycle, level in enumerate([levels[1] for levels in trace][:-1], start=1):
        trace[cycle][1] = level


def colour_at(line, clock, colour=63):
    def fault(trace):
        trace[at(line, clock)][2] = colour
    return fault


@pytest.mark.parametrize("fault, message", [
    (long_line, "HSYNC period"),
    (short_hsync, "HSYNC pulse"),
    (long_frame, "VSYNC period"),
    (short_vsync, "VSYNC pulse"),
    (late_vsync, "VSYNC moved"),
    (colour_at(TOP, FIRST - 1), "horizontal blanking"),
    (colour_at(TOP, FIRST + TINY.h_visible * vga.CLOCKS_PER_PIXEL), "horizontal blanking"),
    (colour_at(TOP - 1, FIRST), "vertical blanking"),
    (colour_at(TOP + TINY.v_visible, FIRST), "vertical blanking"),
    (colour_at(TOP, FIRST + 1), "inside a pixel"),
    (colour_at(TOP, FIRST + 1, 0), "inside a pixel"),
])
def test_the_monitor_fails_each_fault(fault, message):
    trace = ideal()
    fault(trace)
    with pytest.raises(AssertionError, match=message):
        judge(trace)
