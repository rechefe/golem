# SPDX-License-Identifier: Apache-2.0
"""asm/usb.py on `tt_um_rechefe_golem`: programs and MAC registers loaded over the host SPI link,
a USB low-speed host on uio[0] (D+) and uio[1] (D-), data and verdicts read back over SPI.

The deadline is `asm/test_usb.py`'s: an answer starts 2 to 7.5 bit times after EOP.
"""

import cocotb

from asm import usb
from asm.test_usb import IRQ_BAD, IRQ_DONE, TOKEN, check_deadline
from asm.usb import ACK, BIT, DATA0, DATA1, NAK
from mac_ports import HAS_MAC
from test_programs import IRQ, RUN, start


@cocotb.test(skip=not HAS_MAC)
async def test_mac_flg_001_usb_ls_handshake_over_the_chip(dut):
    """MAC-FLG-001, MAC-CRC-004, MAC-CFG-002, MAC-CLM-004, MAC-CLK-002, MAC-CLK-004,
    MAC-STF-004, MAC-COD-002, MAC-MAP-001."""
    host = usb.Host()
    chip = await start(dut, host, usb.PROGRAMS, uio_used=usb.DP | usb.DM)
    for addr, data in usb.MAC_CONFIG:
        await chip.write(addr, *data)
    await chip.push(0, [usb.token_word(TOKEN)])
    await chip.push(1, [usb.handshake_word(ACK)])
    await chip.write(RUN, 0x03)
    await chip.idle(10 * BIT)

    async def transaction(data):
        await chip.write(IRQ, 0xFF)
        host.replies.clear()
        host.send(TOKEN)
        host.send(data)
        await chip.run_until(lambda: not host.busy)
        await chip.idle(40 * BIT)
        words = await chip.pop(0, (await chip.levels(0))[1])
        verdict = await chip.read1(IRQ) & (IRQ_DONE | IRQ_BAD)
        return usb.unpack(words), verdict, list(host.replies)

    def answered(replies, pid):
        assert [p for p, _ in replies] == [bytes([pid])], replies
        check_deadline(replies[0][1])
        dut._log.info(f"answered {replies[0][1] / BIT:.2f} bit times after EOP")

    good = usb.data_packet(DATA0, b"\x80\x06\x00\x01\x00\x00\x40\x00")
    data, verdict, replies = await transaction(good)
    assert (data, verdict) == (good, IRQ_DONE)
    answered(replies, ACK)

    bad = bytes([*good[:-1], good[-1] ^ 1])
    host.replies.clear()
    host.send(TOKEN)
    host.send(bad)
    await chip.run_until(lambda: not host.busy)
    await chip.idle(40 * BIT)
    assert host.replies == [], "a bad CRC16 was answered"
    assert await chip.read1(IRQ) & IRQ_BAD
    await chip.pop(0, (await chip.levels(0))[1])

    stuffed = usb.data_packet(DATA1, b"\xff\xff\xff\xff")
    assert usb.stuffed_bits(stuffed), "no stuffed bit"
    data, verdict, replies = await transaction(stuffed)
    assert (data, verdict) == (stuffed, IRQ_DONE)
    answered(replies, ACK)

    await chip.push(1, [usb.handshake_word(NAK)])
    data, verdict, replies = await transaction(good)
    assert (data, verdict) == (good, IRQ_DONE)
    answered(replies, NAK)
    await chip.check_no_fifo_errors(0)
