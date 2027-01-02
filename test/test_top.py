# SPDX-License-Identifier: Apache-2.0
"""spec/top.md's pin, reset and latency requirements on the whole chip (issue #248), through the
top's ports only, so this also runs on the gate-level netlist (GATES=yes). The netlist clauses are
in formal/top.sby.

Cycle n is the n-th entry of `Pads.log`: the outputs sampled in it and the inputs driven in it.
"""

import random

import cocotb

from asm.assembler import assemble
from test_programs import (ATTN_CAUSE, ATTN_MASK, ID, IRQ, OD, RUN, RXD, SERR, SSTAT, TXD,
                           UO_BITS, start)

SRST, OINV0, OINV1, IINV0, IINV1, SDEPTH0, SDEPTH1 = 0x11, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46
TXSTARVE = 0x02  # ATTN_CAUSE bit: a running sequencer with an empty TX FIFO

# Input pin space: 0..7 = uio_in[0..7], 8..12 = ui_in[3..7]. Output pin space: 0..7 = uio[0..7],
# 8..13 = uo_out[1], [2], [4], [5], [6], [7] (SEQ-PIN-001).
INPUT_PINS = range(13)
UO_PINS = range(8, 14)
UO_ALL = sum(1 << b for b in UO_BITS)


def straight(instruction, **pins):
    """32 copies, so the PC's wrap (SEQ-EXE-002) executes it on every tick."""
    return assemble(f"{instruction}\n" * 32, **pins)


def copy(in_base, out_base, width, what="pins"):
    """`MOV pins, pins`: SEQ-PIN-013's path of N = 0."""
    return straight(f"mov {what}, pins", IN_BASE=in_base, IN_WIDTH=width,
                    OUT_BASE=out_base, OUT_WIDTH=width)


def echo(out_base, width):
    """Takes a direction word, then a value word, from the TX FIFO."""
    return assemble("""
        loop: pull block
              mov pindirs, osr
              pull block
              mov pins, osr
              jmp loop
        """, OUT_BASE=out_base, OUT_WIDTH=width)


class Pads:
    """The far side of the pads: drives what the test sets and logs every cycle."""

    def __init__(self, dut):
        self.dut = dut
        self.pulls, self.log = {}, []
        self.stimulus = lambda: None

    def cycle(self, driven):
        self.stimulus()
        dut = self.dut
        self.log.append((int(dut.uo_out.value), int(dut.uio_out.value), int(dut.uio_oe.value),
                         dict(self.pulls)))
        return self.pulls

    def pad(self, n, pin):
        """The level on input pin `pin` during cycle n."""
        return self.log[n][3].get(pin, 0 if pin >= 8 else 1)

    def out(self, n, pin, what="pins"):
        """Output pin `pin` during cycle n."""
        uo, uio_out, uio_oe, _ = self.log[n]
        if pin >= 8:
            return uo >> UO_BITS[pin - 8] & 1
        return (uio_oe if what == "pindirs" else uio_out) >> pin & 1


async def bench(dut, programs, *, uio_used=0, uo_used=0):
    pads = Pads(dut)
    chip = await start(dut, pads, programs, uio_used=uio_used, uo_used=uo_used)
    return chip, pads


async def load(chip, s, program):
    """Parks and resets sequencer `s`, then loads it; the others are parked too."""
    await chip.write(RUN, 0)
    await chip.write(SRST, 1 << s)
    await chip.write(SRST, 0)  # HST-CTL-002: held until written back
    for addr, data in program.load_bursts(s):
        await chip.write(addr, *data)


async def drive(chip, s, dirs, values):
    """Has `echo` on sequencer `s` write `dirs` and `values`."""
    await chip.push(s, [dirs, values])
    await chip.idle(10)


def outputs(dut):
    return int(dut.uo_out.value), int(dut.uio_out.value), int(dut.uio_oe.value)


# ---------------------------------------------------------------------------------------------
# Host link and ATTN


@cocotb.test()
async def test_top_clk_004_pin_002_read_id_at_fastest_sck(dut):
    """TOP-CLK-004, TOP-PIN-002: a mode-0 read of ID on ui_in[2:0] and uo_out[3] alone, at exactly
    4 clk per SCK level, every other input low and every uio left at reset."""
    pads = Pads(dut)
    pads.pulls = {pin: 0 for pin in INPUT_PINS}
    chip = await start(dut, pads, {})  # reads ID once
    pads.log.clear()
    levels = []
    pads.stimulus = lambda: levels.append((chip.csn, chip.sck))
    assert await chip.read1(ID) == 0x47
    runs, last = [], None
    for csn, sck in levels:
        if not csn:
            if sck == last:
                runs[-1][1] += 1
            else:
                runs.append([sck, 1])
                last = sck
    assert len(runs) == 33 and {n for _, n in runs[:-1]} == {4}, f"not 4 cycles a level: {runs}"
    for uo, uio_out, uio_oe, _ in pads.log:
        assert (uio_out, uio_oe, uo & ~(1 << 3)) == (0, 0, 0)


@cocotb.test()
async def test_top_pin_003_rst_004_attn_is_uo_out_0_alone(dut):
    """TOP-PIN-003, TOP-RST-004: a pending but masked cause leaves ATTN low; unmasking it moves
    uo_out[0] and no other pin."""
    chip, pads = await bench(dut, {0: echo(0, 0)})
    await chip.write(RUN, 0x01)  # parks on `pull block` with an empty FIFO
    assert await chip.read1(ATTN_CAUSE) & TXSTARVE, "no cause pending"
    assert not any(uo & 1 for uo, *_ in pads.log), "ATTN high with nothing unmasked"
    await chip.write(ATTN_MASK, TXSTARVE)
    await chip.idle(5)
    assert outputs(dut) == (0x01, 0, 0)
    await chip.write(ATTN_MASK, 0)
    await chip.idle(5)
    assert outputs(dut) == (0x00, 0, 0)
    for uo, uio_out, uio_oe, _ in pads.log:
        assert (uio_out, uio_oe, uo & ~(1 << 3 | 1)) == (0, 0, 0)


# PMM-PAR-005: the park-and-reload below parks at word 1 of PHASE_1 and swaps there. No protocol
# runs, so no deadline window is open.
PHASE_1 = assemble("""
    irq set 0
    done: jmp done
    """)
PHASE_2 = assemble("""
    irq set 0
    irq set 1
    done: jmp done
    """)


@cocotb.test()
async def test_pmm_par_001_irq_raises_attn_and_host_parks(dut):
    """PMM-PAR-001: a phase ending in `irq set 0` and a self-`jmp` raises ATTN through IRQSET, the
    host reads IRQ, clears RUN[s] and reads `parked` in SSTAT<s>. The parked word is then rewritten
    to `irq set 1`, which raises nothing until RUN[s] rises: the parked sequencer applies nothing
    (SEQ-EXE-005).

    The Acceptance's last clause is read off hst.md's register map, not off a trace: the addresses
    that return state are ID, SSTAT, SLVL, RUN, SRST, IRQ, ATTN_CAUSE, ATTN_MASK, SERR, PMEM_PTR
    (the load pointer, not PC) and RXD (words a program pushed). PMEM_DATA is write-only. None
    returns PC or a word of instruction memory.

    PMM-RST-002: every word the sequencer reads is loaded over the link before RUN rises."""
    s = 2
    chip, _ = await bench(dut, {s: PHASE_1})
    await chip.write(ATTN_MASK, 0x08)  # bit 3, IRQSET
    await chip.idle(10)
    assert not chip.uo & 1, "ATTN high before the program ran"
    assert await chip.read1(IRQ) == 0
    await chip.write(RUN, 1 << s)
    await chip.run_until(lambda: chip.uo & 1, limit=100)
    assert await chip.read1(IRQ) == 0x01
    assert not await chip.read1(SSTAT + 2 * s) & 1, "parked while RUN is set"

    await chip.write(RUN, 0)
    assert await chip.read1(SSTAT + 2 * s) & 1, "not parked"
    addr, data = PHASE_2.load_bursts(s)[1]  # PMEM_PTR and the words
    await chip.write(addr, *data)
    await chip.idle(100)
    assert await chip.read1(IRQ) == 0x01, "a parked sequencer applied the rewritten word"
    await chip.write(RUN, 1 << s)  # the rewritten word does raise its flag once it is applied
    assert await chip.read1(IRQ) == 0x03


# ---------------------------------------------------------------------------------------------
# The pin array


async def sample(chip, pads, in_base, width, invert=0):
    """Runs a `copy` of `width` inputs onto uo_out and checks walking and random patterns.
    `invert` is the input-invert mask over the whole input pin space."""
    for pattern in [1 << k for k in range(width)] + [0, (1 << width) - 1, 0x2A & (1 << width) - 1]:
        pads.pulls = {in_base + k: pattern >> k & 1 for k in range(width)}
        await chip.idle(8)
        got = sum(pads.out(-1, 8 + k) << k for k in range(width))
        assert got == pattern ^ (invert >> in_base & (1 << width) - 1), \
            f"pins {in_base}+: pads {pattern:#04x}, read {got:#04x}"


@cocotb.test()
async def test_top_pin_004_every_sequencer_samples_all_uio(dut):
    """TOP-PIN-004: each of the four sequencers reads all eight uio pads, with and without input
    invert."""
    chip, pads = await bench(dut, {}, uo_used=UO_ALL)
    for s in range(4):
        invert = [0x00, 0xFF, 0x5A, 0xA5][s]
        await chip.write(IINV0, invert)
        for in_base, width in ((0, 6), (6, 2)):
            await load(chip, s, copy(in_base, 8, width))
            await chip.write(RUN, 1 << s)
            await sample(chip, pads, in_base, width, invert)


@cocotb.test()
async def test_seq_reg_001_each_pc_addresses_its_own_memory(dut):
    """SEQ-REG-001, second Acceptance clause. All four sequencers run at once, each looping over
    its own words at its own length, so a fetch from another sequencer's memory, or through
    another's `pc`, changes the values or the period on its pins."""
    rng = random.Random(305)
    programs, expected = {}, []
    for s, length in enumerate((32, 23, 17, 11)):
        values = [rng.randrange(8) for _ in range(length - 2)]
        body = "".join(f"set pins, {v}\n" for v in values)
        programs[s] = assemble(f"set pindirs, 7\nloop: {body}jmp loop\n",
                               SET_BASE=3 * s, SET_WIDTH=3)
        expected.append(values + values[-1:])  # the `jmp` tick holds the last value
    chip, pads = await bench(dut, programs, uio_used=0xFF,
                             uo_used=sum(1 << b for b in UO_BITS[:4]))
    await chip.write(RUN, 0x0F)
    await chip.idle(200)
    window = range(len(pads.log) - 128, len(pads.log))  # over four of the longest period
    for s, period in enumerate(expected):
        got = [sum(pads.out(n, 3 * s + k) << k for k in range(3)) for n in window]
        phases = [p for p in range(len(period))
                  if all(v == period[(p + i) % len(period)] for i, v in enumerate(got))]
        assert len(phases) == 1, f"sequencer {s}: pins show {got}, not its program {period}"


@cocotb.test()
async def test_top_pin_004_enable_open_drain_and_invert_per_pin(dut):
    """TOP-PIN-004: output enable, open drain and output invert act on each uio pin by itself,
    from every sequencer."""
    rng = random.Random(248)
    chip, _ = await bench(dut, {}, uio_used=0xFF)
    for s in range(4):
        await load(chip, s, echo(0, 8))
        await chip.write(OD, 0)
        await chip.write(OINV0, 0)
        await chip.write(RUN, 1 << s)
        for pin in range(8):
            values = rng.getrandbits(8)
            await drive(chip, s, 1 << pin, values)
            assert outputs(dut)[1:] == (values, 1 << pin)
        for od, oinv in [(1 << p, 0) for p in range(8)] + [(0, 1 << p) for p in range(8)] \
                + [(0x3C, 0x0F)]:
            await chip.write(OD, od)
            await chip.write(OINV0, oinv)
            dirs, values = rng.getrandbits(8), rng.choice([0x00, 0xFF, rng.getrandbits(8)])
            for value in (values, values ^ 0xFF):
                await drive(chip, s, dirs, value)
                assert outputs(dut)[1:] == (value & ~od ^ oinv, dirs), f"OD {od:#x} OINV {oinv:#x}"
        await drive(chip, s, 0, 0)


@cocotb.test()
async def test_top_pin_004_006_rst_007_host_traffic_drives_no_pin(dut):
    """TOP-PIN-004, TOP-PIN-006, TOP-RST-002, TOP-RST-003, TOP-RST-007: with every sequencer
    parked, configuring every pin, loading programs and filling FIFOs drives no uio pad and none
    of uo_out[7:4], [2:1]."""
    everything = straight("mov pins, pins", IN_WIDTH=15, OUT_WIDTH=14, SET_WIDTH=15)
    chip, pads = await bench(dut, {s: everything for s in range(4)})
    for s in range(4):
        await chip.push(s, [0xFFFFFFFF] * 4)
        await chip.read(RXD + s, 4)
        await chip.read(SSTAT + 2 * s)
        await chip.read(SERR + s)
    for addr in (OD, IINV0, IINV1, SDEPTH0, SDEPTH1, ATTN_MASK, IRQ, ATTN_CAUSE, SRST):
        await chip.write(addr, 0xFF)
    await chip.write(SRST, 0)
    await chip.idle(20)
    for uo, uio_out, uio_oe, _ in pads.log:
        assert (uio_out, uio_oe, uo & UO_ALL) == (0, 0, 0)


@cocotb.test()
async def test_top_pin_005_every_sequencer_samples_ui_in(dut):
    """TOP-PIN-005: ui_in[7:3] are read by the sequencers, and toggling them does nothing to the
    host link or any pin while no sequencer runs."""
    rng = random.Random(249)
    chip, pads = await bench(dut, {}, uo_used=UO_ALL)
    pads.stimulus = lambda: pads.pulls.update({p: rng.getrandbits(1) for p in range(8, 13)})
    pads.log.clear()
    for addr, value in ((ID, 0x47), (RUN, 0), (IRQ, 0), (SSTAT, 0x01), (ATTN_CAUSE, 0)):
        assert await chip.read1(addr) == value, f"register {addr:#04x}"
    assert all((uo & ~(1 << 3), out, oe) == (0, 0, 0) for uo, out, oe, _ in pads.log)
    pads.stimulus = lambda: None
    for s in range(4):
        await load(chip, s, copy(8, 8, 5))
        await chip.write(RUN, 1 << s)
        await sample(chip, pads, 8, 5)


@cocotb.test()
async def test_top_pin_006_sequencers_drive_each_uo_pin(dut):
    """TOP-PIN-006, TOP-PIN-003: every sequencer drives each of uo_out[1], [2], [4:7] by itself,
    and a write covering the whole output space reaches neither ATTN nor MISO."""
    chip, _ = await bench(dut, {}, uio_used=0xFF, uo_used=UO_ALL)
    for s in range(4):
        await load(chip, s, echo(8, 8))  # pins 8..13 and, past them, the two that do not exist
        await chip.write(OINV1, 0)
        await chip.write(RUN, 1 << s)
        for k, bit in enumerate(UO_BITS):
            await drive(chip, s, 0xFF, 1 << k)
            assert outputs(dut) == (1 << bit, 0, 0)
        await drive(chip, s, 0xFF, 0xFF)
        assert outputs(dut) == (UO_ALL, 0, 0)
        await drive(chip, s, 0, 0)
        assert outputs(dut) == (0, 0, 0)


# ---------------------------------------------------------------------------------------------
# Synchroniser depth and latency


def toggling(pads, pins, rng, chance=0.5):
    def stimulus():
        for pin in pins:
            if rng.random() < chance:
                pads.pulls[pin] = 1 - pads.pulls.get(pin, 0)
    return stimulus


async def check_delay(chip, pads, rng, pins, delay, invert=0, what="pins"):
    """With `pins` = {input pin: output pin} copied by a running sequencer, toggles the inputs and
    checks each output is its input `delay[input]` cycles earlier, inverted where `invert` says."""
    pads.pulls = {p: 0 for p in pins}
    pads.stimulus = toggling(pads, pins, rng)
    first = len(pads.log)
    await chip.idle(80)
    pads.stimulus = lambda: None
    for source, target in pins.items():
        d = delay[source]
        got = [pads.out(n, target, what) for n in range(first + 10, first + 80)]
        want = [pads.pad(n - d, source) ^ (invert >> source & 1)
                for n in range(first + 10, first + 80)]
        assert got == want, f"input pin {source} -> output pin {target} is not {d} cycles"


# (input base, width): together the 13 pins of the input pin space, each copied to uo_out.
GROUPS = ((8, 5), (0, 6), (6, 2))


@cocotb.test()
async def test_top_syn_003_syn_005_lat_002_pad_to_pad(dut):
    """TOP-SYN-003, TOP-SYN-005, TOP-LAT-002, TOP-LAT-001: through `MOV pins, pins` (N = 0,
    SEQ-PIN-013) each of the 13 pad inputs shows on uo_out d + 1 cycles later, d being 2 after
    reset and 1 where that pin's SDEPTH bit is set, and the same with input invert on."""
    rng = random.Random(250)
    chip, pads = await bench(dut, {}, uo_used=UO_ALL)
    mixed = 0b1_0110_0101_1010  # over the 13 input pins
    # Reset depth first: no SDEPTH write yet.
    for depth_mask, invert in ((None, 0), (None, mixed), (mixed, 0), (mixed, ~mixed),
                               (~mixed, 0), (~mixed, mixed), (0x1FFF, 0x1FFF), (0, 0)):
        await chip.write(RUN, 0)
        await chip.write(IINV0, invert & 0xFF)
        await chip.write(IINV1, invert >> 8 & 0x1F)
        if depth_mask is not None:
            await chip.write(SDEPTH0, depth_mask & 0xFF)
            await chip.write(SDEPTH1, depth_mask >> 8 & 0x1F)
        delay = {p: (1 if depth_mask is not None and depth_mask >> p & 1 else 2) + 1
                 for p in INPUT_PINS}
        for in_base, width in GROUPS:
            await load(chip, 0, copy(in_base, 8, width))
            await chip.write(RUN, 1)
            pins = {in_base + k: 8 + k for k in range(width)}
            await check_delay(chip, pads, rng, pins, delay, invert)


@cocotb.test()
async def test_top_lat_001_same_count_with_invert_and_open_drain(dut):
    """TOP-LAT-001: a uio pin's value and enable change d + 1 = 3 cycles after the pad that causes
    them, so one cycle after the write, with output invert and open drain on or off."""
    rng = random.Random(251)
    chip, pads = await bench(dut, {}, uio_used=0x1F)
    pins = {8 + k: k for k in range(5)}  # ui_in[7:3] -> uio[4:0]
    delay = {p: 3 for p in pins}
    for what, od, oinv in (("pins", 0, 0), ("pins", 0, 0x1F), ("pindirs", 0, 0),
                           ("pindirs", 0x1F, 0), ("pindirs", 0x1F, 0x1F)):
        await chip.write(RUN, 0)
        await chip.write(OD, od)
        await chip.write(OINV0, oinv)
        await load(chip, 0, copy(8, 0, 5, what))
        await chip.write(RUN, 1)
        # Output invert does not reach the direction (SEQ-PIN-008).
        invert = oinv << 8 if what == "pins" else 0
        await check_delay(chip, pads, rng, pins, delay, invert, what)
        if what == "pindirs" and od:
            assert all(out & 0x1F == oinv for _, out, _, _ in pads.log[-40:])


@cocotb.test()
async def test_top_syn_004_depth_change_shows_no_invented_value(dut):
    """TOP-SYN-004, through SEQ-PIN-011's property: across depth writes under toggling pads, every
    change the core sees in cycle k is a change the pad made in cycle k-1 or k-2, to that value.
    `copy` shows the value of cycle k on uo_out in cycle k+1."""
    rng = random.Random(252)
    chip, pads = await bench(dut, {}, uo_used=UO_ALL)
    for in_base, width in GROUPS:
        await load(chip, 0, copy(in_base, 8, width))
        await chip.write(RUN, 1)
        pins = {in_base + k: 8 + k for k in range(width)}
        pads.pulls = {p: 0 for p in pins}
        pads.stimulus = toggling(pads, pins, rng, chance=0.35)
        await chip.idle(10)
        first = len(pads.log)
        for _ in range(12):
            for addr in (SDEPTH0, SDEPTH1):
                await chip.write(addr, rng.choice([0x00, 0xFF, rng.getrandbits(8)]))
        pads.stimulus = lambda: None
        for source, target in pins.items():
            changes = 0
            for k in range(first, len(pads.log) - 1):
                value = pads.out(k + 1, target)
                if value == pads.out(k, target):
                    continue
                changes += 1
                assert any(pads.pad(j, source) != pads.pad(j - 1, source)
                           and pads.pad(j, source) == value for j in (k - 1, k - 2)), \
                    f"input pin {source}: the core saw {value} in cycle {k}, the pad never did"
            assert changes > 100, f"input pin {source} hardly moved"


# ---------------------------------------------------------------------------------------------
# Pad round trip


class EchoFar(Pads):
    """A far end whose output on input pin `to` follows golem's output pin `source` one cycle
    late, so it changes exactly one cycle after the edge golem drove (t_co = 1, TOP-LAT-003)."""

    def __init__(self, dut):
        super().__init__(dut)
        self.echo, self.seen = None, 0

    def cycle(self, driven):
        if self.echo is not None:
            source, to = self.echo
            self.pulls[to] = self.seen
            self.seen = driven[source] or 0  # None before golem enables a uio pad
        return super().cycle(driven)


@cocotb.test()
async def test_top_lat_004_pad_round_trip(dut):
    """TOP-LAT-004: sequencer 0 toggles a pin, the far end answers one cycle after each edge, and
    sequencer 1's `MOV pins, pins` (N = 0, SEQ-PIN-013) copies the sampled pin to uo_out[1]. A
    value written in cycle c is on its pad from c + 1; the answer is on uo_out[1] from
    c + L_rt + N + 1, so L_rt cycles after that, and the previous answer until then. L_rt is 4 at
    depth 2 and 3 at depth 1. Every input pin is sampled at both depths."""
    rng = random.Random(334)
    pads = EchoFar(dut)
    chip = await start(dut, pads, {}, uio_used=0x01, uo_used=UO_ALL)
    observe, loaded = 8, None
    # The driven pin is uo_out[7] for every input, then uio[0] as a two-way protocol would.
    for drive_pin, sampled in [(13, p) for p in INPUT_PINS] + [(0, 1), (0, 8)]:
        pads.echo = None
        if drive_pin != loaded:
            toggles = "".join(f"set pins, {~k & 1} [{rng.choice([0, 0, 1, 2, 5, 9])}]\n"
                              for k in range(31))
            await load(chip, 0, assemble("set pindirs, 1\n" + toggles,
                                         SET_BASE=drive_pin, SET_WIDTH=1))
            loaded = drive_pin
        await load(chip, 1, copy(sampled, observe, 1))
        for depth, l_rt in ((2, 4), (1, 3)):
            await chip.write(RUN, 0)
            # Every other pin takes the other depth: only the sampled pin's may count.
            mask = 1 << sampled if depth == 1 else 0x1FFF ^ 1 << sampled
            await chip.write(SDEPTH0, mask & 0xFF)
            await chip.write(SDEPTH1, mask >> 8)
            pads.pulls, pads.echo = {}, (drive_pin, sampled)
            await chip.write(RUN, 0x03)
            first = len(pads.log)
            await chip.idle(300)
            cycles = range(first, len(pads.log))
            drove = [pads.out(n - 1, drive_pin) for n in cycles]
            assert [pads.pad(n, sampled) for n in cycles] == drove, "far end: t_co is not 1"
            got = [pads.out(n, observe) for n in cycles]
            want = [pads.out(n - l_rt, drive_pin) for n in cycles]
            wrong = [n for n, g, w in zip(cycles, got, want) if g != w]
            assert not wrong, (f"pin {drive_pin} -> input {sampled} at depth {depth}: round trip "
                               f"is not {l_rt} in {len(wrong)} cycles, first {wrong[0] - first}")
            edges = [w for v, w in zip(want, want[1:]) if v != w]
            assert edges.count(0) > 10 and edges.count(1) > 10, f"too few edges: {len(edges)}"


# ---------------------------------------------------------------------------------------------
# Reset


@cocotb.test()
async def test_top_rst_001_to_007_reset_from_driving_state(dut):
    """TOP-RST-001, TOP-RST-002, TOP-RST-003, TOP-RST-004, TOP-RST-005, TOP-RST-007: with every
    output high, a pulse on rst_n in cycle c leaves the pads alone in cycles c to c+2 and shows the
    reset values from cycle c+3, for pulses of 1, 2 and 7 cycles."""
    chip, pads = await bench(dut, {}, uio_used=0xFF, uo_used=UO_ALL)
    for low in (1, 2, 7):
        await load(chip, 0, echo(0, 8))
        await load(chip, 1, echo(8, 6))
        await chip.write(RUN, 0x03)
        await drive(chip, 0, 0xFF, 0xFF)
        await drive(chip, 1, 0, 0x3F)
        await chip.write(ATTN_MASK, TXSTARVE)
        await chip.idle(5)
        driving = (UO_ALL | 1, 0xFF, 0xFF)
        assert outputs(dut) == driving, "not every output is high before the reset"

        fall = len(pads.log)

        def pulse(fall=fall, low=low):
            dut.rst_n.value = int(not fall <= len(pads.log) < fall + low)

        pads.stimulus = pulse
        # Nothing may be driven any more once the reset lands, whatever Chip allowed before.
        await chip.idle(100)
        pads.stimulus = lambda: None
        for n in range(fall, len(pads.log)):
            want = driving if n < fall + 3 else (0, 0, 0)
            assert pads.log[n][:3] == want, f"cycle c+{n - fall}, rst_n low for {low}"
        # The pin configuration and the ATTN mask are back at reset too.
        assert await chip.read1(ATTN_MASK) == 0
        assert await chip.read1(RUN) == 0
        assert outputs(dut) == (0, 0, 0)
