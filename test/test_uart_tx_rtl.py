# SPDX-License-Identifier: Apache-2.0
# golem_uart_tx (spec/uart_tx.md, UTX-*) at its own ports, with the compiled emet monitor.

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "formal" / "emet" / "generated"))
from covers import COVERS  # noqa: E402  (generated; see formal/emet/compile.py)

CLOCK_NS = 20
# T = divisor + 1: the shortest bit, two short ones, and 115200 baud at 48 MHz.
DIVISORS = (0, 1, 2, 416)


def assert_emet_ok(dut):
    """emet_fail is sticky, so one check covers every edge so far."""
    assert int(dut.emet_any_fail.value) == 0, "an emet property failed"


def tx(dut):
    return int(dut.tx.value)


def ready(dut):
    return int(dut.ready.value)


async def reset(dut, divisor):
    """clear is high from time 0, so every trace starts as UTX-RST-002 requires."""
    dut.clear.value = 1
    dut.data.value = 0
    dut.valid.value = 0
    dut.divisor.value = divisor
    cocotb.start_soon(Clock(dut.clock, CLOCK_NS, unit="ns").start())
    await ClockCycles(dut.clock, 5)
    await FallingEdge(dut.clock)
    dut.clear.value = 0
    await FallingEdge(dut.clock)


async def capture(dut, cycles_per_bit, count):
    """Sample every cycle of `count` bit times, starting in the cycle after the accept edge."""
    bits = []
    for _ in range(count):
        samples = []
        for _ in range(cycles_per_bit):
            samples.append(tx(dut))
            assert ready(dut) == 0, "ready during a frame"
            await FallingEdge(dut.clock)
        assert len(set(samples)) == 1, f"tx changed inside bit {len(bits)}: {samples}"
        bits.append(samples[0])
    return bits


def decode(frame):
    assert frame[0] == 0 and frame[9] == 1, f"framing {frame}"
    return sum(b << i for i, b in enumerate(frame[1:9]))


@cocotb.test()
async def test_utx_rst_001(dut):
    """UTX-RST-001: after clear the line idles high and ready is set, mid-frame included."""
    await reset(dut, 2)
    assert tx(dut) == 1
    assert ready(dut) == 1
    dut.valid.value = 1
    await FallingEdge(dut.clock)
    dut.valid.value = 0
    await ClockCycles(dut.clock, 5 * 3)  # past bit 4 of 10, T = 3
    await FallingEdge(dut.clock)
    assert ready(dut) == 0, "not mid-frame"
    dut.clear.value = 1
    await FallingEdge(dut.clock)
    assert tx(dut) == 1
    assert ready(dut) == 1
    dut.clear.value = 0
    await ClockCycles(dut.clock, 40)
    assert_emet_ok(dut)


@cocotb.test()
async def test_utx_frm_001_frm_002(dut):
    """UTX-FRM-001/002, UTX-HSK-003: 8N1 frames at divisor + 1 cycles per bit, with data and
    divisor changed after the accept edge."""
    for divisor in DIVISORS:
        await reset(dut, divisor)
        for byte in (0x55, 0xA5, 0x00, 0xFF, 0x3C):
            dut.divisor.value = divisor
            dut.data.value = byte
            dut.valid.value = 1
            await FallingEdge(dut.clock)
            dut.valid.value = 0
            dut.data.value = byte ^ 0xFF
            dut.divisor.value = divisor ^ 0xFFFF
            assert decode(await capture(dut, divisor + 1, 10)) == byte, f"divisor {divisor}"
            assert ready(dut) == 1 and tx(dut) == 1, "idle after the frame"
    assert_emet_ok(dut)


@cocotb.test()
async def test_utx_hsk_001_hsk_004(dut):
    """UTX-HSK-001/004: valid held high through a frame is not queued mid-frame; the next byte
    goes out only after ready returns, back to back."""
    for divisor in DIVISORS:
        await reset(dut, divisor)
        dut.data.value = 0x81
        dut.valid.value = 1
        await FallingEdge(dut.clock)
        dut.data.value = 0x7E
        assert decode(await capture(dut, divisor + 1, 10)) == 0x81, f"divisor {divisor}"
        assert ready(dut) == 1, "ready between back-to-back frames"
        await FallingEdge(dut.clock)
        dut.valid.value = 0
        assert decode(await capture(dut, divisor + 1, 10)) == 0x7E, f"divisor {divisor}"
        assert ready(dut) == 1
    assert_emet_ok(dut)


@cocotb.test()
async def test_emet_coverage_report(dut):
    """Report which emet cover scenarios this run hit. Defined last: the flags are sticky."""
    await reset(dut, 2)
    for inst, label in COVERS:
        monitor = getattr(dut, inst, None)
        hit = bool(getattr(monitor, f"{label}_hit").value) if monitor is not None else None
        dut._log.info("emet cover %s.%s: %s", inst, label, "hit" if hit else "MISSED")
    assert_emet_ok(dut)
