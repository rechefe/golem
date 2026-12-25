# SPDX-License-Identifier: Apache-2.0
# cocotb tests for the Tiny Tapeout top (spec/top.md) through the real pins.
# Runs on RTL (`make sim`) and on the gate-level netlist (GATES=yes, in the gds workflow).

import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "formal" / "emet" / "generated"))
from covers import COVERS  # noqa: E402  (generated; see formal/emet/compile.py)

# Read by test/Makefile:11; supplied by the gl_test action in .github/workflows/gds.yaml for
# the gate-level run. Unset (RTL) is everything else, including plain `make sim`.
GATES = os.environ.get("GATES") == "yes"

# Simulated clock period. Every check below counts clock *cycles*, never nanoseconds, so this
# only scales simulated time; the board clock itself (info.yaml `clock_hz`, src/config.json
# `CLOCK_PERIOD`) is the designer's lane and no pin-level test can observe it. Keep it an even
# number of timesteps: cocotb 2.x rejects a fractional `ns` period without an explicit
# `period_high`, which is how the 20 -> 20.833 edit in the first cut of this retime broke all
# three tests at 0.00 ns.
CLOCK_NS = 20

# TOP-PIN-001 (Withdrawn 2026-12-13) states the gate's bit period via its `divisor`, and
# UTX-FRM-001's frame makes the period `T = divisor + 1` cycles. The tests derive T from the
# DUT rather than naming it: `measure_cycles_per_bit` reads it off `uo_out[0]`, and
# `test_bit_period_tracks_divisor` cross-checks it against the `divisor` port of the UART
# instance inside the top. A literal here would have to be edited in lockstep with
# `rtl/src/top.ml`'s `gate_divisor` -- different lane, different PR -- so neither change could
# land first (#8/#25, #26/#28).
DIVISOR_PATH = ("user_project", "golem_uart_tx", "divisor")

# A frame is 10 bit times, so no bounded wait below needs more than a few frames.
WAIT_LIMIT_FRAMES = 3


def assert_emet_ok(dut):
    """issue #19, point 3: emet_fail is sticky, so checking once here (rather
    than at the edge it rises) still catches a failure anywhere earlier in
    this test. Not present under GATES=yes (see tb.v: RTL only).

    issue #110 / PR #115 review (B1): also check emet_any_started. A unit's
    chip-level reset anchor (UTX-RST-002) gates every port its monitor sees to a
    quiescent 0 until the anchor rises; if the anchor never rises -- the reset
    stimulus narrows below the two-edge floor, say -- every check it gates runs on
    the forced-zero vector all run and emet_any_fail reads 0 vacuously. Asserting
    the anchor turns that into a reported failure instead of a silent pass."""
    fail = getattr(dut, "emet_any_fail", None)
    if fail is not None:
        assert int(fail.value) == 0, "an emet property failed during this test"
    started = getattr(dut, "emet_any_started", None)
    if started is not None:
        assert int(started.value) == 1, (
            "an emet chip-level reset anchor (UTX-RST-002) never rose during this "
            "test -- every check it gates ran on forced-zero inputs and passed vacuously"
        )


def tx(dut):
    return int(dut.uo_out.value) & 1


def ready(dut):
    return (int(dut.uo_out.value) >> 1) & 1


def gate_divisor(dut):
    """The `divisor` input of the UART instance inside the top, or None where the hierarchy
    does not survive: the hardened netlist is flat (`golem_uart_tx.bit_index` is a wire name,
    not an instance) and the constant divisor is folded into the logic, so the gate-level run
    has no such signal to read."""
    node = dut
    for name in DIVISOR_PATH:
        node = getattr(node, name, None)
        if node is None:
            return None
    return int(node.value)


async def reset(dut):
    """Holds rst_n low across five edges: more than UTX-RST-002 (spec/uart_tx.md) requires
    of a harness, which is only edges 1 and 2, but never fewer. The chip-level emet gate
    (`_chip_reset_anchor`, issue #110) needs slightly more than that floor -- three
    consecutive `clear = 1` edges of the *run*, not two. Its `started` wire reads 1 from the
    second such edge on (not the third), so the trace it presents begins there, and
    UTX-RST-002's "edge 1 and edge 2" of that presented trace are the run's second and third.
    Five cycles still clears it."""
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)


async def wait_for(dut, predicate, limit, what):
    """Advance to the next falling edge until `predicate` holds, at most `limit` cycles."""
    for _ in range(limit):
        if predicate(dut):
            return
        await FallingEdge(dut.clk)
    assert predicate(dut), f"timed out after {limit} cycles waiting for {what}"


async def measure_cycles_per_bit(dut):
    """TOP-PIN-001 (Withdrawn 2026-12-13): derive the bit period T from the DUT's own output,
    so no cycle count is written down here. Sending 0x00 holds tx low for the start bit plus
    eight zero data bits -- nine bit times exactly, by UTX-FRM-001's frame -- so the low
    interval divided by nine is T. Leaves the DUT idle and ready, with the frame finished."""
    await FallingEdge(dut.clk)
    dut.ui_in.value = 0x00
    dut.uio_in.value = 1
    await FallingEdge(dut.clk)
    dut.uio_in.value = 0

    # An unbounded divisor would be a hung test, not a failing one; 2**16 - 1 is the widest
    # `divisor` the UART takes (its 16-bit width, spec/uart_tx.md's interface table), and nine
    # of its bit times bound the start bit.
    limit = 9 * (1 << 16)
    await wait_for(dut, lambda d: tx(d) == 0, limit, "the start bit")
    low = 0
    while tx(dut) == 0:
        low += 1
        assert low <= limit, f"tx stuck low for {low} cycles"
        await FallingEdge(dut.clk)

    assert low % 9 == 0, (
        f"tx was low for {low} cycles sending 0x00, not a whole number of nine bit times"
    )
    cycles_per_bit = low // 9
    assert cycles_per_bit > 1, f"implausible bit period {cycles_per_bit}"

    # The stop bit and the return of ready still have to pass before the next frame.
    await wait_for(
        dut,
        lambda d: ready(d) == 1,
        WAIT_LIMIT_FRAMES * 10 * cycles_per_bit,
        "ready after the measuring frame",
    )
    return cycles_per_bit


async def send_and_capture(dut, byte, cycles_per_bit):
    """Present `byte` with valid for one cycle, then sample tx mid-bit for 10 bits."""
    await FallingEdge(dut.clk)
    dut.ui_in.value = byte
    dut.uio_in.value = 1
    await FallingEdge(dut.clk)
    dut.uio_in.value = 0
    dut.ui_in.value = 0  # UTX-FRM-002: changing data after accept must not matter
    await ClockCycles(dut.clk, cycles_per_bit // 2)
    bits = []
    for _ in range(10):
        bits.append(tx(dut))
        await ClockCycles(dut.clk, cycles_per_bit)
    return bits


@cocotb.test()
async def test_reset_idle(dut):
    """TOP-RST-001 / UTX-RST-001: after reset the line idles high and ready is set."""
    await reset(dut)
    assert tx(dut) == 1
    assert ready(dut) == 1
    assert int(dut.uio_oe.value) == 0
    assert int(dut.uio_out.value) == 0
    assert int(dut.uo_out.value) >> 2 == 0
    assert_emet_ok(dut)


@cocotb.test()
async def test_bit_period_tracks_divisor(dut):
    """TOP-PIN-001 (Withdrawn 2026-12-13): the bit period observed at the pins is
    `divisor + 1` cycles -- the only check anywhere that ties the top level's bit period to
    the divisor the generator chose (nothing in `make unit` or `make formal` pins
    `gate_divisor`; see the N3 finding on PR #26). On the RTL build `divisor` is read from the
    UART instance the top wires up. On the flattened gate-level netlist there is no such
    signal, so `GOLEM_GATE_DIVISOR` -- exported by the `gl_test` job
    (`.github/workflows/gds.yaml`) from `rtl/src/top.ml`'s `gate_divisor` -- stands in instead
    (#99); its absence under `GATES=yes` fails the test rather than passing it vacuously."""
    await reset(dut)
    cycles_per_bit = await measure_cycles_per_bit(dut)
    divisor = gate_divisor(dut)
    assert GATES or divisor is not None, (
        "no divisor at " + ".".join(DIVISOR_PATH) + " in the RTL build -- "
        "the hierarchy moved; fix the path, do not fall through"
    )
    if GATES:
        raw = os.environ.get("GOLEM_GATE_DIVISOR")
        assert raw is not None, (
            "GATES=yes but GOLEM_GATE_DIVISOR is not set -- the gl_test job's export "
            "(.github/workflows/gds.yaml) dropped; cannot pin the gate-level bit period"
        )
        env_divisor = int(raw)
        assert cycles_per_bit == env_divisor + 1, (
            f"GOLEM_GATE_DIVISOR={env_divisor} means T = {env_divisor + 1} cycles per bit, "
            f"measured {cycles_per_bit}"
        )
    else:
        assert cycles_per_bit == divisor + 1, (
            f"gate divisor {divisor} means T = {divisor + 1} cycles per bit, measured "
            f"{cycles_per_bit}"
        )


@cocotb.test()
async def test_frames_on_pins(dut):
    """TOP-PIN-001 (Withdrawn 2026-12-13): bytes appear on uo_out[0] as 8N1 frames at
    `divisor + 1` cycles per bit."""
    await reset(dut)
    cycles_per_bit = await measure_cycles_per_bit(dut)
    for byte in (0x55, 0xA5, 0x00, 0xFF, 0x3C):
        bits = await send_and_capture(dut, byte, cycles_per_bit)
        start, data_bits, stop = bits[0], bits[1:9], bits[9]
        value = sum(b << i for i, b in enumerate(data_bits))
        assert start == 0, f"start bit for {byte:#04x}"
        assert value == byte, f"sent {byte:#04x}, line carried {value:#04x}"
        assert stop == 1, f"stop bit for {byte:#04x}"
        await ClockCycles(dut.clk, cycles_per_bit)
        assert ready(dut) == 1, "ready after the frame"
    assert_emet_ok(dut)


@cocotb.test()
async def test_busy_ignores_valid(dut):
    """UTX-HSK-001/004: valid held high through a frame is not queued mid-frame; the next
    byte goes out only after ready returns, back to back."""
    await reset(dut)
    cycles_per_bit = await measure_cycles_per_bit(dut)
    await FallingEdge(dut.clk)
    dut.ui_in.value = 0x81
    dut.uio_in.value = 1
    await FallingEdge(dut.clk)
    dut.ui_in.value = 0x7E  # valid stays high with new data during the whole first frame
    await ClockCycles(dut.clk, cycles_per_bit // 2)
    bits = []
    for _ in range(20):
        bits.append(tx(dut))
        await ClockCycles(dut.clk, cycles_per_bit)
    dut.uio_in.value = 0

    def decode(frame):
        assert frame[0] == 0 and frame[9] == 1, f"framing {frame}"
        return sum(b << i for i, b in enumerate(frame[1:9]))

    assert decode(bits[:10]) == 0x81, "first frame unaffected by the held valid"
    assert decode(bits[10:]) == 0x7E, "second byte sent right after the first"
    assert_emet_ok(dut)


@cocotb.test()
async def test_emet_coverage_report(dut):
    """issue #19, point 3: report which emet cover scenarios this run hit.
    Defined last so it sees the covers accumulated by every test above --
    cocotb runs a module's tests in definition order against one continuing
    simulation, and the `_hit` flags are sticky for the whole run."""
    await reset(dut)
    for inst, label in COVERS:
        monitor = getattr(dut, inst, None)
        hit = bool(getattr(monitor, f"{label}_hit").value) if monitor is not None else None
        dut._log.info("emet cover %s.%s: %s", inst, label, "hit" if hit else "MISSED")
    assert_emet_ok(dut)
