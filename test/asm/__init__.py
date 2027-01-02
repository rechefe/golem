"""The sequencer assembler; see assembler.py for the source syntax."""

# PMM-PAR-005, by inspection as its Acceptance asks (2027-01-01): no program in test/asm/ or
# test/test_chip_mac.py uses park-and-reload. Each is loaded whole before its sequencer runs and
# never replaced, so there is no park word or swap interval to name. A program that adds a phase
# boundary names both in a comment citing PMM-PAR-005.

from .assembler import AsmError, Config, Program, assemble

__all__ = ["AsmError", "Config", "Program", "assemble"]
