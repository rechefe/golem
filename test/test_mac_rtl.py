# SPDX-License-Identifier: Apache-2.0
"""golem_mac (spec/mac.md, MAC-*) at its own ports, issue #280.

Every test runs in lockstep with `mac_model` (`Bench.peek` compares every output, every cycle)
and, on top of it, asserts its requirement's Acceptance values as literals read from the design.
"""

from __future__ import annotations

import itertools
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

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


async def write_from_park(b, writes):
    """`maccfg` writes `{s: value}` at the first running edge, a tick edge (MAC-CLK-003)."""
    b.i.run = [0] * N
    await b.clock()
    b.i.run = [1] * N
    for s, value in writes.items():
        b.put_maccfg(s, value)
    await b.clock()


def flag(out, k):
    return out["mac_flags"] >> k & 1


async def ticks(b, s, n):
    """Lets `n` tick edges of `s` pass with no instruction."""
    for _ in range(n):
        await b.to_tick(s)
        await b.clock()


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

    # In SE0, with and without an `IN` at the edge, and for each way the detector is not `s`'s.
    for det_en, det_src in ((1, 2), (0, 2), (1, 1)):
        b = await boot(dut)
        await b.cfg(0x69, 0x10)  # DET_DP = pin 0, DET_DM = pin 1
        await b.cfg(0x6A, det_en << 7 | det_src)
        await b.maccfg(2, CODER | DIR)
        raw = det_en and det_src == 2
        for lv, level, chn_in in itertools.product((0, 1), repeat=3):
            b.i.pin_in = 2  # not SE0, so the sample sets LV
            await b.in_bit(2, lv)
            b.i.chn_in_pin[2] = lv
            assert (await b.peek())["chn_in_bit_s2"] == 1, "LV is not the value set up"
            b.i.pin_in = 0
            await b.to_tick(2)
            b.i.chn_in[2], b.i.chn_in_pin[2] = chn_in, level
            got = (await b.clock())["chn_in_bit_s2"]
            assert got == (level if raw else int(level == lv)), (det_en, det_src, lv, level, chn_in)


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
        b.i.chn_out_bit[0] = 1
        out = await b.peek()
        assert out["mac_crc"] != 0xBEEF and out["chn_out_pins_s0"] & 1 == 1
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
    await b.cfg(0x67, 1)
    await b.maccfg(0, STUFF | DIR)
    await b.in_bit(0, 1)
    b.i.chn_in_pin[0] = 1  # a stuffed 1
    await b.clocks(3)
    assert flag(await b.peek(), 6)
    await b.maccfg(0, STUFF | DIR)  # re-claim
    assert flag(await b.peek(), 6)
    await b.maccfg(0, 0)
    await b.maccfg(1, STUFF)
    assert not flag(await b.peek(), 6)

    b = await boot(dut)
    await b.cfg(0x67, 3)
    await b.maccfg(0, STUFF | CODER)
    for bit in (0, 1, 1):
        await b.out_bit(0, bit)
    await b.maccfg(0, STUFF | CODER)  # re-claim: LV = 1 and run count 2 stay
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


# ---- time base ---------------------------------------------------------------------------------

async def tick_edges(b, s, n):
    """The next `n` edges at which `tick_en` of `s` is 1."""
    edges = []
    while len(edges) < n:
        if (await b.clock())[f"tick_en_s{s}"]:
            edges.append(b.edge)
    return edges


def gaps(edges):
    return [y - x for x, y in zip(edges, edges[1:])]


async def divider(dut, tdiv, frac=0):
    b = await boot(dut, run=0)
    await b.setup(0, tdiv=tdiv, frac=frac)
    b.i.run[0] = 1
    return b


@cocotb.test()
async def test_mac_clk_001_fractional_divider(dut):
    """MAC-CLK-001: period `I + F/256`, the accumulator's carry, and writes to and from 0."""
    b = await divider(dut, 4)
    assert gaps(await tick_edges(b, 0, 20)) == [4] * 19
    b = await divider(dut, 52, 21)
    g = gaps(await tick_edges(b, 0, 300))
    assert set(g) == {52, 53}
    assert all(sum(g[k:k + 256]) == 13333 for k in range(len(g) - 255))
    b = await divider(dut, 0, 200)
    assert gaps(await tick_edges(b, 0, 20)) == [1] * 19

    b = await divider(dut, 0, 128)
    await b.clocks(5)
    await b.cfg(0x52, 4)
    g = gaps(await tick_edges(b, 0, 9))  # the first tick is the one that reads 4
    assert g == [4, 5] * 4, g
    await b.cfg(0x52, 0)
    await b.clocks(10)
    assert gaps(await tick_edges(b, 0, 10)) == [1] * 9

    # 4 -> 0 -> 4 inside one period: ACC is not cleared, and 128 stays in it.
    b = await divider(dut, 4, 128)
    await tick_edges(b, 0, 3)  # the third tick left ACC = 128
    await b.cfg(0x52, 0)
    await b.cfg(0x52, 4)
    g = gaps(await tick_edges(b, 0, 9))
    assert g == [5, 4] * 4, g


@cocotb.test()
async def test_mac_clk_003_where_the_phase_starts(dut):
    """MAC-CLK-003: the first running edge is a tick, after `clear` and after any park."""
    b = await divider(dut, 12, 0)
    await b.clock()
    e = b.edge
    assert b.out["tick_en_s0"] == 1
    assert await tick_edges(b, 0, 2) == [e + 12, e + 24]
    for before, parked in ((1, 1), (5, 3), (11, 40), (12, 2)):
        await tick_edges(b, 0, 1)
        await b.clocks(before)
        b.i.run[0] = 0
        await b.clocks(parked)
        b.i.run[0] = 1
        await b.clock()
        e = b.edge
        assert b.out["tick_en_s0"] == 1
        assert await tick_edges(b, 0, 2) == [e + 12, e + 24]


async def resync(dut, p, stop_divider=False):
    """A sample, then a transition seen at edge `t` with `PH` = `p` after it. The raw ticks'
    offsets from `t`, up to the 16th edge."""
    b = await divider(dut, 4)
    await b.setup(0, bt=7, rs=3)
    await b.maccfg(0, DIR)
    await b.in_bit(0, 0)
    await tick_edges(b, 0, p)  # `PH` = `p`, saturating at `B` = 8
    await b.clock()
    b.i.pin_in = 1 << 3
    await b.clock()  # edge t
    t, seen = b.edge, []
    if stop_divider:
        b.i.cfg_addr, b.i.cfg_wdata, b.i.cfg_we = 0x52, 0, 1  # read as 0 from edge t+2 on
    for k in range(1, 18):
        if (await b.clock())["tick_en_s0"]:
            seen.append(b.edge - t)
    return seen


@cocotb.test()
async def test_mac_clk_004_resync(dut):
    """MAC-CLK-004: the Acceptance's ticks for `p` = 2, 4, 6, 8, and 7 with the divider stopped."""
    cases = {
        2: [1, 2, 4, 8, 12, 16],
        6: [12, 16],
        4: [4, 8, 12, 16],
        8: [4, 8, 12, 16],
    }
    for p, want in cases.items():
        got = [k for k in await resync(dut, p) if k <= 16]
        assert got == want, (p, got)
    got = await resync(dut, 7, stop_divider=True)
    assert got == list(range(5, 18)), got


@cocotb.test()
async def test_mac_clk_006_tick_en_reads_no_input(dut):
    """MAC-CLK-006: no input of the cycle reaches `tick_en` (lockstep checks the conjunction)."""
    b = await boot(dut)
    await b.setup(0, tdiv=3, bt=1, rs=0, load=11)
    await b.cfg(0x67, 1)
    await b.maccfg(0, RESET | STUFF)
    await b.out_bit(0, 1)
    rng = random.Random(9)
    seen = set()
    for _ in range(60):
        before = (await b.peek())["tick_en_s0"]
        seen.add(before)
        for name in ("clear", "cfg_we", "pin_in", "cfg_addr", "cfg_wdata"):
            getattr(dut, name).value = rng.getrandbits(1)
        for s in range(N):
            for name in ("run", "srst", "maccfg_we", "chn_out", "chn_out_bit", "chn_in",
                         "chn_in_pin"):
                getattr(dut, f"{name}_s{s}").value = rng.getrandbits(1)
            getattr(dut, f"maccfg_data_s{s}").value = rng.getrandbits(5)
        await Timer(1, unit="ns")
        assert [b.get(f"tick_en_s{s}") for s in range(N)] == [before, 1, 1, 1]
        b.driven = {}
        await b.clock()
    assert seen == {0, 1}


# ---- detector ----------------------------------------------------------------------------------

J_PINS, K_PINS, SE0_PINS = 2, 1, 0  # D+ = pin 0, D- = pin 1, IDLE = 0


async def detector(dut, *, tdiv=0, bt=7, eop_len=10, src=0):
    b = await boot(dut)
    await b.setup(src, tdiv=tdiv, bt=bt, rs=0)
    await b.cfg(0x69, 0x10)
    await b.cfg(0x6A, 0x80 | src)
    await b.cfg(0x6B, eop_len)
    b.i.pin_in = J_PINS
    await b.clocks(3)
    return b


@cocotb.test()
async def test_mac_clk_002_sop(dut):
    """MAC-CLK-002: a USB SYNC at 32 cycles a bit."""
    b = await detector(dut, tdiv=4)
    await b.maccfg(0, RESET | STUFF | CODER | DIR)
    await b.clocks(100)
    for level in (K_PINS, J_PINS) * 3:
        b.i.pin_in = level
        for _ in range(32):
            assert not flag(await b.clock(), 4)
    b.i.pin_in = K_PINS
    assert not flag(await b.clock(), 4)  # edge t
    for k in range(1, 50):
        assert flag(await b.clock(), 4) == (k == 49), k
    await b.to_tick(0)
    assert await b.in_bit(0, 1) == 1  # LV took D+ = 1, the level of K
    await b.maccfg(0, RESET | STUFF | CODER | DIR)
    assert not flag(await b.peek(), 4)
    for level in (J_PINS, K_PINS, K_PINS, J_PINS, K_PINS, K_PINS, K_PINS):
        b.i.pin_in = level
        for _ in range(32):
            assert not flag(await b.clock(), 4)

    # USB counts SYNC's last 1: after SOP the run count is 1, so five more ones stall.
    b = await detector(dut, bt=0)
    await b.cfg(0x67, 6)
    await b.maccfg(0, STUFF | CODER | DIR)
    b.i.pin_in = K_PINS
    await b.clocks(3)
    assert flag(await b.peek(), 4)
    seen = []
    for _ in range(5):
        assert await b.in_bit(0, 1) == 1
        seen.append((await b.peek())["tick_en_s0"])
    assert seen == [1, 1, 1, 1, 0]


@cocotb.test()
async def test_mac_clk_005_eop(dut):
    """MAC-CLK-005: one EOP per stretch of SE0, and a reset of `q` ends the stretch."""
    for length, want in ((9, 0), (10, 0), (11, 1), (16, 1), (1000, 1)):
        b = await detector(dut)
        rises, before = 0, 0
        for k in range(length + 20):
            b.i.pin_in = SE0_PINS if k < length else J_PINS
            now = flag(await b.clock(), 5)
            rises += now and not before
            before = now
        assert rises == want, (length, rises)

    b = await detector(dut)
    b.i.pin_in = SE0_PINS
    await b.clocks(20)
    assert flag(await b.peek(), 5)
    await b.maccfg(0, RESET)
    for _ in range(100):
        assert not flag(await b.clock(), 5)
    # A longer EOP_LEN, not yet reached, gives no second one; DET_EN = 0 ends no stretch.
    b = await detector(dut)
    b.i.pin_in = SE0_PINS
    await b.clocks(20)
    assert flag(await b.peek(), 5)
    await b.maccfg(0, RESET)
    await b.cfg(0x6B, 40)
    await b.cfg(0x6A, 0)
    await b.cfg(0x6A, 0x80)
    assert b.m.lc < 40
    for _ in range(100):
        assert not flag(await b.clock(), 5)
    assert b.m.lc == 63  # LC passed the new EOP_LEN inside the stretch

    b = await detector(dut, tdiv=4)
    b.i.pin_in = SE0_PINS
    await b.clocks(60)
    assert flag(await b.peek(), 5)
    b.i.srst[1] = 1
    await b.clock()
    for _ in range(45):
        assert flag(await b.clock(), 5)
    b.i.srst[0] = 1
    await b.clock()  # edge e
    e = b.edge
    for _ in range(37):
        assert not flag(await b.clock(), 5), b.edge - e
    assert flag(await b.clock(), 5) and b.edge == e + 38
    await b.maccfg(0, RESET)
    b.i.srst[1] = 1
    await b.clock()
    for _ in range(60):
        assert not flag(await b.clock(), 5)


@cocotb.test()
async def test_mac_clk_007_se0_sample_is_not_data(dut):
    """MAC-CLK-007: a chain bit in SE0 leaves the CRC, LV and run count; with `DET_EN` = 0 not."""
    for det_en in (1, 0):
        b = await detector(dut, bt=0, eop_len=0)
        await b.setup(0, poly=0x8005, init=0xFFFF)
        await b.cfg(0x6A, det_en << 7)
        await b.cfg(0x67, 3)
        await b.maccfg(0, RESET | CRC_EN | STUFF | CODER | DIR)
        await b.in_bit(0, 1)  # LV = 1, decoded 0
        await b.in_bit(0, 1)
        await b.in_bit(0, 1)  # run count 2
        crc = (await b.peek())["mac_crc"]
        b.i.pin_in = SE0_PINS
        taken = [await b.in_bit(0, 0), await b.in_bit(0, 0)]
        after = (await b.peek())["mac_crc"]
        b.i.pin_in = J_PINS
        if det_en:
            assert taken == [0, 0] and after == crc
            assert await b.in_bit(0, 1) == 1  # LV still 1, run count still 2: this is the third
            assert (await b.peek())["tick_en_s0"] == 0
        else:
            assert after != crc and taken == [0, 1]


@cocotb.test()
async def test_mac_clk_007_se0_stuffed_bit(dut):
    """MAC-CLK-007: a stuffed bit received in SE0 sets no `STFERR` and leaves `LV`."""
    for det_en in (1, 0):
        for level in (0, 1):  # `LV` = 0: a level of 0 would decode to 1, one of 1 would move `LV`
            b = await detector(dut, bt=7, eop_len=0)
            await b.cfg(0x6A, det_en << 7)
            await b.cfg(0x67, 1)
            await b.maccfg(0, RESET | STUFF | CODER | DIR)
            assert await b.in_bit(0, 0) == 1  # completes the run: r(B) is 8 edges on
            b.i.chn_in_pin[0] = level ^ 1
            await b.clocks(7)
            b.i.pin_in, b.i.chn_in_pin[0] = SE0_PINS, level
            assert b.m.stall == ("pending", 0) and b.m.raw(0)  # this edge is r(B)
            await b.clock()
            b.i.pin_in, b.i.chn_in_pin[0] = J_PINS, level ^ 1
            await b.clocks(10)
            assert flag(await b.peek(), 6) == (not det_en and level == 0)
            assert await b.in_bit(0, 0) == bool(det_en or level == 0)


@cocotb.test()
async def test_mac_clk_007_se0_sample_restarts_the_phase(dut):
    """MAC-CLK-007: a sample in SE0 makes `PH` 0, seen through a resync with `p` = 2."""
    for stuffed in (0, 1):
        b = await divider(dut, 4)
        await b.setup(0, bt=7, rs=3)
        await b.cfg(0x69, 0x10)  # D+ = pin 0, D- = pin 1
        await b.cfg(0x6A, 0x80)
        await b.cfg(0x67, 1)
        await b.maccfg(0, DIR | STUFF * stuffed)
        await tick_edges(b, 0, 10)  # `PH` saturated at `B`
        if stuffed:
            b.i.pin_in = J_PINS
            await b.in_bit(0, 1)  # edge k, completes the run; r(n) = k + 4n
            await b.clocks(31)
            b.i.pin_in = SE0_PINS
            assert b.m.stall == ("pending", 0) and b.m.raw(0)  # this edge is r(B)
            await b.clock()
            await b.clocks(8)  # r(B+1), r(B+2), both inside the stall
        else:
            b.i.pin_in = SE0_PINS
            await b.in_bit(0, 1)
            await tick_edges(b, 0, 2)
        await b.clock()
        b.i.pin_in = 1 << 3  # still SE0
        await b.clock()  # edge t
        t, seen = b.edge, []
        for _ in range(28):
            if (await b.clock())["tick_en_s0"]:
                seen.append(b.edge - t)
        # Owed ticks at t+1 and t+2; in the stuffed case the stall takes five raw ticks first.
        assert seen == ([16, 20, 24, 28] if stuffed else [1, 2, 4, 8, 12, 16, 20, 24, 28]), seen


@cocotb.test()
async def test_mac_clk_008_what_clears_sop_and_eop(dut):
    """MAC-CLK-008: each clear, the event beating a `reset` at its own edge."""
    async def both(dut):
        b = await detector(dut, bt=0, eop_len=3)
        b.i.pin_in = K_PINS
        await b.clocks(3)
        assert flag(await b.peek(), 4) and not flag(await b.peek(), 5)
        return b

    for eop in (0, 1):
        for how in ("reset", "det_en", "srst", "clear"):
            b = await both(dut)
            if eop:
                b.i.pin_in = SE0_PINS
                await b.clocks(6)
                assert flag(await b.peek(), 5) and not flag(await b.peek(), 4)
            if how == "reset":
                await b.maccfg(1, RESET)
                assert (await b.peek())["mac_flags"] & 0x30
                await b.maccfg(0, RESET)
            elif how == "det_en":
                await b.cfg(0x6A, 0)
                await b.clock()
            elif how == "srst":
                b.i.srst[0] = 1
                await b.clock()
            else:
                b.i.clear = 1
                await b.clock()
            assert (await b.peek())["mac_flags"] & 0x30 == 0, how

    b = await detector(dut, bt=0)
    b.i.pin_in = K_PINS
    await b.clock()  # the transition
    b.put_maccfg(0, RESET)
    await b.clock()  # the start of packet and the write at one edge
    assert flag(await b.peek(), 4)
    # ACT outlives a `reset`: no new SOP until an end of packet.
    await b.maccfg(0, RESET)
    for level in (J_PINS, J_PINS, K_PINS, K_PINS, K_PINS):
        b.i.pin_in = level
        assert not flag(await b.clock(), 4)


@cocotb.test()
async def test_mac_clk_008_the_event_wins(dut):
    """MAC-CLK-008: a `reset`, a claim or a chain bit at the SOP's edge, a `reset` at the EOP's."""
    for what in ("reset", "claim", 0, 1):  # 0, 1: the level an `IN` samples at that edge
        b = await detector(dut, bt=0, eop_len=3)
        await b.cfg(0x67, 6)
        if what != "claim":
            await b.maccfg(0, STUFF | CODER | DIR)
        b.i.pin_in = K_PINS
        await b.clock()  # the transition
        if what == "reset":
            b.put_maccfg(0, RESET | STUFF | CODER | DIR)
        elif what == "claim":
            b.put_maccfg(0, STUFF | CODER | DIR)
        else:
            b.i.chn_in[0], b.i.chn_in_pin[0] = 1, what
        assert not flag(await b.peek(), 4)
        await b.clock()  # the start of packet
        assert flag(await b.peek(), 4), what
        seen = []
        for _ in range(5):
            assert await b.in_bit(0, 1) == 1, what  # LV = D+ = 1
            seen.append((await b.peek())["tick_en_s0"])
        assert seen == [1, 1, 1, 1, 0], (what, seen)  # run count 1

    b = await detector(dut, bt=0, eop_len=3)
    b.i.pin_in = SE0_PINS
    await b.clocks(3)  # LC = 2
    b.put_maccfg(0, RESET)
    assert not flag(await b.peek(), 5)
    await b.clock()  # the end of packet
    assert flag(await b.peek(), 5)


# ---- CRC ---------------------------------------------------------------------------------------

async def crc_run(b, bits, *, poly, init, refin, res=0):
    await b.setup(0, crc=refin, poly=poly, init=init, res=res)
    await b.maccfg(0, RESET | CRC_EN)
    for bit in bits:
        await b.out_bit(0, bit)
    return (await b.peek())["mac_crc"]


@cocotb.test()
async def test_mac_crc_001_the_step(dut):
    """MAC-CRC-001: the Acceptance's four vectors."""
    b = await boot(dut)
    lsb, msb = bits_lsb(CHECK), bits_msb(CHECK)
    assert await crc_run(b, lsb, poly=0xA001, init=0xFFFF, refin=1) == 0x4B37
    assert await crc_run(b, lsb, poly=0x8005, init=0xFFFF, refin=0) == 0xECD2
    assert await crc_run(b, msb, poly=0x1021, init=0, refin=0) == 0x31C3
    assert await crc_run(b, lsb, poly=0x0014, init=0x001F, refin=1) == 0x0006


@cocotb.test()
async def test_mac_crc_002_initial_value(dut):
    """MAC-CRC-002: `CRC_INIT` is loaded by a `reset` write and by nothing else."""
    b = await boot(dut)
    await b.setup(0, init=0x1234)
    assert (await b.peek())["mac_crc"] == 0
    for value in (0, CRC_EN, CODER, 0):
        await b.maccfg(0, value)
        assert (await b.peek())["mac_crc"] == 0
    for value in (RESET, RESET | CRC_EN):
        await b.setup(0, init=0x1234 + value)
        await b.maccfg(1, RESET)  # another's
        assert (await b.peek())["mac_crc"] != 0x1234 + value
        await b.maccfg(0, value)
        assert (await b.peek())["mac_crc"] == 0x1234 + value
    await b.setup(0, init=0xAAAA)
    await b.clocks(20)
    assert (await b.peek())["mac_crc"] == 0x1234 + RESET + CRC_EN


@cocotb.test()
async def test_mac_crc_003_mac_crc(dut):
    """MAC-CRC-003: reflect and complement, zero-extended, of the sequencer `CRC_SEL` names."""
    b = await boot(dut)
    for s, init in enumerate((0x4B37, 0x0001, 0x00F0, 0x8000)):
        await b.setup(s, init=init)
        await b.maccfg(s, RESET)
    for xorout, refout, want in ((0, 0, 0x4B37), (0, 1, 0xECD2), (1, 0, 0xB4C8), (1, 1, 0x132D)):
        await b.setup(0, crc=xorout << 2 | refout << 1)
        assert (await b.peek())["mac_crc"] == want
    await b.setup(0, crc=0)
    for s, want in enumerate((0x4B37, 0x0001, 0x00F0, 0x8000)):
        await b.cfg(0x6C, s)
        assert (await b.peek())["mac_crc"] == want


@cocotb.test()
async def test_mac_crc_004_residue_match(dut):
    """MAC-CRC-004: payload plus complemented CRC leaves the residue; a flipped bit does not."""
    b = await boot(dut)
    payload = bits_lsb(b"Golem")
    cases = (  # poly, init, refin, width, residue
        (0xA001, 0xFFFF, 1, 16, 0xB001),
        (0x0014, 0x001F, 1, 5, 0x0006),
        (0x8005, 0xFFFF, 0, 16, 0x800D),
        (0x2800, 0xF800, 0, 5, 0x6000),
    )
    for poly, init, refin, width, residue in cases:
        r = crc_of(payload, poly, init, refin)
        if refin:
            tail = [(r >> k & 1) ^ 1 for k in range(width)]
        else:
            tail = [(r >> (15 - k) & 1) ^ 1 for k in range(width)]
        good = payload + tail
        await crc_run(b, good, poly=poly, init=init, refin=refin, res=residue)
        out = await b.peek()
        assert out["mac_crc"] == residue and flag(out, 0), hex(residue)
        await b.setup(0, crc=refin | 6)  # REFOUT and XOROUT do not reach the flag
        assert flag(await b.peek(), 0)
        for flip in (0, 17, len(good) - 1):
            bad = list(good)
            bad[flip] ^= 1
            await crc_run(b, bad, poly=poly, init=init, refin=refin, res=residue)
            assert not flag(await b.peek(), 0)


@cocotb.test()
async def test_mac_crc_005_width(dut):
    """MAC-CRC-005 at `CRC_W` = 16: 16-bit registers, and `0x61` ... `0x66` reserved.

    The `CRC_W` = 32 half is `test_mac_crc32_rtl.py`."""
    b = await boot(dut)
    await b.setup(0, poly=0xA001, init=0xFFFF, res=0x4B37)
    await b.cfg(0x61, *[0xFF] * 6)
    await b.maccfg(0, RESET | CRC_EN)
    assert (await b.peek())["mac_crc"] == 0xFFFF
    await b.setup(0, crc=1)
    for bit in bits_lsb(CHECK):
        await b.out_bit(0, bit)
    out = await b.peek()
    assert out["mac_crc"] == 0x4B37 and flag(out, 0)


# ---- stuffer -----------------------------------------------------------------------------------

async def stuffed_run(dut, tdiv=1, value=STUFF):
    """`STF_LEN` = 6, `B` = 8, `OUT` every 8 raw ticks. Returns the bench at the edge `e+40`."""
    b = await boot(dut)
    await b.setup(0, tdiv=tdiv, bt=7)
    await b.cfg(0x67, 6)
    await b.maccfg(0, value)
    for k in range(6):
        if k:
            await ticks(b, 0, 7)
        await b.out_bit(0, 1)
    return b


@cocotb.test()
async def test_mac_stf_001_stall_of_one_bit_time(dut):
    """MAC-STF-001: the Acceptance's edges, for `TDIV_INT` = 1 and 4 and across a park."""
    b = await stuffed_run(dut)
    e40 = b.edge
    for k in range(1, 16):
        out = await b.clock()
        assert out["tick_en_s0"] == (k < 8) and out["stf_we_s0"] == (k == 8), k
    await b.clock()
    assert b.out["tick_en_s0"] == 1 and b.edge == e40 + 16

    b = await stuffed_run(dut, tdiv=4)
    e = b.edge
    raw = 0
    while raw < 16:
        out = await b.clock()
        if (b.edge - e) % 4:
            assert out["tick_en_s0"] == 0 and out["stf_we_s0"] == 0
            continue
        raw += 1
        assert out["tick_en_s0"] == (raw < 8 or raw == 16), raw
        assert out["stf_we_s0"] == (raw == 8), raw

    b = await stuffed_run(dut)
    await b.clocks(7)
    b.i.run[0] = 0
    for _ in range(10):  # edges e+48 to e+57
        out = await b.clock()
        assert out["tick_en_s0"] == 0 and out["stf_we_s0"] == 0
    b.i.run[0] = 1
    for k in range(58, 67):
        out = await b.clock()
        assert out["stf_we_s0"] == (k == 58) and out["tick_en_s0"] == (k == 66), k

    # A second run completing before r(B) restarts the count.
    b = await boot(dut)
    await b.setup(0, bt=7)
    await b.cfg(0x67, 1)
    await b.maccfg(0, STUFF)
    await b.out_bit(0, 1)
    await ticks(b, 0, 3)
    await b.out_bit(0, 1)
    seen = [(await b.clock())["stf_we_s0"] for _ in range(20)]
    assert seen == [0] * 7 + [1] + [0] * 12


@cocotb.test()
async def test_mac_stf_001_bt_is_read_twice(dut):
    """MAC-STF-001: `BT` is read at `k` and at `r(B)`; a write at another time moves nothing."""
    # The edge after `k` at which `BT` = 1 is written, and the edges withheld.
    for at, stall in ((2, range(8, 10)), (8, range(8, 16)), (10, range(8, 16))):
        b = await boot(dut)
        await b.setup(0, bt=7)
        await b.cfg(0x67, 1)
        await b.maccfg(0, STUFF)
        await b.out_bit(0, 1)  # edge k
        for n in range(1, 24):
            if n == at:
                b.i.cfg_addr, b.i.cfg_wdata, b.i.cfg_we = 0x55, 1, 1
            out = await b.clock()
            assert out["stf_we_s0"] == (n == 8), (at, n)
            assert out["tick_en_s0"] == (n not in stall), (at, n)


@cocotb.test()
async def test_mac_stf_002_what_completes_a_run(dut):
    """MAC-STF-002: the 6th and 12th of twelve ones, broken runs, 5 and 0."""
    async def completes(stf_len, bits):
        b = await boot(dut)
        await b.cfg(0x67, stf_len)
        await b.maccfg(0, STUFF)
        at = []
        for k, bit in enumerate(bits, 1):
            await b.out_bit(0, bit)
            if not (await b.peek())["tick_en_s0"]:
                at.append(k)
        return at

    assert await completes(6, [1] * 12) == [6, 12]
    assert await completes(6, [1, 1, 1, 1, 1, 0] * 4) == []
    assert await completes(5, [1] * 9) == [5]
    assert await completes(0, [1] * 40) == []

    # The count stops at 7 and `STF_LEN` is read at each bit.
    b = await boot(dut)
    await b.maccfg(0, STUFF)
    for _ in range(20):
        await b.out_bit(0, 1)
    await b.cfg(0x67, 7)
    await b.out_bit(0, 1)
    assert (await b.peek())["tick_en_s0"] == 0


@cocotb.test()
async def test_mac_stf_003_transmitting_a_stuffed_bit(dut):
    """MAC-STF-003: a coded 0 on the pins at `r(B)`, not taken by the CRC."""
    b = await stuffed_run(dut, value=STUFF | CODER | CRC_EN)
    level = 0  # six ones from LV = 0 leave the line where it was
    crc = (await b.peek())["mac_crc"]
    for k in range(1, 17):
        out = await b.clock()
        assert out["mac_crc"] == crc
        assert out["stf_we_s0"] == (k == 8)
        if k == 8:
            assert out["chn_out_pins_s0"] & 1 == level ^ 1


@cocotb.test()
async def test_mac_stf_004_receiving_a_stuffed_bit(dut):
    """MAC-STF-004: the bit is decoded and dropped; a 1 sets `STFERR`."""
    async def six(b):
        await b.cfg(0x67, 6)
        await b.maccfg(0, STUFF | CODER | DIR)
        for _ in range(6):
            assert await b.in_bit(0, 0) == 1  # an unchanged level is a 1

    b = await boot(dut)
    await six(b)
    b.i.chn_in_pin[0] = 0  # a seventh one
    assert not flag(await b.clock(), 6)
    assert flag(await b.clock(), 6)
    assert await b.in_bit(0, 0) == 1  # reception goes on
    await b.maccfg(0, DIR)  # released: STFERR stands
    assert flag(await b.peek(), 6)
    await b.maccfg(1, STUFF)  # a new owner's unit start clears it
    assert not flag(await b.peek(), 6)

    b = await boot(dut)
    await six(b)
    b.i.chn_in_pin[0] = 1  # the stuffed 0
    await b.clocks(3)
    assert not flag(await b.peek(), 6)
    assert await b.in_bit(0, 1) == 1  # decoded against the dropped bit's level

    for clear_by in ("reset", "srst"):
        b = await boot(dut)
        await six(b)
        await b.clocks(3)
        assert flag(await b.peek(), 6)
        b.i.srst[1] = 1
        await b.clock()
        assert flag(await b.peek(), 6)
        if clear_by == "reset":
            await b.maccfg(0, RESET | STUFF)
        else:
            b.i.srst[0] = 1
            await b.clock()
        assert not flag(await b.peek(), 6)


@cocotb.test()
async def test_mac_stf_005_only_the_instruction_tick(dut):
    """MAC-STF-005: the same run with and without stuffing agrees on all else."""
    async def run(stf_len):
        b = await boot(dut)
        await b.setup(1, tdiv=3, frac=77)
        await b.setup(2, load=40)
        await b.setup(0, bt=7, load=60)
        await b.cfg(0x67, stf_len)
        await b.maccfg(2, RESET)
        await b.maccfg(0, RESET | STUFF)
        seen = []
        for _ in range(6):
            await b.out_bit(0, 1)
        for _ in range(80):
            out = await b.clock()
            own = out["tick_en_s0"]
            seen.append((own, [out[f"tick_en_s{s}"] for s in (1, 2, 3)],
                         [out[f"trap_s{s}"] for s in range(N)]))
        return seen

    with_stall, without = await run(6), await run(0)
    assert [x[1:] for x in with_stall] == [x[1:] for x in without]
    assert sum(x[0] for x in without) - sum(x[0] for x in with_stall) == 8


@cocotb.test()
async def test_mac_stf_006_no_tick_inside_a_stall(dut):
    """MAC-STF-006: whatever the inputs do, the first tick edge after the run is `r(2B)`.

    The blocked instruction itself is the sequencer's (`SEQ-EXE-004`, `SEQ-WAI-002`)."""
    b = await stuffed_run(dut)
    await b.clocks(7)
    rng = random.Random(16)
    for _ in range(8):  # r(B) ... r(2B-1)
        b.i.pin_in = rng.getrandbits(16)
        b.i.chn_in_pin[0], b.i.chn_out_bit[0] = rng.getrandbits(1), rng.getrandbits(1)
        assert (await b.clock())["tick_en_s0"] == 0
    assert (await b.clock())["tick_en_s0"] == 1


@cocotb.test()
async def test_mac_stf_007_what_cancels_a_stall(dut):
    """MAC-STF-007: a release, a `reset` and a start of packet cancel; a trap does not."""
    for value in (0, RESET | STUFF):
        b = await boot(dut)
        await b.setup(0, bt=7)
        await b.cfg(0x67, 1)
        await b.maccfg(0, STUFF)
        await b.out_bit(0, 1)
        await b.maccfg(0, value)  # at r1
        for _ in range(30):
            out = await b.clock()
            assert out["tick_en_s0"] == 1 and out["stf_we_s0"] == 0

    b = await detector(dut)  # a start of packet inside the stall
    await b.cfg(0x67, 1)
    await b.maccfg(0, STUFF | CODER | DIR)
    await b.in_bit(0, 0)  # pending
    b.i.pin_in = K_PINS
    ticked = [(await b.clock())["tick_en_s0"] for _ in range(40)]
    assert flag(await b.peek(), 4)
    assert ticked[:7] == [1] * 7 and ticked[7:12] == [0] * 5 and ticked[14:] == [1] * 26, ticked

    b = await boot(dut)
    await b.setup(0, bt=7, load=50)
    await b.cfg(0x67, 6)
    await b.maccfg(0, RESET | STUFF)  # edge w
    w = b.edge
    for k in range(6):
        if k:
            await ticks(b, 0, 7)
        await b.out_bit(0, 1)
    assert b.edge == w + 41
    for k in range(1, 17):
        out = await b.clock()
        assert out["trap_s0"] == (k == 9), k  # r(B) + 1
        assert out["tick_en_s0"] == (k < 8 or k == 16), k


# ---- coder -------------------------------------------------------------------------------------

SYNC_PINS = [1, 2, 1, 2, 1, 2, 1, 1]  # chn_out_pins: KJKJKJKK as {D-, D+}


@cocotb.test()
async def test_mac_cod_001_nrzi_encoding(dut):
    """MAC-COD-001: `0x80` after a `reset` is USB low speed's SYNC."""
    b = await boot(dut)
    await b.cfg(0x68, 1)
    await b.maccfg(0, CODER)
    await b.out_bit(0, 0)  # disturb LV
    await b.maccfg(0, RESET | CODER)
    assert [await b.out_bit(0, bit) for bit in bits_lsb(b"\x80")] == SYNC_PINS
    await b.cfg(0x68, 3)  # IDLE = 1: the same from the other level
    await b.maccfg(0, RESET | CODER)
    assert [await b.out_bit(0, bit) for bit in bits_lsb(b"\x80")] == [p ^ 3 for p in SYNC_PINS]


@cocotb.test()
async def test_mac_cod_002_nrzi_decoding(dut):
    """MAC-COD-002: those levels decode to `0x80`."""
    b = await boot(dut)
    await b.maccfg(0, RESET | CODER | DIR)
    got = [await b.in_bit(0, pins & 1) for pins in SYNC_PINS]
    assert got == bits_lsb(b"\x80"), got


# ---- flags and timer ---------------------------------------------------------------------------

@cocotb.test()
async def test_mac_flg_001_each_flag_at_its_bit(dut):
    """MAC-FLG-001: each of the eight flags alone."""
    b = await boot(dut)
    assert (await b.peek())["mac_flags"] == 0x0F
    for s in range(N):
        await b.setup(s, res=1)
    assert (await b.peek())["mac_flags"] == 0
    for s in range(N):
        await b.setup(s, res=0)
        assert (await b.peek())["mac_flags"] == 1 << s
        await b.setup(s, res=1)
    b.i.pin_in = J_PINS
    await b.cfg(0x69, 0x10)
    await b.cfg(0x6A, 0x80)
    await b.cfg(0x6B, 3)
    await b.clocks(3)
    b.i.pin_in = K_PINS
    await b.clocks(3)
    assert (await b.peek())["mac_flags"] == 0x10
    b.i.pin_in = SE0_PINS
    await b.clocks(6)
    assert (await b.peek())["mac_flags"] == 0x20
    await b.cfg(0x6A, 0)
    await b.clock()
    await b.cfg(0x67, 1)
    await b.maccfg(0, STUFF | DIR)
    await b.in_bit(0, 1)
    b.i.chn_in_pin[0] = 1
    await b.clocks(3)
    assert (await b.peek())["mac_flags"] == 0x40
    await b.maccfg(0, RESET | STUFF)
    await b.maccfg(1, STUFF)
    assert (await b.peek())["mac_flags"] == 0x80


async def trap_offsets(b, s, n):
    """The offsets from the last edge at which `trap` of `s` is 1, over the next `n` edges."""
    start, seen = b.edge, []
    for _ in range(n):
        if (await b.clock())[f"trap_s{s}"]:
            seen.append(b.edge - start)
    return seen


async def armed(dut, load, s=0, **kw):
    b = await boot(dut)
    await b.setup(s, load=load, **kw)
    await b.maccfg(s, RESET)
    return b


@cocotb.test()
async def test_mac_tmr_001_deadline(dut):
    """MAC-TMR-001: the trap edge is `e+L`, once; `L` = 0 leaves the timer off."""
    for load in (5, 1, 2, 0x100, 0x10003):
        b = await armed(dut, load, trap=21)
        assert await trap_offsets(b, 0, load + 5) == [load]
        assert (await b.peek())["trap_pc_s0"] == 21
    b = await armed(dut, 0)
    assert await trap_offsets(b, 0, 40) == []


@cocotb.test()
async def test_mac_tmr_001_long_deadline(dut):
    """MAC-TMR-001: `L` = 1 200 000, 25 ms at 48 MHz, on a free-running clock."""
    b = await armed(dut, 1_200_000)
    b.drive()  # drop the arming strobe before the clock runs free
    period = 10
    clock = cocotb.start_soon(Clock(dut.clock, period, unit="ns").start(start_high=False))
    start = get_sim_time("ns")
    await with_timeout(RisingEdge(dut.trap_s0), 1_300_000 * period, "ns")
    # Edge `e+k` is `k` periods less half of one from here; `trap` rises at edge `e+L-1`.
    assert get_sim_time("ns") - start == (1_200_000 - 1) * period - period // 2
    await FallingEdge(dut.clock)
    assert int(dut.trap_s0.value) == 1
    await FallingEdge(dut.clock)
    assert int(dut.trap_s0.value) == 0
    clock.cancel()


@cocotb.test()
async def test_mac_tmr_002_counts_clock_cycles(dut):
    """MAC-TMR-002: the same trap edge whatever the divider, the stalls and a park do."""
    for tdiv, stuff, park in ((0, 0, 0), (65535, 0, 0), (1, 1, 0), (1, 0, 30), (7, 1, 30)):
        b = await boot(dut, run=0)
        await b.setup(0, tdiv=tdiv, load=90, bt=7)
        await b.cfg(0x67, stuff)
        b.put_maccfg(0, RESET | STUFF)  # the first running edge is a tick
        b.i.run[0] = 1
        await b.clock()
        start = b.edge
        if stuff:
            await b.out_bit(0, 1)
        if park:
            b.i.run[0] = 0
            await b.clocks(park)
            b.i.run[0] = 1
        while not (await b.clock())["trap_s0"]:
            pass
        assert b.edge - start == 90, (tdiv, stuff, park)


@cocotb.test()
async def test_mac_tmr_003_the_trap_edge(dut):
    """MAC-TMR-003: no tick at a trap edge; CRC, ownership and `dir` stand."""
    b = await boot(dut)
    await b.setup(0, load=10, trap=9, poly=0x8005, init=0x55AA)
    await b.maccfg(0, RESET | CRC_EN | STUFF | CODER)
    crc = (await b.peek())["mac_crc"]
    while not (await b.peek())["trap_s0"]:
        await b.clock()
    out = await b.clock()
    assert out["tick_en_s0"] == 0 and out["trap_pc_s0"] == 9
    out = await b.peek()
    assert out["tick_en_s0"] == 1 and out["mac_crc"] == crc and out["claim_ref_s0"] == 0
    assert await coder_owners(b) == [0]
    await b.out_bit(0, 1)
    assert (await b.peek())["mac_crc"] != crc  # `crc_en` stands


@cocotb.test()
async def test_mac_tmr_004_the_trap_waits_for_nothing(dut):
    """MAC-TMR-004 at this block: the trap edge needs no tick and no end of a stall.

    Breaking a blocked instruction is the sequencer's (`SEQ-*`)."""
    b = await boot(dut)
    await b.setup(0, tdiv=65535, load=30)
    b.i.run[0] = 0
    await b.clock()
    b.i.run[0] = 1
    b.put_maccfg(0, RESET)
    await b.clock()
    for k in range(1, 31):
        out = await b.clock()
        assert out["irq_set"] == (k == 30) and out["tick_en_s0"] == 0


@cocotb.test()
async def test_mac_tmr_005_irq(dut):
    """MAC-TMR-005: one-hot at `TMR_IRQ`, only at trap edges, two at once."""
    b = await boot(dut)
    await b.setup(1, load=8, irq=2)
    await b.setup(3, load=7, irq=7)
    await b.maccfg(1, RESET)
    await b.maccfg(3, RESET)
    seen = [(await b.clock())["irq_set"] for _ in range(20)]
    assert [x for x in seen if x] == [0x84]
    for irq in range(8):
        b = await armed(dut, 3, s=2, irq=irq)
        assert [(await b.clock())["irq_set"] for _ in range(6)] == [0, 0, 1 << irq, 0, 0, 0]


@cocotb.test()
async def test_mac_tmr_006_disarming(dut):
    """MAC-TMR-006: the four disarms, a write that keeps the count, and a restart."""
    for how in ("zero", "load0", "srst", "clear"):
        b = await armed(dut, 20)
        await b.clocks(5)
        if how == "zero":
            await b.maccfg(0, 0)
        elif how == "load0":
            await b.cfg(0x56, 0)
            await b.maccfg(0, RESET)
        elif how == "srst":
            b.i.srst[0] = 1
            await b.clock()
        else:
            b.i.clear = 1
            await b.clock()
        assert await trap_offsets(b, 0, 40) == [], how
    b = await armed(dut, 20)
    e = b.edge
    await b.clocks(5)
    for value in (0b01000, 1, 2, 4):
        await b.maccfg(0, value)
    await trap_offsets(b, 0, e + 19 - b.edge)
    assert await trap_offsets(b, 0, 1) == [1] and b.edge == e + 20
    b = await armed(dut, 20)
    await b.clocks(12)
    await b.maccfg(0, 0b10000)
    assert await trap_offsets(b, 0, 40) == [20]


@cocotb.test()
async def test_mac_tmr_007_deadline_while_parked(dut):
    """MAC-TMR-007: `trap` holds until the first running edge, which takes it."""
    b = await armed(dut, 5, irq=4)
    e = b.edge
    await b.clock()  # e+1
    b.i.run[0] = 0
    for k in range(2, 100):
        out = await b.clock()
        assert out["trap_s0"] == (k >= 5) and out["irq_set"] == 0, k
    b.i.run[0] = 1
    out = await b.clock()  # e+100
    assert b.edge == e + 100 and out["trap_s0"] == 1 and out["irq_set"] == 0x10
    assert (await b.clock())["trap_s0"] == 0


# ---- the map -----------------------------------------------------------------------------------

async def busy_config(b):
    """Every unit on, on small values, so that a changed field shows."""
    for s in range(N):
        await b.setup(s, tdiv=2 + s % 2, frac=100, bt=1, rs=s, load=40 + s, trap=s, irq=s,
                      crc=s & 1, poly=0x8005, init=0x0F0F, res=0x0F0F)
    await b.cfg(0x67, 2)
    await b.cfg(0x68, 1)
    await b.cfg(0x69, 0x10)
    await b.cfg(0x6A, 0x81)
    await b.cfg(0x6B, 5)
    await b.cfg(0x6C, 1)


async def probe(b, rng, edges, watch=lambda b: None):
    """Random programs on the sequencers' side, in lockstep with the model."""
    i = b.i
    held, left = 0, 0
    for _ in range(edges):
        if not left:
            held, left = rng.getrandbits(16), rng.choice((1, 2, 3, 8, 20, 60))
            if rng.random() < 0.6:
                held = held & ~3 | rng.choice((J_PINS, K_PINS, K_PINS, SE0_PINS, SE0_PINS))
        left -= 1
        i.pin_in = held
        for s in range(N):
            i.chn_out_bit[s] = int(rng.random() < 0.8)
            if rng.random() < 0.2:
                i.chn_in_pin[s] ^= 1
            if i.run[s] and not i.srst[s] and not i.clear and b.m.tick_en(s):
                r = rng.random()
                if r < 0.04:
                    b.put_maccfg(s, rng.getrandbits(5))
                elif r < 0.25:
                    i.chn_out[s] = 1
                elif r < 0.46:
                    i.chn_in[s] = 1
        watch(b)  # the edge's inputs, before the strobes drop
        await b.clock()


@cocotb.test()
async def test_mac_map_001_every_address(dut):
    """MAC-MAP-001: `0xFF` at every address for each `MSEL`, from reset and from a busy
    configuration, each followed by traffic that the model decodes independently."""
    b = await boot(dut)
    for msel in range(N):
        for addr in range(0x50, 0x70):
            b.i.clear = 1
            await b.clock()
            await b.cfg(0x50, msel)
            await b.cfg(addr, 0xFF)
            rng = random.Random(addr)
            await write_from_park(b, {s: RESET | CRC_EN | (s & 1) for s in range(N)})
            await probe(b, rng, 30)
            b.i.clear = 1
            await b.clock()
            await busy_config(b)
            await b.cfg(0x50, msel)
            await b.cfg(addr, 0xFF)
            writes = {s: RESET | CRC_EN | (s & 1) for s in range(N)}
            writes[0] = RESET | CRC_EN | STUFF | CODER | (msel & 1)
            await write_from_park(b, writes)
            await probe(b, rng, 60)
    for addr in (0x00, 0x10, 0x4F, 0x70, 0x7F):  # outside the region
        await b.cfg(addr, 0xFF)
    await probe(b, random.Random(1), 200)


@cocotb.test()
async def test_mac_map_002_when_a_write_takes_effect(dut):
    """MAC-MAP-002: a write at the edge its consumer reads the field is not seen there."""
    def write(b, addr, data):
        b.i.cfg_addr, b.i.cfg_wdata, b.i.cfg_we = addr, data, 1

    b = await boot(dut)
    await b.setup(0, load=20, init=0x1111)
    for addr, new_load, old_load in ((0x56, 30, 20),):
        write(b, addr, new_load)  # `TMR_LOAD` at the arming write
        await b.maccfg(0, RESET)
        assert await trap_offsets(b, 0, 40) == [old_load]
        await b.maccfg(0, RESET)
        assert await trap_offsets(b, 0, 40) == [new_load]
    write(b, 0x5D, 0x22)  # `CRC_INIT` at the arming write
    await b.maccfg(0, RESET)
    assert (await b.peek())["mac_crc"] == 0x1111
    await b.maccfg(0, RESET)
    assert (await b.peek())["mac_crc"] == 0x1122

    b = await divider(dut, 4)
    await tick_edges(b, 0, 1)
    await b.clocks(3)
    write(b, 0x52, 7)  # `TDIV_INT` at a divider tick
    assert (await b.clock())["tick_en_s0"] == 1
    assert gaps([b.edge] + await tick_edges(b, 0, 3)) == [4, 7, 7]

    b = await boot(dut)
    await b.cfg(0x67, 2)
    await b.maccfg(0, STUFF)
    await b.out_bit(0, 1)
    write(b, 0x67, 7)  # `STF_LEN` at the chain bit that completes the run
    await b.out_bit(0, 1)
    assert (await b.peek())["tick_en_s0"] == 0
    await b.clocks(3)
    for _ in range(6):
        await b.out_bit(0, 1)
        assert (await b.peek())["tick_en_s0"] == 1

    b = await boot(dut)  # `MSEL`: the byte at its edge goes to the old selection
    await b.cfg(0x50, 2)
    write(b, 0x50, 3)
    await b.clock()
    await b.cfg(0x59, 5)
    out = await b.peek()
    assert [out[f"trap_pc_s{s}"] for s in range(N)] == [0, 0, 0, 5]


# ---- reset -------------------------------------------------------------------------------------

def assert_reset_outputs(out):
    assert out["mac_flags"] == 0x0F and out["mac_crc"] == 0 and out["irq_set"] == 0
    for s in range(N):
        assert out[f"tick_en_s{s}"] == 1
        for name in ("claim_ref", "trap", "stf_we", "trap_pc"):
            assert out[f"{name}_s{s}"] == 0, (name, s)


@cocotb.test()
async def test_mac_rst_001_clear(dut):
    """MAC-RST-001: `clear` from many states, outranking the events of its edge."""
    b = await boot(dut)
    rng = random.Random(21)
    for _ in range(40):
        await busy_config(b)
        await probe(b, rng, rng.randrange(20, 200))
        b.i.clear = 1
        for s in range(N):
            b.i.maccfg_we[s], b.i.maccfg_data[s] = 1, 31
            b.i.chn_out[s] = 1
        b.i.cfg_addr, b.i.cfg_wdata, b.i.cfg_we = 0x50, 3, 1
        b.i.pin_in = K_PINS
        await b.clock()
        assert_reset_outputs(await b.peek())


@cocotb.test()
async def test_mac_rst_002_srst(dut):
    """MAC-RST-002: a one-edge `srst` mid-stall with a deadline running, twice."""
    b = await boot(dut)
    await b.setup(0, bt=7, load=60, trap=3, poly=0x8005, init=0xBEEF, res=0x0001)
    await b.cfg(0x67, 1)
    for _ in range(2):
        b.i.run[1] = 1
        await b.maccfg(1, CODER)
        await b.maccfg(0, RESET | CRC_EN | STUFF)
        await b.maccfg(0, RESET | CRC_EN | STUFF | CODER)  # refused: REF0
        await b.maccfg(1, 0)
        await b.maccfg(0, CRC_EN | STUFF | CODER)
        await b.maccfg(1, CODER)  # refused: REF1
        await b.out_bit(0, 1)
        await ticks(b, 0, 7)
        out = await b.peek()
        assert out["claim_ref_s1"] == 1 and out["tick_en_s0"] == 0 and out["mac_crc"] != 0
        b.i.srst[0] = 1
        await b.clock()
        out = await b.peek()
        assert out["tick_en_s0"] == 1 and out["mac_crc"] == 0 and out["claim_ref_s0"] == 0
        assert out["claim_ref_s1"] == 1 and out["trap_pc_s0"] == 3  # not its own, and config
        await b.maccfg(1, STUFF | CODER)
        assert (await b.peek())["claim_ref_s1"] == 0
        assert await trap_offsets(b, 0, 80) == []
        await b.maccfg(1, 0)
    await b.maccfg(0, RESET)
    assert (await b.peek())["mac_crc"] == 0xBEEF  # configuration stayed

    b = await boot(dut)  # `srst` outranks a trap and a start of packet at its edge
    await b.setup(0, load=3, irq=1)
    await b.cfg(0x69, 0x10)
    await b.cfg(0x6A, 0x80)
    b.i.pin_in = J_PINS
    await b.maccfg(0, RESET)
    await b.clocks(1)
    b.i.pin_in = K_PINS
    await b.clock()
    b.i.srst[0] = 1
    out = await b.clock()  # trap = 1 and LC reaching 1 at this edge
    assert out["trap_s0"] == 1 and out["irq_set"] == 0
    assert not flag(await b.peek(), 4)


@cocotb.test()
async def test_mac_rst_003_traces_begin_in_reset(dut):
    """MAC-RST-003: `Bench.start` samples `clear` at edge 1; the outputs at edge 2 are reset's."""
    b = Bench(dut)
    await b.start()
    assert b.edge == 1
    assert_reset_outputs(await b.peek())


# ---- random ------------------------------------------------------------------------------------

async def random_config(b, rng):
    for s in range(N):
        await b.setup(
            s, tdiv=rng.choice((0, 1, 1, 2, 3, 4, 7)), frac=rng.choice((0, 0, 1, 128, 255)),
            bt=rng.choice((0, 0, 1, 3, 7, 31)), load=rng.choice((0, 1, 2, 5, 30, 200)),
            trap=rng.getrandbits(5), irq=rng.getrandbits(3), crc=rng.getrandbits(3),
            poly=rng.choice((1, 0x8005, 0xA001, rng.getrandbits(16))),
            init=rng.getrandbits(16), res=rng.choice((0, rng.getrandbits(16))),
        )
        await b.cfg(0x54, rng.choice((0, 0x80)) | rng.choice((0, 1, 2, 9)))
    await b.cfg(0x67, rng.choice((0, 1, 2, 3, 6, 7)))
    await b.cfg(0x68, rng.getrandbits(2))
    await b.cfg(0x69, rng.choice((0x10, 0x10, 0x10, 0x01, 0x93)))
    await b.cfg(0x6A, rng.choice((0x80, 0x80, 0x80, 0)) | rng.getrandbits(2))
    await b.cfg(0x6B, rng.choice((0, 1, 3, 10, 40, 63)))
    await b.cfg(0x6C, rng.getrandbits(2))


@cocotb.test()
async def test_mac_random_lockstep(dut):
    """Every MAC-* requirement the model encodes, under random programs, pins, configuration
    writes, parks and resets. The counters are its covers: each names a case that was reached."""
    reached = dict.fromkeys(
        ("grant", "refused", "stall", "stf_we", "stferr", "sop", "eop", "trap", "two_irqs",
         "parked_trap", "parked_stall", "owe_early", "owe_late", "se0_chain_bit",
         "se0_stuffed_bit", "crcok_moves", "srst_owner", "cfg_while_running"), 0)

    def se0_samples(b):
        m, i = b.m, b.i
        q = m.c.det_src
        if not (m.dir[q] and m.se0_sample(q, i)):
            return
        reached["se0_chain_bit"] += i.chn_in[q]
        reached["se0_stuffed_bit"] += bool(
            m.stf_owner == q and m.stall == ("pending", 0) and m.running(q, i) and m.raw(q))

    rng = random.Random(280)
    b = await boot(dut)
    for episode in range(150):
        b.i.clear = 1
        await b.clock()
        b.i.run = [1] * N
        await random_config(b, rng)
        for _ in range(200):
            m, i = b.m, b.i
            if rng.random() < 0.02:
                i.run[rng.randrange(N)] ^= 1
            if rng.random() < 0.004:
                s = rng.randrange(N)
                i.srst[s] = 1
                reached["srst_owner"] += s in (m.stf_owner, m.cod_owner)
            if rng.random() < 0.03:
                i.cfg_we, i.cfg_addr = 1, rng.randrange(0x4C, 0x74)
                i.cfg_wdata = rng.choice((0, 1, 2, rng.getrandbits(8)))
                reached["cfg_while_running"] += 1
            before = (m.stf_owner, m.cod_owner, m.sop, m.eop, m.stferr, list(m.ref), m.mac_flags())
            await probe(b, rng, 1, se0_samples)
            out = b.out
            reached["grant"] += any(
                new is not None and new != old
                for new, old in zip((m.stf_owner, m.cod_owner), before[:2]))
            reached["sop"] += m.sop > before[2]
            reached["eop"] += m.eop > before[3]
            reached["stferr"] += m.stferr > before[4]
            reached["refused"] += sum(m.ref) > sum(before[5])
            reached["crcok_moves"] += bool((m.mac_flags() ^ before[6]) & 15)
            reached["stall"] += m.stf_owner is not None and m.withholding(m.stf_owner)
            reached["stf_we"] += any(out[f"stf_we_s{s}"] for s in range(N))
            reached["trap"] += bool(out["irq_set"])
            reached["two_irqs"] += bin(out["irq_set"]).count("1") > 1
            for s in range(N):
                reached["parked_trap"] += not i.run[s] and m.trap(s)
                reached["parked_stall"] += not i.run[s] and m.withholding(s)
                reached["owe_early"] += m.owe[s] > 0
                reached["owe_late"] += m.owe[s] < 0
    dut._log.info("reached: %s", reached)
    assert all(reached.values()), reached
