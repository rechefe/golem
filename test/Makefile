# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# golem_seq_array's SEQ-EXE-006 RTL comparison (issue #173), its SEQ-RST-001 minimal repro
# (issue #178), golem_pmm's standalone RTL tests (spec/pmm.md's PMM-*, issue #191) and
# golem_pmm wired to golem_seq_array (the same issue's PMM-PAR-*), golem_hst's standalone
# tests (spec/hst.md's HST-*, issue #181) and golem_fif wired to the three (spec/fif.md's
# FIF-*, issue #203), golem_uart_tx with its emet monitor (issue #246) and golem_mac standalone
# (spec/mac.md's MAC-*, issue #280): eight more cocotb
# runs, each its own toplevel, defined in their own `Makefile.<name>` because their
# TOPLEVEL/VERILOG_SOURCES/COCOTB_TEST_MODULES differ from this file's and cocotb's own included
# rules bind those as plain variables, not per-target state a second run here could override. The
# default goal, `suite`, runs this file's bench (cocotb's `sim`) and all of those, and merges
# their results into the one `results.xml` the root Makefile's `sim` target checks. Not `all`:
# the included Makefile.sim adds `all: sim`, so this file's bench would run twice.
.PHONY: suite asm seq-rtl seq-rst001 pmm pmm-par hst fif uart-tx mac
.DEFAULT_GOAL := suite

suite: asm sim seq-rtl seq-rst001 pmm pmm-par hst fif uart-tx mac
	$(PYTHON_BIN) merge_junit.py results.xml results_seq.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_seq_rst001.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_pmm.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_pmm_par.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_hst.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_fif.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_uart_tx.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_mac.xml
	$(PYTHON_BIN) merge_junit.py results.xml results_mac32.xml

# The sequencer assembler's pytest tests (issue #244): no simulator, here so `make sim` runs them.
# In parallel where pytest-xdist (requirements.txt) is installed.
XDIST = $(shell $(PYTHON_BIN) -c 'import xdist' 2>/dev/null && echo '-n auto')
asm:
	$(PYTHON_BIN) -m pytest asm -q $(XDIST)

seq-rtl:
	$(MAKE) -f Makefile.seq COCOTB_RESULTS_FILE=results_seq.xml clean
	$(MAKE) -f Makefile.seq COCOTB_RESULTS_FILE=results_seq.xml

seq-rst001:
	$(MAKE) -f Makefile.seq_rst001 COCOTB_RESULTS_FILE=results_seq_rst001.xml clean
	$(MAKE) -f Makefile.seq_rst001 COCOTB_RESULTS_FILE=results_seq_rst001.xml

pmm:
	$(MAKE) -f Makefile.pmm COCOTB_RESULTS_FILE=results_pmm.xml clean
	$(MAKE) -f Makefile.pmm COCOTB_RESULTS_FILE=results_pmm.xml

pmm-par:
	$(MAKE) -f Makefile.pmm_seq COCOTB_RESULTS_FILE=results_pmm_par.xml clean
	$(MAKE) -f Makefile.pmm_seq COCOTB_RESULTS_FILE=results_pmm_par.xml

hst:
	$(MAKE) -f Makefile.hst COCOTB_RESULTS_FILE=results_hst.xml clean
	$(MAKE) -f Makefile.hst COCOTB_RESULTS_FILE=results_hst.xml

fif:
	$(MAKE) -f Makefile.fif COCOTB_RESULTS_FILE=results_fif.xml clean
	$(MAKE) -f Makefile.fif COCOTB_RESULTS_FILE=results_fif.xml

uart-tx:
	$(MAKE) -f Makefile.uart_tx COCOTB_RESULTS_FILE=results_uart_tx.xml clean
	$(MAKE) -f Makefile.uart_tx COCOTB_RESULTS_FILE=results_uart_tx.xml

mac:
	$(MAKE) -f Makefile.mac COCOTB_RESULTS_FILE=results_mac.xml clean
	$(MAKE) -f Makefile.mac COCOTB_RESULTS_FILE=results_mac.xml
	$(MAKE) -f Makefile.mac MAC_CRC_W=32 COCOTB_RESULTS_FILE=results_mac32.xml clean
	$(MAKE) -f Makefile.mac MAC_CRC_W=32 COCOTB_RESULTS_FILE=results_mac32.xml

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = golem.v
PYTHON_BIN ?= python3

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/sg13cmos5l_io.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v
# The flip-flop and mux cells are built from UDP primitives (ihp_dff_r, ihp_mux2) in this file.
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test,test_programs,test_top,test_chip_mac,test_chip_usb

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim
