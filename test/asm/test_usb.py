"""asm/usb.py on the reference models of the sequencers (SEQ-EXE-006) and the MAC units.

The deadline is USB 2.0 section 7.1.18's: a response starts 2 to 7.5 bit times after the EOP it
answers. No spec requirement states it.
"""

import copy
import pickle

import pytest

from mac_model import Inputs, Mac

from . import usb
from .bench import Bench
from .usb import ACK, BIT, DATA0, DATA1, NAK, OUT, SETUP, Host

ADDR, ENDP = 0x15, 0x3
TOKEN = usb.token(OUT, ADDR, ENDP)
IRQ_DONE, IRQ_BAD, IRQ_LATE = 1 << 2, 1 << 3, 1 << usb.LATE_FLAG
DEPTH = 4  # words in one FIFO (FIF-MEM-001)
# (payload, whether its packet has stuffed bits)
PAYLOADS = [(b"", False), (b"\x01\x02\x03\x04\x05\x06\x07\x08", False),
            (b"\xff\xff\xff\xff", True), (b"\x00\x7e\xfc\x3f", True)]


class MacSeqBlock:
    """`SeqBlock.step` with the MAC model in the same cycle (SEQ-MAC-001)."""

    def __init__(self, block):
        self.block, self.mac = block, Mac()

    def configure(self):
        """After `clear`, which zeroes the registers (MAC-RST-001)."""
        for addr, data in usb.MAC_CONFIG:
            for k, byte in enumerate(data):
                self.mac.c.write(addr + k, byte)

    def step(self, clear, run, _tick, pads, tx_data, tx_empty, rx_full, **_):
        i = Inputs()
        i.clear, i.run = clear, run

        def seq(mac):
            return self.block.step(
                clear, run, [mac[f"tick_en_s{s}"] for s in range(4)], pads, tx_data, tx_empty,
                rx_full, mac["mac_flags"], mac["mac_crc"], 0,
                claim_ref=[mac[f"claim_ref_s{s}"] for s in range(4)],
                stf_we=[mac[f"stf_we_s{s}"] for s in range(4)],
                chn_out_pins=[mac[f"chn_out_pins_s{s}"] for s in range(4)],
                chn_in_bit=[mac.get(f"chn_in_bit_s{s}") for s in range(4)],
                trap=[mac[f"trap_s{s}"] for s in range(4)],
                trap_pc=[mac[f"trap_pc_s{s}"] for s in range(4)], irq_set=mac["irq_set"])

        # The chain's inputs do not depend on its outputs: a throwaway step reads them.
        real, self.block = self.block, pickle.loads(pickle.dumps(self.block))  # faster than deepcopy
        probe = seq(self.mac.outputs(i))
        self.block = real
        i.pin_in = probe["pin_in"]
        for name in ("chn_out", "chn_out_bit", "chn_in", "chn_in_pin", "maccfg_data", "maccfg_we"):
            setattr(i, name, probe[name])
        out = seq(self.mac.outputs(i))
        self.mac.step(i)
        return out


class UsbBench(Bench):
    def __init__(self, host, handshake=ACK):
        self.mac_block = None
        super().__init__(usb.PROGRAMS, host, divider=1)
        self.mac_block.configure()
        self.tx[0].append(usb.token_word(TOKEN))
        self.tx[1].append(usb.handshake_word(handshake))
        self.cycle_for(200)

    def step(self):
        full = len(self.rx[0]) >= DEPTH
        super().step()
        if full:
            del self.rx[0][DEPTH:]  # FIF-RXQ-001: a push to a full FIFO is discarded

    def _edge(self, clear=0):
        if self.mac_block is None:
            self.mac_block = MacSeqBlock(self.block)
        self.cycles += 1
        return self.mac_block.step(
            clear, [0] * 4 if clear else self.run, None, self.pads,
            [q[0] if q else 0 for q in self.tx], [int(not q) for q in self.tx],
            [int(len(q) >= DEPTH) for q in self.rx])

    def transaction(self, data, token=TOKEN):
        """Token and data packet, then long enough for any answer."""
        self.transaction_start(data, token)
        self.cycle_for(40 * BIT)

    def transaction_start(self, data, token=TOKEN):
        """Both packets, up to the end of the second one's EOP."""
        self.far.send(token)
        self.far.send(data)
        self.run_until(lambda: not self.far.busy)

    def received(self):
        words, self.rx[0] = self.rx[0], []
        return usb.unpack(words)


def check_deadline(turnaround):
    assert 2 * BIT <= turnaround <= 7.5 * BIT, f"answered {turnaround / BIT} bit times after EOP"


@pytest.mark.parametrize("payload,stuffed", PAYLOADS, ids=[p.hex() for p, _ in PAYLOADS])
def test_mac_crc_004_good_crc_is_acknowledged(payload, stuffed):
    """MAC-CRC-004, MAC-FLG-001, MAC-CLK-002, MAC-STF-004, MAC-COD-002: ACK in time."""
    host = Host()
    bench = UsbBench(host)
    data = usb.data_packet(DATA0, payload)
    assert (usb.stuffed_bits(data) > 0) == stuffed
    bench.transaction(data)
    assert [p for p, _ in host.replies] == [bytes([ACK])]
    check_deadline(host.replies[0][1])
    assert bench.received() == data
    assert bench.irq_flags & (IRQ_DONE | IRQ_BAD) == IRQ_DONE


@pytest.mark.parametrize("flip", [1, -2, -1], ids=["payload", "crc_low", "crc_high"])
def test_mac_flg_001_bad_crc_is_not_answered(flip):
    """MAC-FLG-001, MAC-CRC-004: no handshake, and the next good packet is acknowledged."""
    host = Host()
    bench = UsbBench(host)
    good = usb.data_packet(DATA0, b"\x12\x34\x56\x78")
    bad = bytearray(good)
    bad[flip] ^= 0x10
    bench.transaction(bytes(bad))
    assert host.replies == []
    assert bench.irq_flags & (IRQ_DONE | IRQ_BAD) == IRQ_BAD
    bench.rx[0] = []
    bench.transaction(good)
    assert [p for p, _ in host.replies] == [bytes([ACK])]
    assert bench.received() == good


@pytest.mark.parametrize("token", [
    usb.token(OUT, ADDR ^ 1, ENDP), usb.token(OUT, ADDR, ENDP ^ 1), usb.token(SETUP, ADDR, ENDP),
    TOKEN[:2] + bytes([TOKEN[2] ^ 0x80]),
], ids=["address", "endpoint", "pid", "crc5"])
def test_seq_jmp_002_other_token_is_not_answered(token):
    """SEQ-JMP-002, MAC-CLK-002, MAC-CLK-005: a token that is not the expected one, CRC5
    included, is skipped along with its data packet."""
    host = Host()
    bench = UsbBench(host)
    data = usb.data_packet(DATA0, b"\xa5")
    bench.transaction(data, token=token)
    assert host.replies == [] and bench.rx[0] == []
    bench.transaction(data)
    assert [p for p, _ in host.replies] == [bytes([ACK])]


def test_mac_clm_004_back_to_back_and_nak():
    """MAC-CLM-004, MAC-CFG-002: the units pass between receiver and transmitter every time, and
    the host of the chip changes the handshake to NAK."""
    host = Host()
    bench = UsbBench(host)
    for k, pid in enumerate((DATA0, DATA1, DATA0)):
        if k == 2:
            bench.tx[1].append(usb.handshake_word(NAK))
        data = usb.data_packet(pid, bytes([k, 0xF0 + k]))
        bench.transaction(data)
        assert bench.received() == data
    assert [p for p, _ in host.replies] == [bytes([ACK]), bytes([ACK]), bytes([NAK])]
    for _, turnaround in host.replies:
        check_deadline(turnaround)


@pytest.mark.parametrize("error", [0.985, 1.015])
def test_mac_clk_004_host_clock_tolerance(error):
    """MAC-CLK-004: resynchronisation holds the longest packet at low speed's +-1.5 %."""
    host = Host(bit_cycles=BIT * error)
    bench = UsbBench(host)
    data = usb.data_packet(DATA0, b"\xff\x00\x55\xaa\x0f\xf0\x33\xcc")
    bench.transaction(data)
    assert [p for p, _ in host.replies] == [bytes([ACK])]
    check_deadline(host.replies[0][1])
    assert bench.received() == data


def unread(bench, payload):
    """Leaves in RX FIFO 0 the words that make the last push of `payload`'s packet find it
    full, every autopush before it having fitted."""
    n = DEPTH - (8 * (len(payload) + 3) + 1) // usb.RX_BITS
    bench.rx[0] = [0] * n
    return n


@pytest.mark.parametrize("payload", [b"", b"\x11\x22", b"\x01\x02\x03\x04\x05\x06\x07\x08"],
                         ids=["1_word", "2_words", "3_words"])
def test_seq_fio_002_full_rx_fifo_is_not_acknowledged(payload):
    """SEQ-FIO-002, SEQ-MAC-006: the last word finds RX FIFO 0 full. No ACK, no word lost, and
    the next packet is acknowledged."""
    host = Host()
    bench = UsbBench(host)
    stale = unread(bench, payload)
    data = usb.data_packet(DATA0, payload)
    bench.transaction(data)
    assert host.replies == [], "a packet that is not stored was answered"
    assert bench.irq_flags & (IRQ_DONE | IRQ_BAD | IRQ_LATE) == IRQ_LATE
    assert len(bench.rx[0]) == DEPTH and bench.stalls[0] & 8  # SEQ-EXE-004: stall[3]
    del bench.rx[0][:stale]  # the host of the chip catches up
    bench.cycle_for(40 * BIT)
    assert host.replies == [], "answered after the deadline"
    assert bench.received() == data
    bench.transaction(data)
    assert [p for p, _ in host.replies] == [bytes([ACK])]
    check_deadline(host.replies[0][1])
    assert bench.received() == data
    assert bench.irq_flags & IRQ_DONE


def test_seq_mac_006_a_late_drain_is_not_acknowledged_late():
    """SEQ-MAC-006, MAC-TMR-001, MAC-TMR-006: whenever the host of the chip makes room, the
    answer is an ACK inside USB's window or none, and the next packet is acknowledged."""
    payload = b"\x11\x22"
    data = usb.data_packet(DATA0, payload)
    outcomes = []
    sent = UsbBench(Host())
    stale = unread(sent, payload)
    sent.transaction_start(data)
    for delay in range(0, 8 * BIT, 4):
        bench = copy.deepcopy(sent)  # every delay starts from the same state
        host = bench.far
        bench.cycle_for(delay)
        del bench.rx[0][:stale]
        bench.cycle_for(40 * BIT)
        for _, turnaround in host.replies:
            check_deadline(turnaround)
        outcomes.append([p for p, _ in host.replies])
        assert bench.received() == data
        bench.transaction(data)
        assert [p for p, _ in host.replies[len(outcomes[-1]):]] == [bytes([ACK])], delay
    acked = outcomes.count([bytes([ACK])])
    assert outcomes == [[bytes([ACK])]] * acked + [[]] * (len(outcomes) - acked)
    assert 0 < acked < len(outcomes)


@pytest.mark.parametrize("length", [1, 5])
def test_seq_reg_006_full_rx_fifo_at_the_last_autopush(length):
    """SEQ-REG-006: RX FIFO 0 is already full at an autopush near the end of the packet. No
    ACK, however late the host of the chip drains it. The packets end on J, the level the idle
    line gives a late sample."""
    data = next(d for k in range(256) for d in [usb.data_packet(DATA0, bytes([k] * length))]
                if usb.line_bits(d)[-4] == usb.J)
    host = Host()
    bench = UsbBench(host)
    bench.rx[0] = [0] * DEPTH
    bench.transaction_start(data)
    bench.cycle_for(30 * BIT)
    assert bench.stalls[0] & 8
    bench.rx[0] = []
    bench.cycle_for(40 * BIT)
    assert host.replies == []
    bench.rx[0] = []
    bench.transaction(data)
    assert [p for p, _ in host.replies] == [bytes([ACK])]
    assert bench.received() == data
