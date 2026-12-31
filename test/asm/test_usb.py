"""asm/usb.py on the reference models of the sequencers (SEQ-EXE-006) and the MAC units.

The deadline is USB 2.0 section 7.1.18's: a response starts 2 to 7.5 bit times after the EOP it
answers. No spec requirement states it.
"""

import copy

import pytest

from mac_model import Inputs, Mac

from . import usb
from .bench import Bench
from .usb import ACK, BIT, DATA0, DATA1, NAK, OUT, SETUP, Host

ADDR, ENDP = 0x15, 0x3
TOKEN = usb.token(OUT, ADDR, ENDP)
IRQ_DONE, IRQ_BAD = 1 << 2, 1 << 3
# The third payload is stuffed inside the data and across into the CRC16.
PAYLOADS = [b"", b"\x01\x02\x03\x04\x05\x06\x07\x08", b"\xff\xff\xff\xff", b"\x00\x7e\xfc\x3f"]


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
        real, self.block = self.block, copy.deepcopy(self.block)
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

    def _edge(self, clear=0):
        if self.mac_block is None:
            self.mac_block = MacSeqBlock(self.block)
        self.cycles += 1
        return self.mac_block.step(
            clear, [0] * 4 if clear else self.run, None, self.pads,
            [q[0] if q else 0 for q in self.tx], [int(not q) for q in self.tx], [0] * 4)

    def transaction(self, data, token=TOKEN):
        """Token and data packet, then long enough for any answer."""
        self.far.send(token)
        self.far.send(data)
        self.run_until(lambda: not self.far.busy)
        self.cycle_for(40 * BIT)

    def received(self):
        words, self.rx[0] = self.rx[0], []
        return usb.unpack(words)


def check_deadline(turnaround):
    assert 2 * BIT <= turnaround <= 7.5 * BIT, f"answered {turnaround / BIT} bit times after EOP"


@pytest.mark.parametrize("payload", PAYLOADS, ids=bytes.hex)
def test_mac_crc_004_good_crc_is_acknowledged(payload):
    """MAC-CRC-004, MAC-FLG-001, MAC-CLK-002, MAC-STF-004, MAC-COD-002: ACK in time."""
    host = Host()
    bench = UsbBench(host)
    data = usb.data_packet(DATA0, payload)
    if payload and payload[0] != 1:
        assert len(usb.line_bits(data)) > 8 * (len(data) + 1) + 3, "no stuffed bit in this case"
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
def test_mac_clk_005_other_token_is_not_answered(token):
    """MAC-CLK-005, MAC-CLK-002: a token that is not the expected one, CRC5 included, is skipped
    along with its data packet."""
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
