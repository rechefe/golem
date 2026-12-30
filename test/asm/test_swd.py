"""The SWD programs against a target, on the reference model (test/seq_model.py)."""

import random

import pytest

from seq_model import STALL_FIFO

from . import swd
from .bench import Bench

READ_SEQ, WRITE_SEQ = 0, 1
DP, AP = 0, 1

# SWCLK rises of one transfer: request, turnaround, ACK, turnaround and idle, plus 33 of data.
SHORT = 8 + 1 + 3 + 1 + swd.IDLE_CLOCKS
FULL = SHORT + 33


def bench(target, divider=1):
    return Bench({READ_SEQ: swd.READ, WRITE_SEQ: swd.WRITE}, target, divider=divider)


def transfer(b, s, words, replies):
    """Queues `words` on sequencer `s` and returns its RX words, `replies(ack word)` of them."""
    seen = len(b.rx[s])
    b.tx[s].extend(words)
    b.run_until(lambda: len(b.rx[s]) > seen)
    count = replies(b.rx[s][seen])
    b.run_until(lambda: len(b.rx[s]) == seen + count)
    b.cycle_for(20 * b.divider)
    assert len(b.rx[s]) == seen + count and not b.tx[s]
    return b.rx[s][seen:]


def write(b, apndp, addr, data):
    return transfer(b, WRITE_SEQ, swd.write_words(apndp, addr, data), lambda ack: 1)[0]


def read(b, apndp, addr):
    return transfer(b, READ_SEQ, swd.read_words(apndp, addr),
                    lambda ack: 3 if swd.ack_of(ack) == swd.OK else 2)


def test_request_bytes():
    """The four DP reads of ADIv5, as the wire carries them."""
    assert [swd.request(DP, 1, addr) for addr in (0x0, 0x4, 0x8, 0xC)] == [0xA5, 0x8D, 0x95, 0xBD]


@pytest.mark.parametrize("divider, t_co", [(1, 1), (1, 5), (2, 13), (5, 1)])
def test_write_then_read(divider, t_co):
    """SEQ-ENC-003, SEQ-ENC-005, SEQ-EXE-001, SEQ-EXE-003, SEQ-FIO-002, SEQ-FIO-003, SEQ-IN-001,
    SEQ-IN-003, SEQ-JMP-002, SEQ-JMP-003, SEQ-MOV-002, SEQ-MOV-004, SEQ-OUT-001, SEQ-PIN-004,
    SEQ-PIN-012, SEQ-SET-001: request, turnarounds, ACK, data and parity, both directions, at
    clock-to-out up to the latest the sample point allows."""
    target = swd.SwdTarget(t_co=t_co)
    b = bench(target, divider)
    rng = random.Random(322)
    transfers = 0
    for apndp, addr, data in [(DP, 0x8, 0x00000000), (AP, 0x0, 0xFFFFFFFF), (AP, 0x4, 0x80000000),
                              (AP, 0xC, 0x00000001), (DP, 0x4, rng.getrandbits(32))]:
        assert swd.ack_of(write(b, apndp, addr, data)) == swd.OK
        assert target.regs[apndp, addr] == data
        assert swd.read_data(read(b, apndp, addr)) == data
        transfers += 2
    assert target.log[:2] == [(swd.request(DP, 0, 0x8), swd.OK), (swd.request(DP, 1, 0x8), swd.OK)]
    assert not target.write_errors
    assert target.rises == transfers * FULL
    assert target.idle == [swd.IDLE_CLOCKS] * transfers
    assert target.shortest == {"low": 4 * divider, "high": 4 * divider}


@pytest.mark.parametrize("reply, seen", [(swd.WAIT, swd.WAIT), (swd.FAULT, swd.FAULT),
                                         (None, swd.NO_ANSWER), (0b011, 0b011)])
def test_a_wrong_ack_is_detected_and_has_no_data_phase(reply, seen):
    """SEQ-JMP-002, SEQ-FIO-002, SEQ-MOV-004: WAIT, FAULT, silence and a malformed ACK, on a
    write and on a read. Nothing is left in either FIFO, and the next transfers work."""
    target = swd.SwdTarget(acks=[reply, reply])
    target.regs[DP, 0x4] = 0x12345678
    b = bench(target)

    ack = write(b, DP, 0x4, 0xDEADBEEF)
    assert swd.ack_of(ack) == seen
    with pytest.raises(swd.SwdError, match="ACK"):
        swd.check_ack(ack)
    assert target.rises == SHORT and target.regs[DP, 0x4] == 0x12345678

    rx = read(b, DP, 0x4)
    assert swd.ack_of(rx[0]) == seen and rx[1:] == [0]
    with pytest.raises(swd.SwdError, match="ACK"):
        swd.read_data(rx)
    assert target.rises == 2 * SHORT and target.idle == [swd.IDLE_CLOCKS] * 2

    assert swd.ack_of(write(b, DP, 0x4, 0xCAFEF00D)) == swd.OK
    assert swd.read_data(read(b, DP, 0x4)) == 0xCAFEF00D


@pytest.mark.parametrize("data", [0x00000000, 0x00000001, 0xA5A5A5A4])
def test_wrong_read_parity_is_detected(data):
    """SEQ-IN-001: the target's 33rd bit reaches the host, which rejects a wrong one."""
    target = swd.SwdTarget(bad_parity=True)
    target.regs[AP, 0xC] = data
    b = bench(target)
    rx = read(b, AP, 0xC)
    assert rx[1] == data
    with pytest.raises(swd.SwdError, match="parity"):
        swd.read_data(rx)
    target.bad_parity = False
    assert swd.read_data(read(b, AP, 0xC)) == data


def test_the_target_sees_the_parity_bits_the_host_gave():
    """SEQ-OUT-001: a wrong write parity reaches the target, which drops the data; a wrong
    request parity gets no answer."""
    target = swd.SwdTarget()
    b = bench(target)
    request, data, good = swd.write_words(AP, 0x4, 0x0000FFFF)
    assert swd.ack_of(transfer(b, WRITE_SEQ, [request, data, good ^ 1], lambda ack: 1)[0]) == swd.OK
    assert target.write_errors == [data] and (AP, 0x4) not in target.regs

    rx = transfer(b, READ_SEQ, [swd.request(DP, 1, 0x0) ^ 1 << 5], lambda ack: 2)
    assert swd.ack_of(rx[0]) == swd.NO_ANSWER and target.log[-1][1] is None


def test_the_host_may_be_late_with_each_word():
    """SEQ-FIO-003, SEQ-ENC-005: SWCLK stops low while a program waits for its next TX word."""
    target = swd.SwdTarget()
    b = bench(target, 2)
    words = swd.write_words(AP, 0x0, 0x89ABCDEF)
    for word, clocks in zip(words, [8 + 1 + 3, 8 + 1 + 3 + 1 + 32]):
        b.tx[WRITE_SEQ].append(word)
        b.cycle_for(2000)
        assert target.rises == clocks and target.swclk == 0
        assert b.stalls[WRITE_SEQ] & STALL_FIFO
    assert swd.ack_of(transfer(b, WRITE_SEQ, words[2:], lambda ack: 1)[0]) == swd.OK
    assert target.regs[AP, 0x0] == 0x89ABCDEF and target.rises == FULL
