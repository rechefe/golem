# SPDX-License-Identifier: Apache-2.0
"""Reference model of the per-sequencer FIFOs, written from `spec/fif.md` alone (`FIF-*`).

`outputs` is what the block drives during the cycle ending at an edge, from the contents at
that edge and the combinational status inputs; `step` applies that edge.
"""

from __future__ import annotations

from collections import deque

N = 4
DEPTH = 4


class FifModel:
    def __init__(self):
        # FIF-RST-003: traces begin in reset, so the model starts empty with no error.
        self.tx = [deque() for _ in range(N)]
        self.rx = [deque() for _ in range(N)]
        self.err = [0] * N

    def outputs(self, run, stall) -> dict:
        tx, rx = self.tx, self.rx
        return {
            "tx_data": [q[0] if q else 0 for q in tx],            # FIF-TXQ-003
            "tx_empty": [int(not q) for q in tx],                 # FIF-TXQ-002
            "rx_full": [int(len(q) == DEPTH) for q in rx],        # FIF-RXQ-002
            "host_rx_data": [q[0] if q else 0 for q in rx],       # FIF-RXQ-003
            "tx_level": [min(len(q), 15) for q in tx],            # FIF-STA-004
            "rx_level": [min(len(q), 15) for q in rx],            # FIF-STA-005
            "fifo_err": list(self.err),                           # FIF-ERR-005
            "parked": [int(not r) for r in run],                  # FIF-STA-001
            "stalled": [int(c != 0) for c in stall],              # FIF-STA-002
            "stall_cause": list(stall),                           # FIF-STA-003
        }

    def step(self, clear, tx_pop, rx_push, rx_data, tx_push, tx_wdata, rx_pop, err_clr):
        for s in range(N):
            if clear:  # FIF-RST-001, FIF-RST-002
                self.tx[s].clear()
                self.rx[s].clear()
                self.err[s] = 0
                continue
            events = 0
            for q, push, data, pop, over, under in (
                (self.tx[s], tx_push[s], tx_wdata, tx_pop[s], 0b0001, 0b0010),
                (self.rx[s], rx_push[s], rx_data[s], rx_pop[s], 0b0100, 0b1000),
            ):
                # FIF-TXQ-001, FIF-RXQ-001: both decided on the contents at this edge.
                n = len(q)
                if push and n == DEPTH:
                    events |= over  # FIF-ERR-001, FIF-ERR-003
                if pop and n == 0:
                    events |= under  # FIF-ERR-002, FIF-ERR-004
                if pop and n:
                    q.popleft()
                if push and n < DEPTH:
                    q.append(data)
            self.err[s] = (self.err[s] & ~err_clr[s] & 0xF) | events  # FIF-ERR-005: set wins
