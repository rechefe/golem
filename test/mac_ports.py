# SPDX-License-Identifier: Apache-2.0
"""Whether `golem_seq_array` in `src/golem.v` has the MAC ports (spec/seq.md, "Interface").

Only the module header is read. Any one MAC port turns every MAC check on, so a netlist with
some of them fails to elaborate rather than skipping the checks. Issue #301 removes this switch.

Run as a script, prints the Verilog define for the testbenches. It prints one in both cases, so a
Makefile that gets nothing knows the script failed.
"""

import re
from pathlib import Path

GOLEM_V = Path(__file__).resolve().parent.parent / "src" / "golem.v"
MAC_PORTS = (
    "claim_ref_s0", "stf_we_s0", "trap_s0", "trap_pc_s0", "chn_out_pins_s0", "chn_in_bit_s0",
    "chn_out_s0", "chn_out_bit_s0", "chn_in_s0", "chn_in_pin_s0", "irq_set", "pin_in",
)


def has_mac_ports(verilog=GOLEM_V):
    header = re.search(r"^module golem_seq_array \((.*?)\);", verilog.read_text(), re.S | re.M)
    names = set(re.findall(r"\w+", header.group(1)))
    return any(port in names for port in MAC_PORTS)


HAS_MAC = has_mac_ports()

if __name__ == "__main__":
    print("-DGOLEM_SEQ_MAC" if HAS_MAC else "-DGOLEM_SEQ_NO_MAC")
