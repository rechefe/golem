"""The NEC programs against their far end, on the reference models of the sequencers
(SEQ-EXE-006) and of the MAC units' dividers (MAC-CLK-001).

The far end's tolerances are NEC's own, not a spec requirement's: carrier within 1 %, bursts within
3 %, leader and bit periods within 1 %.

A frame lasts 3 million clocks at 48 MHz, so most tests scale the dividers and the far end down
together; `test_the_dividers_give_the_nec_times` covers the unscaled register values.
"""

import pytest

from mac_model import Inputs, Mac

from . import nec
from .bench import Bench
from .nec import Far, Receiver, Transmitter, frame_word

TXS, RXS = 0, 1

# Scaled: a transmitter tick is 2 clocks, a receiver tick 8.
TX_SCALED, RX_SCALED = (2, 0), (8, 0)
SCALE_UNIT, SCALE_CARRIER = 171 * 2, 8 * 2      # what the transmitter's far end expects
RX_UNIT = 16 * 8                                # the far end's T


class NecBench(Bench):
    """`Bench` with each sequencer's `tick_en` from the MAC model and `nec.dividers`."""

    def __init__(self, far, programs=None, tx=TX_SCALED, rx=RX_SCALED):
        self.mac, self.ready = Mac(), False
        super().__init__(programs or {TXS: nec.TX, RXS: nec.RX}, far)
        for addr, data in nec.dividers(TXS, RXS, tx, rx):
            for k, byte in enumerate(data):
                self.mac.c.write(addr + k, byte)
        self.ready = True

    def _edge(self, clear=0):
        i = Inputs()
        i.clear, i.run = clear, [0] * 4 if clear else self.run
        ticks = [self.mac.tick_en(s) if self.ready else 0 for s in range(4)]
        out = self.block.step(
            clear, i.run, ticks, self.pads, [q[0] if q else 0 for q in self.tx],
            [int(not q) for q in self.tx], [0] * 4, mac_flags=0, mac_crc=0, irq_host_clr=0)
        self.mac.step(i)
        self.cycles += 1
        return out


def bench(*, unit=RX_UNIT, stretch=0, rx_unit=SCALE_UNIT, carrier=SCALE_CARRIER, **dividers):
    far = Far(Receiver(rx_unit, carrier), Transmitter(unit, stretch))
    return NecBench(far, **dividers)


def settle(b):
    b.run_until(lambda: not b.far.tx.busy, limit=2_000_000)
    b.cycle_for(500)


def test_frame_word():
    """The bytes of a frame, first byte first in time (LSB-first OSR, SEQ-REG-003)."""
    assert nec.unpack(frame_word(0x04, 0x08)) == (0x04, 0xFB, 0x08, 0xF7)


def test_the_dividers_give_the_nec_times():
    """MAC-CLK-001, MAC-MAP-001, SEQ-EXE-001, SEQ-EXE-003: with the real register values a
    carrier period is 1/38 kHz and the leader's pulses fill 16 T of 562.5 us."""
    b = bench(rx_unit=nec.UNIT, carrier=nec.CARRIER, tx=nec.TX_TDIV, rx=nec.RX_TDIV)
    b.tx[TXS].append(frame_word(0, 0))
    b.run_until(lambda: len(b.far.rx.pulses) == 101 and not b.far.rx.level)
    rises = [rise for rise, _ in b.far.rx.pulses]
    assert b.far.rx.bursts() == [[rises[0], 101]]
    assert abs((rises[-1] - rises[0]) / 100 / nec.CARRIER - 1) < 0.0005
    assert 342 == round(16 * nec.UNIT / nec.CARRIER)
    # The receiver's tick is T/16, to the divider's 1/256.
    ticks = []
    for _ in range(40_000):
        if b.mac.tick_en(RXS):
            ticks.append(b.cycles)
        b.step()
    assert abs((ticks[-1] - ticks[0]) / (len(ticks) - 1) * 16 / nec.UNIT - 1) < 0.0001


def test_transmitted_frames():
    """SEQ-OUT-001, SEQ-REG-007, SEQ-JMP-002, SEQ-JMP-003, SEQ-FIO-003, SEQ-MOV-001, SEQ-IN-001,
    SEQ-SET-001, SEQ-PIN-012: leader, 32 bits LSB first and a stop burst, the carrier in every
    burst, and the LED off until the host queues the next frame."""
    frames = [(0x00, 0x00), (0xFF, 0xFF), (0x04, 0x08), (0xA5, 0x3C)]
    b = bench()
    b.tx[TXS].extend(frame_word(a, c) for a, c in frames[:3])
    per_frame = 342 + 33 * 21
    b.run_until(lambda: len(b.far.rx.pulses) == 3 * per_frame, limit=500_000)
    b.cycle_for(5000)
    assert len(b.far.rx.pulses) == 3 * per_frame and b.far.rx.level == 0 and not b.tx[TXS]
    b.tx[TXS].append(frame_word(*frames[3]))
    b.run_until(lambda: len(b.far.rx.pulses) == 4 * per_frame, limit=500_000)
    b.cycle_for(5000)
    assert b.far.rx.frames() == [nec.unpack(frame_word(a, c)) for a, c in frames]


@pytest.mark.parametrize("unit, stretch", [
    (RX_UNIT, 0),
    (RX_UNIT * 0.85, 0), (RX_UNIT * 1.15, 0),       # a remote 15 % fast or slow
    (RX_UNIT, RX_UNIT // 5), (RX_UNIT, -RX_UNIT // 5),  # a demodulator's long or short bursts
])
def test_received_frames_and_repeat_codes(unit, stretch):
    """SEQ-WAI-001, SEQ-WAI-002, SEQ-JMP-002, SEQ-JMP-004, SEQ-IN-001, SEQ-OUT-001,
    SEQ-MOV-004, SEQ-FIO-002: frames in the RX FIFO as sent, a repeat code as the word 0."""
    b = bench(unit=unit, stretch=stretch)
    b.far.tx.frame(nec.unpack(frame_word(0x04, 0x08)))
    b.far.tx.repeat()
    b.far.tx.repeat()
    b.far.tx.frame(nec.unpack(frame_word(0xFF, 0xFF)))
    b.far.tx.frame(nec.unpack(frame_word(0x00, 0x00)), gap=2)
    b.far.tx.repeat()
    settle(b)
    assert b.rx[RXS] == [frame_word(0x04, 0x08), nec.REPEAT, nec.REPEAT,
                         frame_word(0xFF, 0xFF), frame_word(0, 0), nec.REPEAT]
    assert b.irq_flags == 0


def test_a_bad_inverted_command_is_dropped():
    """SEQ-JMP-002, SEQ-IRQ-002, SEQ-MOV-004: the fourth byte not the inverse of the third raises
    the IRQ flag and pushes nothing; the next frame is received, and a repeat code is still 0."""
    b = bench()
    for bit in (0, 7):
        b.far.tx.frame((0x04, 0xFB, 0x08, 0xF7 ^ 1 << bit))
        settle(b)
        assert b.rx[RXS] == [] and b.irq_flags == 1 << nec.BAD_IRQ
    b.far.tx.repeat()
    b.far.tx.frame(nec.unpack(frame_word(0x04, 0x08)))
    settle(b)
    assert b.rx[RXS] == [nec.REPEAT, frame_word(0x04, 0x08)]


def test_a_16_bit_address_is_passed_through():
    """SEQ-FIO-002: extended NEC's second byte is not the first's inverse."""
    b = bench()
    b.far.tx.frame((0x34, 0x12, 0x08, 0xF7))
    settle(b)
    assert [nec.unpack(w) for w in b.rx[RXS]] == [(0x34, 0x12, 0x08, 0xF7)]
    assert b.irq_flags == 0


def test_bursts_that_are_no_leader_are_ignored():
    """SEQ-JMP-004: bursts shorter than a leader, among them a stray bit train, push nothing."""
    b = bench()
    for units in (1, 2, 4, 6):
        b.far.tx.burst(units, 6)
    for _ in range(40):
        b.far.tx.burst(1, 3)
    settle(b)
    assert b.rx[RXS] == [] and b.irq_flags == 0
    b.far.tx.frame(nec.unpack(frame_word(0x10, 0x20)))
    settle(b)
    assert b.rx[RXS] == [frame_word(0x10, 0x20)]


def test_transmitting_and_receiving_at_once():
    """SEQ-EXE-006, SEQ-PIN-012, MAC-CLK-001: two sequencers, each on its own divider."""
    b = bench()
    sent, incoming = [(0x12, 0x34), (0x56, 0x78)], [(0x9A, 0xBC), (0xDE, 0xF0)]
    b.tx[TXS].extend(frame_word(a, c) for a, c in sent)
    for a, c in incoming:
        b.far.tx.frame(nec.unpack(frame_word(a, c)))
    b.far.tx.repeat()
    b.run_until(lambda: len(b.far.rx.pulses) == 2 * (342 + 33 * 21), limit=500_000)
    settle(b)
    assert b.far.rx.frames() == [nec.unpack(frame_word(a, c)) for a, c in sent]
    assert b.rx[RXS] == [frame_word(a, c) for a, c in incoming] + [nec.REPEAT]
    assert b.irq_flags == 0
