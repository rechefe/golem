"""The 1-Wire master against a DS18B20-like slave, on the reference model (test/seq_model.py).

The tick is every 48th cycle, one us at 48 MHz, as `onewire.MAC_CONFIG` sets on the chip.
"""

import random

import pytest

from seq_model import STALL_FIFO

from . import onewire
from .bench import Bench
from .onewire import CYCLES_PER_US, ROM, Ds18b20, byte_of, byte_word

# The datasheet's extremes of what a slave may do: the earliest, shortest presence pulse, the
# latest, longest one, the earliest and latest write sample, the shortest and longest read 0.
SLAVES = [
    dict(t_pdh=15, t_pdl=60, t_sample=15, t_hold=15),
    dict(t_pdh=60, t_pdl=240, t_sample=60, t_hold=60),
    dict(),
]


def bench(slave):
    return Bench({0: onewire.MASTER}, slave, divider=CYCLES_PER_US,
                 open_drain=onewire.OPEN_DRAIN)


def run(b, words):
    """Queues `words` and returns their RX words, one each."""
    seen = len(b.rx[0])
    b.tx[0].extend(words)
    b.run_until(lambda: len(b.rx[0]) == seen + len(words), limit=1_000_000)
    b.cycle_for(100 * CYCLES_PER_US)
    assert len(b.rx[0]) == seen + len(words) and not b.tx[0]
    return b.rx[0][seen:]


def test_crc8():
    """The example of Maxim AN27, and a code followed by its CRC gives 0."""
    assert onewire.crc8(bytes([0x02, 0x1C, 0xB8, 0x01, 0, 0, 0])) == 0xA2
    assert onewire.crc8(ROM) == 0 and onewire.crc8(ROM[:7]) == ROM[7]


@pytest.mark.parametrize("timing", SLAVES)
def test_read_rom(timing):
    """SEQ-ENC-003, SEQ-ENC-005, SEQ-EXE-001, SEQ-EXE-003, SEQ-FIO-002, SEQ-FIO-003, SEQ-IN-001,
    SEQ-IN-003, SEQ-JMP-003, SEQ-MOV-004, SEQ-OUT-001, SEQ-OUT-003, SEQ-PIN-007, SEQ-SET-001:
    reset, presence, Read ROM and 64 bits back, at both ends of every slave time."""
    slave = Ds18b20(**timing)
    rx = run(bench(slave), onewire.read_rom_words())
    assert onewire.present(rx[0])
    assert onewire.rom_of(rx) == ROM
    assert slave.commands == [onewire.READ_ROM]
    assert (slave.resets, slave.slots) == (1, 9 * 8)

    slave.check_timing()
    assert slave.seen["reset low"] == (482, 482)
    assert slave.seen["write 1 low"] == (6, 6)
    assert slave.seen["write 0 low"] == (63, 63)
    assert slave.seen["slot"][0] == 68
    assert slave.seen["reset high"][0] >= 480


def test_another_rom_code():
    """SEQ-IN-001: every bit read is the slave's, not a property of the program."""
    body = bytes([0x00, 0xFF]) + random.Random(356).randbytes(5)
    rom = body + bytes([onewire.crc8(body)])
    assert onewire.rom_of(run(bench(Ds18b20(rom)), onewire.read_rom_words())) == rom


def test_an_absent_slave():
    """SEQ-PIN-007: nothing pulls the released line, so there is no presence pulse, the reads give
    ones and the program still answers every word."""
    slave = Ds18b20(present=False)
    b = bench(slave)
    rx = run(b, onewire.read_rom_words())
    assert not onewire.present(rx[0])
    assert [byte_of(word) for word in rx[1:]] == [onewire.READ_ROM] + [0xFF] * 8
    with pytest.raises(onewire.OneWireError, match="presence"):
        onewire.rom_of(rx)
    assert (slave.resets, slave.slots) == (1, 9 * 8)
    slave.check_timing()

    slave.present = True
    assert onewire.rom_of(run(b, onewire.read_rom_words())) == ROM


def test_a_bad_crc():
    rom = ROM[:7] + bytes([ROM[7] ^ 0x80])
    rx = run(bench(Ds18b20(rom)), onewire.read_rom_words())
    with pytest.raises(onewire.OneWireError, match="CRC"):
        onewire.rom_of(rx)


@pytest.mark.parametrize("t_sample", [15, 60])
@pytest.mark.parametrize("data", [0x5A, 0x81])
def test_write_slots(data, t_sample):
    """SEQ-OUT-001, SEQ-MOV-004: a slave that samples at either end of its window takes the byte
    the host gave, LSB first; only Read ROM is answered."""
    slave = Ds18b20(t_sample=t_sample)
    rx = run(bench(slave), [onewire.RESET, byte_word(data), byte_word()])
    assert slave.commands == [data]
    assert [byte_of(word) for word in rx[1:]] == [data, 0xFF]
    slave.check_timing()


def test_the_host_may_be_late_with_each_word():
    """SEQ-FIO-003: between words DQ is released and no slot starts."""
    slave = Ds18b20()
    b = bench(slave)
    rx = []
    for word in onewire.read_rom_words():
        rx += run(b, [word])
        resets, slots = slave.resets, slave.slots
        b.cycle_for(500 * CYCLES_PER_US)
        assert (slave.resets, slave.slots) == (resets, slots)
        assert not slave.low and slave.line == 1
        assert b.stalls[0] & STALL_FIFO
    assert onewire.rom_of(rx) == ROM
    slave.check_timing()
