# SPDX-License-Identifier: Apache-2.0
"""Cycle-accurate reference model of the host SPI link, written from `spec/hst.md` alone.

`step` takes the input values during one cycle and returns the output values `spec/hst.md`
requires during that same cycle, then advances to the next one. An output the model names a
strobe carries 1 during cycle `e-1` for "1 at edge `e`" (hst.md, Definitions, *Strobe*).
"""

from __future__ import annotations

from dataclasses import dataclass, field

N = 4
ID_VALUE = 0x47

SSTAT = tuple(0x08 + 2 * s for s in range(N))
SLVL = tuple(0x09 + 2 * s for s in range(N))
RUN = 0x10
SRST = 0x11
IRQ = 0x12
ATTN_CAUSE = 0x13
ATTN_MASK = 0x14
SERR = tuple(0x18 + s for s in range(N))
PMEM_PTR = 0x70
PMEM_DATA = 0x71
TXD = tuple(0x74 + s for s in range(N))
RXD = tuple(0x78 + s for s in range(N))

# HST-MAP-004's write-only configuration addresses.
CONFIG = frozenset(
    [0x20 + 8 * s + k for s in range(N) for k in range(6)]
    + list(range(0x40, 0x47))
    + list(range(0x50, 0x70))
)
NAMED = frozenset(
    (0x00, *SSTAT, *SLVL, RUN, SRST, IRQ, ATTN_CAUSE, ATTN_MASK, *SERR, PMEM_PTR, PMEM_DATA)
    + (*TXD, *RXD)
) | CONFIG
RESERVED = tuple(a for a in range(128) if a not in NAMED)

# HST-WIN-001: the nine window addresses and their word length in bytes.
WINDOW_LEN = {PMEM_DATA: 2, **{a: 4 for a in TXD + RXD}}


def _zeros():
    return [0] * N


@dataclass
class Inputs:
    csn: int = 1
    sck: int = 0
    mosi: int = 0
    clear: int = 0
    irq_flags: int = 0
    parked: list = field(default_factory=_zeros)
    stalled: list = field(default_factory=_zeros)
    stall_cause: list = field(default_factory=_zeros)
    tx_level: list = field(default_factory=_zeros)
    rx_level: list = field(default_factory=_zeros)
    fifo_err: list = field(default_factory=_zeros)
    host_rx_data: list = field(default_factory=_zeros)


@dataclass
class Outputs:
    miso: int = 0
    attn: int = 0
    run: int = 0
    srst: int = 0
    cfg: tuple | None = None  # (cfg_addr, cfg_wdata) while cfg_we = 1
    irq_host_clr: int = 0
    fifo_err_clr: tuple = (0, 0, 0, 0)
    tx_push: int = 0  # one bit per sequencer
    tx_data: int | None = None  # host_tx_data while a push bit is 1
    rx_pop: int = 0
    pmem: tuple | None = None  # (pmem_waddr, pmem_wdata) while pmem_we = 1

    STROBES = ("cfg", "irq_host_clr", "fifo_err_clr", "tx_push", "tx_data", "rx_pop", "pmem")

    def strobing(self) -> bool:
        return bool(
            self.cfg
            or self.irq_host_clr
            or any(self.fifo_err_clr)
            or self.tx_push
            or self.rx_pop
            or self.pmem
        )


class HstModel:
    def __init__(self):
        self.csn_prev = 1
        self.sck_prev = 0
        self.live = False  # a transfer this block has not abandoned (HST-FRM-001, HST-RST-001)
        self.nbits = 0
        self.shift = 0
        self.read = False  # the direction the link currently holds
        self.addr = 0
        self.win_idx = 0
        self.win_word = 0
        self.run = self.srst = self.mask = self.cause = self.ptr = 0
        self.miso = 0
        self.attn = 0
        self.sampled_prev = False
        self.read_byte = 0
        self.rx_word = 0

    def read_value(self, addr: int, i: Inputs) -> int:
        """The value of `addr` during the current cycle (HST-RDL-003)."""
        if addr == 0x00:
            return ID_VALUE
        if addr in SSTAT:
            s = SSTAT.index(addr)
            return i.parked[s] | (i.stalled[s] << 1) | (i.stall_cause[s] << 2)
        if addr in SLVL:
            s = SLVL.index(addr)
            return i.tx_level[s] | (i.rx_level[s] << 4)
        if addr == RUN:
            return self.run
        if addr == SRST:
            return self.srst
        if addr == IRQ:
            return i.irq_flags
        if addr == ATTN_CAUSE:
            return self.cause
        if addr == ATTN_MASK:
            return self.mask
        if addr in SERR:
            return i.fifo_err[SERR.index(addr)]
        if addr == PMEM_PTR:
            return self.ptr
        return 0

    def step(self, i: Inputs) -> Outputs:
        out = Outputs(miso=self.miso, attn=self.attn, run=self.run, srst=self.srst)

        if self.csn_prev and not i.csn:
            self.live, self.nbits, self.shift, self.win_idx = True, 0, 0, 0
            self.read = False
        if i.csn or i.clear:
            self.live = False

        # HST-RDL-001/002/003: the bit that miso carries from the next edge.
        miso_next = self.miso
        if self.sampled_prev:
            miso_next = 0
            if self.read and self.nbits >= 8:
                k = self.nbits % 8
                if k == 0:
                    if self.addr in RXD:
                        if self.win_idx == 0:
                            self.rx_word = i.host_rx_data[RXD.index(self.addr)]
                        self.read_byte = (self.rx_word >> (24 - 8 * self.win_idx)) & 0xFF
                    else:
                        self.read_byte = self.read_value(self.addr, i)
                miso_next = (self.read_byte >> (7 - k)) & 1
        if i.csn or i.clear or not self.read:
            miso_next = 0

        sample = self.live and i.sck and not self.sck_prev
        run_next, srst_next, mask_next, ptr_next = self.run, self.srst, self.mask, self.ptr
        cause_clr = 0

        if sample:
            self.nbits += 1
            self.shift = ((self.shift << 1) | i.mosi) & 0xFF
            if self.nbits == 8:
                self.read = bool(self.shift >> 7)
                self.addr = self.shift & 0x7F
                self.win_idx = 0
            elif self.nbits % 8 == 0:
                byte, a = self.shift, self.addr
                if self.read:
                    if a in RXD and self.win_idx == 0:
                        out.rx_pop = 1 << RXD.index(a)
                elif a == RUN:
                    run_next = byte & 0xF
                elif a == SRST:
                    srst_next = byte & 0xF
                elif a == IRQ:
                    out.irq_host_clr = byte
                elif a == ATTN_CAUSE:
                    cause_clr = byte
                elif a == ATTN_MASK:
                    mask_next = byte
                elif a in SERR:
                    clr = [0] * N
                    clr[SERR.index(a)] = byte & 0xF
                    out.fifo_err_clr = tuple(clr)
                elif a in CONFIG:
                    out.cfg = (a, byte)
                elif a == PMEM_PTR:
                    ptr_next = byte
                elif a == PMEM_DATA:
                    if self.win_idx == 0:
                        self.win_word = byte
                    else:
                        if (self.ptr >> 5) < N:
                            out.pmem = (self.ptr, (self.win_word << 8) | byte)
                        ptr_next = (self.ptr + 1) % 256
                elif a in TXD:
                    self.win_word = ((self.win_word << 8) | byte) & 0xFFFFFFFF
                    if self.win_idx == 3:
                        out.tx_push = 1 << TXD.index(a)
                        out.tx_data = self.win_word
                if a in WINDOW_LEN:
                    self.win_idx = (self.win_idx + 1) % WINDOW_LEN[a]
                else:
                    self.addr = (a + 1) % 128
                    self.win_idx = 0

        # HST-ATN-001/002/003.
        cond = (
            int(any(i.rx_level))
            | int(any((self.run >> s) & 1 and i.tx_level[s] == 0 for s in range(N))) << 1
            | int(any(i.fifo_err)) << 2
            | int(i.irq_flags != 0) << 3
        )
        attn_next = int(bool(self.cause & self.mask))
        cause_next = (self.cause & ~cause_clr) | cond

        self.sampled_prev = bool(sample)
        self.csn_prev, self.sck_prev = i.csn, i.sck
        if i.clear:
            run_next = srst_next = mask_next = ptr_next = cause_next = 0
            miso_next = attn_next = 0
            self.read, self.addr, self.win_idx, self.sampled_prev = False, 0, 0, False
        self.run, self.srst, self.mask, self.ptr = run_next, srst_next, mask_next, ptr_next
        self.cause, self.miso, self.attn = cause_next, miso_next, attn_next
        return out
