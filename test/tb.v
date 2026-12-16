`default_nettype none
`timescale 1ns / 1ps

/* Testbench: instantiates the tt_um_proteus wrapper and exposes convenient
   wires that the cocotb test.py drives/checks. */
module tb ();

  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end

  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  tt_um_proteus user_project (
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

`ifdef SDF
  // Post-layout timing: back-annotate the placed-and-routed SDF (cell + wire
  // delays). Enable with `make GATES=yes SDF=1`; the SDF file is copied to
  // this directory as tt_um_proteus.sdf by the Makefile.
  initial $sdf_annotate("tt_um_proteus.sdf", user_project);
`endif

endmodule
