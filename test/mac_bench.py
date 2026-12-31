# SPDX-License-Identifier: Apache-2.0
"""Drives `golem_mac` at its own ports and checks every output, every cycle, against `mac_model`.

MAC-RST-003: `Bench.start` samples `clear` = 1 at the first edge, and no output is read before it.
"""

from __future__ import annotations

from cocotb.triggers import Timer

from mac_model import N, Inputs, Mac

PER_SEQ = ("run", "srst", "maccfg_data", "maccfg_we", "chn_out", "chn_out_bit", "chn_in", "chn_in_pin")
SHARED = ("clear", "cfg_addr", "cfg_wdata", "cfg_we", "pin_in")


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.m = Mac()
        self.i = Inputs()
        self.edge = 0
        self.out = {}
        self.driven = {}

    def _set(self, name, value):
        if self.driven.get(name) != value:
            getattr(self.dut, name).value = value
            self.driven[name] = value

    def drive(self):
        for name in SHARED:
            self._set(name, getattr(self.i, name))
        for name in PER_SEQ:
            for s, value in enumerate(getattr(self.i, name)):
                self._set(f"{name}_s{s}", value)

    def get(self, name):
        return int(getattr(self.dut, name).value)

    async def start(self):
        self.dut.clock.value = 0
        self.i.clear = 1
        self.drive()
        await Timer(5, unit="ns")
        self.dut.clock.value = 1
        await Timer(5, unit="ns")
        self.dut.clock.value = 0
        self.m.step(self.i)
        self.i.clear = 0
        self.edge = 1

    async def peek(self):
        """The outputs during the current cycle, each checked against the model."""
        self.drive()
        await Timer(1, unit="ns")
        want = self.m.outputs(self.i)
        self.out = {name: self.get(name) for name in want}
        bad = {n: (self.out[n], v) for n, v in want.items() if self.out[n] != v}
        assert not bad, f"edge {self.edge + 1}: (design, spec model) {bad}"
        return self.out

    async def clock(self):
        """One edge. Returns the outputs sampled at it, then drops the one-edge strobes."""
        out = await self.peek()
        for s in range(N):  # MAC-CFG-001, **Definitions**: a `maccfg` write is a tick edge
            if self.i.maccfg_we[s] and not self.i.clear:
                assert self.i.run[s] and self.m.tick_en(s), f"harness: maccfg off a tick, s={s}"
        self.dut.clock.value = 1
        await Timer(5, unit="ns")
        self.dut.clock.value = 0
        self.m.step(self.i)
        self.edge += 1
        self.i.clear = self.i.cfg_we = 0
        for s in range(N):
            self.i.maccfg_we[s] = self.i.chn_out[s] = self.i.chn_in[s] = self.i.srst[s] = 0
        return out

    async def clocks(self, n):
        for _ in range(n):
            await self.clock()

    # ---- the host and the sequencers -----------------------------------------------------

    async def cfg(self, addr, *data):
        for k, byte in enumerate(data):
            self.i.cfg_addr, self.i.cfg_wdata, self.i.cfg_we = addr + k, byte, 1
            await self.clock()

    async def setup(self, s=0, *, tdiv=None, frac=None, bt=None, rs=None, load=None, trap=None,
                    irq=0, crc=None, poly=None, init=None, res=None):
        """Writes the given fields of sequencer `s` (MAC-MAP-001). `rs` is a pin, `crc` byte 0x5A."""
        await self.cfg(0x50, s)
        if frac is not None:
            await self.cfg(0x51, frac)
        if tdiv is not None:
            await self.cfg(0x52, tdiv & 0xFF, tdiv >> 8)
        if rs is not None:
            await self.cfg(0x54, 0x80 | rs)
        if bt is not None:
            await self.cfg(0x55, bt)
        if load is not None:
            await self.cfg(0x56, load & 0xFF, load >> 8 & 0xFF, load >> 16)
        if trap is not None or irq:
            await self.cfg(0x59, irq << 5 | (trap or 0))
        if crc is not None:
            await self.cfg(0x5A, crc)
        for addr, value in ((0x5B, poly), (0x5D, init), (0x5F, res)):
            if value is not None:
                await self.cfg(addr, value & 0xFF, value >> 8)

    async def to_tick(self, s, limit=100_000):
        """Waits for the cycle of a tick edge of `s`, the only edge an instruction is applied at."""
        for _ in range(limit):
            if (await self.peek())[f"tick_en_s{s}"] and self.i.run[s]:
                return
            await self.clock()
        raise AssertionError(f"no tick of sequencer {s} in {limit} edges")

    def put_maccfg(self, s, value):
        self.i.maccfg_we[s], self.i.maccfg_data[s] = 1, value

    async def maccfg(self, s, value):
        await self.to_tick(s)
        self.put_maccfg(s, value)
        return await self.clock()

    async def out_bit(self, s, bit):
        """An `OUT pins, 1`. Returns the two pins it drives."""
        await self.to_tick(s)
        self.i.chn_out[s], self.i.chn_out_bit[s] = 1, bit
        return (await self.clock())[f"chn_out_pins_s{s}"]

    async def in_bit(self, s, level):
        """An `IN pins, 1` of `level`. Returns the bit `ISR` takes."""
        await self.to_tick(s)
        self.i.chn_in[s], self.i.chn_in_pin[s] = 1, level
        return (await self.clock())[f"chn_in_bit_s{s}"]
