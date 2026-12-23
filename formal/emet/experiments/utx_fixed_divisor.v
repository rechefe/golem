// Diagnostic wrapper for issue #156, used by `utx_convergence.sby`'s `fixed_divisor` task.
// The generated harness takes `divisor` as a free input, so the monitor's bit period is
// symbolic; this ties it to a single small value to tell "PDR cannot relate the two counters
// at all" from "PDR cannot relate them for a *symbolic* period".
// Not a property and not part of `make formal` -- see `formal/emet/README.md` §4.
`default_nettype none
module utx_fixed_divisor (
    input wire clock,
    input wire clear,
    input wire [7:0] data,
    input wire valid
);
  emet_utx_formal inner (
      .clock  (clock),
      .clear  (clear),
      .data   (data),
      .valid  (valid),
      .divisor(16'd2)
  );
endmodule
