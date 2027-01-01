# SPDX-License-Identifier: Apache-2.0
"""asm/usb.py on `tt_um_rechefe_golem`: programs and MAC registers loaded over the host SPI link,
a USB low-speed host on uio[0] (D+) and uio[1] (D-), data and verdicts read back over SPI.

The deadline is `asm/test_usb.py`'s: an answer starts 2 to 7.5 bit times after EOP.
"""

import cocotb

from asm import usb
from asm.test_usb import IRQ_BAD, IRQ_DONE, IRQ_LATE, TOKEN, check_deadline
from asm.usb import ACK, BIT, DATA0, DATA1, NAK
from mac_ports import HAS_MAC
from test_programs import IRQ, RUN, start


@cocotb.test(skip=not HAS_MAC)
async def test_mac_flg_001_usb_ls_handshake_over_the_chip(dut):
    """MAC-FLG-001, MAC-CRC-004, MAC-CFG-002, MAC-CLM-004, MAC-CLK-002, MAC-CLK-004,
    MAC-STF-004, MAC-COD-002, MAC-MAP-001, SEQ-FIO-002, SEQ-MAC-006, MAC-TMR-001, MAC-TMR-005,
    MAC-TMR-006."""
    host = usb.Host()
    chip = await start(dut, host, usb.PROGRAMS, uio_used=usb.DP | usb.DM)
    for addr, data in usb.MAC_CONFIG:
        await chip.write(addr, *data)
    await chip.push(0, [usb.token_word(TOKEN)])
    await chip.push(1, [usb.handshake_word(ACK)])
    await chip.write(RUN, 0x03)
    await chip.idle(10 * BIT)

    async def send(data):
        await chip.write(IRQ, 0xFF)
        host.replies.clear()
        host.send(TOKEN)
        host.send(data)
        await chip.run_until(lambda: not host.busy)
        await chip.idle(40 * BIT)

    async def unread():
        return await chip.pop(0, (await chip.levels(0))[1])

    async def verdict():
        return await chip.read1(IRQ) & (IRQ_DONE | IRQ_BAD | IRQ_LATE)

    async def transaction(data):
        await send(data)
        return usb.unpack(await unread()), await verdict(), list(host.replies)

    def answered(replies, pid):
        assert [p for p, _ in replies] == [bytes([pid])], replies
        check_deadline(replies[0][1])
        dut._log.info(f"answered {replies[0][1] / BIT:.2f} bit times after EOP")

    good = usb.data_packet(DATA0, b"\x80\x06\x00\x01\x00\x00\x40\x00")
    data, flags, replies = await transaction(good)
    assert (data, flags) == (good, IRQ_DONE)
    answered(replies, ACK)

    bad = bytes([*good[:-1], good[-1] ^ 1])
    await send(bad)
    assert host.replies == [], "a bad CRC16 was answered"
    assert await verdict() == IRQ_BAD
    await unread()

    stuffed = usb.data_packet(DATA1, b"\xff\xff\xff\xff")
    assert usb.stuffed_bits(stuffed), "no stuffed bit"
    data, flags, replies = await transaction(stuffed)
    assert (data, flags) == (stuffed, IRQ_DONE)
    answered(replies, ACK)

    # A 2-word packet left unread leaves no room for the last of the next one's 3 words.
    short = usb.data_packet(DATA0, b"\x5a")
    await send(short)
    answered(host.replies, ACK)
    await send(good)
    assert host.replies == [], "a packet that is not stored was answered"
    assert await verdict() == IRQ_LATE
    words = await unread()
    await chip.idle(10 * BIT)
    words += await unread()
    assert (usb.unpack(words[:2]), usb.unpack(words[2:])) == (short, good)
    assert host.replies == [], "answered after the deadline"

    await chip.push(1, [usb.handshake_word(NAK)])
    data, flags, replies = await transaction(good)
    assert (data, flags) == (good, IRQ_DONE)
    answered(replies, NAK)
    await chip.check_no_fifo_errors(0)
