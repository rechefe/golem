#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Merges two cocotb JUnit-style results files into one, in place (issue #178): the root
Makefile's `sim` target greps a single `test/results.xml` for failures, so a second cocotb run
with its own `Makefile.<name>` (its own `TOPLEVEL`/`VERILOG_SOURCES`/`COCOTB_TEST_MODULES`,
since cocotb's included rules bind those as plain variables a second run here could not
override) has to land in that same file rather than beside it, or a failure there would go
unchecked."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET


def main(dst: str, src: str) -> None:
    """Appends `src`'s `<testsuite>` elements under `dst`'s root as-is, including each one's own
    `tests`/`failures`/`errors` counts; it does not roll those into a `<testsuites>` root's own
    counters, if `dst` has one. The root `Makefile`'s `grep -q failure` reads the merged file's
    text directly and does not care, but a consumer that trusts the root's aggregate totals
    would under-count."""
    dst_tree = ET.parse(dst)
    dst_root = dst_tree.getroot()
    src_root = ET.parse(src).getroot()
    for testsuite in src_root.findall("testsuite"):
        dst_root.append(testsuite)
    dst_tree.write(dst, xml_declaration=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
