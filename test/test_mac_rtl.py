# SPDX-License-Identifier: Apache-2.0
"""golem_mac (spec/mac.md, MAC-*) at its own ports, issue #280.

Every test runs in lockstep with `mac_model` (`Bench.peek` compares every output, every cycle)
and, on top of it, asserts its requirement's Acceptance values as literals read from the design.
"""

from __future__ import annotations

import random

import cocotb
from cocotb.triggers import Timer

from mac_bench import Bench
from mac_model import N, crc_step

RESET, CRC_EN, STUFF, CODER, DIR = 16, 8, 4, 2, 1
CHECK = b"123456789"


def bits_lsb(data):
    return [byte >> k & 1 for byte in data for k in range(8)]


def bits_msb(data):
    return [byte >> (7 - k) & 1 for byte in data for k in range(8)]


def crc_of(bits, poly, init, refin):
    r = init
    for b in bits:
        r = crc_step(r, b, poly, refin)
    return r


async def boot(dut, run=0xF):
    b = Bench(dut)
    await b.start()
    b.i.run = [run >> s & 1 for s in range(N)]
    return b


def flag(out, k):
    return out["mac_flags"] >> k & 1


async def ticks(b, s, n):
    """Lets `n` tick edges of `s` pass with no instruction."""
    for _ in range(n):
        await b.to_tick(s)
        await b.clock()


async def trace(b, n):
    return [await b.clock() for _ in range(n)]


async def coder_owners(b):
    """Who owns the coder, with every `dir` 0 and `LV` = 0: a TX 0 comes out as 1."""
    b.i.chn_out_bit = [0] * N
    out = await b.peek()
    return [s for s in range(N) if out[f"chn_out_pins_s{s}"] & 1]


async def stuffer_owners(b):
    """Who owns the stuffer, with `STF_LEN` = 1 and `B` = 1: a 1 withholds the next tick."""
    owners = []
    for s in range(N):
        await b.out_bit(s, 1)
        if not (await b.peek())[f"tick_en_s{s}"]:
            owners.append(s)
        await b.clocks(3)
    return owners


# ---- chain -----------------------------------------------------------------------------------

async def chn_setup(b, s):
    await b.setup(s, tdiv=1, bt=7, crc=1, poly=0xA001, init=0xFFFF)


@cocotb.test()
async def test_mac_chn_001_chain_order(dut):
    """MAC-CHN-001: CRC tap before the stuffer before the coder, and the reverse on RX."""
    b = await boot(dut)
    await chn_setup(b, 0)
    await chn_setup(b, 1)
    await b.cfg(0x67, 6)
    await b.maccfg(0, RESET | CRC_EN | STUFF | CODER)
    want = crc_of([1] * 6 + [0], 0xA001, 0xFFFF, 1)
    assert want != crc_of([1] * 6 + [0, 0], 0xA001, 0xFFFF, 1)
    levels = []
    for k, bit in enumerate([1, 1, 1, 1, 1, 1, 0]):
        if k == 6:  # the stuffed bit comes first
            while True:
                out = await b.clock()
                if out["stf_we_s0"]:
                    levels.append(out["chn_out_pins_s0"] & 1)
                    break
        levels.append(await b.out_bit(0, bit) & 1)
        await ticks(b, 0, 7)
    assert levels == [0, 0, 0, 0, 0, 0, 1, 0], levels
    assert (await b.peek())["mac_crc"] == want

    await b.maccfg(0, 0)
    await b.cfg(0x6C, 1)
    await b.maccfg(1, RESET | CRC_EN | STUFF | CODER | DIR)
    got = []
    for k, level in enumerate(levels):
        if k == 6:  # the stuffed bit: the stuffer samples it, ISR does not
            b.i.chn_in_pin[1] = level
            continue
        got.append(await b.in_bit(1, level))
        await ticks(b, 1, 7)
    assert got == [1, 1, 1, 1, 1, 1, 0], got
    out = await b.peek()
    assert out["mac_crc"] == want and not flag(out, 6)


@cocotb.test()
async def test_mac_chn_002_what_the_chain_hands_back(dut):
    """MAC-CHN-002: every combination of ownership, `dir`, `COD_DIFF` and both bits."""
    for owned in (0, 1):
        for d in (0, 1):
            for diff in (0, 1):
                b = await boot(dut)
                await b.cfg(0x68, diff)
                await b.maccfg(2, (CODER if owned else 0) | d)
                for bit in (0, 1):
                    b.i.chn_out_bit[2] = b.i.chn_in_pin[2] = bit
                    out = await b.peek()
                    if owned and not d:
                        p0 = 0 if bit else 1
                        assert out["chn_out_pins_s2"] == p0 | ((p0 ^ 1) & diff) << 1
                    else:
                        assert out["chn_out_pins_s2"] == bit
                    decoded = int(bit == 0) if owned and d else bit
                    assert out["chn_in_bit_s2"] == decoded


@cocotb.test()
async def test_mac_chn_003_every_unit_has_a_bypass(dut):
    """MAC-CHN-003: the bypass state after `clear`, then one unit at a time on sequencer 0."""
    rng = random.Random(3)

    async def check_others(b, ss, n=200):
        for _ in range(n):
            b.i.pin_in = rng.getrandbits(16)
            for s in range(N):
                b.i.chn_out_bit[s], b.i.chn_in_pin[s] = rng.getrandbits(1), rng.getrandbits(1)
            out = await b.clock()
            for s in ss:
                assert out[f"tick_en_s{s}"] == 1 and out[f"trap_s{s}"] == 0
                assert out[f"stf_we_s{s}"] == 0
                assert out[f"chn_out_pins_s{s}"] == b.i.chn_out_bit[s]
                assert out[f"chn_in_bit_s{s}"] == b.i.chn_in_pin[s]
            assert out["mac_flags"] & 0x70 == 0

    b = await boot(dut)
    await check_others(b, range(N))
    for unit in ("tick", "timer", "crc", "stuffer", "coder", "detector"):
        b = await boot(dut)
        if unit == "tick":
            await b.setup(0, tdiv=3)
        elif unit == "timer":
            await b.setup(0, load=20)
            await b.maccfg(0, RESET)
        elif unit == "crc":
            await b.setup(0, poly=0x8005)
            await b.maccfg(0, CRC_EN)
            await b.out_bit(0, 1)
        elif unit == "stuffer":
            await b.cfg(0x67, 1)
            await b.maccfg(0, STUFF)
            await b.out_bit(0, 1)
        elif unit == "coder":
            await b.maccfg(0, CODER)
        else:
            await b.cfg(0x69, 0x10)
            await b.cfg(0x6A, 0x80)
        if unit == "detector":  # it changes no tick, pin or strobe while its pins are not SE0
            b.i.pin_in = 2
            for _ in range(20):
                out = await b.clock()
                assert all(out[f"tick_en_s{s}"] == 1 for s in range(N))
        else:
            await check_others(b, range(1, N))


@cocotb.test()
async def test_mac_chn_004_the_chain_adds_no_cycle(dut):
    """MAC-CHN-004: with no clock edge, the outputs follow the chain's inputs."""
    b = await boot(dut)
    await b.cfg(0x69, 0x10)  # DET_DP = pin 0, DET_DM = pin 1
    await b.cfg(0x6A, 0x80)
    await b.cfg(0x67, 1)
    await b.maccfg(0, STUFF | CODER)
    for bit in (0, 1, 0, 1):
        b.i.chn_out_bit[0] = bit
        assert (await b.peek())["chn_out_pins_s0"] == bit ^ 1
    await b.out_bit(0, 1)  # the stuffed bit is now due
    b.i.chn_out_bit[0] = 1
    out = await b.peek()
    assert out["stf_we_s0"] == 1 and out["chn_out_pins_s0"] & 1 == 1
    b.i.run[0] = 0  # `stf_we` follows its source in the same cycle
    assert (await b.peek())["stf_we_s0"] == 0
    b.i.run[0] = 1
    await b.clocks(2)
    await b.out_bit(0, 0)  # LV back to 0
    await b.maccfg(0, CODER | DIR)
    b.i.pin_in = 2
    for level in (0, 1, 0, 1):
        b.i.chn_in_pin[0] = level
        assert (await b.peek())["chn_in_bit_s0"] == int(level == 0)
    b.i.chn_in_pin[0] = 0
    assert (await b.peek())["chn_in_bit_s0"] == 1
    b.i.pin_in = 0  # SE0, from `pin_in` alone, turns the decode off
    b.i.chn_in[0] = 1
    assert (await b.peek())["chn_in_bit_s0"] == 0


# ---- maccfg and claims ------------------------------------------------------------------------

async def crc_moves(b, s):
    """(moved on OUT, moved on IN) for one bit of each, with `CRC_SEL` = `s`."""
    before = (await b.peek())["mac_crc"]
    await b.out_bit(s, 1)
    mid = (await b.peek())["mac_crc"]
    await b.in_bit(s, 1)
    after = (await b.peek())["mac_crc"]
    return mid != before, after != mid


@cocotb.test()
async def test_mac_cfg_001_every_value_from_every_value(dut):
    """MAC-CFG-001: 32 values from 32 prior values; `crc_en` and `dir` as written the next edge."""
    b = await boot(dut)
    await b.setup(1, poly=0x8005, init=0x1234)
    await b.setup(0, poly=0x1021, init=0xFFFF)
    await b.maccfg(1, RESET | CRC_EN)
    for prior in range(32):
        for value in range(32):
            await b.maccfg(0, prior)
            await b.maccfg(0, value)
            en, d = bool(value & CRC_EN), value & DIR
            assert await crc_moves(b, 0) == (en and not d, en and bool(d)), (prior, value)
    await b.cfg(0x6C, 1)
    assert (await b.peek())["mac_crc"] == 0x1234  # no other sequencer's state moved
    assert await crc_moves(b, 1) == (True, False)


@cocotb.test()
async def test_mac_cfg_002_reset(dut):
    """MAC-CFG-002: `reset` puts each item in its start state; `reset` = 0 keeps them."""
    b = await boot(dut)
    await b.setup(0, load=100, poly=0x8005, init=0xBEEF)
    await b.cfg(0x67, 3)
    await b.cfg(0x69, 0x10)
    await b.cfg(0x6A, 0x80)
    b.i.pin_in = 2  # J
    keep = CRC_EN | STUFF | CODER

    async def disturb():
        await b.maccfg(0, RESET | keep)
        start = b.edge
        for bit in (0, 1, 1):  # CRC moved, LV = 1, run count 2
            await b.out_bit(0, bit)
        b.i.pin_in = 1  # K: SOP
        await b.clocks(3)
        out = await b.peek()
        assert out["mac_crc"] != 0xBEEF and out["chn_out_pins_s0"] & 1 == out["chn_out_pins_s0"]
        assert flag(out, 4)
        return start

    start = await disturb()
    await b.maccfg(0, keep)  # reset = 0: nothing moves, the timer counts on
    out = await b.peek()
    b.i.chn_out_bit[0] = 1
    assert (await b.peek())["chn_out_pins_s0"] & 1 == 1 and flag(out, 4) and out["mac_crc"] != 0xBEEF
    while not (await b.peek())["trap_s0"]:
        await b.clock()
    assert b.edge + 1 == start + 100
    await b.out_bit(0, 1)  # the third 1: the run count was kept
    assert (await b.peek())["tick_en_s0"] == 0
    await b.clocks(4)

    b.i.pin_in = 2
    await b.maccfg(0, RESET)
    await b.cfg(0x6A, 0x00)
    await b.cfg(0x6A, 0x80)
    await disturb()
    await b.maccfg(0, RESET | keep)
    again = b.edge
    out = await b.peek()
    assert out["mac_crc"] == 0xBEEF and not flag(out, 4) and not flag(out, 5)
    b.i.chn_out_bit[0] = 1
    assert (await b.peek())["chn_out_pins_s0"] & 1 == 0  # LV = IDLE
    for _ in range(2):  # run count 0: two ones are no run of three
        await b.out_bit(0, 1)
        assert (await b.peek())["tick_en_s0"] == 1
    while not (await b.peek())["trap_s0"]:
        await b.clock()
    assert b.edge + 1 == again + 100  # TMR = TMR_LOAD

    # A unit another sequencer owns is untouched by either write.
    b = await boot(dut)
    await b.maccfg(1, CODER)
    await b.out_bit(1, 0)  # LV1 = 1
    for value in (RESET | CODER, CODER, RESET, 0):
        await b.maccfg(0, value)
        b.i.chn_out_bit[1] = 1
        assert (await b.peek())["chn_out_pins_s1"] == 1


@cocotb.test()
async def test_mac_cfg_003_crc_en(dut):
    """MAC-CFG-003: bits toggled in and out of the CRC."""
    b = await boot(dut)
    await b.setup(0, poly=0x8005, init=0xFFFF)
    await b.maccfg(0, RESET)
    rng = random.Random(5)
    taken = []
    for _ in range(60):
        en, bit = rng.getrandbits(1), rng.getrandbits(1)
        await b.maccfg(0, CRC_EN * en)
        await b.out_bit(0, bit)
        taken += [bit] * en
    assert 10 < len(taken) < 50
    assert (await b.peek())["mac_crc"] == crc_of(taken, 0x8005, 0xFFFF, 0)


async def six_ones(b, s):
    seen = []
    for _ in range(6):
        await b.out_bit(s, 1)
        seen.append((await b.peek())[f"tick_en_s{s}"])
    return seen


@cocotb.test()
async def test_mac_cfg_004_stuff_en(dut):
    """MAC-CFG-004: only the owner's ones stall."""
    b = await boot(dut)
    await b.cfg(0x67, 6)
    await b.maccfg(0, STUFF)
    assert await six_ones(b, 1) == [1] * 6
    assert await six_ones(b, 0) == [1] * 5 + [0]
    await b.clocks(3)
    await b.maccfg(0, 0)
    assert await six_ones(b, 0) == [1] * 6


@cocotb.test()
async def test_mac_cfg_005_coder_en(dut):
    """MAC-CFG-005: the owner's 0 toggles the line; another's drives 0."""
    b = await boot(dut)
    await b.maccfg(0, CODER)
    levels = [await b.out_bit(0, 0) for _ in range(4)]
    assert levels == [1, 0, 1, 0]
    await b.out_bit(0, 0)
    assert await b.out_bit(1, 0) == 0
    assert await b.out_bit(0, 1) == 1
    await b.maccfg(0, 0)
    assert await b.out_bit(0, 0) == 0


@cocotb.test()
async def test_mac_cfg_006_dir(dut):
    """MAC-CFG-006: the CRC moves on the chosen direction only."""
    b = await boot(dut)
    await b.setup(0, poly=0x1021, init=0xFFFF)
    for d in (0, 1):
        await b.maccfg(0, RESET | CRC_EN | d)
        assert await crc_moves(b, 0) == (not d, bool(d))


@cocotb.test()
async def test_mac_clm_001_claim_patterns(dut):
    """MAC-CLM-001: four requests against each unit free, the requester's and another's."""
    states = (None, 1, 0)  # requester is sequencer 1
    for request in (0, STUFF, CODER, STUFF | CODER):
        for stf in states:
            for cod in states:
                b = await boot(dut)
                await b.cfg(0x67, 1)
                for who in (0, 1):
                    keep = STUFF * (stf == who) | CODER * (cod == who)
                    if keep:
                        await b.maccfg(who, keep)
                await b.maccfg(1, request)
                assert (await b.peek())["tick_en_s1"] == 1  # never blocks
                refused = bool((request & STUFF and stf == 0) or (request & CODER and cod == 0))
                want = []
                for u, who in ((CODER, cod), (STUFF, stf)):
                    if who == 1 and not request & u:
                        who = None  # released, refused or not
                    elif who is None and request & u and not refused:
                        who = 1
                    want.append([] if who is None else [who])
                assert (await b.peek())["claim_ref_s1"] == refused
                got = [await coder_owners(b), await stuffer_owners(b)]
                assert got == want, (request, stf, cod, got, want)


@cocotb.test()
async def test_mac_clm_002_two_claims_at_one_edge(dut):
    """MAC-CLM-002: ascending index, refusals deny nothing, releases are not seen."""
    both = STUFF | CODER

    async def together(writes):
        b = await boot(dut)
        await b.cfg(0x67, 1)
        for s, v in writes:
            b.put_maccfg(s, v)
        await b.clock()
        return b

    async def refs(b):
        out = await b.peek()
        return [out[f"claim_ref_s{s}"] for s in range(N)]

    b = await together([(0, both), (1, both)])
    assert await refs(b) == [0, 1, 0, 0]
    assert await coder_owners(b) == [0] and await stuffer_owners(b) == [0]

    b = await together([(0, STUFF), (1, both), (2, CODER)])
    assert await refs(b) == [0, 1, 0, 0]
    assert await coder_owners(b) == [2] and await stuffer_owners(b) == [0]

    for releaser, claimer in ((0, 1), (3, 1)):
        b = await boot(dut)
        await b.maccfg(releaser, CODER)
        b.put_maccfg(releaser, 0)
        b.put_maccfg(claimer, CODER)
        await b.clock()
        assert (await b.peek())[f"claim_ref_s{claimer}"] == 1
        assert await coder_owners(b) == []


@cocotb.test()
async def test_mac_clm_003_refusal_is_reported(dut):
    """MAC-CLM-003: `REF<s>` and `mac_flags[7]`."""
    b = await boot(dut)
    await b.maccfg(0, CODER)
    assert not flag(await b.peek(), 7)
    await b.maccfg(1, CODER)
    out = await b.peek()
    assert [out[f"claim_ref_s{s}"] for s in range(N)] == [0, 1, 0, 0] and flag(out, 7)
    await b.maccfg(2, STUFF)  # granted
    out = await b.peek()
    assert out["claim_ref_s1"] == 1 and flag(out, 7)
    await b.maccfg(1, 0)  # requests nothing
    out = await b.peek()
    assert out["claim_ref_s1"] == 0 and not flag(out, 7)
    await b.maccfg(1, CODER)
    await b.maccfg(0, 0)
    assert (await b.peek())["claim_ref_s1"] == 1  # another's release does not clear it
    await b.maccfg(1, CODER)  # granted
    assert (await b.peek())["claim_ref_s1"] == 0


@cocotb.test()
async def test_mac_clm_004_release(dut):
    """MAC-CLM-004: exactly three releases."""
    async def owned():
        b = await boot(dut)
        await b.cfg(0x67, 1)
        await b.setup(2, load=3)
        await b.maccfg(2, STUFF | CODER)
        return b

    for how in ("write", "srst", "clear"):
        b = await owned()
        if how == "write":
            await b.maccfg(2, 0)
        elif how == "srst":
            b.i.srst[2] = 1
            await b.clock()
        else:
            b.i.clear = 1
            await b.clock()
            await b.cfg(0x67, 1)
        assert await coder_owners(b) == [] and await stuffer_owners(b) == [], how

    b = await owned()
    for s in (0, 1, 3):
        for value in range(32):
            await b.maccfg(s, value & ~DIR)
    b.i.run[2] = 0
    await b.clocks(5)
    b.i.run[2] = 1
    await b.maccfg(2, RESET | STUFF | CODER)  # arm
    await b.clocks(5)  # trap
    assert await coder_owners(b) == [2] and await stuffer_owners(b) == [2]

    b = await boot(dut)  # released one while refused the other
    await b.cfg(0x67, 1)
    await b.maccfg(0, CODER)
    await b.maccfg(1, STUFF)
    await b.maccfg(1, CODER)
    assert (await b.peek())["claim_ref_s1"] == 1
    assert await coder_owners(b) == [0] and await stuffer_owners(b) == []


@cocotb.test()
async def test_mac_clm_005_new_owner_finds_a_clean_unit(dut):
    """MAC-CLM-005: LV, run count and STFERR start clean; an owner's re-claim keeps them."""
    b = await boot(dut)
    await b.cfg(0x67, 3)
    await b.maccfg(0, STUFF | CODER)
    for bit in (0, 1, 1):
        await b.out_bit(0, bit)
    await b.maccfg(0, STUFF | CODER)  # re-claim: LV = 1 and the pending stall stay
    b.i.chn_out_bit[0] = 1
    assert (await b.peek())["chn_out_pins_s0"] == 1
    await b.out_bit(0, 1)
    assert (await b.peek())["tick_en_s0"] == 0
    await b.clocks(3)
    for bit in (0, 1, 1):  # run count 2, LV toggled
        await b.out_bit(0, bit)
    await b.maccfg(0, 0)
    await b.maccfg(1, STUFF | CODER)
    b.i.chn_out_bit[1] = 1
    assert (await b.peek())["chn_out_pins_s1"] == 0  # LV = IDLE
    seen = []
    for _ in range(3):
        await b.out_bit(1, 1)
        seen.append((await b.peek())["tick_en_s1"])
    assert seen == [1, 1, 0]


@cocotb.test()
async def test_mac_clm_006_one_coder(dut):
    """MAC-CLM-006: while one sequencer owns the coder every other claim is refused.

    The one-instance half: `golem.v` has one `golem_mac` module and no unit submodule; a flat
    netlist shows no more, so ownership is checked at every edge instead."""
    b = await boot(dut)
    await b.maccfg(2, CODER)
    rng = random.Random(6)
    for _ in range(100):
        s = rng.choice((0, 1, 3))
        await b.maccfg(s, CODER | (rng.getrandbits(5) & ~CODER & ~STUFF & ~DIR))
        assert (await b.peek())[f"claim_ref_s{s}"] == 1
        assert await coder_owners(b) == [2]

