# SPDX-License-Identifier: Apache-2.0
"""golem_mac_crc32, the `CRC_W` = 32 build (MAC-CRC-005), in lockstep with `mac_model` at 32."""

from __future__ import annotations

import random

import cocotb

from mac_model import CRC_W, N
from test_mac_rtl import (CHECK, CRC_EN, RESET, bits_lsb, bits_msb, boot, flag, probe,
                          random_config)


async def setup32(b, s, *, poly, init, res=0):
    await b.setup(s, poly=poly & 0xFFFF, init=init & 0xFFFF, res=res & 0xFFFF)
    for addr, value in ((0x61, poly), (0x63, init), (0x65, res)):
        await b.cfg(addr, value >> 16 & 0xFF, value >> 24)


async def take(b, bits):
    await b.maccfg(0, RESET | CRC_EN)
    for bit in bits:
        await b.out_bit(0, bit)
    return await b.peek()


@cocotb.test()
async def test_mac_crc_005_width_32(dut):
    """MAC-CRC-005: CRC-32 and its residue, both shift directions, `REFOUT` over 32 bits."""
    assert CRC_W == 32
    b = await boot(dut)
    await setup32(b, 0, poly=0xEDB88320, init=0xFFFFFFFF, res=0xDEBB20E3)
    await b.setup(0, crc=1 | 4)  # REFIN, XOROUT
    message = bits_lsb(CHECK)
    out = await take(b, message)
    assert out["mac_crc"] == 0xCBF43926 and not flag(out, 0)
    out = await take(b, message + [0xCBF43926 >> k & 1 for k in range(32)])
    assert out["mac_crc"] == 0xDEBB20E3 ^ 0xFFFFFFFF and flag(out, 0)
    await b.cfg(0x66, 0xDF)  # `CRC_RES` now differs from the CRC in bit 24 alone
    assert not flag(await b.peek(), 0)
    await b.setup(0, crc=1)
    assert (await b.peek())["mac_crc"] == 0xDEBB20E3
    await b.setup(0, crc=1 | 2)  # REFOUT
    assert (await b.peek())["mac_crc"] == int(f"{0xDEBB20E3:032b}"[::-1], 2)

    await setup32(b, 0, poly=0x04C11DB7, init=0xFFFFFFFF)  # CRC-32/MPEG-2
    await b.setup(0, crc=0)
    assert (await take(b, bits_msb(CHECK)))["mac_crc"] == 0x0376E6E7


@cocotb.test()
async def test_mac_crc_005_random_lockstep_32(dut):
    """MAC-CRC-005: no other requirement changes with `CRC_W`: random traffic at 32."""
    reached = dict.fromkeys(("crc_upper", "crcok_moves"), 0)
    rng = random.Random(32)
    b = await boot(dut)
    for _ in range(40):
        b.i.clear = 1
        await b.clock()
        b.i.run = [1] * N
        await random_config(b, rng)
        for s in range(N):
            await setup32(b, s, poly=rng.choice((0xEDB88320, 0x04C11DB7, rng.getrandbits(32))),
                          init=rng.getrandbits(32), res=rng.choice((0, rng.getrandbits(32))))
        for _ in range(200):
            before = b.m.mac_flags() & 15
            await probe(b, rng, 1)
            reached["crc_upper"] += b.out["mac_crc"] >> 16 != 0
            reached["crcok_moves"] += b.m.mac_flags() & 15 != before
    dut._log.info("reached: %s", reached)
    assert all(reached.values()), reached
