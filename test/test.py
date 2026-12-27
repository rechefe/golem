# SPDX-License-Identifier: Apache-2.0
# cocotb tests for the Tiny Tapeout top (spec/top.md) through the real pins.
# Runs on RTL (`make sim`) and on the gate-level netlist (GATES=yes, in the gds workflow).
#
# The host link is held idle (CSn high, SCK low), so no pin-configuration write and no sequencer
# drive can occur and the reset values must persist, whatever the other inputs do.

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

CLOCK_NS = 20

CSN = 1 << 0  # ui_in[0], TOP-PIN-002
SCK = 1 << 1  # ui_in[1]
# TOP-RST-007's pins uo_out[7:4] and uo_out[2], plus MISO uo_out[3] (TOP-RST-005). uo_out[1] is
# also TOP-RST-007's and uo_out[0] is TOP-RST-004's: neither is checked here (issue #248).
UO_LOW_MASK = 0xFC

# TOP-RST-001: a pad value of cycle c reaches `clear` in cycle c+2, which edge c+3 samples, so the
# reset values are due from cycle c+3 (TOP-RST-002).
RESET_LATENCY = 3


def check_reset_values(dut, where):
    for name in ("uio_oe", "uio_out"):
        value = getattr(dut, name).value
        assert value.is_resolvable and int(value) == 0, f"{name} = {value}, {where}"
    bits = str(dut.uo_out.value)  # MSB first
    low = "".join(bits[7 - i] for i in range(8) if UO_LOW_MASK >> i & 1)
    assert set(low) == {"0"}, f"uo_out = {bits}, {where}"


def drive_random(dut, rng):
    dut.ui_in.value = (rng.getrandbits(8) & ~SCK) | CSN
    dut.uio_in.value = rng.getrandbits(8)
    dut.ena.value = rng.getrandbits(1)  # TOP-ENA-001


async def step(dut, rng):
    await FallingEdge(dut.clk)
    drive_random(dut, rng)


async def start(dut, rng):
    dut.rst_n.value = 0
    drive_random(dut, rng)
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    await FallingEdge(dut.clk)


async def reset_and_check(dut, rng, low_cycles, run_cycles):
    """Pull rst_n low for `low_cycles` cycles, release it, and check every cycle from the first
    one TOP-RST-002 constrains until `run_cycles` after the release."""
    dut.rst_n.value = 0
    for cycle in range(low_cycles + run_cycles):
        if cycle == low_cycles:
            dut.rst_n.value = 1
        await step(dut, rng)
        if cycle + 1 >= RESET_LATENCY:
            check_reset_values(dut, f"cycle {cycle + 1} after rst_n fell, low for {low_cycles}")


@cocotb.test()
async def test_top_rst_002_003_zero_after_reset(dut):
    """TOP-RST-002, TOP-RST-003 (and TOP-RST-005, TOP-RST-007 on uo_out[7:2]): from the first
    edge the reset values are due, through reset and long after it."""
    rng = random.Random(246)
    await start(dut, rng)
    await reset_and_check(dut, rng, low_cycles=10, run_cycles=5000)


@cocotb.test()
async def test_top_rst_002_003_reset_from_activity(dut):
    """TOP-RST-002, TOP-RST-003 "from any state": reset again after random input activity, with
    pulses down to one cycle (TOP-RST-001's per-cycle rule)."""
    rng = random.Random(247)
    await start(dut, rng)
    await reset_and_check(dut, rng, low_cycles=10, run_cycles=10)
    for low_cycles in (1, 1, 2, 3, 5, 1, 8, 2):
        for _ in range(rng.randrange(1, 600)):
            await step(dut, rng)
            check_reset_values(dut, "between resets")
        await reset_and_check(dut, rng, low_cycles=low_cycles, run_cycles=50)
