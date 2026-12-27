"""The UART programs against a far end, on the reference model (test/seq_model.py)."""

import random

import pytest

from seq_model import STALL_FIFO

from . import uart
from .bench import Bench

# Cycles per tick: 1, 3, and 115200 baud from 48 MHz.
DIVIDERS = [1, 3, 52]
BYTES = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0xC3]


def bench(divider):
    far = uart.UartFar(uart.TICKS_PER_BIT * divider)
    return Bench({0: uart.TX, 1: uart.RX}, far, divider=divider), far


@pytest.mark.parametrize("divider", DIVIDERS)
def test_tx_sends_every_byte_in_exact_bit_times(divider):
    """SEQ-EXE-001, SEQ-EXE-003, SEQ-FIO-003, SEQ-JMP-003, SEQ-OUT-001, SEQ-PIN-012,
    SEQ-SET-001: the far end fails a bit that does not last exactly 8 ticks, and the host is
    late for some bytes."""
    b, far = bench(divider)
    b.cycle_for(50 * divider)
    assert b.stalls[0] & STALL_FIFO and far.received == []
    b.tx[0].extend(BYTES[:4])
    b.run_until(lambda: len(far.received) == 4)
    b.cycle_for(37 * divider)
    b.tx[0].extend(BYTES[4:])
    b.run_until(lambda: len(far.received) == len(BYTES))
    b.cycle_for(200 * divider)
    assert far.received == BYTES


@pytest.mark.parametrize("divider", DIVIDERS)
def test_rx_receives_back_to_back_and_spaced_frames(divider):
    """SEQ-FIO-002, SEQ-IN-001, SEQ-WAI-001, SEQ-WAI-002."""
    rng = random.Random(divider)
    b, far = bench(divider)
    data = BYTES + [rng.randrange(256) for _ in range(8)]
    gaps = [0] * len(BYTES) + [rng.randrange(1, 40 * divider) for _ in range(8)]
    for byte, gap in zip(data, gaps):
        far.send(byte, gap=gap)
    b.run_until(lambda: not far.line)
    b.cycle_for(100 * divider)
    assert b.rx[1] == [byte << 24 for byte in data]
    assert b.irq_flags == 0


@pytest.mark.parametrize("percent", [-2, 2])
def test_rx_tolerates_a_sender_two_percent_off(percent):
    b, far = bench(52)
    for byte in BYTES:
        far.send(byte, bit_cycles=416 * (100 + percent) // 100)
    b.run_until(lambda: not far.line)
    b.cycle_for(1000)
    assert b.rx[1] == [byte << 24 for byte in BYTES]


@pytest.mark.parametrize("divider", DIVIDERS)
def test_rx_flags_a_low_stop_bit_and_recovers(divider):
    """SEQ-IRQ-002, SEQ-JMP-004, SEQ-MOV-003: the dropped byte must not leak into the next."""
    b, far = bench(divider)
    far.send(0x5A, gap=20 * divider)
    b.run_until(lambda: not far.line)
    b.cycle_for(20 * divider)
    assert b.irq_flags == 0 and b.rx[1] == [0x5A << 24]
    far.send(0x33, stop=0)
    far.send(0xC6, gap=20 * divider)
    b.run_until(lambda: not far.line)
    b.cycle_for(100 * divider)
    assert b.irq_flags == 1 << uart.FRAMING_IRQ
    assert b.rx[1] == [0x5A << 24, 0xC6 << 24]


def test_full_duplex_on_two_sequencers():
    rng = random.Random(7)
    b, far = bench(3)
    out = [rng.randrange(256) for _ in range(12)]
    back = [rng.randrange(256) for _ in range(12)]
    b.tx[0].extend(out)
    for byte in back:
        far.send(byte, gap=rng.randrange(30))
    b.run_until(lambda: len(far.received) == 12 and not far.line)
    b.cycle_for(300)
    assert far.received == out
    assert b.rx[1] == [byte << 24 for byte in back]
