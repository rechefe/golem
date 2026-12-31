"""The SPI master against a mode 0 slave, on the reference model (test/seq_model.py)."""

import random

import pytest

from seq_model import STALL_FIFO

from . import spi
from .bench import Bench


@pytest.mark.parametrize("divider, t_co", [(1, 1), (2, 1), (2, 3), (5, 4)])
def test_full_duplex_bytes(divider, t_co):
    """SEQ-ENC-003, SEQ-EXE-001, SEQ-EXE-003, SEQ-FIO-002, SEQ-FIO-003, SEQ-IN-001,
    SEQ-JMP-003, SEQ-OUT-001, SEQ-PIN-004, SEQ-PIN-012, SEQ-SET-001: the slave checks mode 0
    edges, 8 bits per CSn frame and an SCK period of exactly 6 ticks, and answers `t_co` cycles
    after each falling edge."""
    rng = random.Random(divider * 10 + t_co)
    sent = [0x00, 0xFF, 0xA5, 0x3C] + [rng.randrange(256) for _ in range(8)]
    answered = [0xFF, 0x00, 0x5A, 0xC3] + [rng.randrange(256) for _ in range(8)]
    slave = spi.SpiSlave(answered, t_co=t_co, bit_cycles=spi.TICKS_PER_BIT * divider)
    b = Bench({0: spi.MASTER}, slave, divider=divider)
    b.tx[0].extend(byte << 24 for byte in sent[:6])
    b.run_until(lambda: len(slave.received) == 6)
    b.cycle_for(40 * divider)
    assert b.stalls[0] & STALL_FIFO
    b.tx[0].extend(byte << 24 for byte in sent[6:])
    b.run_until(lambda: len(slave.received) == len(sent))
    b.cycle_for(20 * divider)
    assert slave.received == sent
    assert b.rx[0] == answered


def test_the_slave_answers_a_cycle_after_the_edge():
    """TOP-LAT-003: MISO holds through the cycle in which the slave sees CSn fall."""
    slave = spi.SpiSlave([0x80], t_co=1, bit_cycles=spi.TICKS_PER_BIT)
    idle = {spi.CSN_PIN: 1, spi.SCK_PIN: 0, spi.MOSI_PIN: 0}
    selected = {**idle, spi.CSN_PIN: 0}
    got = [slave.cycle(pins)[spi.MISO_PIN] for pins in (idle, selected, selected)]
    assert got == [0, 0, 1]
    with pytest.raises(AssertionError, match="TOP-LAT-003"):
        spi.SpiSlave([0x80], t_co=0, bit_cycles=spi.TICKS_PER_BIT)
