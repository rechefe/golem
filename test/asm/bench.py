"""Runs assembled programs on the reference model of SEQ-EXE-006 (`seq_model.py`), with a far
end on the pads.

A far end is anything with `cycle(driven) -> pulls`, called once per clock cycle: `driven` maps
each output pin index (spec/seq.md, "Pin index spaces") to the level golem drives on it, or None
where a `uio` pad is released, and `pulls` maps an input pin index to the level the far end
drives onto that pad during the same cycle. An undriven `uio` pad reads 1 (pull-up). A pull that
answers an edge in `driven` must first appear in a later cycle's return (TOP-LAT-003).
"""

from collections import deque

from seq_model import N, WORDS, SeqBlock, SeqConfig


class Bench:
    def __init__(self, programs, far, *, divider=1, open_drain=()):
        """`programs` maps a sequencer index to its `Program`; one tick is `divider` cycles."""
        self.block = SeqBlock()
        for s, program in programs.items():
            self.block.load_program(s, list(program.words) + [0] * (WORDS - len(program.words)))
        self.far = far
        self.divider = divider
        self.run = [int(s in programs) for s in range(N)]
        self.tx = [deque() for _ in range(N)]
        self.rx = [[] for _ in range(N)]
        self.cycles = 0
        self.stalls = [0] * N  # every stall cause seen so far, ORed (SEQ-EXE-004).
        # SEQ-RST-006: every trace opens with `clear`; the synchronisers fill meanwhile.
        self.pads = self._pads(0, 0)
        for _ in range(3):
            out = self._edge(clear=1)
            self.pads = self._pads(out["pin_out"], out["pin_oe"])
        for s, program in programs.items():
            self.block.cfg[s] = SeqConfig(**program.config.registers())
        for pin in open_drain:
            self.block.pin_cfg.OD[pin] = 1
        self.irq_flags = 0

    def _edge(self, clear=0):
        tick = int(self.cycles % self.divider == 0)
        out = self.block.step(
            clear, [0] * N if clear else self.run, [tick] * N, self.pads,
            [q[0] if q else 0 for q in self.tx], [int(not q) for q in self.tx], [0] * N,
            mac_flags=0, mac_crc=0, irq_host_clr=0)
        self.cycles += 1
        return out

    def _pads(self, pin_out, pin_oe):
        driven = {i: (pin_out >> i) & 1 for i in range(14)}
        for i in range(8):
            if not (pin_oe >> i) & 1:
                driven[i] = None
        pulls = self.far.cycle(driven)
        pads = {i: pulls.get(i, 0) for i in range(8, 13)}
        for i in range(8):
            level = driven[i]
            if level is None:
                level = pulls.get(i, 1)
            else:
                assert pulls.get(i, level) == level, f"cycle {self.cycles}: contention on uio[{i}]"
            pads[i] = level
        return pads

    def step(self):
        out = self._edge()
        for s in range(N):
            self.stalls[s] |= out["stall"][s]
            if out["tx_pop"][s] and self.tx[s]:
                self.tx[s].popleft()
            if out["rx_push"][s]:
                self.rx[s].append(out["rx_data"][s])
        self.irq_flags = sum(bit << k for k, bit in enumerate(out["irq_flags"]))
        self.pads = self._pads(out["pin_out"], out["pin_oe"])

    def cycle_for(self, cycles):
        for _ in range(cycles):
            self.step()

    def run_until(self, done, limit=200_000):
        for _ in range(limit):
            if done():
                return
            self.step()
        raise AssertionError(f"not done after {limit} cycles")
