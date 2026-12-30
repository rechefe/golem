"""The I2C master against a slave, on the reference model (test/seq_model.py)."""

import random

import pytest

from seq_model import STALL_FIFO, STALL_WAIT

from . import i2c
from .bench import Bench
from .i2c import tx_word

ADDRESS = 0x52
WRITE, READ = ADDRESS << 1, ADDRESS << 1 | 1


def bench(slave, divider):
    return Bench({0: i2c.MASTER}, slave, divider=divider, open_drain=i2c.OPEN_DRAIN)


def transfer(b, slave, words):
    """Queues `words`, runs until the bus has stopped, and returns the new RX words."""
    seen, stops = len(b.rx[0]), slave.events.count("P")
    b.tx[0].extend(words)
    b.run_until(lambda: slave.events.count("P") == stops + 1)
    b.cycle_for(40 * b.divider)
    return b.rx[0][seen:]


def write_words(data):
    return [tx_word(WRITE, start=True)] + [
        tx_word(byte, stop=k == len(data) - 1) for k, byte in enumerate(data)]


def read_words(count):
    """Writes a register number, then reads `count` bytes after a repeated START."""
    return [tx_word(WRITE, start=True), tx_word(0x10), tx_word(READ, start=True)] + [
        tx_word(ack=int(k == count - 1), stop=k == count - 1) for k in range(count)]


STRETCHES = {  # cycles the slave holds SCL after each fall, per cycle of tick
    "none": lambda rng, tick: lambda: 0,
    "short": lambda rng, tick: lambda: rng.randrange(12 * tick),
    "long": lambda rng, tick: lambda: rng.choice([0, 0, 0, 200 * tick]),
}


@pytest.mark.parametrize("divider", [1, 2, 12])
@pytest.mark.parametrize("stretch", STRETCHES)
def test_write_then_read(divider, stretch):
    """SEQ-ENC-003, SEQ-ENC-005, SEQ-FIO-002, SEQ-FIO-003, SEQ-IN-001, SEQ-JMP-002,
    SEQ-JMP-003, SEQ-MOV-004, SEQ-OUT-001, SEQ-OUT-003, SEQ-PIN-004, SEQ-SET-001, SEQ-WAI-001,
    SEQ-WAI-002."""
    rng = random.Random(divider)
    written = [0x00, 0xFF, 0xA5, rng.randrange(256)]
    read = [0x00, 0xFF, 0x5A, rng.randrange(256)]
    slave = i2c.I2cSlave(ADDRESS, read_data=read, stretch=STRETCHES[stretch](rng, divider))
    b = bench(slave, divider)

    rx = transfer(b, slave, write_words(written))
    assert slave.written == written
    assert rx == [byte << 1 for byte in [WRITE] + written]
    assert slave.events == ["S"] + [(byte, 0) for byte in [WRITE] + written] + ["P"]

    slave.events.clear()
    rx = transfer(b, slave, read_words(len(read)))
    acked = [(byte, 0) for byte in read[:-1]] + [(read[-1], 1)]
    assert slave.events == ["S", (WRITE, 0), (0x10, 0), "S", (READ, 0)] + acked + ["P"]
    assert rx[3:] == [byte << 1 | nak for byte, nak in acked]
    assert b.irq_flags == 0
    assert (slave.stretched > 0) == (stretch != "none")
    assert b.stalls[0] & STALL_WAIT  # `wait ... side 0` blocked, so it released SCL blocked


def test_fast_mode_timing_at_a_quarter_microsecond_tick():
    """SEQ-EXE-001, SEQ-EXE-003: with 12 cycles per tick the delays give the fast-mode minimums."""
    slave = i2c.I2cSlave(ADDRESS, read_data=[0x96, 0x69])
    b = bench(slave, 12)
    transfer(b, slave, write_words([0x0F, 0xF0]))
    transfer(b, slave, read_words(2))
    assert set(slave.minimum) == set(i2c.FAST_MODE_MIN)
    short = {k: v for k, v in slave.minimum.items() if v < i2c.FAST_MODE_MIN[k]}
    assert not short, f"cycles below the fast-mode minimum: {short}"


def test_the_slave_answers_a_cycle_after_the_edge():
    """TOP-LAT-003: the stretch is not on SCL in the cycle in which the slave sees SCL fall."""
    slave = i2c.I2cSlave(ADDRESS, stretch=lambda: 3)
    released, low = None, 0
    for sda, scl in [(released, released), (low, released)]:  # idle, START
        assert slave.cycle({i2c.SDA_PIN: sda, i2c.SCL_PIN: scl}) == {}
    fallen = {i2c.SDA_PIN: low, i2c.SCL_PIN: low}
    assert slave.cycle(fallen) == {}
    assert slave.cycle(fallen) == {i2c.SCL_PIN: 0}


def test_the_host_may_be_late_with_the_next_byte():
    """SEQ-FIO-003: SCL stays low while the master waits for the host."""
    slave = i2c.I2cSlave(ADDRESS)
    b = bench(slave, 2)
    for word in write_words([0x12, 0x34, 0x56])[:-1]:
        b.tx[0].append(word)
        b.cycle_for(1000)
        assert slave.scl == 0 and b.stalls[0] & STALL_FIFO
    transfer(b, slave, write_words([0x12, 0x34, 0x56])[-1:])
    assert slave.written == [0x12, 0x34, 0x56]


@pytest.mark.parametrize("address, accept, bytes_seen", [(0x33, None, 1), (ADDRESS, 1, 3)])
def test_a_nak_stops_the_transaction(address, accept, bytes_seen):
    """SEQ-JMP-004, SEQ-IRQ-002: nobody at the address, and a slave that refuses a byte. What
    the host had queued is dropped without touching the bus, and the next transaction works."""
    slave = i2c.I2cSlave(address, accept=accept)
    b = bench(slave, 2)
    words = write_words([0x11, 0x22, 0x33, 0x44])
    rx = transfer(b, slave, words)
    assert b.irq_flags == 1 << i2c.NAK_IRQ
    assert [word & 1 for word in rx] == [0] * (bytes_seen - 1) + [1]
    assert slave.events[-2][1] == 1 and slave.events[-1] == "P"
    assert not b.tx[0] and len(b.rx[0]) == bytes_seen

    slave.address, slave.accept = ADDRESS, None
    slave.written.clear()
    rx = transfer(b, slave, write_words([0x77]))
    assert slave.written == [0x77] and [word & 1 for word in rx] == [0, 0]
