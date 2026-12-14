// Tiny Tapeout wrapper: maps the 24 TT pins to protocol_emu's split interface.
// ui_in[7:0]=in_pins, uo_out[7:0]=out_pins, uio[7:0]=io_in/out/oe.
module tt_um_proteus (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire [7:0] out_pins, io_out, io_oe;
    protocol_emu dut (
        .clk(clk),
        .rst_n(rst_n),
        .in_pins(ui_in),
        .out_pins(out_pins),
        .io_in(uio_in),
        .io_out(io_out),
        .io_oe(io_oe)
    );
    // Gate outputs with ena (deselect = no driving, avoids bus contention).
    assign uo_out  = ena ? out_pins : 8'b0;
    assign uio_out = ena ? io_out   : 8'b0;
    assign uio_oe  = ena ? io_oe    : 8'b0;
endmodule
