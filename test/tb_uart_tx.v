`default_nettype none
`timescale 1ns / 1ps

/* golem_uart_tx on its own ports, with the emet monitor compiled from spec/uart_tx.md beside it
   (formal/emet/generated/emet_utx.v). Driven by test_uart_tx_rtl.py. */
module tb_uart_tx ();

  initial begin
    $dumpfile("tb_uart_tx.fst");
    $dumpvars(0, tb_uart_tx);
    #1;
  end

  reg clock;
  reg clear;
  reg [7:0] data;
  reg valid;
  reg [15:0] divisor;
  wire tx;
  wire ready;
  wire emet_any_fail;

  golem_uart_tx dut (
      .clock(clock),
      .clear(clear),
      .data(data),
      .valid(valid),
      .divisor(divisor),
      .tx(tx),
      .ready(ready)
  );

  emet_utx emet_utx_inst (
      .clock(clock),
      .clear(clear),
      .data(data),
      .valid(valid),
      .divisor(divisor),
      .tx(tx),
      .ready(ready),
      .emet_fail(emet_any_fail)
  );

endmodule
