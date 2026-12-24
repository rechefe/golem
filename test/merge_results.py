#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Merges two cocotb JUnit-style results files into one, in place (issue #173): the root
Makefile's `sim` target greps a single `test/results.xml` for failures, so the second cocotb
run `Makefile.seq` drives (`golem_seq_array` against `seq_model.py`, `SEQ-EXE-006`) has to land
in that same file rather than beside it, or a failure there would go unchecked."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET


def main(dst: str, src: str) -> None:
    dst_tree = ET.parse(dst)
    dst_root = dst_tree.getroot()
    src_root = ET.parse(src).getroot()
    for testsuite in src_root.findall("testsuite"):
        dst_root.append(testsuite)
    dst_tree.write(dst, xml_declaration=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
