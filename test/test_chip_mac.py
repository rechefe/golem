# SPDX-License-Identifier: Apache-2.0
"""HST-CTL-002: the host's `SRST` reaches the MAC units' per-sequencer state (MAC-RST-002), seen
through the pins of `tt_um_rechefe_golem`.

Only claims and `REF<s>` are observed here; the rest of MAC-RST-002 is golem_mac's own (#280).
"""

import cocotb

from asm.assembler import assemble
from mac_ports import HAS_MAC
from test_programs import IRQ, RUN, start

SRST = 0x11

# `maccfg` 6 requests the stuffer and the coder (MAC-CFG-001, MAC-CLM-001).
HOLDER = assemble("""
    set maccfg, 6
halt:
    jmp halt
""")

# One IRQ flag per outcome; `macflag 7` is this sequencer's own `claim_ref` (SEQ-JMP-005).
CLAIMANT = assemble("""
    jmp macflag 7, stale
    set maccfg, 6
    jmp macflag 7, refused
    irq set 0
granted:
    jmp granted
refused:
    irq set 1
r:
    jmp r
stale:
    irq set 2
s:
    jmp s
""")

GRANTED, REFUSED, STALE = 1 << 0, 1 << 1, 1 << 2


class NoFar:
    """Nothing on the protocol pins. `Chip` samples MISO only with a far end attached."""

    def cycle(self, driven):
        return {}


async def pulse_srst(chip, mask):
    await chip.write(SRST, mask)  # a level, not a pulse
    await chip.write(SRST, 0)


async def claim(chip, run):
    """Clears the IRQ flags, sets `RUN` and returns what sequencer 1 raised."""
    await chip.write(IRQ, 0xFF)
    await chip.write(RUN, run)
    await chip.idle(20)
    return await chip.read1(IRQ)


@cocotb.test(skip=not HAS_MAC)
async def test_hst_ctl_002_srst_resets_mac_claims(dut):
    """HST-CTL-002, MAC-RST-002, MAC-CLM-003, MAC-CLM-004."""
    chip = await start(dut, NoFar(), {0: HOLDER, 1: CLAIMANT})
    await chip.write(RUN, 0x01)
    await chip.idle(20)
    assert await claim(chip, 0x03) == REFUSED  # sequencer 0 holds both, and REF1 is now 1

    # srst[1]: REF1 goes (no STALE), and sequencer 0's claims stay (REFUSED again).
    await chip.write(RUN, 0x01)
    await pulse_srst(chip, 0x02)
    assert await claim(chip, 0x03) == REFUSED

    # srst[0], with sequencer 0 parked so it cannot claim again: both units are free.
    await chip.write(RUN, 0x00)
    await pulse_srst(chip, 0x01)
    await pulse_srst(chip, 0x02)
    assert await claim(chip, 0x02) == GRANTED
