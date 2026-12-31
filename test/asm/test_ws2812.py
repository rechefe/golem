"""The WS2812 program against a chain of LEDs, on the reference model (test/seq_model.py), and
the chain model's own tolerances."""

import random

import pytest

from seq_model import STALL_FIFO

from . import ws2812
from .bench import Bench
from .ws2812 import DATA_PIN, Ws2812Chain, frame_words

COLOURS = [(0x12, 0x34, 0x56), (0xFF, 0x00, 0xAA), (0x00, 0xFF, 0x55), (0x80, 0x01, 0xC3),
           (0x00, 0x00, 0x00), (0xFF, 0xFF, 0xFF)]
BIT, T0H, T1H = 60, 19, 38  # cycles
LED = 24 * BIT


def bench(chain, divider=1):
    return Bench({0: ws2812.PROGRAM}, chain, divider=divider)


def assert_exact(chain):
    assert chain.errors == []
    assert set(chain.highs) == {(0, T0H), (1, T1H)}
    assert set(chain.periods) == {BIT}


def test_three_leds_take_their_colours():
    """SEQ-EXE-001, SEQ-EXE-003, SEQ-EXE-006, SEQ-REG-005, SEQ-OUT-001, SEQ-OUT-003,
    SEQ-OUT-004, SEQ-SET-001, SEQ-MOV-003, SEQ-JMP-003, SEQ-PIN-012, SEQ-PIN-014."""
    chain = Ws2812Chain(3)
    b = bench(chain)
    b.cycle_for(5000)
    assert b.stalls[0] & STALL_FIFO and chain.highs == [], "sent with nothing to send"
    b.tx[0].extend(frame_words(COLOURS[:3]))
    b.run_until(lambda: chain.frames)
    assert chain.frames == [COLOURS[:3]] and chain.passed_on == []
    assert len(chain.highs) == 3 * 24
    assert_exact(chain)


def test_frames_queued_together_are_separated_by_a_reset():
    """SEQ-EXE-003, SEQ-JMP-003, SEQ-REG-005: the second and third frames are in the FIFO before
    the first ends. A short frame leaves the far LED's colour; a long one is passed on."""
    chain = Ws2812Chain(3)
    b = bench(chain)
    for colours in (COLOURS[:3], COLOURS[3:5], COLOURS[1:6]):
        b.tx[0].extend(frame_words(colours))
    b.run_until(lambda: len(chain.frames) == 3)
    assert chain.frames == [COLOURS[:3], [*COLOURS[3:5], COLOURS[2]], COLOURS[1:4]]
    passed = [int(bit) for r, g, bl in COLOURS[4:6] for byte in (g, r, bl)
              for bit in f"{byte:08b}"]
    assert chain.passed_on == passed
    assert len(chain.resets) == 2
    assert min(chain.resets) * chain.cycle_ns >= ws2812.RESET_NS
    assert_exact(chain)


@pytest.mark.parametrize("seed", [1, 2])
def test_a_host_that_feeds_each_led_late_but_in_time(seed):
    """SEQ-REG-005, SEQ-OUT-004: a word that reaches the FIFO any time before the LED ahead of
    it ends leaves the waveform unchanged."""
    rng = random.Random(seed)
    colours = [tuple(rng.randrange(256) for _ in range(3)) for _ in range(12)]
    words = frame_words(colours)
    chain = Ws2812Chain(12)
    b = bench(chain)
    b.tx[0].extend(words[:2])
    for k, word in enumerate(words[2:], 1):
        b.run_until(lambda: len(chain.highs) >= 24 * (k - 1) + 1)
        b.cycle_for(rng.randrange(22 * BIT))
        b.tx[0].append(word)
    b.run_until(lambda: chain.frames)
    assert chain.frames == [colours]
    assert_exact(chain)


@pytest.mark.parametrize("late", [100, 4000])
def test_a_host_too_late_inside_a_frame_is_caught(late):
    """SEQ-OUT-004: the FIFO dry at a LED boundary rests the line low, which is out of
    tolerance when short and latches the chain early when past 50 us."""
    chain = Ws2812Chain(3)
    b = bench(chain)
    words = frame_words(COLOURS[:3])
    b.tx[0].extend(words[:2])
    b.run_until(lambda: len(chain.highs) == 24)
    b.cycle_for(late)
    b.tx[0].extend(words[2:])
    b.run_until(lambda: len(chain.highs) == 72)
    b.cycle_for(3000)
    if late == 100:
        assert chain.frames == [COLOURS[:3]]
        assert len(chain.errors) == 1 and "L of" in chain.errors[0], chain.errors
    else:
        first, second, third = COLOURS[:3]
        assert chain.frames == [[first, None, None], [second, third, None]]


def test_the_program_at_half_the_tick_rate_is_out_of_tolerance():
    chain = Ws2812Chain(3)
    b = bench(chain, divider=2)
    b.tx[0].extend(frame_words(COLOURS[:3]))
    b.run_until(lambda: chain.frames)
    assert any("H of" in e for e in chain.errors)


def drive(chain, *runs):
    """Drives (level, cycles) runs into `chain`."""
    for level, cycles in runs:
        for _ in range(cycles):
            chain.cycle({DATA_PIN: level})


def pulses(high, low, n=24):
    return [(1, high), (0, low)] * n


# At 48 MHz: T0H 12..26 cycles, T1H 32..45, T0L 34..48, T1L 15..28, reset 2400.
@pytest.mark.parametrize("bit, high, low", [
    (0, 12, 41), (0, 26, 41), (0, 19, 34), (0, 19, 48),
    (1, 32, 22), (1, 45, 22), (1, 38, 15), (1, 38, 28)])
def test_the_chain_accepts_the_tolerance_limits(bit, high, low):
    chain = Ws2812Chain(1)
    drive(chain, *pulses(high, low), (0, 2400))
    value = 0xFF * bit
    assert chain.errors == [] and chain.frames == [[(value, value, value)]]


@pytest.mark.parametrize("high, low, what", [
    (11, 41, "T0H"), (27, 41, "T0H"), (31, 22, "T1H"), (46, 22, "T1H"),
    (19, 33, "T0L"), (19, 49, "T0L"), (38, 14, "T1L"), (38, 29, "T1L")])
def test_the_chain_catches_timing_outside_tolerance(high, low, what):
    chain = Ws2812Chain(1)
    drive(chain, *pulses(high, low, 2))
    assert chain.errors and all(what in e for e in chain.errors), chain.errors


def test_the_chain_needs_a_whole_reset():
    """A low one cycle short of 50 us latches nothing; the next bit reports it."""
    chain = Ws2812Chain(1)
    drive(chain, *pulses(19, 41, 23), (1, 19), (0, 2399))
    assert chain.frames == []
    drive(chain, (1, 19))
    assert any("T0L" in e for e in chain.errors)
    drive(chain, (0, 2400))
    assert len(chain.frames) == 1


def test_the_chain_reports_a_frame_cut_inside_a_colour():
    chain = Ws2812Chain(3)
    drive(chain, *pulses(19, 41, 30), (0, 2400))
    assert any("6 bits of LED 1" in e for e in chain.errors)
    assert chain.colours() == [(0, 0, 0), None, None]
