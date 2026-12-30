// Reset-value properties of spec/top.md on tt_um_rechefe_golem through its ports only
// (issue #248). The inputs are free: no assumption on rst_n, on the initial state or on the host.
//
// Cycle n is the one ending at the edge an assertion is sampled on. A pad value of cycle c reaches
// `clear` in c+2, which edge c+3 samples (TOP-RST-001), so cycle n holds reset values whenever
// rst_n carried 0 in cycle n-3.

`default_nettype none

module top_formal (
    input wire       clk,
    input wire       rst_n,
    input wire       ena,
    input wire [7:0] ui_in,
    input wire [7:0] uio_in
);
    wire [7:0] uo_out, uio_out, uio_oe;

    tt_um_rechefe_golem dut (
        .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uio_in(uio_in),
        .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe)
    );

    wire csn = ui_in[0];  // TOP-PIN-002

    reg [2:0] rst_n_d;  // {cycle n-3, n-2, n-1}
    reg [3:0] age = 0;  // cycles since the start of the trace, saturating
    always @(posedge clk) begin
        rst_n_d <= {rst_n_d[1:0], rst_n};
        if (age != 4'd15) age <= age + 1'b1;
    end

    wire in_window = age >= 3 && !rst_n_d[2];

    // "Quiet": reset, and CSn not low since. No host write can have happened, so no pin
    // configuration, mask or RUN bit differs from reset (HST-RST-001).
    reg  quiet_q = 1'b0;
    wire quiet = csn && (in_window || quiet_q);
    always @(posedge clk) quiet_q <= quiet;

    wire due = in_window || quiet;

    always @(posedge clk) begin
        // The pins only. Release, and one `clear` for every block, are top_netlist.py's.
        if (in_window) begin
            TOP_RST_001_pins: assert ({uo_out, uio_out, uio_oe} == 24'd0);
        end
        if (due) begin
            TOP_RST_002_uio_oe: assert (uio_oe == 8'd0);
            TOP_RST_003_uio_out: assert (uio_out == 8'd0);
            TOP_RST_004_attn: assert (uo_out[0] == 1'b0);
            TOP_RST_005_miso: assert (uo_out[3] == 1'b0);
            TOP_RST_007_uo: assert ({uo_out[7:4], uo_out[2:1]} == 6'd0);
        end
    end

    // Non-vacuity.
    reg driven_q = 1'b0;  // some output was not at its reset value
    always @(posedge clk) if (age >= 1 && {uo_out, uio_out, uio_oe} != 24'd0) driven_q <= 1'b1;

    always @(posedge clk) begin
        COVER_TOP_RST_001_one_cycle_pulse:
            cover (age >= 4 && rst_n_d == 3'b011 && $past(rst_n_d[2]));
        COVER_TOP_RST_002_window_after_drive: cover (in_window && driven_q);
        COVER_TOP_RST_005_quiet_released: cover (quiet && rst_n && age == 4'd15);
        COVER_TOP_RST_007_driven_before_reset: cover (age >= 1 && uo_out[7:4] != 4'd0 && uio_oe != 8'd0);
    end
endmodule
