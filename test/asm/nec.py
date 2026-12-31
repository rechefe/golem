"""NEC infrared remote control: a transmitter, a receiver, and a far end for both.

The transmitter drives the 38 kHz-modulated LED signal on `uo_out[5]`. The receiver reads a
demodulator module's output (low during a burst, high otherwise) on `uio[1]`, where `jmp pin`
reaches (SEQ-JMP-004). Each sequencer has its own tick from its fractional divider
(MAC-CLK-001): `dividers()` gives the two register writes, for a 48 MHz clock.

`TX`   tick = 1/8 of a carrier period, so NEC's unit T = 562.5 us is 171 ticks. A burst of T is
       21 carrier pulses (0.98 T); a bit takes 2 T (0) or 4 T (1) from burst to burst. TX FIFO:
       one word per frame (`frame_word`), sent LSB first: address, ~address, command, ~command.
       At least 4.5 ms idle follows each frame.

`RX`   tick = T/16. RX FIFO: the frame's four bytes as one word, the first byte in bits 7..0
       (`unpack`); a repeat code is the word 0, which no frame can be. A frame whose fourth byte
       is not the inverse of its third is not pushed and raises IRQ flag 0. The address pair is
       the host's to check: extended NEC uses both bytes as a 16-bit address.
       A frame cut short is not timed out: the next leader and bits complete its word. That
       next frame is lost, and IRQ flag 0 is raised unless the mixed word passes the check, in
       which case a wrong word is pushed (seen for cuts after 14 to 18 bits).
"""

from .assembler import assemble

TX_PIN = 11                 # output pin index: uo_out[5]
RX_PIN = 1                  # uio[1]
BAD_IRQ = 0
REPEAT = 0

TX = assemble("""
.program nec_tx
    set x, 21               ; 0b10101
    mov isr, null           ;                                                   SEQ-MOV-003
    in x, 5                 ;                                                   SEQ-IN-001
    in x, 4                 ; 0b1_0101_0101 = 341
    mov y, isr              ; Y: pulses in the 9 ms leader, less one
frame:
    pull block              ;                                                   SEQ-FIO-003
    mov x, y
leader:
    set pins, 1 [2]         ; a carrier pulse: 3 ticks high, 5 low              SEQ-EXE-003
    set pins, 0 [3]
    jmp x--, leader         ; 342 pulses = 9 ms                                 SEQ-JMP-003
    mov x, y
gap:
    jmp x--, gap [3]        ; 4.5 ms
bit:
    set x, 20
mark:
    set pins, 1 [2]
    set pins, 0 [3]
    jmp x--, mark           ; 21 pulses
    jmp !osre, space        ; 32 bits gone: that was the stop burst             SEQ-REG-007
    mov x, y
idle:
    jmp x--, idle [3]       ; 4.5 ms before the next frame
    jmp frame
space:
    out x, 1                ;                                                   SEQ-OUT-001
    jmp !x, short
    set x, 10
long:
    jmp x--, long [30]      ; a 1: 2 T = 342 ticks more
short:
    set x, 7
rest:
    jmp x--, rest [20]      ; to 2 T from the burst's start
    jmp bit
""", SET_BASE=TX_PIN, SET_WIDTH=1, ISR_DIR=1)

RX = assemble("""
.program nec_rx
start:
    wait 1, pin 1           ;                                                   SEQ-WAI-001
    wait 0, pin 1           ; a burst
    set x, 15
lead:
    jmp pin 1, start        ; it has to last 8 T to be a leader                 SEQ-JMP-004
    jmp x--, lead [6]
    wait 1, pin 1
    set x, 11
space:
    jmp !pin 1, repeat      ; a space under 6 T: a repeat code
    jmp x--, space [6]
    set x, 31
bits:
    wait 0, pin 1
    wait 1, pin 1 [23]      ; 1.5 T after a burst: still high for a 1, in the next burst for a 0
    in pins, 1              ;                                                   SEQ-IN-001
    jmp x--, bits
    mov osr, ~isr           ;                                                   SEQ-MOV-004
    out null, 16
    out x, 8                ; ~command
    mov osr, isr
    out null, 24
    out y, 8                ; the fourth byte
    jmp x!=y, bad           ;                                                   SEQ-JMP-002
    push block              ;                                                   SEQ-FIO-002
    jmp start
bad:
    irq set 0               ;                                                   SEQ-IRQ-002
    jmp start
repeat:
    wait 1, pin 1           ; the repeat code's stop burst
    mov isr, null
    push block
    jmp start
""", IN_BASE=RX_PIN, IN_WIDTH=1)

# (TDIV_INT, TDIV_FRAC) at 48 MHz: 8 ticks to a 38 kHz period, 16 ticks to T.
TX_TDIV = (157, 228)
RX_TDIV = (1687, 128)


def dividers(tx_s, rx_s, tx=TX_TDIV, rx=RX_TDIV):
    """`(address, bytes)` host writes: MSEL, then TDIV_FRAC and TDIV_INT (MAC-MAP-001)."""
    return [(0x50, (s, frac, whole & 0xFF, whole >> 8))
            for s, (whole, frac) in ((tx_s, tx), (rx_s, rx))]


def frame_word(address, command):
    return (address | (address ^ 0xFF) << 8 | command << 16 | (command ^ 0xFF) << 24)


def unpack(word):
    return tuple(word.to_bytes(4, "little"))


# The far end. It knows the NEC format, not the programs: T = 562.5 us, a 38 kHz carrier, a
# 16 T leader and 8 T space (4 T in a repeat code), bits of a T burst and a T or 3 T space.
CLOCK_HZ = 48_000_000
UNIT = CLOCK_HZ * 9 // 16_000           # T in clock cycles
CARRIER = CLOCK_HZ / 38_000             # one carrier period in clock cycles


class Transmitter:
    """A demodulator's output: queued bursts and spaces, low during a burst. `unit` is the
    remote's T in cycles; `stretch` is added to every burst and taken off the space after it,
    as receiver modules do."""

    def __init__(self, unit=UNIT, stretch=0):
        self.unit, self.stretch = unit, stretch
        self.segments = []      # [level, cycles left]

    def burst(self, units, space):
        self.segments.append([0, round(units * self.unit) + self.stretch])
        self.segments.append([1, round(space * self.unit) - self.stretch])

    def frame(self, data, gap=20):
        """Four bytes, sent as given: the inverses are the caller's."""
        assert len(data) == 4
        self.burst(16, 8)
        for byte in data:
            for k in range(8):
                self.burst(1, 3 if byte >> k & 1 else 1)
        self.burst(1, gap)

    def repeat(self, gap=20):
        self.burst(16, 4)
        self.burst(1, gap)

    @property
    def busy(self):
        return bool(self.segments)

    def level(self, cycles=1):
        """The line's level for the next `cycles`, which must not outlast the segment."""
        if not self.segments:
            return 1
        level, left = self.segments[0]
        assert cycles <= left
        if left == cycles:
            self.segments.pop(0)
        else:
            self.segments[0][1] = left - cycles
        return level


class Receiver:
    """Watches the LED signal: `edge(now, level)` at every change, `frames()` to decode."""

    def __init__(self, unit=UNIT, carrier=CARRIER):
        self.unit, self.carrier = unit, carrier
        self.level = 0
        self.pulses = []        # [rise, fall]

    def edge(self, now, level):
        if level == self.level:
            return
        self.level = level
        if level:
            self.pulses.append([now, None])
        else:
            self.pulses[-1][1] = now

    def bursts(self):
        """(start, pulses) of each burst, having checked the carrier in every one."""
        slack = 1 + 0.01 * self.carrier
        out, previous = [], None
        for rise, fall in self.pulses:
            assert fall is not None, "the LED is still on"
            high = fall - rise
            assert 0.25 * self.carrier - 1 <= high <= 0.5 * self.carrier + 1, (
                f"cycle {rise}: a pulse of {high} cycles, carrier {self.carrier:.0f}")
            if previous is None or rise - previous > 1.5 * self.carrier:
                out.append([rise, 1])
            else:
                assert abs(rise - previous - self.carrier) <= slack, (
                    f"cycle {rise}: carrier period {rise - previous}, not {self.carrier:.1f}")
                out[-1][1] += 1
            previous = rise
        return out

    def _near(self, value, units, tolerance, what):
        assert abs(value - units * self.unit) <= tolerance * units * self.unit, (
            f"{what}: {value / self.unit:.3f} T, not {units} T")

    def frames(self):
        """The four bytes of each frame seen."""
        bursts = self.bursts()
        assert len(bursts) % 34 == 0, f"{len(bursts)} bursts is no whole number of frames"
        out, end = [], None
        for k in range(0, len(bursts), 34):
            frame = bursts[k:k + 34]
            starts = [start for start, _ in frame]
            lengths = [pulses * self.carrier for _, pulses in frame]
            if end is not None:
                assert starts[0] - end >= 8 * self.unit, "no idle time between frames"
            self._near(lengths[0], 16, 0.01, "leader burst")
            self._near(starts[1] - starts[0], 24, 0.01, "leader burst and space")
            for length in lengths[1:]:
                self._near(length, 1, 0.03, "bit burst")
            bits = []
            for n in range(1, 33):
                interval = starts[n + 1] - starts[n]
                one = interval > 3 * self.unit
                self._near(interval, 4 if one else 2, 0.01, f"bit {n - 1}")
                bits.append(int(one))
            end = starts[-1] + lengths[-1]
            out.append(tuple(sum(b << i for i, b in enumerate(bits[j:j + 8]))
                             for j in range(0, 32, 8)))
        return out


class Far:
    """Both ends on the pads: `rx` hears the transmitter, `tx` drives the receiver."""

    def __init__(self, rx, tx):
        self.rx, self.tx = rx, tx
        self.now = 0

    def cycle(self, driven):
        self.rx.edge(self.now, driven[TX_PIN])
        self.now += 1
        return {RX_PIN: self.tx.level()}
