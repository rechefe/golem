"""USB low-speed device: the part with a deadline, as two sequencers and the MAC units, and a
far-end host.

On chip: framing (SOP, EOP, SYNC), NRZI and bit stuffing (MAC-COD-*, MAC-STF-*, MAC-CLK-*),
address filter and CRC5 by exact match of the token, CRC16 of the data packet (MAC-CRC-*, MAC-FLG-001)
and the handshake. Buffering and enumeration stay with the host of the chip.

Sequencer 0 receives `token, DATAx`. On a good CRC16 it raises IRQ flag 4, stores the last word and
hands over on flag 0; sequencer 1 transmits the handshake, raises flag 2 and clears flag 0
(SEQ-IRQ-*). A data packet with a bad CRC16 raises flag 3 and gets no answer; its last word is not
pushed, so only its autopushed words are in RX FIFO 0, for the host of the chip to discard. D+ is
`uio[0]`, D- is `uio[1]`; 48 MHz, 4 cycles per tick, 8 ticks per bit (MAC-CLK-001).

Host of the chip: first TX word of sequencer 0 is `token_word(...)`, of sequencer 1
`handshake_word(ACK)`; a later TX word of sequencer 1 (say NAK) replaces the handshake. The
received data packet, PID and CRC16 included, is read from RX FIFO 0 (`unpack`).

RX FIFO 0: empty it before the next data packet, which takes up to 3 of its 4 words
(FIF-MEM-001). An unread word can cost that packet its handshake; the USB host then resends:
- Full at the last word: sequencer 0 waits (SEQ-FIO-002) instead of dropping it. If the wait
  outlasts sequencer 1's deadline (`LATE_CYCLES`, MAC-TMR-001), there is no handshake and flag 5
  is raised. Once drained the packet reads whole; discard it, as the resend brings it again.
- Full at an autopush: the receiver stalls and loses bits (SEQ-REG-006), which ends as a bad
  CRC16, flag 3, once drained.

Not checked: the data PID, so a packet with a corrupted PID and a good CRC16 is ACKed. CRC16
does not cover the PID, and sequencer 0's 32 words are all used (SEQ-JMP-001): there is no room
to compare it with DATA0 and DATA1. Starting the CRC before the PID with an adjusted `CRC_INIT`
would cost no word, but a CRC unit has one `CRC_INIT` and one `CRC_RES` (MAC-CRC-002,
MAC-CRC-004), so it would accept only one of DATA0 and DATA1. The host of the chip sees the PID
in RX FIFO 0 only after the ACK has gone, too late for a resend.
"""

from asm.assembler import assemble

DP, DM = 1 << 0, 1 << 1
J, K, SE0 = DM, DP, 0  # low speed: J is D- high (MAC-COD-001's IDLE = 0)

SYNC, OUT, DATA0, DATA1, SETUP, ACK, NAK = 0x80, 0xE1, 0xC3, 0x4B, 0x2D, 0xD2, 0x5A
BIT = 32  # cycles per bit at 48 MHz
MAX_PAYLOAD = 8
# Bits in an autopushed word. No packet's last CRC16 bit is a multiple of 31, so a full RX FIFO
# never delays that sample: taken late it could still match, and the ACK would be late too.
RX_BITS = 31

# `maccfg` is {reset, crc_en, stuff_en, coder_en, dir} (MAC-CFG-001): 23 arms the receiver,
# 15 adds CRC to it, 22 claims the transmitter, 0 releases (MAC-CLM-*).
_PINS = dict(OUT_BASE=0, OUT_WIDTH=2, SET_BASE=0, SET_WIDTH=2, IN_BASE=0, IN_WIDTH=1)

RX = assemble("""
    pull block              ; the token to answer
    mov y, osr
arm:
    set maccfg, 23
    mov isr, null
    set x, 23
    wait 1, macflag 4 [6]   ; SOP; the next sample is at a bit centre (MAC-CLK-002)
token:
    in pins, 1 [5]
    jmp macflag 5, arm      ; a packet shorter than a token
    jmp x--, token
    mov x, isr
    jmp x!=y, skip          ; not ours, or a bad CRC5
    wait 1, macflag 5       ; EOP
    set maccfg, 23
    mov isr, null
    set x, 6
    wait 1, macflag 4 [6]
pid:
    in pins, 1 [6]
    jmp x--, pid
    in pins, 1 [6]
    set maccfg, 15          ; CRC16 starts after the PID
data:
    in pins, 1 [6]
    jmp !macflag 5, data
    jmp !macflag 0, bad     ; CRCOK0
    irq set 4               ; sequencer 1 starts its deadline
    push block              ; on a full RX FIFO, wait: the word is not dropped
    set maccfg, 0
    irq set 0
    wait 0, irq 0           ; the transmitter is done with the line and the units
    jmp arm
bad:
    irq set 3
skip:
    wait 1, macflag 5
    jmp arm
""", AUTOPUSH=1, PUSH_THRESH=RX_BITS, **_PINS)

TX = assemble("""
    pull block              ; the handshake
    mov y, osr
top:
    wait 1, irq 4           ; a data packet with a good CRC16
    irq clear 4
    set maccfg, 16          ; reset alone: starts the deadline, claims nothing
    wait 1, irq 0           ; the whole packet is in the RX FIFO
    set maccfg, 0           ; stops the deadline
    set maccfg, 6           ; a new owner finds clean units (MAC-CLM-005)
    mov osr, y
    pull noblock            ; a new handshake, if the host queued one
    mov y, osr
    set x, 15
    set pins, 2 [6]         ; J, driven only once the host has let go
    set pindirs, 3 [7]
bit:
    out pins, 1 [6]
    jmp x--, bit
    set pins, 0 [15]        ; EOP: two bits of SE0
    set pins, 2 [7]
    set pindirs, 0
    set maccfg, 0
    irq set 2
done:
    irq clear 0
    jmp top
late:                       ; the deadline passed: take the hand-over, answer nothing
    wait 1, irq 0
    jmp done
""", **_PINS)

PROGRAMS = {0: RX, 1: TX}

# Sequencer 1's deadline, in cycles from `set maccfg, 16`, and the IRQ flag its trap raises.
LATE_CYCLES, LATE_FLAG = 2 * 32, 5

# `(address, bytes)` bursts of MAC-MAP-001; 0x50 is MSEL.
MAC_CONFIG = (
    (0x50, (0, 0, 4, 0, 0x80, 7)),                      # seq 0: TDIV 4, resync on D+, BT
    (0x5A, (0x01, 0x01, 0xA0, 0xFF, 0xFF, 0x01, 0xB0)),  # CRC-16/USB, reflected
    (0x67, (6, 0x01, 1 << 4 | 0, 0x80, 8, 0)),          # STF_LEN, COD_DIFF, pins, EOP_LEN, CRC_SEL
    (0x50, (1, 0, 4, 0, 0x00, 7,                        # seq 1: TDIV 4, BT,
            LATE_CYCLES, 0, 0, LATE_FLAG << 5 | TX.labels["late"])),  # TMR_LOAD, TMR_IRQ/TRAP
)


def crc(bits, poly, width):
    r = (1 << width) - 1
    for bit in bits:
        r = (r >> 1) ^ (poly if (r ^ bit) & 1 else 0)
    return r ^ ((1 << width) - 1)


def lsb_first(data):
    return [(byte >> i) & 1 for byte in data for i in range(8)]


def token(pid, addr, endp):
    field = addr | endp << 7
    field |= crc([(field >> i) & 1 for i in range(11)], 0x14, 5) << 11
    return bytes([pid, field & 0xFF, field >> 8])


def data_packet(pid, payload):
    c = crc(lsb_first(payload), 0xA001, 16)
    return bytes([pid, *payload, c & 0xFF, c >> 8])


def token_word(packet):
    """Sequencer 0's TX word: the token as `ISR` holds it after 24 right shifts."""
    return int.from_bytes(packet, "little") << 8


def handshake_word(pid):
    return SYNC | pid << 8


def unpack(words):
    """The data packet in RX FIFO 0's words. All but the last are autopushed, `RX_BITS` bits at
    the top; the last holds the tail at its top, followed by the one SE0 sample. CRC16 gives the
    length."""
    head = [(w >> i) & 1 for w in words[:-1] for i in range(32 - RX_BITS, 32)]
    last = [(words[-1] >> i) & 1 for i in range(32)]
    for n in range(MAX_PAYLOAD + 1):
        tail = 8 * (n + 3) + 1 - len(head)  # PID, payload, CRC16, SE0
        if not 0 < tail <= RX_BITS:
            continue
        bits = head + last[32 - tail:-1]
        packet = bytes(sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8))
        if data_packet(packet[0], packet[1:-2]) == packet:
            return packet
    raise AssertionError(f"no data packet in {[hex(w) for w in words]}")


def line_bits(packet):
    """The line, one state per bit: SYNC, stuffed and NRZI coded `packet`, then EOP and J."""
    states, level, ones = [], J, 0
    for bit in lsb_first([SYNC, *packet]):
        for b in [bit] + ([0] if bit and ones == 5 else []):
            level = level if b else level ^ (DP | DM)
            states.append(level)
            ones = ones + 1 if b else 0
    return states + [SE0, SE0, J]


def stuffed_bits(packet):
    return len(line_bits(packet)) - 8 * (len(packet) + 1) - 3


class Host:
    """The far end: sends packets and records what the device drives back."""

    def __init__(self, bit_cycles=BIT):
        self.bit_cycles = bit_cycles  # low speed allows +-1.5 %
        self.now = 0
        self.wire = []       # the levels still to drive, one per cycle
        self.eop_end = None  # cycle of the SE0 -> J edge of the last packet sent
        self.replies = []    # (packet, cycles from that edge to the reply's first K)
        self._seen = []      # the device's levels since it started driving

    def send(self, packet, gap_bits=4):
        self.wire += [J] * (gap_bits * BIT)
        states = line_bits(packet)
        start = len(self.wire)
        for k, state in enumerate(states):
            self.wire += [state] * (round((k + 1) * self.bit_cycles) - (len(self.wire) - start))

    @property
    def busy(self):
        return bool(self.wire)

    def cycle(self, driven):
        self.now += 1
        d = (driven[0], driven[1])
        if d != (None, None):
            assert None not in d, f"cycle {self.now}: one of D+/D- driven alone"
            assert not self.wire, f"cycle {self.now}: device drives while the host sends"
            self._seen.append((self.now, d[0] | d[1] << 1))
            return {}
        if self._seen:
            self.replies.append(self._decode(self._seen))
            self._seen = []
        level = J
        if self.wire:
            level = self.wire.pop(0)
            if level == SE0:
                self.eop_end = -1
            elif level == J and self.eop_end == -1:
                self.eop_end = self.now
        return {0: level & 1, 1: level >> 1}

    def _decode(self, seen):
        levels = [level for _, level in seen]
        assert set(levels) <= {J, K, SE0}, "SE1 on the line"
        start = levels.index(K)
        end = levels.index(SE0, start)
        se0 = levels.count(SE0)
        assert abs(se0 - 2 * BIT) <= 4, f"EOP has {se0} cycles of SE0"
        n = round((end - start) / BIT)
        assert abs(end - start - n * BIT) <= 4, f"{end - start} cycles is no whole number of bits"
        previous, bits, ones = J, [], 0
        for k in range(n):
            level = levels[start + k * BIT + BIT // 2]
            bit, previous = int(level == previous), level
            if ones == 6:
                assert not bit, "the device did not stuff a 0"
                ones = 0
                continue
            ones = ones + 1 if bit else 0
            bits.append(bit)
        data = bytes(sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8))
        assert len(bits) % 8 == 0 and data[0] == SYNC, f"bad reply {bits}"
        return data[1:], seen[start][0] - self.eop_end
