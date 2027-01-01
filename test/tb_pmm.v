`default_nettype none
`timescale 1ns / 1ps

/* Standalone testbench for `golem_pmm` (spec/pmm.md, `PMM-*`), issue #191. `golem_pmm` is not
   yet instantiated by `tt_um_rechefe_golem` (program memory has no chip-level pins of its own
   -- `hst.md`'s link drives `pmem_waddr`/`pmem_wdata`/`pmem_we` and `seq.md`'s core reads
   `pc`/`instr`, neither wired up end to end yet), so this wrapper instantiates it directly, by
   module name, the way `test/tb_seq_rst001.v` instantiates `golem_seq_array`. Covers
   `PMM-MEM-001`, `PMM-MEM-002`, `PMM-LD-001`, `PMM-LD-002`, `PMM-LD-003` and `PMM-RST-001`
   against the module's own ports only -- no internals read, per this role's lane
   (agents/verifier.md: "In src/golem.v read only module headers"). The memory is not initialised
   here: test_pmm_rtl.py anchors it with write edges (PMM-RST-002). */
module tb_pmm ();

  initial begin
    $dumpfile("tb_pmm.fst");
    $dumpvars(0, tb_pmm);
    #1;
  end

  reg clock;
  reg clear;
  reg [4:0] pc_s0, pc_s1, pc_s2, pc_s3;
  reg [15:0] pmem_wdata;
  reg [7:0] pmem_waddr;
  reg pmem_we;
  wire [15:0] instr_s0, instr_s1, instr_s2, instr_s3;

  golem_pmm dut (
      .clock(clock),
      .clear(clear),
      .pc_s0(pc_s0),
      .pc_s1(pc_s1),
      .pc_s2(pc_s2),
      .pc_s3(pc_s3),
      .pmem_wdata(pmem_wdata),
      .pmem_waddr(pmem_waddr),
      .pmem_we(pmem_we),
      .instr_s0(instr_s0),
      .instr_s1(instr_s1),
      .instr_s2(instr_s2),
      .instr_s3(instr_s3)
  );

endmodule
