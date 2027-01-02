# SPDX-License-Identifier: Apache-2.0
"""Whole chip (PLAN.md Focus item 6): each UART, SPI, I2C, SWD, JTAG, VGA, 1-Wire, WS2812 and NEC
infrared program is loaded over the host SPI link into `tt_um_rechefe_golem`, run, and checked on the
protocol pins against a far end, with the data moved through the host FIFO windows. Only the top's
ports are used, so this also runs on the gate-level netlist (GATES=yes).

Every clock is a tick, so a bit lasts `TICKS_PER_BIT` clocks, except in the 1-Wire and NEC tests,
which set the MAC units' tick dividers (MAC-CLK-001).
"""

import os
import random

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

from asm import i2c, jtag, nec, onewire, spi, swd, uart, vga, ws2812
from mac_ports import HAS_MAC

CLOCK_NS = 20
DEPTH = 4  # words per FIFO (fif.md)

# The host register map (spec/hst.md).
ID, SSTAT, SLVL, RUN, IRQ, ATTN_CAUSE, ATTN_MASK = 0x00, 0x08, 0x09, 0x10, 0x12, 0x13, 0x14
SERR, OD, TXD, RXD = 0x18, 0x40, 0x74, 0x78

UO_BITS = (1, 2, 4, 5, 6, 7)  # uo_out bit of output pin indices 8..13 (seq.md)
UO_PROTOCOL = sum(1 << b for b in UO_BITS)


class Chip:
    """The host on `ui_in[2:0]`/`uo_out[3]` and a far end on the pads, one `cycle` per clock."""

    def __init__(self, dut):
        self.dut = dut
        self.csn, self.sck, self.mosi = 1, 0, 0
        self.far = None
        self.uio_used = self.uo_used = 0
        self.uo = 0

    def _drive(self, driven, pulls):
        uio = 0
        for i in range(8):
            level = driven.get(i)
            if level is None:
                level = pulls.get(i, 1)  # pull-up
            else:
                assert pulls.get(i, level) == level, f"contention on uio[{i}]"
            uio |= level << i
        inputs = sum(pulls.get(8 + k, 0) << (3 + k) for k in range(5))  # ui_in[7:3]
        self.dut.uio_in.value = uio
        self.dut.ui_in.value = self.csn | self.sck << 1 | self.mosi << 2 | inputs

    async def cycle(self):
        await FallingEdge(self.dut.clk)
        driven, pulls = {}, {}
        if self.far is not None:
            self.uo = int(self.dut.uo_out.value)
            oe, out = int(self.dut.uio_oe.value), int(self.dut.uio_out.value)
            assert not oe & ~self.uio_used, f"uio_oe = {oe:#04x}: a pad no program owns"
            assert not self.uo & UO_PROTOCOL & ~self.uo_used, f"uo_out = {self.uo:#04x}"
            driven = {i: out >> i & 1 if oe >> i & 1 else None for i in range(8)}
            driven.update({8 + k: self.uo >> b & 1 for k, b in enumerate(UO_BITS)})
            pulls = self.far.cycle(driven)
        self._drive(driven, pulls)

    async def idle(self, cycles):
        for _ in range(cycles):
            await self.cycle()

    async def run_until(self, done, limit=20_000):
        for _ in range(limit):
            if done():
                return
            await self.cycle()
        raise AssertionError(f"not done after {limit} cycles")

    async def xfer(self, data):
        """One SPI mode 0 transfer at HST-FRM-002's fastest, 4 clocks per SCK level."""
        got = []
        self.csn = 0
        for byte in data:
            value = 0
            for k in range(7, -1, -1):
                self.sck, self.mosi = 0, byte >> k & 1
                await self.idle(4)
                self.sck = 1
                await self.cycle()
                value = value << 1 | self.uo >> 3 & 1  # MISO at the pad's rising edge
                await self.idle(3)
            got.append(value)
        self.sck = 0
        await self.idle(4)
        self.csn = 1
        await self.idle(4)
        return got

    async def write(self, addr, *data):
        await self.xfer([addr, *data])

    async def read(self, addr, count=1):
        return (await self.xfer([0x80 | addr] + [0] * count))[1:]

    async def read1(self, addr):
        return (await self.read(addr))[0]

    async def levels(self, s):
        """(TX level, RX level) of sequencer `s` (HST-STA-002)."""
        value = await self.read1(SLVL + 2 * s)
        return value & 15, value >> 4

    async def push(self, s, words):
        await self.write(TXD + s, *b"".join(w.to_bytes(4, "big") for w in words))

    async def pop(self, s, count):
        data = bytes(await self.read(RXD + s, 4 * count))
        return [int.from_bytes(data[4 * k:4 * k + 4], "big") for k in range(count)]

    async def exchange(self, s, words):
        """Pushes `words` and collects one RX word for each, as the FIFO levels allow."""
        pending, got = list(words), []
        for _ in range(100):
            tx, rx = await self.levels(s)
            if pending and tx < DEPTH:
                await self.push(s, pending[:DEPTH - tx])
                del pending[:DEPTH - tx]
            if rx:
                got += await self.pop(s, rx)
            if len(got) >= len(words):
                return got
        raise AssertionError(f"{len(got)} of {len(words)} words came back")

    async def check_no_fifo_errors(self, *sequencers):
        for s in sequencers:
            assert await self.read1(SERR + s) == 0, f"SERR{s}"


async def start(dut, far, programs, *, uio_used=0, uo_used=0):
    """Resets the chip, connects `far` and loads `programs` ({sequencer: Program}), parked."""
    chip = Chip(dut)
    dut.ena.value = 1
    dut.rst_n.value = 0
    chip._drive({}, {})
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    await chip.idle(10)
    dut.rst_n.value = 1
    await chip.idle(10)
    chip.far, chip.uio_used, chip.uo_used = far, uio_used, uo_used
    await chip.cycle()
    assert await chip.read1(ID) == 0x47
    for s, program in programs.items():  # PMM-RST-002: loaded over the link before RUN rises
        for addr, data in program.load_bursts(s):
            await chip.write(addr, *data)
    return chip


class DuplexUartFar(uart.UartFar):
    overlap = 0  # cycles with a frame under way in both directions

    def cycle(self, driven):
        pulls = super().cycle(driven)
        self.overlap += bool(self.frame and self.line)
        return pulls


@cocotb.test()
async def test_uart_loaded_over_host_spi(dut):
    """TOP-PIN-003, TOP-PIN-004, HST-PGM-002, HST-MAP-004, HST-CTL-001, HST-CTL-003,
    HST-FIO-001, HST-FIO-002, HST-STA-001, HST-STA-002, HST-ATN-002, SEQ-IRQ-002.

    TX on sequencer 0 (uio[0]) and RX on sequencer 1 (uio[1]) run at once."""
    far = DuplexUartFar(uart.TICKS_PER_BIT)
    chip = await start(dut, far, {0: uart.TX, 1: uart.RX}, uio_used=1 << uart.TX_PIN)
    sent = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0xC5, 0x3A]
    incoming = [0xA3, 0x00, 0xFF, 0x5C, 0x80, 0x01, 0x96, 0x69]
    await chip.write(ATTN_MASK, 0x01)  # RXAVAIL
    await chip.push(0, sent[:DEPTH])
    assert await chip.levels(0) == (DEPTH, 0)
    assert not far.received, "a parked sequencer sent"
    await chip.write(RUN, 0x03)

    got = []
    for first in (0, DEPTH):
        assert not chip.uo & 1, "ATTN with no RX word waiting"
        for byte in incoming[first:first + DEPTH]:
            far.send(byte)  # back to back
        if first:
            await chip.push(0, sent[first:first + DEPTH])
        await chip.run_until(lambda: chip.uo & 1)
        await chip.run_until(lambda: not far.line)
        await chip.idle(100)
        assert (await chip.levels(1))[1] == DEPTH
        got += await chip.pop(1, DEPTH)
        await chip.write(ATTN_CAUSE, 0x01)
    assert got == [byte << 24 for byte in incoming]
    await chip.run_until(lambda: len(far.received) == len(sent))
    assert far.received == sent
    assert far.overlap > 0

    await chip.idle(100)
    assert await chip.read1(SSTAT + 0) == 0x22  # stalled on the empty TX FIFO
    assert await chip.read1(SSTAT + 2) == 0x12  # stalled waiting for a start bit
    assert await chip.read1(IRQ) == 0

    far.send(0x5A, stop=0)
    far.send(0xC3, gap=20)
    await chip.run_until(lambda: not far.line)
    await chip.idle(100)
    assert await chip.read1(IRQ) == 1 << uart.FRAMING_IRQ
    assert await chip.levels(1) == (0, 1), "the badly framed byte was not dropped"
    assert await chip.pop(1, 1) == [0xC3 << 24]
    await chip.write(IRQ, 1 << uart.FRAMING_IRQ)
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0, 1)


@cocotb.test()
async def test_spi_loaded_over_host_spi(dut):
    """TOP-PIN-005, TOP-PIN-006, HST-PGM-002, HST-MAP-004, HST-CTL-001, HST-FIO-001,
    HST-FIO-002, HST-STA-001, HST-STA-002, SEQ-FIO-002.

    SCK, MOSI, CSn on uo_out[7:5] and MISO on ui_in[3]. The host leaves the RX FIFO full for a
    while: the master holds its frame open in `push block` and no byte is lost."""
    sent = [0x00, 0xFF, 0xA5, 0x5A, 0x01, 0x80, 0xC3, 0x3C]
    responses = [0xFF, 0x00, 0x96, 0x69, 0x80, 0x01, 0x6D, 0xB2]
    # TOP-LAT-003: the slave changes MISO one clock after it sees the edge.
    slave = spi.SpiSlave(responses, t_co=1, bit_cycles=spi.TICKS_PER_BIT)
    pins = sum(1 << UO_BITS[pin - 8] for pin in (spi.SCK_PIN, spi.MOSI_PIN, spi.CSN_PIN))
    chip = await start(dut, slave, {0: spi.MASTER}, uo_used=pins)
    await chip.write(RUN, 0x01)
    assert await chip.read1(SSTAT) == 0x22

    await chip.push(0, [byte << 24 for byte in sent[:DEPTH]])
    await chip.run_until(lambda: len(slave.received) == DEPTH)
    await chip.push(0, [byte << 24 for byte in sent[DEPTH:]])
    await chip.idle(400)
    assert len(slave.received) == DEPTH and len(slave.bits) == 8, "not held in the fifth frame"
    assert await chip.levels(0) == (DEPTH - 1, DEPTH)
    assert await chip.read1(SSTAT) == 0x22

    got = await chip.pop(0, DEPTH)
    await chip.run_until(lambda: len(slave.received) == len(sent))
    await chip.idle(20)
    got += await chip.pop(0, DEPTH)
    assert slave.received == sent
    assert got == responses
    assert await chip.levels(0) == (0, 0)
    await chip.check_no_fifo_errors(0)


@cocotb.test()
async def test_i2c_loaded_over_host_spi(dut):
    """TOP-PIN-004, HST-PGM-002, HST-MAP-004, HST-CTL-001, HST-CTL-003, HST-FIO-001,
    HST-FIO-002, HST-STA-002, SEQ-IRQ-002.

    SDA on uio[0], SCL on uio[1], both open drain, with a slave that stretches the clock: a
    write, a read after a repeated START, a NAKed address and the recovery from it."""
    address = 0x52
    write, read = address << 1, address << 1 | 1
    rng = random.Random(249)
    slave = i2c.I2cSlave(address, read_data=[0x5A, 0x00, 0xFF],
                         stretch=lambda: rng.choice([0, 0, 0, 40]))
    chip = await start(dut, slave, {0: i2c.MASTER},
                       uio_used=1 << i2c.SDA_PIN | 1 << i2c.SCL_PIN)
    await chip.write(OD, sum(1 << pin for pin in i2c.OPEN_DRAIN))
    await chip.write(RUN, 0x01)

    tx = i2c.tx_word
    rx = await chip.exchange(0, [
        tx(write, start=True), tx(0x00), tx(0xFF), tx(0xA5, stop=True)])
    await chip.run_until(lambda: slave.events.count("P") == 1)
    assert slave.written == [0x00, 0xFF, 0xA5]
    assert slave.events == ["S", (write, 0), (0x00, 0), (0xFF, 0), (0xA5, 0), "P"]
    assert rx == [byte << 1 for byte in (write, 0x00, 0xFF, 0xA5)]

    slave.events.clear()
    rx = await chip.exchange(0, [
        tx(write, start=True), tx(0x10), tx(read, start=True),
        tx(ack=0), tx(ack=0), tx(ack=1, stop=True)])
    await chip.run_until(lambda: "P" in slave.events)
    assert slave.events == ["S", (write, 0), (0x10, 0), "S", (read, 0),
                            (0x5A, 0), (0x00, 0), (0xFF, 1), "P"]
    assert rx == [write << 1, 0x10 << 1, read << 1, 0x5A << 1, 0x00 << 1, 0xFF << 1 | 1]
    assert slave.stretched > 0
    assert await chip.read1(IRQ) == 0

    slave.events.clear()
    nobody = 0x33 << 1
    await chip.push(0, [tx(nobody, start=True), tx(0x11), tx(0x22), tx(0x33, stop=True)])
    await chip.run_until(lambda: "P" in slave.events)
    await chip.idle(100)
    assert slave.events == ["S", (nobody, 1), "P"]
    assert await chip.read1(IRQ) == 1 << i2c.NAK_IRQ
    assert await chip.levels(0) == (0, 1), "the words behind the NAK were not dropped"
    assert await chip.pop(0, 1) == [nobody << 1 | 1]
    await chip.write(IRQ, 1 << i2c.NAK_IRQ)
    assert await chip.read1(IRQ) == 0

    slave.events.clear()
    rx = await chip.exchange(0, [tx(write, start=True), tx(0x77, stop=True)])
    await chip.run_until(lambda: "P" in slave.events)
    assert slave.events == ["S", (write, 0), (0x77, 0), "P"]
    assert rx == [write << 1, 0x77 << 1]
    await chip.check_no_fifo_errors(0)


@cocotb.test()
async def test_swd_loaded_over_host_spi(dut):
    """TOP-PIN-004, TOP-PIN-006, TOP-LAT-003, HST-PGM-002, HST-MAP-004, HST-CTL-001,
    HST-FIO-001, HST-FIO-002, HST-STA-001, HST-STA-002, PMM-MEM-001, PMM-LD-001, FIF-MEM-001,
    FIF-MEM-002, FIF-BLK-001, FIF-STA-004, FIF-STA-005, SEQ-FIO-002, SEQ-FIO-003, SEQ-PIN-004,
    SEQ-PIN-012.

    The read program on sequencer 0 and the write program on sequencer 1, SWDIO on uio[0] and
    SWCLK on uo_out[5]: writes and reads, then WAIT, FAULT, no answer and a wrong read parity."""
    target = swd.SwdTarget(t_co=5)  # the latest the sample point allows with every clock a tick
    chip = await start(dut, target, {0: swd.READ, 1: swd.WRITE}, uio_used=1 << swd.SWDIO_PIN,
                       uo_used=1 << UO_BITS[swd.SWCLK_PIN - 8])
    await chip.write(RUN, 0x03)
    dp, ap = 0, 1

    async def transfer(s, words, replies):
        done, rises = len(target.idle), target.rises
        await chip.push(s, words)
        await chip.run_until(
            lambda: len(target.idle) > done and target.idle[-1] == swd.IDLE_CLOCKS)
        await chip.idle(100)
        assert await chip.levels(s) == (0, replies)
        return await chip.pop(s, replies), target.rises - rises

    async def write(apndp, addr, data):
        rx, rises = await transfer(1, swd.write_words(apndp, addr, data), 1)
        return rx[0], rises

    short = 8 + 1 + 3 + 1 + swd.IDLE_CLOCKS
    full = short + 33
    for apndp, addr, data in [(ap, 0x4, 0xDEADBEEF), (dp, 0x8, 0x00000001)]:
        ack, rises = await write(apndp, addr, data)
        swd.check_ack(ack)
        assert target.regs[apndp, addr] == data and rises == full
        rx, rises = await transfer(0, swd.read_words(apndp, addr), 3)
        assert swd.read_data(rx) == data and rises == full
    assert target.log[:2] == [(swd.request(ap, 0, 0x4), swd.OK), (swd.request(ap, 1, 0x4), swd.OK)]

    target.t_co = 1
    target.regs[ap, 0xC] = 0x5A5A0001
    rx, _ = await transfer(0, swd.read_words(ap, 0xC), 3)
    assert swd.read_data(rx) == 0x5A5A0001

    for reply, seen in [(swd.WAIT, swd.WAIT), (swd.FAULT, swd.FAULT), (None, swd.NO_ANSWER)]:
        target.acks = [reply, reply]
        ack, rises = await write(ap, 0x4, 0x12345678)
        assert swd.ack_of(ack) == seen and rises == short
        assert target.regs[ap, 0x4] == 0xDEADBEEF, "a refused write changed the register"
        rx, rises = await transfer(0, swd.read_words(ap, 0x4), 2)
        assert swd.ack_of(rx[0]) == seen and rx[1] == 0 and rises == short
        with pytest.raises(swd.SwdError, match="ACK"):
            swd.read_data(rx)

    target.bad_parity = True
    rx, _ = await transfer(0, swd.read_words(ap, 0x4), 3)
    assert rx[1] == 0xDEADBEEF
    with pytest.raises(swd.SwdError, match="parity"):
        swd.read_data(rx)

    assert not target.write_errors
    assert target.idle == [swd.IDLE_CLOCKS] * len(target.log)
    assert target.shortest == {"low": 4, "high": 4}
    assert await chip.read1(SSTAT + 0) == 0x22  # both stalled on an empty TX FIFO
    assert await chip.read1(SSTAT + 2) == 0x22
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0, 1)


@cocotb.test()
async def test_jtag_loaded_over_host_spi(dut):
    """TOP-PIN-005, TOP-PIN-006, TOP-LAT-003, HST-PGM-002, HST-MAP-004, HST-CTL-001,
    HST-FIO-001, HST-FIO-002, HST-STA-001, HST-STA-002, PMM-MEM-001, PMM-LD-001, FIF-MEM-001,
    FIF-MEM-002, FIF-BLK-001, FIF-STA-004, FIF-STA-005, SEQ-OUT-004, SEQ-REG-005, SEQ-REG-006.

    TCK, TDI, TMS on uo_out[7:5] and TDO on ui_in[3]: reset, IDCODE, IR and DR scans, a data
    register written and read back, and a scan the host leaves unread until both FIFOs stop it."""
    target = jtag.TapTarget(t_co=4, state="Shift-IR")  # the latest the sample point allows
    pins = sum(1 << UO_BITS[pin - 8] for pin in (jtag.TCK_PIN, jtag.TDI_PIN, jtag.TMS_PIN))
    chip = await start(dut, target, {0: jtag.PROGRAM}, uo_used=pins)
    await chip.write(RUN, 0x01)

    async def feed(pending):
        tx, rx = await chip.levels(0)
        if pending and tx < DEPTH:
            await chip.push(0, pending[:DEPTH - tx])
            del pending[:DEPTH - tx]
        return rx

    async def finish(scan, pending, got):
        for _ in range(100):
            rx = await feed(pending)
            if rx:
                got += await chip.pop(0, rx)
            if len(got) >= scan.replies:
                break
        await chip.idle(100)
        assert await chip.levels(0) == (0, 0) and not pending
        assert target.tck == 0 and target.state == "Run-Test/Idle"
        return scan.tdo(got)

    async def run(scan):
        rises = target.rises
        value = await finish(scan, list(scan.words), [])
        assert target.rises - rises == jtag.CLOCKS_PER_WORD * scan.replies
        return value

    await run(jtag.reset())
    assert "Test-Logic-Reset" in target.states
    assert await run(jtag.shift_dr(0, 32)) == 0x4BA00477
    assert await run(jtag.shift_ir(jtag.USER, jtag.IR_WIDTH)) == jtag.IR_CAPTURE
    assert await run(jtag.shift_dr(0xDEADBEEF, 32)) == 0
    assert target.user == 0xDEADBEEF
    assert await run(jtag.shift_dr(0x01234567, 32)) == 0xDEADBEEF
    assert await run(jtag.shift_dr(0x01234567, 32)) == 0x01234567

    assert await run(jtag.shift_ir(jtag.BYPASS, jtag.IR_WIDTH)) == jtag.IR_CAPTURE
    data = random.Random(323).getrandbits(300)
    scan = jtag.shift_dr(data, 300)
    assert scan.replies > 2 * DEPTH
    pending, rises = list(scan.words), target.rises
    for _ in range(8):
        await feed(pending)
    await chip.idle(400)
    # RX is full: the `in` of the next word's last bit waits, with TCK high.
    assert await chip.levels(0) == (DEPTH, DEPTH)
    assert target.rises - rises == jtag.CLOCKS_PER_WORD * (DEPTH + 1) and target.tck == 1
    assert await chip.read1(SSTAT) == 0x22
    assert await finish(scan, pending, []) == data << 1 & ((1 << 300) - 1)
    assert target.rises - rises == jtag.CLOCKS_PER_WORD * scan.replies

    assert target.shortest == {"low": 4, "high": 4}
    assert await chip.read1(SSTAT) == 0x22  # stalled on the empty TX FIFO
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0)


async def vga_on_chip(dut, visible_lines, band_lines):
    """Loads the VGA programs, runs them until VSYNC has fallen twice, and returns the monitor."""
    timing = vga.Timing(v_visible=visible_lines)
    monitor = vga.Monitor(timing)
    pins = sum(1 << UO_BITS[vga.COLOUR_BASE - 8 + k] for k in range(6))
    chip = await start(dut, monitor, vga.PROGRAMS, uio_used=0b111, uo_used=pins)
    for s, word in vga.tx_words(visible_lines, band_lines).items():
        await chip.push(s, [word])
    await chip.write(RUN, 0x0F)
    await chip.idle(vga.run_cycles(timing))
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0, 1, 2, 3)
    return monitor


@cocotb.test()
async def test_vga_short_frame_loaded_over_host_spi(dut):
    """TOP-CLK-002, TOP-PIN-004, TOP-PIN-006, HST-PGM-002, HST-MAP-004, HST-CTL-001, HST-FIO-001,
    SEQ-EXE-001, SEQ-EXE-003, SEQ-WAI-002, SEQ-IRQ-002, SEQ-JMP-003, SEQ-JMP-004, SEQ-ENC-006,
    SEQ-FIO-003, SEQ-MOV-003, SEQ-MOV-004, SEQ-OUT-003, SEQ-PIN-012, SEQ-PIN-014.

    VGA timing on the pads, with the visible lines cut from 480 to 8 (two bands of two lines,
    twice) by the TX words alone. `VGA_FULL=1` runs the 640x480 frame too."""
    vga.check_picture(await vga_on_chip(dut, 8, 2), 2, "vga_short_frame.png")


@cocotb.test(skip=os.environ.get("VGA_FULL") != "1")
async def test_vga_full_frame_loaded_over_host_spi(dut):
    """As the short-frame test, all 640x480: about 1.6 million cycles of the whole chip."""
    monitor = await vga_on_chip(dut, 480, vga.BAND_LINES)
    vga.check_picture(monitor, vga.BAND_LINES, "vga_frame.png")


@cocotb.test(skip=not HAS_MAC)
async def test_onewire_loaded_over_host_spi(dut):
    """TOP-PIN-004, HST-PGM-002, HST-MAP-004, HST-CTL-001, HST-FIO-001, HST-FIO-002,
    HST-STA-001, HST-STA-002, MAC-CLK-001, MAC-MAP-001, SEQ-PIN-007,
    SEQ-FIO-002, SEQ-FIO-003.

    DQ on uio[0], open drain, at one tick per us of a 48 MHz clock: a reset on an empty bus, then
    Read ROM from a slave whose presence pulse and read 0 are as late and short as allowed."""
    slave = onewire.Ds18b20(present=False, t_pdh=60, t_pdl=60, t_sample=15, t_hold=15)
    chip = await start(dut, slave, {0: onewire.MASTER}, uio_used=1 << onewire.DQ_PIN)
    await chip.write(OD, sum(1 << pin for pin in onewire.OPEN_DRAIN))
    addr, data = onewire.MAC_CONFIG
    await chip.write(addr, *data)
    await chip.write(RUN, 0x01)

    async def exchange(words):  # `Chip.exchange`, for words that take up to 1 ms each
        pending, got = list(words), []
        for _ in range(400):
            tx, rx = await chip.levels(0)
            if pending and tx < DEPTH:
                await chip.push(0, pending[:DEPTH - tx])
                del pending[:DEPTH - tx]
            if rx:
                got += await chip.pop(0, rx)
            if len(got) >= len(words):
                return got
            await chip.idle(2000)
        raise AssertionError(f"{len(got)} of {len(words)} words came back")

    rx = await exchange(onewire.read_rom_words()[:3])
    assert [onewire.byte_of(word) for word in rx[1:]] == [onewire.READ_ROM, 0xFF]
    with pytest.raises(onewire.OneWireError, match="presence"):
        onewire.rom_of(rx)
    assert (slave.resets, slave.slots, slave.commands) == (1, 16, [])

    slave.present = True
    rx = await exchange(onewire.read_rom_words())
    assert onewire.rom_of(rx) == onewire.ROM
    assert slave.commands == [onewire.READ_ROM]
    assert (slave.resets, slave.slots) == (2, 16 + 72)

    slave.check_timing()
    assert slave.seen["reset low"] == (482, 482)
    assert slave.seen["write 1 low"] == (6, 6)
    assert slave.seen["write 0 low"] == (63, 63)
    assert slave.seen["slot"][0] == 68
    await chip.idle(100)
    assert await chip.levels(0) == (0, 0)
    # Waiting on the empty TX FIFO: the cause reads FIFO at a tick edge, tick between them (fif.md).
    assert await chip.read1(SSTAT) in (0x22, 0x06)
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0)


@cocotb.test()
async def test_ws2812_loaded_over_host_spi(dut):
    """TOP-PIN-006, TOP-RST-007, TOP-LAT-001, HST-PGM-002, HST-MAP-004, HST-CTL-001,
    HST-FIO-001, HST-STA-001, HST-STA-002, PMM-MEM-001, PMM-LD-001, FIF-MEM-001, FIF-BLK-001,
    FIF-STA-004, SEQ-EXE-003, SEQ-EXE-006, SEQ-REG-005, SEQ-OUT-004, SEQ-MOV-003, SEQ-JMP-003,
    SEQ-PIN-012.

    The data line on uo_out[1] into three LEDs: two frames queued back to back, then a strip of
    twelve that the host feeds over SPI while it is being sent."""
    chain = ws2812.Ws2812Chain(3)
    chip = await start(dut, chain, {0: ws2812.PROGRAM},
                       uo_used=1 << UO_BITS[ws2812.DATA_PIN - 8])
    await chip.write(RUN, 0x01)
    assert await chip.read1(SSTAT) == 0x22

    async def send(words):
        pending = list(words)
        for _ in range(1000):
            tx, _ = await chip.levels(0)
            if pending and tx < DEPTH:
                await chip.push(0, pending[:DEPTH - tx])
                del pending[:DEPTH - tx]
            if not pending:
                return
        raise AssertionError(f"{len(pending)} words never fitted in the FIFO")

    colours = [(0x12, 0x34, 0x56), (0xFF, 0x00, 0xAA), (0x00, 0xFF, 0x55)]
    second = [(0x80, 0x01, 0xC3), (0x00, 0x00, 0x00), (0xFF, 0xFF, 0xFF)]
    await send(ws2812.frame_words(colours) + ws2812.frame_words(second))
    await chip.run_until(lambda: len(chain.frames) == 2)
    assert chain.frames == [colours, second] and chain.passed_on == []
    assert len(chain.resets) == 1 and chain.resets[0] * chain.cycle_ns >= ws2812.RESET_NS

    rng = random.Random(357)
    strip = [tuple(rng.randrange(256) for _ in range(3)) for _ in range(12)]
    await send(ws2812.frame_words(strip))
    await chip.run_until(lambda: len(chain.frames) == 3)
    assert chain.frames[2] == strip[:3]
    assert chain.passed_on == [int(bit) for r, g, b in strip[3:] for byte in (g, r, b)
                               for bit in f"{byte:08b}"]
    assert chain.errors == []
    assert set(chain.highs) == {(0, 19), (1, 38)} and set(chain.periods) == {60}

    await chip.idle(4000)
    assert await chip.levels(0) == (0, 0)
    assert await chip.read1(SSTAT) == 0x22  # stalled on the empty TX FIFO
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0)


NEC_UO = UO_BITS[nec.TX_PIN - 8]


@cocotb.test(skip=not HAS_MAC)
async def test_nec_loaded_over_host_spi(dut):
    """TOP-PIN-004, TOP-PIN-006, HST-PGM-002, HST-MAP-004, HST-CTL-001, HST-FIO-001, HST-FIO-002,
    HST-STA-001, HST-STA-002, MAC-CLK-001, MAC-MAP-001, SEQ-IRQ-002, SEQ-JMP-004,
    SEQ-FIO-002, SEQ-FIO-003.

    The NEC transmitter on sequencer 0 (uo_out[5]) and the receiver on sequencer 1 (uio[1]) run at
    once, with both dividers and the far end's T scaled down (a transmitter tick is 2 clocks, a
    receiver tick 8): two frames out; frames, a repeat code and a bad inverted byte in."""
    far = nec.Far(nec.Receiver(171 * 2, 8 * 2), nec.Transmitter(16 * 8))
    chip = await start(dut, far, {0: nec.TX, 1: nec.RX}, uo_used=1 << NEC_UO)
    for addr, data in nec.dividers(0, 1, tx=(2, 0), rx=(8, 0)):
        await chip.write(addr, *data)
    await chip.write(RUN, 0x03)
    await chip.idle(100)

    sent = [(0x04, 0x08), (0xA5, 0x3C)]
    await chip.push(0, [nec.frame_word(a, c) for a, c in sent])
    far.tx.frame(nec.unpack(nec.frame_word(0x9A, 0xBC)))
    far.tx.repeat()
    far.tx.frame((0x04, 0xFB, 0x08, 0xF6))  # the fourth byte is not ~0x08
    far.tx.frame(nec.unpack(nec.frame_word(0x00, 0xFF)))
    pulses = len(sent) * (342 + 33 * 21)
    await chip.run_until(lambda: len(far.rx.pulses) == pulses and not far.tx.busy, limit=200_000)
    await chip.idle(1000)

    assert far.rx.frames() == [nec.unpack(nec.frame_word(a, c)) for a, c in sent]
    assert await chip.levels(1) == (0, 3)
    assert await chip.pop(1, 3) == [
        nec.frame_word(0x9A, 0xBC), nec.REPEAT, nec.frame_word(0x00, 0xFF)]
    assert await chip.read1(IRQ) == 1 << nec.BAD_IRQ
    await chip.write(IRQ, 1 << nec.BAD_IRQ)
    assert await chip.read1(IRQ) == 0
    # Stalled on the empty TX FIFO and on `wait`; between two ticks the cause reads as tick.
    assert await chip.read1(SSTAT + 0) in (0x22, 0x06)
    assert await chip.read1(SSTAT + 2) in (0x12, 0x06)
    await chip.check_no_fifo_errors(0, 1)


class NoFarEnd:
    def cycle(self, driven):
        return {}


# Skipped on the gate-level netlist only for its length: 700 000 clocks.
@cocotb.test(skip=not HAS_MAC or os.getenv("GATES") == "yes")
async def test_nec_at_the_real_rate(dut):
    """MAC-CLK-001, MAC-MAP-001, SEQ-EXE-001, SEQ-EXE-003: with the divider values computed for a
    48 MHz clock the chip sends the leader as 9 ms of 38 kHz carrier and 4.5 ms of space, and
    receives a repeat code with NEC's times, at once. A whole frame takes minutes to simulate.

    Only the pads that change are touched, so the Python side does not run once a clock."""
    chip = await start(dut, NoFarEnd(), {0: nec.TX, 1: nec.RX}, uo_used=1 << NEC_UO)
    for addr, data in nec.dividers(0, 1):
        await chip.write(addr, *data)
    await chip.push(0, [nec.frame_word(0x04, 0x08)])
    receiver, remote = nec.Receiver(), nec.Transmitter()

    async def watch():
        while True:
            await ValueChange(dut.uo_out)
            now = round(get_sim_time("ns") / CLOCK_NS)
            receiver.edge(now, int(dut.uo_out.value) >> NEC_UO & 1)

    watcher = cocotb.start_soon(watch())
    await chip.write(RUN, 0x03)
    await FallingEdge(dut.clk)

    remote.repeat(gap=4)    # 25 T, so it ends after the transmitter's first bit has started
    idle = int(dut.uio_in.value)
    assert idle >> nec.RX_PIN & 1
    while remote.busy:
        level, cycles = remote.segments[0]
        dut.uio_in.value = idle if level else idle & ~(1 << nec.RX_PIN)
        await Timer(cycles * CLOCK_NS, unit="ns")
        remote.level(cycles)
    await chip.idle(100)
    watcher.cancel()

    receiver.pulses = [pulse for pulse in receiver.pulses if pulse[1] is not None]
    (leader, pulses), (first_bit, _) = receiver.bursts()[:2]
    assert pulses == 342
    assert abs((first_bit - leader) / (24 * nec.UNIT) - 1) < 0.01
    assert await chip.levels(1) == (0, 1)
    assert await chip.pop(1, 1) == [nec.REPEAT]
    assert await chip.read1(IRQ) == 0
    await chip.check_no_fifo_errors(0, 1)
