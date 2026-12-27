"""UART, 8N1, LSB first, 8 ticks per bit: the TX and RX programs and their far end.

One sequencer each, both on one tick rate. TX is `uio[0]`, RX is `uio[1]` (it must be a `uio`
pad: `jmp pin` reaches no other, SEQ-JMP-004). The host pushes a byte in bits 7..0 and reads a
received byte from bits 31..24. A frame whose stop bit is low sets IRQ flag 0 and is dropped.
"""

from .assembler import assemble

TX_PIN, RX_PIN, TICKS_PER_BIT, FRAMING_IRQ = 0, 1, 8, 0

TX = assemble("""
.program uart_tx
    set pins, 1                 ; idle level first, then drive the pad      SEQ-SET-001
    set pindirs, 1
tx_loop:
    pull block                  ; SEQ-FIO-003: waits with the line high
    set pins, 0                 ; start bit: this tick and the next 7       SEQ-PIN-012
    set x, 7            [6]     ;                                           SEQ-EXE-003
tx_bit:
    out pins, 1         [6]     ; 7 ticks, LSB first                        SEQ-OUT-001
    jmp x--, tx_bit             ; 1 tick; 8 passes                          SEQ-JMP-003
    set pins, 1         [7]     ; stop bit
    jmp tx_loop
""", SET_BASE=TX_PIN, SET_WIDTH=1, OUT_BASE=TX_PIN, OUT_WIDTH=1)

# The stop bit is judged at tick 76 and the next start bit awaited from tick 78, so a sender
# up to 2 % fast is still caught back to back. `nop` stands for the other entry's `jmp`.
RX = assemble("""
.program uart_rx
.define RX 1
idle:
    wait 0, pin RX              ; tick 0: start bit                         SEQ-WAI-001
    nop
start:
    set x, 7            [9]
rx_bit:
    in pins, 1          [6]     ; tick 12 + 8k: the middle of bit k         SEQ-IN-001
    jmp x--, rx_bit
    jmp !pin RX, bad            ; tick 76: the middle of the stop bit       SEQ-JMP-004
    push block                  ;                                           SEQ-FIO-002
    wait 0, pin RX              ; tick 0 of a back-to-back frame
    jmp start
bad:
    irq set 0                   ; framing error                             SEQ-IRQ-002
    mov isr, null               ; drop the byte                             SEQ-MOV-003
    wait 1, pin RX              ; the line is still low: not a start bit
    jmp idle
""", IN_BASE=RX_PIN, IN_WIDTH=1)


class UartFar:
    """Transmits the frames queued by `send` into golem's RX and receives golem's TX."""

    def __init__(self, bit_cycles):
        self.bit_cycles = bit_cycles
        self.line = []          # levels still to drive on RX, one per cycle
        self.received = []
        self.frame = None       # TX levels since the start edge
        self.last = 1

    def send(self, byte, *, gap=0, stop=1, bit_cycles=None):
        """Queues `gap` idle cycles and one frame; `bit_cycles` lets the sender's baud differ."""
        period = bit_cycles or self.bit_cycles
        bits = [0] + [(byte >> k) & 1 for k in range(8)] + [stop]
        self.line += [1] * gap + [b for b in bits for _ in range(period)]

    def cycle(self, driven):
        tx = 1 if driven[TX_PIN] is None else driven[TX_PIN]
        if self.frame is None and self.last and not tx:
            self.frame = []
        if self.frame is not None:
            self.frame.append(tx)
            if len(self.frame) == 10 * self.bit_cycles:
                self._decode()
        self.last = tx
        return {RX_PIN: self.line.pop(0) if self.line else 1}

    def _decode(self):
        """Every bit has to hold one level for exactly `bit_cycles`."""
        n = self.bit_cycles
        bits = []
        for k in range(10):
            window = set(self.frame[k * n:(k + 1) * n])
            assert len(window) == 1, f"TX bit {k} changed level inside its bit time"
            bits.append(window.pop())
        assert bits[0] == 0 and bits[9] == 1, f"bad TX frame {bits}"
        self.received.append(sum(b << k for k, b in enumerate(bits[1:9])))
        self.frame = None
