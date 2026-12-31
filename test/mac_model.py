# SPDX-License-Identifier: Apache-2.0
"""Cycle-accurate reference model of the MAC-assist units, written from spec/mac.md alone.

One `step` is one rising edge. `outputs(inp)` is what the block's ports carry during the cycle
that edge ends (inputs `inp` held, registers as they stand); `step(inp)` samples `inp` at it.
The model starts in the state `clear` leaves (MAC-RST-001, MAC-RST-003); a harness must still
drive `clear` at its first edge.
"""

from __future__ import annotations

import os

N = 4
CRC_W = int(os.environ.get("MAC_CRC_W", "16"))
MASK = (1 << CRC_W) - 1

J, K, SE0, SE1 = "J", "K", "SE0", "SE1"


class Inputs:
    """The inputs of spec/mac.md's Interface table at one edge."""

    def __init__(self):
        self.clear = 0
        self.run = [0] * N
        self.srst = [0] * N
        self.cfg_addr = 0
        self.cfg_wdata = 0
        self.cfg_we = 0
        self.maccfg_data = [0] * N
        self.maccfg_we = [0] * N
        self.pin_in = 0
        self.chn_out = [0] * N
        self.chn_out_bit = [0] * N
        self.chn_in = [0] * N
        self.chn_in_pin = [0] * N


class Config:
    """The configuration fields; all 0 after `clear` (MAC-RST-001)."""

    def __init__(self):
        self.msel = 0
        self.tdiv_int = [0] * N
        self.tdiv_frac = [0] * N
        self.bt = [0] * N
        self.rs_en = [0] * N
        self.rs_pin = [0] * N
        self.tmr_load = [0] * N
        self.tmr_trap = [0] * N
        self.tmr_irq = [0] * N
        self.refin = [0] * N
        self.refout = [0] * N
        self.xorout = [0] * N
        self.poly = [0] * N
        self.init = [0] * N
        self.res = [0] * N
        self.stf_len = 0
        self.cod_diff = 0
        self.idle = 0
        self.det_dp = 0
        self.det_dm = 0
        self.det_en = 0
        self.det_src = 0
        self.eop_len = 0
        self.crc_sel = 0

    def write(self, addr, byte):
        """MAC-MAP-001."""
        s = self.msel

        def part(arr, lo, width):
            field = ((1 << width) - 1) << lo
            arr[s] = (arr[s] & ~field) | ((byte << lo) & field)

        if addr == 0x50:
            self.msel = byte & 3
        elif addr == 0x51:
            self.tdiv_frac[s] = byte
        elif addr in (0x52, 0x53):
            part(self.tdiv_int, 8 * (addr - 0x52), 8)
        elif addr == 0x54:
            self.rs_en[s] = byte >> 7 & 1
            self.rs_pin[s] = byte & 15
        elif addr == 0x55:
            self.bt[s] = byte & 31
        elif addr in (0x56, 0x57, 0x58):
            part(self.tmr_load, 8 * (addr - 0x56), 8)
        elif addr == 0x59:
            self.tmr_irq[s] = byte >> 5
            self.tmr_trap[s] = byte & 31
        elif addr == 0x5A:
            self.xorout[s] = byte >> 2 & 1
            self.refout[s] = byte >> 1 & 1
            self.refin[s] = byte & 1
        elif addr in (0x5B, 0x5C):
            part(self.poly, 8 * (addr - 0x5B), 8)
        elif addr in (0x5D, 0x5E):
            part(self.init, 8 * (addr - 0x5D), 8)
        elif addr in (0x5F, 0x60):
            part(self.res, 8 * (addr - 0x5F), 8)
        elif addr in (0x61, 0x62) and CRC_W == 32:
            part(self.poly, 8 * (addr - 0x5F), 8)
        elif addr in (0x63, 0x64) and CRC_W == 32:
            part(self.init, 8 * (addr - 0x61), 8)
        elif addr in (0x65, 0x66) and CRC_W == 32:
            part(self.res, 8 * (addr - 0x63), 8)
        elif addr == 0x67:
            self.stf_len = byte & 7
        elif addr == 0x68:
            self.idle = byte >> 1 & 1
            self.cod_diff = byte & 1
        elif addr == 0x69:
            self.det_dm = byte >> 4
            self.det_dp = byte & 15
        elif addr == 0x6A:
            self.det_en = byte >> 7 & 1
            self.det_src = byte & 3
        elif addr == 0x6B:
            self.eop_len = byte & 63
        elif addr == 0x6C:
            self.crc_sel = byte & 3


def crc_step(r, bit, poly, refin):
    """MAC-CRC-001."""
    if refin:
        f = (r & 1) ^ bit
        return (r >> 1) ^ (poly if f else 0)
    f = (r >> (CRC_W - 1)) ^ bit
    return ((r << 1) & MASK) ^ (poly if f else 0)


def line_state(pins, c):
    dp = pins >> c.det_dp & 1
    dm = pins >> c.det_dm & 1
    if dp == dm:
        return SE1 if dp else SE0
    return J if dp == c.idle else K


class Mac:
    def __init__(self):
        self.reset()

    def reset(self):
        """MAC-RST-001."""
        self.c = Config()
        self.crc_en = [0] * N
        self.dir = [0] * N
        self.ref = [0] * N
        self.crc = [0] * N
        self.tmr = [0] * N
        self.to_tick = [0] * N  # edges before the next divider tick; 0 = this edge
        self.acc = [0] * N
        self.owe = [0] * N
        self.ph = [1] * N
        self.rs_prev = [0] * N
        self.stf_owner = None
        self.cod_owner = None
        self.run_count = 0
        self.stferr = 0
        self.lv = 0
        self.stall = None  # None, ("pending", raw ticks before r(B)) or ("stall", ticks left)
        self.sop = self.eop = self.act = 0
        self.lc = 0
        self.eop_given = False
        self.prev_line = SE0

    # ---- what a cycle carries ---------------------------------------------------------------

    def running(self, s, i):
        return bool(i.run[s] and not i.srst[s] and not i.clear)

    def raw(self, s):
        """MAC-CLK-004's table."""
        return self.owe[s] >= 0 if self.to_tick[s] == 0 else self.owe[s] > 0

    def withholding(self, s):
        """MAC-STF-001."""
        if self.stf_owner != s or self.stall is None:
            return False
        kind, n = self.stall
        return kind == "stall" or n == 0

    def trap(self, s):
        return self.tmr[s] == 1

    def tick_en(self, s):
        """MAC-CLK-006."""
        return int(self.raw(s) and not self.withholding(s) and not self.trap(s))

    def stf_we(self, s, i):
        """MAC-STF-003."""
        return int(
            self.stf_owner == s
            and self.stall == ("pending", 0)
            and self.running(s, i)
            and self.raw(s)
            and not self.dir[s]
        )

    def coded(self, bit):
        """MAC-COD-001."""
        return self.lv if bit else self.lv ^ 1

    def se0_sample(self, s, i):
        """MAC-CLK-007."""
        c = self.c
        return bool(c.det_en and s == c.det_src and line_state(i.pin_in, c) == SE0)

    def chn_out_pins(self, s, i):
        """MAC-CHN-002."""
        stf = self.stf_we(s, i)
        bit = 0 if stf else i.chn_out_bit[s]
        if self.cod_owner != s or self.dir[s]:
            return bit
        p0 = self.coded(bit)
        p1 = (p0 ^ 1) if self.c.cod_diff else 0
        return p0 | p1 << 1

    def chn_in_bit(self, s, i):
        """MAC-CHN-002, MAC-COD-002."""
        v = i.chn_in_pin[s]
        if self.dir[s] and self.cod_owner == s and not self.se0_sample(s, i):
            return int(v == self.lv)
        return v

    def mac_crc(self):
        """MAC-CRC-003."""
        s = self.c.crc_sel
        v = self.crc[s]
        if self.c.refout[s]:
            v = int(format(v, f"0{CRC_W}b")[::-1], 2)
        if self.c.xorout[s]:
            v ^= MASK
        return v

    def mac_flags(self):
        """MAC-FLG-001."""
        flags = sum(int(self.crc[s] == self.c.res[s]) << s for s in range(N))
        return flags | self.sop << 4 | self.eop << 5 | self.stferr << 6 | int(any(self.ref)) << 7

    def irq_set(self, i):
        """MAC-TMR-005."""
        v = 0
        for s in range(N):
            if self.trap(s) and self.running(s, i):
                v |= 1 << self.c.tmr_irq[s]
        return v

    def outputs(self, i):
        out = {"mac_flags": self.mac_flags(), "mac_crc": self.mac_crc(), "irq_set": self.irq_set(i)}
        for s in range(N):
            out[f"tick_en_s{s}"] = self.tick_en(s)
            out[f"chn_out_pins_s{s}"] = self.chn_out_pins(s, i)
            out[f"stf_we_s{s}"] = self.stf_we(s, i)
            out[f"chn_in_bit_s{s}"] = self.chn_in_bit(s, i)
            out[f"claim_ref_s{s}"] = self.ref[s]
            out[f"trap_s{s}"] = int(self.trap(s))
            out[f"trap_pc_s{s}"] = self.c.tmr_trap[s]
            # With no `IN` at this edge, MAC-CHN-002 in SE0 is an open question (#347).
            if self.dir[s] and self.cod_owner == s and self.se0_sample(s, i) and not i.chn_in[s]:
                del out[f"chn_in_bit_s{s}"]
        return out

    # ---- the edge ---------------------------------------------------------------------------

    def step(self, i):
        if i.clear:
            rs_prev = [i.pin_in >> self.c.rs_pin[s] & 1 for s in range(N)]
            self.reset()  # MAC-RST-001: clear outranks everything
            self.rs_prev = rs_prev
            return

        c = self.c
        q = c.det_src
        line = line_state(i.pin_in, c)
        running = [self.running(s, i) for s in range(N)]
        raw = [self.raw(s) and running[s] for s in range(N)]
        trap_edge = [self.trap(s) and running[s] for s in range(N)]
        stf_owner, cod_owner = self.stf_owner, self.cod_owner

        stuffed = None  # the owner whose stuffed bit is at this edge, r(B)
        if stf_owner is not None and self.stall == ("pending", 0) and raw[stf_owner]:
            stuffed = stf_owner

        # ---- the chain
        new_lv = self.lv
        new_count = self.run_count
        new_stferr = self.stferr
        new_stall = self.stall
        new_crc = list(self.crc)
        sampled = [False] * N  # an RX chain bit or received stuffed bit, for PH
        completed = None

        for s in range(N):
            tx = bool(i.chn_out[s]) and not self.dir[s]
            rx = bool(i.chn_in[s]) and bool(self.dir[s])
            if not (tx or rx):
                continue
            if rx:
                sampled[s] = True
                if self.se0_sample(s, i):
                    continue  # MAC-CLK-007
                bit = self.chn_in_bit(s, i)
                if cod_owner == s:
                    new_lv = i.chn_in_pin[s]
            else:
                bit = i.chn_out_bit[s]
                if cod_owner == s:
                    new_lv = self.coded(bit)
            if self.crc_en[s]:
                new_crc[s] = crc_step(self.crc[s], bit, c.poly[s], c.refin[s])
            if stf_owner == s:  # MAC-STF-002
                if bit and c.stf_len and self.run_count + 1 >= c.stf_len:
                    new_count = 0
                    completed = s
                elif bit:
                    new_count = min(self.run_count + 1, 7)
                else:
                    new_count = 0

        if stuffed is not None:
            s = stuffed
            if self.dir[s]:  # MAC-STF-004
                sampled[s] = True
                if not self.se0_sample(s, i):
                    if self.chn_in_bit(s, i):
                        new_stferr = 1
                    if cod_owner == s:
                        new_lv = i.chn_in_pin[s]
            elif cod_owner == s:
                new_lv = self.coded(0)
            left = c.bt[s]  # B - 1 more raw ticks
            new_stall = ("stall", left) if left else None
        elif stf_owner is not None and self.stall is not None and raw[stf_owner]:
            kind, n = self.stall
            if kind == "pending":
                new_stall = ("pending", n - 1)
            else:
                new_stall = ("stall", n - 1) if n > 1 else None
        if completed is not None:
            new_stall = ("pending", c.bt[completed])

        # ---- claims (MAC-CLM-001, -002, -004)
        new_stf, new_cod = stf_owner, cod_owner
        new_ref = list(self.ref)
        granted_st = granted_cd = False
        for s in range(N):
            if not i.maccfg_we[s]:
                continue
            d = i.maccfg_data[s]
            want_st, want_cd = d >> 2 & 1, d >> 1 & 1
            if not want_st and stf_owner == s:
                new_stf = None
            if not want_cd and cod_owner == s:
                new_cod = None
            ok = True
            if want_st and (stf_owner not in (None, s) or granted_st):
                ok = False
            if want_cd and (cod_owner not in (None, s) or granted_cd):
                ok = False
            new_ref[s] = int(not ok)
            if ok:
                if want_st:
                    new_stf, granted_st = s, True
                if want_cd:
                    new_cod, granted_cd = s, True
        for s in range(N):
            if i.srst[s]:
                if stf_owner == s:
                    new_stf = None
                    new_stferr = 0
                if cod_owner == s:
                    new_cod = None

        # ---- unit starts and cancels (MAC-CFG-002, MAC-CLM-005, MAC-STF-007)
        def reset_by(s):
            return bool(i.maccfg_we[s] and i.maccfg_data[s] >> 4 & 1)

        if new_stf is not None and (new_stf != stf_owner or reset_by(new_stf)):
            new_count, new_stall, new_stferr = 0, None, 0
        if new_cod is not None and (new_cod != cod_owner or reset_by(new_cod)):
            new_lv = c.idle
        if new_stf != stf_owner:
            if new_stf is None:
                new_stall = None

        # ---- timer (MAC-TMR-001, -006, -007)
        new_tmr = []
        for s in range(N):
            d = i.maccfg_data[s]
            v = self.tmr[s]
            if i.srst[s]:
                v = 0
            elif trap_edge[s]:
                v = 0
            elif i.maccfg_we[s] and d == 0:
                v = 0
            elif reset_by(s):
                v = c.tmr_load[s]
            elif v > 1:
                v -= 1
            new_tmr.append(v)

        # ---- time base (MAC-CLK-001, -003, -004)
        for s in range(N):
            B = c.bt[s] + 1
            pin = i.pin_in >> c.rs_pin[s] & 1
            changed = pin != self.rs_prev[s]
            self.rs_prev[s] = pin
            if not running[s]:
                self.acc[s], self.to_tick[s], self.owe[s], self.ph[s] = 0, 0, 0, B
                continue
            raw_s = self.raw(s)
            if raw_s:
                self.ph[s] = 0 if sampled[s] else min(self.ph[s] + 1, B)
            tick = self.to_tick[s] == 0
            I = c.tdiv_int[s]
            transition = bool(c.rs_en[s] and self.dir[s] and I >= 1 and changed)
            owe = self.owe[s]
            if tick and owe < 0:
                owe += 1
            elif not tick and owe > 0:
                owe -= 1
            if tick:
                if I == 0:
                    self.acc[s], self.to_tick[s], owe = 0, 0, 0
                else:
                    total = self.acc[s] + c.tdiv_frac[s]
                    self.acc[s] = total & 0xFF
                    self.to_tick[s] = I + (total >> 8) - 1
            else:
                self.to_tick[s] -= 1
            if transition:
                self.acc[s], self.to_tick[s] = 0, I - 1
                p = self.ph[s]
                owe = B // 2 - p if p < B else 0
            self.owe[s] = owe

        # ---- detector (MAC-CLK-002, -005, -008)
        sop_ev = eop_ev = False
        if line != self.prev_line:
            self.lc = 0
            self.eop_given = False
        elif raw[q] and self.lc < 63:
            self.lc += 1
            Bq = c.bt[q] + 1
            if c.det_en and line == K and not self.act and self.lc == 3 * Bq // 2:
                sop_ev = True
            if c.det_en and line == SE0 and c.eop_len and self.lc == c.eop_len and not self.eop_given:
                eop_ev = True
        if line != SE0:
            self.eop_given = False
        if i.srst[q]:
            sop_ev = eop_ev = False
        self.prev_line = line

        if reset_by(q):
            self.sop = self.eop = 0
        if sop_ev:
            self.sop, self.eop, self.act = 1, 0, 1
            new_dir = [i.maccfg_data[s] & 1 if i.maccfg_we[s] else self.dir[s] for s in range(N)]
            if new_cod == q and new_dir[q]:
                new_lv = i.pin_in >> c.det_dp & 1
            if new_stf == q and new_dir[q]:
                new_count, new_stall = 1, None
        if eop_ev:
            self.eop, self.sop, self.act = 1, 0, 0
            self.eop_given = True
        if not c.det_en:
            self.sop = self.eop = self.act = 0
        if i.srst[q]:
            self.sop = self.eop = self.act = 0
            self.lc = 0
            self.eop_given = False

        # ---- commit
        for s in range(N):
            if i.maccfg_we[s]:  # MAC-CFG-001
                self.crc_en[s] = i.maccfg_data[s] >> 3 & 1
                self.dir[s] = i.maccfg_data[s] & 1
            if reset_by(s):
                new_crc[s] = c.init[s]  # MAC-CRC-002
            if i.srst[s]:  # MAC-RST-002
                self.crc_en[s] = self.dir[s] = new_ref[s] = new_crc[s] = 0
        self.crc, self.ref, self.tmr = new_crc, new_ref, new_tmr
        self.stf_owner, self.cod_owner = new_stf, new_cod
        self.run_count, self.stferr, self.stall, self.lv = new_count, new_stferr, new_stall, new_lv
        if i.cfg_we:  # MAC-MAP-002: read by everything above at its old value
            c.write(i.cfg_addr, i.cfg_wdata)
