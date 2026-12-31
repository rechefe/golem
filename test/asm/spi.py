"""SPI master, mode 0, 8 bits MSB first, one CSn frame per byte, 6 ticks per bit.

SCK, MOSI and CSn are `uo_out[5..7]` (no direction to set up, SEQ-PIN-014), MISO is `ui_in[3]`.
The host pushes a byte in bits 31..24 and reads the received byte from bits 7..0. MISO is
sampled 4 ticks after the SCK fall that changes it, which at one cycle per tick leaves the
slave one whole cycle of clock-to-out.
"""

from .assembler import assemble

SCK_PIN, MOSI_PIN, CSN_PIN, MISO_PIN, TICKS_PER_BIT = 11, 12, 13, 8, 6

MASTER = assemble("""
.program spi_master
.side_set 1                             ; SCK                               SEQ-ENC-003
    set pins, 1         side 0          ; CSn high                          SEQ-SET-001
word:
    pull block          side 0          ;                                   SEQ-FIO-003
    set x, 7            side 0
    set pins, 0         side 0  [1]     ; CSn low
bit:
    out pins, 1         side 0  [2]     ; MOSI changes as SCK falls         SEQ-PIN-004
    nop                 side 1
    in pins, 1          side 1          ;                                   SEQ-IN-001
    jmp x--, bit        side 1          ;                                   SEQ-JMP-003
    push block          side 0          ;                                   SEQ-FIO-002
    set pins, 1         side 0
    jmp word            side 0
""", OUT_BASE=MOSI_PIN, OUT_WIDTH=1, SET_BASE=CSN_PIN, SET_WIDTH=1, SIDE_BASE=SCK_PIN,
    IN_BASE=MISO_PIN, IN_WIDTH=1, OSR_DIR=1, ISR_DIR=1)


class SpiSlave:
    """Mode 0 slave. Answers the k-th frame with `responses[k]`, changing MISO `t_co` cycles
    after CSn or SCK falls (at least 1, TOP-LAT-003), and records each byte it receives on
    MOSI."""

    def __init__(self, responses, *, t_co, bit_cycles):
        assert t_co >= 1, "TOP-LAT-003: a far end answers no sooner than one cycle later"
        self.responses = list(responses)
        self.t_co = t_co
        self.bit_cycles = bit_cycles
        self.received = []
        self.miso = 0
        self.pending = []       # (cycle at which MISO changes, level)
        self.now = 0
        self.csn = self.sck = self.mosi = 0
        self.bits = None        # MOSI bits of the open frame; None when not selected

    def cycle(self, driven):
        csn, sck, mosi = driven[CSN_PIN], driven[SCK_PIN], driven[MOSI_PIN]
        if self.csn and not csn:
            assert not sck, "SCK not idle low when CSn fell"
            self.bits, self.rises = [], []
            self.out = self.responses[len(self.received)]
            self._shift_out()
        elif self.bits is not None and csn:
            assert not sck and len(self.bits) == 8, f"CSn rose after {len(self.bits)} bits"
            gaps = {b - a for a, b in zip(self.rises, self.rises[1:])}
            assert gaps == {self.bit_cycles}, f"SCK period {gaps}"
            self.received.append(int("".join(map(str, self.bits)), 2))
            self.bits = None
        elif self.bits is not None:
            if sck and not self.sck:
                assert mosi == self.mosi, "MOSI changed with the sampling edge"
                self.bits.append(mosi)
                self.rises.append(self.now)
            elif sck:
                assert mosi == self.mosi, "MOSI changed while SCK was high"
            elif self.sck and len(self.bits) < 8:
                self._shift_out()
        while self.pending and self.pending[0][0] <= self.now:
            self.miso = self.pending.pop(0)[1]
        self.csn, self.sck, self.mosi = csn, sck, mosi
        self.now += 1
        return {MISO_PIN: self.miso}

    def _shift_out(self):
        self.pending.append((self.now + self.t_co, (self.out >> (7 - len(self.bits))) & 1))
