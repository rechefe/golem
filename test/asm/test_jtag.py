"""The JTAG program against a TAP, on the reference model (test/seq_model.py)."""

import random

import pytest

from seq_model import STALL_FIFO

from . import jtag
from .bench import Bench


def bench(target, divider=1):
    return Bench({0: jtag.PROGRAM}, target, divider=divider)


def run(b, scan):
    """Queues one scan and returns the TDO value of its data bits."""
    seen, rises = len(b.rx[0]), b.far.rises
    b.tx[0].extend(scan.words)
    b.run_until(lambda: len(b.rx[0]) == seen + scan.replies)
    b.cycle_for(20 * b.divider)
    assert not b.tx[0] and len(b.rx[0]) == seen + scan.replies
    assert b.far.rises - rises == jtag.CLOCKS_PER_WORD * scan.replies
    assert b.far.tck == 0 and b.far.state == "Run-Test/Idle"
    return scan.tdo(b.rx[0][seen:])


def test_the_words_of_a_scan():
    """The wire order of `PROGRAM`'s TX words: TDI in bit 0, TMS in bit 1, first clock lowest."""
    assert jtag.reset().words == (0b10_10_10_10_10, 0)
    scan = jtag.shift_ir(jtag.USER, jtag.IR_WIDTH)
    # TMS 1100, then the 4 data bits 0100 with TMS on the last, then Update and Idle.
    assert scan.words == (0x2 | 0x2 << 2 | 1 << 10 | 0x2 << 14 | 0x2 << 16, 0)
    assert (scan.start, scan.width, scan.replies) == (4, 4, 1)


@pytest.mark.parametrize("state", sorted(jtag.STATES))
def test_reset_reaches_idle_from_every_state(state):
    """SEQ-OUT-001, SEQ-PIN-004: whatever state the TAP was left in, `reset` goes through
    Test-Logic-Reset to Run-Test/Idle and IDCODE is selected again."""
    target = jtag.TapTarget(state=state)
    target.ir = jtag.BYPASS
    b = bench(target)
    run(b, jtag.reset())
    assert "Test-Logic-Reset" in target.states and target.ir == jtag.IDCODE
    assert run(b, jtag.shift_dr(0, 32)) == target.idcode


@pytest.mark.parametrize("divider, t_co", [(1, 1), (1, 4), (2, 11), (5, 1)])
def test_idcode_and_a_register_written_and_read_back(divider, t_co):
    """SEQ-ENC-003, SEQ-ENC-005, SEQ-EXE-001, SEQ-EXE-003, SEQ-IN-001, SEQ-IN-003, SEQ-OUT-001,
    SEQ-OUT-004, SEQ-REG-005, SEQ-REG-006, SEQ-PIN-003, SEQ-PIN-004, SEQ-PIN-012: IR and DR
    scans with TDO captured, at clock-to-out up to the latest the sample point allows."""
    target = jtag.TapTarget(t_co=t_co)
    b = bench(target, divider)
    run(b, jtag.reset())
    assert run(b, jtag.shift_dr(0, 32)) == 0x4BA00477      # IDCODE, selected by the reset

    assert run(b, jtag.shift_ir(jtag.USER, jtag.IR_WIDTH)) == jtag.IR_CAPTURE
    assert target.ir == jtag.USER
    old = 0
    rng = random.Random(323)
    for data in [0xFFFFFFFF, 0x00000000, 0x80000001, 0x5A5AA5A5, rng.getrandbits(32)]:
        assert run(b, jtag.shift_dr(data, 32)) == old
        assert target.user == data and target.updates[-1] == (jtag.USER, data)
        assert run(b, jtag.shift_dr(data, 32)) == data     # read back
        old = data

    assert run(b, jtag.shift_ir(jtag.IDCODE, jtag.IR_WIDTH)) == jtag.IR_CAPTURE
    assert run(b, jtag.shift_dr(0, 32)) == target.idcode
    assert target.user == old
    assert target.shortest == {"low": 4 * divider, "high": 4 * divider}


@pytest.mark.parametrize("width", [1, 2, 27, 28, 29, 200])
def test_bypass_delays_by_one_bit(width):
    """SEQ-REG-005, SEQ-REG-006: scans that end at, before and after a word boundary, and one
    of several words, lose and repeat no bit."""
    target = jtag.TapTarget()
    b = bench(target)
    run(b, jtag.reset())
    run(b, jtag.shift_ir(jtag.BYPASS, jtag.IR_WIDTH))
    data = random.Random(width).getrandbits(width) | 1 << (width - 1)
    scan = jtag.shift_dr(data, width)
    assert run(b, scan) == data << 1 & ((1 << width) - 1)  # BYPASS captures 0
    assert target.updates[-1] == (jtag.BYPASS, data >> (width - 1))


def test_the_host_may_be_late_with_each_word():
    """SEQ-OUT-004, SEQ-ENC-005: TCK stops low, mid-scan too, while the program waits for TX."""
    target = jtag.TapTarget()
    b = bench(target, 2)
    scan = jtag.shift_dr(0, 32)
    run(b, jtag.reset())
    rises = target.rises
    for k, word in enumerate(scan.words):
        b.tx[0].append(word)
        b.cycle_for(2000)
        assert target.rises - rises == 16 * (k + 1) and target.tck == 0
        assert b.stalls[0] & STALL_FIFO
    assert scan.tdo(b.rx[0][-scan.replies:]) == target.idcode
    assert target.longest["low"] > 1000
