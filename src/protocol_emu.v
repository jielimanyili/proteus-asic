// encoding_width: 32
// sm_count: 8
// SRAM-mapped instruction memory (8 x RM_IHPSG13_1P_256x16_c2_bm_bist)

module protocol_emu (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] in_pins,
    output wire [7:0] out_pins,
    input  wire [7:0] io_in,
    output wire [7:0] io_out,
    output wire [7:0] io_oe
);

    localparam [2:0] H_WAIT     = 3'd0;
    localparam [2:0] H_CMD      = 3'd1;
    localparam [2:0] H_LEN      = 3'd2;
    localparam [2:0] H_PAYLOAD  = 3'd3;
    localparam [2:0] H_CHECKSUM = 3'd4;

    localparam [2:0] S_FETCH_LO  = 3'd0;
    localparam [2:0] S_FETCH_HI  = 3'd1;
    localparam [2:0] S_FETCH2_LO = 3'd2;
    localparam [2:0] S_FETCH2_HI = 3'd3;
    localparam [2:0] S_EXEC      = 3'd4;
    localparam [2:0] S_DELAY     = 3'd5;
    localparam [2:0] S_WAIT      = 3'd6;

    // ------------------------------------------------------------
    // Reset synchronizer
    // ------------------------------------------------------------
    reg [1:0] rst_sync;
    wire      rst_sync_n = rst_sync[1];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rst_sync <= 2'b00;
        else
            rst_sync <= {rst_sync[0], 1'b1};
    end

    // ------------------------------------------------------------
    // Pin synchronizers (2-FF)
    // ------------------------------------------------------------
    reg [23:0] pin_sync1;
    reg [23:0] pin_sync2;

    always @(posedge clk) begin
        if (!rst_sync_n) begin
            pin_sync1 <= 24'b0;
            pin_sync2 <= 24'b0;
        end else begin
            pin_sync1 <= {io_in, out_pins, in_pins};
            pin_sync2 <= pin_sync1;
        end
    end

    // ------------------------------------------------------------
    // Pin drivers
    // ------------------------------------------------------------
    /* verilator lint_off UNUSEDSIGNAL */
    reg [23:0] pin_out;
    reg [23:0] pin_oe;
    /* verilator lint_on UNUSEDSIGNAL */

    assign out_pins[0] = pin_oe[8]  ? pin_out[8]  : 1'bz;
    assign out_pins[1] = pin_oe[9]  ? pin_out[9]  : 1'bz;
    assign out_pins[2] = pin_oe[10] ? pin_out[10] : 1'bz;
    assign out_pins[3] = pin_oe[11] ? pin_out[11] : 1'bz;
    assign out_pins[4] = pin_oe[12] ? pin_out[12] : 1'bz;
    assign out_pins[5] = pin_oe[13] ? pin_out[13] : 1'bz;
    assign out_pins[6] = pin_oe[14] ? pin_out[14] : 1'bz;
    assign out_pins[7] = pin_oe[15] ? pin_out[15] : 1'bz;

    assign io_out = pin_out[23:16];
    assign io_oe  = pin_oe[23:16];

    // ------------------------------------------------------------
    // Global configuration / status
    // ------------------------------------------------------------
    reg [3:0]  pin_owner [0:23];
    reg [7:0]  go;
    reg [15:0] div_cfg [0:3];

    // ------------------------------------------------------------
    // Instruction memories: 8 SRAM macros (256x16, 2 words per instr)
    // ------------------------------------------------------------
    reg [7:0]  imem_addr [0:3];
    reg [15:0] imem_din  [0:3];
    reg        imem_wen  [0:3];
    wire [15:0] imem_dout [0:3];
    reg [15:0] instr_lo  [0:3];
    reg        imem_wr_req;
    reg [2:0]  imem_wr_sm;
    reg [6:0]  imem_wr_addr;
    reg [15:0] imem_wr_din;

    RM_IHPSG13_1P_256x16_c2_bm_bist imem_sram_0 (.A_CLK(clk), .A_MEN(1'b1), .A_WEN(imem_wen[0]), .A_REN(~imem_wen[0]), .A_ADDR(imem_addr[0]), .A_DIN(imem_din[0]), .A_DLY(1'b1), .A_DOUT(imem_dout[0]), .A_BM(16'hFFFF), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0));
    RM_IHPSG13_1P_256x16_c2_bm_bist imem_sram_1 (.A_CLK(clk), .A_MEN(1'b1), .A_WEN(imem_wen[1]), .A_REN(~imem_wen[1]), .A_ADDR(imem_addr[1]), .A_DIN(imem_din[1]), .A_DLY(1'b1), .A_DOUT(imem_dout[1]), .A_BM(16'hFFFF), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0));
    RM_IHPSG13_1P_256x16_c2_bm_bist imem_sram_2 (.A_CLK(clk), .A_MEN(1'b1), .A_WEN(imem_wen[2]), .A_REN(~imem_wen[2]), .A_ADDR(imem_addr[2]), .A_DIN(imem_din[2]), .A_DLY(1'b1), .A_DOUT(imem_dout[2]), .A_BM(16'hFFFF), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0));
    RM_IHPSG13_1P_256x16_c2_bm_bist imem_sram_3 (.A_CLK(clk), .A_MEN(1'b1), .A_WEN(imem_wen[3]), .A_REN(~imem_wen[3]), .A_ADDR(imem_addr[3]), .A_DIN(imem_din[3]), .A_DLY(1'b1), .A_DOUT(imem_dout[3]), .A_BM(16'hFFFF), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0));

    // ------------------------------------------------------------
    // Per-SM state
    // ------------------------------------------------------------
    reg [5:0]  pcs [0:3];
    reg [15:0] X [0:3];
    reg [15:0] Y [0:3];
    reg [15:0] ISR [0:3];
    reg [15:0] OSR [0:3];
    reg [15:0] status [0:3];
    reg [5:0]  stack_mem [0:31];
    reg [2:0]  sp [0:3];
    reg [2:0]  seq_state [0:3];
    reg [4:0]  delay_cnt [0:3];
    reg [31:0] instr_reg [0:3];
    reg [15:0] div_cnt [0:3];
    reg [5:0]  isr_cnt [0:3];
    reg [5:0]  osr_cnt [0:3];
    reg        carry_flag [0:3];
    reg [15:0] max_x [0:3];
    reg [15:0] max_y [0:3];

    // ------------------------------------------------------------
    // FIFOs (32 x 8 x 32)
    // ------------------------------------------------------------
    reg [15:0] fifo_mem_0 [0:31];
    reg [15:0] fifo_mem_1 [0:31];
    reg [15:0] fifo_mem_2 [0:31];
    reg [15:0] fifo_mem_3 [0:31];
    reg [2:0]  fifo_wr_ptr [0:15];
    reg [2:0]  fifo_rd_ptr [0:15];
    reg [3:0]  fifo_cnt [0:15];

    // ------------------------------------------------------------
    // Cross-SM bus
    // ------------------------------------------------------------
    reg [15:0] xsm_bus;
    reg        xsm_valid;

    // ------------------------------------------------------------
    // IRQ flags
    // ------------------------------------------------------------
    reg [3:0] irq_flags;

    // ------------------------------------------------------------
    // Host command queue
    // ------------------------------------------------------------
    reg [36:0] host_cmd_mem [0:3];
    reg [1:0]  host_wr_ptr;
    reg [1:0]  host_rd_ptr;

    // ------------------------------------------------------------
    // Host parser state
    // ------------------------------------------------------------
    reg [2:0]  host_state;
    reg [7:0]  host_cmd;
    reg [7:0]  host_len;
    reg [7:0]  host_payload_cnt;
    reg [2:0]  host_byte_idx;
    reg [4:0]  host_rec_sm;
    reg [5:0]  host_rec_pc;
    reg [23:0] host_rec_word;
    reg        host_clk_prev;

    integer jb;
    integer jc;
    integer jd;

    // ------------------------------------------------------------
    // Functions
    // ------------------------------------------------------------
    function [15:0] get_src;
        input [2:0] sm;
        input [2:0] code;
        begin
            case (code)
                3'd0: get_src = {8'd0, pin_sync2[15:8]};
                3'd1: get_src = X[sm];
                3'd2: get_src = Y[sm];
                3'd3: get_src = 16'd0;
                3'd4: get_src = status[sm];
                3'd5: get_src = ISR[sm];
                3'd6: get_src = OSR[sm];
                3'd7: get_src = xsm_bus;
                default: get_src = 16'd0;
            endcase
        end
    endfunction

    function cond_true;
        input [2:0] sm;
        input [3:0] cond;
        input [7:0] imm8;
        begin
            case (cond)
                4'd0:  cond_true = 1'b1;
                4'd1:  cond_true = (X[sm] == 0);
                4'd2:  cond_true = (X[sm] != 0);
                4'd3:  cond_true = (Y[sm] == 0);
                4'd4:  cond_true = (Y[sm] != 0);
                4'd5:  cond_true = (X[sm] != Y[sm]);
                4'd6:  cond_true = (imm8 < 24) ? pin_sync2[imm8[4:0]] : 1'b0;
                4'd7:  cond_true = (osr_cnt[sm] != 0);
                4'd8:  cond_true = (isr_cnt[sm] >= 32);
                4'd9:  cond_true = irq_flags[0];
                4'd10: cond_true = irq_flags[1];
                4'd11: cond_true = irq_flags[2];
                4'd12: cond_true = irq_flags[3];
                4'd13: cond_true = (X[sm] > max_x[sm]);
                4'd14: cond_true = (Y[sm] > max_y[sm]);
                4'd15: cond_true = carry_flag[sm];
                default: cond_true = 1'b0;
            endcase
        end
    endfunction

    function [3:0] fifo_index;
        input [2:0] sm;
        input [1:0] fifo;
        begin
            fifo_index = {sm[1:0], fifo};
        end
    endfunction

    function wait_cond;
        input [2:0] sm;
        input [2:0] src;
        input       pol;
        input [7:0] idx;
        input [1:0] irq_idx;
        begin
            case (src)
                3'd0: wait_cond = (idx < 24) ? (pin_sync2[idx[4:0]] == pol) : 1'b1;
                3'd1: wait_cond = (irq_flags[irq_idx] == pol);
                3'd2: wait_cond = xsm_valid;
                3'd3: wait_cond = ((fifo_cnt[fifo_index(sm, idx[1:0])] > 0) == pol);
                default: wait_cond = 1'b1;
            endcase
        end
    endfunction

    function [15:0] fifo_read;
        input [2:0] sm;
        input [4:0] idx;
        begin
            case (sm)
                3'd0: fifo_read = fifo_mem_0[idx];
                3'd1: fifo_read = fifo_mem_1[idx];
                3'd2: fifo_read = fifo_mem_2[idx];
                3'd3: fifo_read = fifo_mem_3[idx];
                default: fifo_read = 16'd0;
            endcase
        end
    endfunction

    task fifo_write;
        input [2:0]  sm;
        input [4:0]  idx;
        input [15:0] val;
        begin
            case (sm)
                3'd0: fifo_mem_0[idx] <= val;
                3'd1: fifo_mem_1[idx] <= val;
                3'd2: fifo_mem_2[idx] <= val;
                3'd3: fifo_mem_3[idx] <= val;
            endcase
        end
    endtask

    function [15:0] shift_in;
        input [15:0] old;
        input [15:0] val;
        input [4:0] n;
        integer nn;
        begin
            nn = (n == 0) ? 16 : {11'd0, n};
            if (nn >= 16)
                shift_in = val;
            else
                shift_in = (old << nn) | (val & ((16'h1 << nn) - 1));
        end
    endfunction

    function [15:0] shift_left;
        input [15:0] val;
        input [4:0] n;
        integer nn;
        begin
            nn = (n == 0) ? 16 : {11'd0, n};
            if (nn >= 16)
                shift_left = 16'd0;
            else
                shift_left = val << nn;
        end
    endfunction

    function [15:0] shift_right;
        input [15:0] val;
        input [4:0] n;
        integer nn;
        begin
            nn = (n == 0) ? 16 : {11'd0, n};
            if (nn >= 16)
                shift_right = 16'd0;
            else
                shift_right = val >> nn;
        end
    endfunction

    function [15:0] mask_n;
        input [4:0] n;
        integer nn;
        begin
            nn = (n == 0) ? 16 : {11'd0, n};
            if (nn >= 16)
                mask_n = 16'hFFFF;
            else
                mask_n = (16'h1 << nn) - 1;
        end
    endfunction

    // ------------------------------------------------------------
    // Destination write task
    // ------------------------------------------------------------
    task write_dst;
        input [2:0]  sm;
        input [2:0]  code;
        input [15:0] val;
        integer b;
        begin
            case (code)
                3'd0: begin // PINS
                    for (b = 0; b < 16; b = b + 1) begin
                        if (pin_owner[b] == ({1'b0, sm} + 4'd1)) begin
                            pin_out[b] <= val[b];
                            pin_oe[b]  <= 1'b1;
                        end
                    end
                end
                3'd1: X[sm] <= val;
                3'd2: Y[sm] <= val;
                3'd3: ; // NULL
                3'd4: status[sm] <= val;
                3'd5: ISR[sm] <= val;
                3'd6: OSR[sm] <= val;
                3'd7: xsm_bus <= val;
            endcase
        end
    endtask

    // ------------------------------------------------------------
    // Host interface (byte-serial, loadable from pins)
    // ------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_sync_n) begin
            go <= 8'h00;
            for (jb = 0; jb < 4; jb = jb + 1)
                div_cfg[jb] <= 16'd0;
            for (jb = 0; jb < 24; jb = jb + 1)
                pin_owner[jb] <= 4'd0;
            for (jb = 0; jb < 4; jb = jb + 1)
                host_cmd_mem[jb] <= 37'd0;
            host_wr_ptr     <= 2'd0;
            host_clk_prev   <= 1'b0;
            host_state      <= H_WAIT;
            host_cmd        <= 8'd0;
            host_len        <= 8'd0;
            host_payload_cnt<= 8'd0;
            host_byte_idx   <= 3'd0;
            host_rec_sm <= 5'd0;
            host_rec_pc <= 6'd0;
            host_rec_word   <= 24'd0;
            imem_wr_req  <= 1'b0;
            imem_wr_sm   <= 3'd0;
            imem_wr_addr <= 7'd0;
            imem_wr_din  <= 16'd0;
        end else begin
            host_clk_prev <= pin_sync2[16];
            imem_wr_req <= 1'b0;
            if (pin_sync2[17] == 1'b0 && host_clk_prev == 1'b0 && pin_sync2[16] == 1'b1) begin
                case (host_state)
                    H_WAIT: begin
                        if (pin_sync2[7:0] == 8'hA5)
                            host_state <= H_CMD;
                    end
                    H_CMD: begin
                        host_cmd   <= pin_sync2[7:0];
                        host_state <= H_LEN;
                    end
                    H_LEN: begin
                        host_len        <= pin_sync2[7:0];
                        host_payload_cnt<= 8'd0;
                        host_byte_idx   <= 3'd0;
                        if (pin_sync2[7:0] == 8'd0)
                            host_state <= H_CHECKSUM;
                        else
                            host_state <= H_PAYLOAD;
                    end
                    H_PAYLOAD: begin
                        case (host_cmd)
                            8'h01: begin // write instruction memory (2 SRAM half-writes)
                                case (host_byte_idx)
                                    3'd0: host_rec_sm <= pin_sync2[4:0];
                                    3'd1: host_rec_pc <= pin_sync2[5:0];
                                    3'd2: host_rec_word[7:0] <= pin_sync2[7:0];
                                    3'd3: begin
                                        host_rec_word[15:8] <= pin_sync2[7:0];
                                        imem_wr_req  <= 1'b1;
                                        imem_wr_sm   <= host_rec_sm[2:0];
                                        imem_wr_addr <= {host_rec_pc[5:0], 1'b0};
                                        imem_wr_din  <= {pin_sync2[7:0], host_rec_word[7:0]};
                                    end
                                    3'd5: begin
                                        imem_wr_req  <= 1'b1;
                                        imem_wr_sm   <= host_rec_sm[2:0];
                                        imem_wr_addr <= {host_rec_pc[5:0], 1'b1};
                                        imem_wr_din  <= {pin_sync2[7:0], host_rec_word[23:16]};
                                    end
                                    default: begin end
                                endcase
                            end
                            8'h02: begin // write FIFO
                                case (host_byte_idx)
                                    3'd0: host_rec_sm <= pin_sync2[4:0];
                                    3'd1: host_rec_pc <= pin_sync2[5:0];
                                    3'd2: host_rec_word[7:0]   <= pin_sync2[7:0];
                                    3'd3: host_rec_word[15:8]  <= pin_sync2[7:0];
                                    3'd4: host_rec_word[23:16] <= pin_sync2[7:0];
                                    3'd5: begin
                                        host_cmd_mem[host_wr_ptr] <=
                                            {host_rec_sm[2:0], host_rec_pc[1:0],
                                             pin_sync2[7:0], host_rec_word[23:0]};
                                        host_wr_ptr <= host_wr_ptr + 1;
                                    end
                                default: begin end
                                endcase
                            end
                            8'h03: begin // write config (pin ownership)
                                if (host_byte_idx == 3'd0)
                                    host_rec_sm <= pin_sync2[4:0];
                                if (host_byte_idx == 3'd1)
                                    pin_owner[host_rec_sm[4:0]] <= pin_sync2[3:0];
                            end
                            8'h06: begin // set GO / halt
                                if (host_byte_idx == 3'd0)
                                    go <= pin_sync2[7:0];
                            end
                            default: begin end
                        endcase
                        if (host_byte_idx == 3'd5)
                            host_byte_idx <= 3'd0;
                        else
                            host_byte_idx <= host_byte_idx + 1;
                        host_payload_cnt <= host_payload_cnt + 1;
                        if (host_payload_cnt == host_len - 1) begin
                            host_state    <= H_CHECKSUM;
                            host_byte_idx <= 3'd0;
                        end
                    end
                    H_CHECKSUM: begin
                        host_state <= H_WAIT;
                    end
                    default: host_state <= H_WAIT;
                endcase
            end
        end
    end

    // ------------------------------------------------------------
    // SRAM control (single driver): host write (priority) > SM fetch read
    // ------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_sync_n) begin
            for (jd = 0; jd < 4; jd = jd + 1) begin
                imem_addr[jd] <= 8'd0;
                imem_din[jd]  <= 16'd0;
                imem_wen[jd]  <= 1'b0;
            end
        end else begin
            for (jd = 0; jd < 4; jd = jd + 1) begin
                if (imem_wr_req && imem_wr_sm == jd[2:0]) begin
                    imem_wen[jd]  <= 1'b1;
                    imem_addr[jd] <= {1'b0, imem_wr_addr};
                    imem_din[jd]  <= imem_wr_din;
                end else begin
                    imem_wen[jd] <= 1'b0;
                    imem_din[jd] <= 16'd0;
                    case (seq_state[jd])
                        S_FETCH_LO: imem_addr[jd] <= {1'b0, pcs[jd], 1'b0};
                        S_FETCH_HI: imem_addr[jd] <= {1'b0, pcs[jd], 1'b1};
                        default:    imem_addr[jd] <= {1'b0, pcs[jd], 1'b0};
                    endcase
                end
            end
        end
    end

    // ------------------------------------------------------------
    // Core: 8 state machines, FIFOs, cross-SM bus, pins
    // ------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_sync_n) begin
            for (jc = 0; jc < 4; jc = jc + 1) begin
                pcs[jc]       <= 6'd0;
                X[jc]         <= 16'd0;
                Y[jc]         <= 16'd0;
                ISR[jc] <= 16'd0;
                OSR[jc] <= 16'd0;
                status[jc]    <= 16'd0;
                sp[jc]        <= 3'd0;
                seq_state[jc] <= S_FETCH_LO;
                delay_cnt[jc] <= 5'd0;
                instr_reg[jc] <= 32'd0;
                div_cnt[jc]   <= 16'd0;
                isr_cnt[jc]   <= 6'd0;
                osr_cnt[jc]   <= 6'd0;
                carry_flag[jc]<= 1'b0;
                max_x[jc] <= 16'd0;
                max_y[jc] <= 16'd0;
                instr_lo[jc]  <= 16'd0;
            end
            for (jc = 0; jc < 32; jc = jc + 1)
                stack_mem[jc] <= 6'd0;
            for (jc = 0; jc < 32; jc = jc + 1) begin
                fifo_mem_0[jc] <= 16'd0;
                fifo_mem_1[jc] <= 16'd0;
                fifo_mem_2[jc] <= 16'd0;
                fifo_mem_3[jc] <= 16'd0;
            end
            for (jc = 0; jc < 16; jc = jc + 1) begin
                fifo_wr_ptr[jc] <= 3'd0;
                fifo_rd_ptr[jc] <= 3'd0;
                fifo_cnt[jc]    <= 4'd0;
            end
            pin_out    <= 24'd0;
            pin_oe     <= 24'd0;
            xsm_bus    <= 16'd0;
            xsm_valid  <= 1'b0;
            irq_flags  <= 4'd0;
            host_rd_ptr<= 2'd0;
        end else begin
            // Host FIFO write request drain
            if (host_rd_ptr != host_wr_ptr) begin
                if (fifo_cnt[fifo_index(host_cmd_mem[host_rd_ptr][36:34],
                                        host_cmd_mem[host_rd_ptr][33:32])] < 8) begin
                    fifo_write(host_cmd_mem[host_rd_ptr][36:34],
                               {host_cmd_mem[host_rd_ptr][33:32],
                                fifo_wr_ptr[fifo_index(host_cmd_mem[host_rd_ptr][36:34],
                                                       host_cmd_mem[host_rd_ptr][33:32])]},
                               host_cmd_mem[host_rd_ptr][15:0]);
                    fifo_wr_ptr[fifo_index(host_cmd_mem[host_rd_ptr][36:34],
                                           host_cmd_mem[host_rd_ptr][33:32])]
                        <= fifo_wr_ptr[fifo_index(host_cmd_mem[host_rd_ptr][36:34],
                                                  host_cmd_mem[host_rd_ptr][33:32])] + 1;
                    fifo_cnt[fifo_index(host_cmd_mem[host_rd_ptr][36:34],
                                        host_cmd_mem[host_rd_ptr][33:32])]
                        <= fifo_cnt[fifo_index(host_cmd_mem[host_rd_ptr][36:34],
                                               host_cmd_mem[host_rd_ptr][33:32])] + 1;
                    host_rd_ptr <= host_rd_ptr + 1;
                end
            end

            // SM execution
            for (jc = 0; jc < 4; jc = jc + 1) begin
                if (go[jc] && (div_cnt[jc] == div_cfg[jc])) begin
                    case (seq_state[jc])
                        S_FETCH_LO: begin
                            seq_state[jc] <= S_FETCH_HI;
                        end
                        S_FETCH_HI: begin
                            seq_state[jc] <= S_FETCH2_LO;
                        end
                        S_FETCH2_LO: begin
                            instr_lo[jc]  <= imem_dout[jc];
                            seq_state[jc] <= S_FETCH2_HI;
                        end
                        S_FETCH2_HI: begin
                            instr_reg[jc] <= {imem_dout[jc], instr_lo[jc]};
                            pcs[jc]       <= pcs[jc] + 6'd1;
                            seq_state[jc] <= S_EXEC;
                        end
                        S_EXEC: begin
                            seq_state[jc] <= S_FETCH_LO; // default next
                            case (instr_reg[jc][31:26])
                                6'h00: begin // JMP
                                    if (cond_true(jc[2:0], instr_reg[jc][11:8], instr_reg[jc][7:0]))
                                        pcs[jc] <= instr_reg[jc][5:0];
                                end
                                6'h01: begin // WAIT
                                    if (!wait_cond(jc[2:0], instr_reg[jc][18:16],
                                                   instr_reg[jc][8], instr_reg[jc][7:0],
                                                   instr_reg[jc][10:9]))
                                        seq_state[jc] <= S_WAIT;
                                end
                                6'h02: begin // IN
                                    ISR[jc] <= shift_in(ISR[jc],
                                                        get_src(jc[2:0], instr_reg[jc][18:16]),
                                                        instr_reg[jc][12:8]);
                                    if (instr_reg[jc][12:8] == 0)
                                        isr_cnt[jc] <= 6'd32;
                                    else
                                        isr_cnt[jc] <= isr_cnt[jc] + instr_reg[jc][12:8];
                                end
                                6'h03: begin // OUT
                                    write_dst(jc[2:0], instr_reg[jc][18:16],
                                              OSR[jc] & mask_n(instr_reg[jc][12:8]));
                                    OSR[jc] <= OSR[jc] >> ((instr_reg[jc][12:8] == 0) ? 6'd32 : {1'b0, instr_reg[jc][12:8]});
                                    if (instr_reg[jc][12:8] == 0)
                                        osr_cnt[jc] <= 6'd0;
                                    else if (osr_cnt[jc] > {1'b0, instr_reg[jc][12:8]})
                                        osr_cnt[jc] <= osr_cnt[jc] - instr_reg[jc][12:8];
                                    else
                                        osr_cnt[jc] <= 6'd0;
                                end
                                6'h04: begin // PUSH
                                    if (fifo_cnt[fifo_index(jc[2:0], instr_reg[jc][17:16])] < 8) begin
                                        fifo_write(jc[2:0],
                                                   {instr_reg[jc][17:16],
                                                    fifo_wr_ptr[fifo_index(jc[2:0], instr_reg[jc][17:16])]},
                                                   ISR[jc]);
                                        fifo_wr_ptr[fifo_index(jc[2:0], instr_reg[jc][17:16])]
                                            <= fifo_wr_ptr[fifo_index(jc[2:0], instr_reg[jc][17:16])] + 1;
                                        fifo_cnt[fifo_index(jc[2:0], instr_reg[jc][17:16])]
                                            <= fifo_cnt[fifo_index(jc[2:0], instr_reg[jc][17:16])] + 1;
                                        if (instr_reg[jc][22])
                                            status[jc][1] <= 1'b1;
                                    end else if (instr_reg[jc][21]) begin
                                        seq_state[jc] <= S_WAIT;
                                    end
                                end
                                6'h05: begin // PULL
                                    if (fifo_cnt[fifo_index(jc[2:0], instr_reg[jc][17:16])] > 0) begin
                                        OSR[jc] <= fifo_read(jc[2:0],
                                                             {instr_reg[jc][17:16],
                                                              fifo_rd_ptr[fifo_index(jc[2:0], instr_reg[jc][17:16])]});
                                        fifo_rd_ptr[fifo_index(jc[2:0], instr_reg[jc][17:16])]
                                            <= fifo_rd_ptr[fifo_index(jc[2:0], instr_reg[jc][17:16])] + 1;
                                        fifo_cnt[fifo_index(jc[2:0], instr_reg[jc][17:16])]
                                            <= fifo_cnt[fifo_index(jc[2:0], instr_reg[jc][17:16])] - 1;
                                        if (instr_reg[jc][22])
                                            status[jc][2] <= 1'b1;
                                    end else if (instr_reg[jc][21]) begin
                                        seq_state[jc] <= S_WAIT;
                                    end
                                end
                                6'h06: begin // MOV
                                    write_dst(jc[2:0], instr_reg[jc][21:19],
                                              get_src(jc[2:0], instr_reg[jc][18:16]));
                                end
                                6'h07: begin // IRQ
                                    case (instr_reg[jc][20:19])
                                        2'b00: irq_flags[instr_reg[jc][11:10]] <= 1'b1;
                                        2'b01: irq_flags[instr_reg[jc][11:10]] <= 1'b0;
                                        2'b10: if (!irq_flags[instr_reg[jc][11:10]])
                                                   seq_state[jc] <= S_WAIT;
                                        2'b11: status[jc][3] <= irq_flags[instr_reg[jc][11:10]];
                                    endcase
                                end
                                6'h08: begin // SET
                                    write_dst(jc[2:0], instr_reg[jc][21:19],
                                              {instr_reg[jc][7:0], 8'd0});
                                end
                                6'h09, 6'h0A, 6'h0B, 6'h0C, 6'h0D: begin // ALU
                                    case (instr_reg[jc][31:26])
                                        6'h09: write_dst(jc[2:0], instr_reg[jc][21:19],
                                                get_src(jc[2:0], instr_reg[jc][21:19]) +
                                                get_src(jc[2:0], instr_reg[jc][18:16]));
                                        6'h0A: write_dst(jc[2:0], instr_reg[jc][21:19],
                                                get_src(jc[2:0], instr_reg[jc][21:19]) -
                                                get_src(jc[2:0], instr_reg[jc][18:16]));
                                        6'h0B: write_dst(jc[2:0], instr_reg[jc][21:19],
                                                get_src(jc[2:0], instr_reg[jc][21:19]) ^
                                                get_src(jc[2:0], instr_reg[jc][18:16]));
                                        6'h0C: write_dst(jc[2:0], instr_reg[jc][21:19],
                                                get_src(jc[2:0], instr_reg[jc][21:19]) &
                                                get_src(jc[2:0], instr_reg[jc][18:16]));
                                        6'h0D: write_dst(jc[2:0], instr_reg[jc][21:19],
                                                get_src(jc[2:0], instr_reg[jc][21:19]) |
                                                get_src(jc[2:0], instr_reg[jc][18:16]));
                                        default: begin end
                                    endcase
                                end
                                6'h0E: begin // SHL/SHR
                                    if (instr_reg[jc][22] == 0)
                                        write_dst(jc[2:0], instr_reg[jc][21:19],
                                            shift_left(get_src(jc[2:0], instr_reg[jc][21:19]),
                                                       instr_reg[jc][12:8]));
                                    else
                                        write_dst(jc[2:0], instr_reg[jc][21:19],
                                            shift_right(get_src(jc[2:0], instr_reg[jc][21:19]),
                                                        instr_reg[jc][12:8]));
                                end
                                6'h0F: begin // CPY
                                    write_dst(jc[2:0], instr_reg[jc][21:19],
                                              get_src(jc[2:0], instr_reg[jc][18:16]));
                                    status[jc][0] <= (get_src(jc[2:0], instr_reg[jc][18:16]) == 0);
                                end
                                6'h10: begin // NOP
                                    if (instr_reg[jc][12:8] != 0) begin
                                        seq_state[jc] <= S_DELAY;
                                        delay_cnt[jc] <= instr_reg[jc][12:8] - 1;
                                    end
                                end
                                6'h11: begin // CALL
                                    stack_mem[{jc[1:0], sp[jc]}] <= pcs[jc];
                                    sp[jc] <= sp[jc] + 1;
                                    pcs[jc] <= instr_reg[jc][5:0];
                                end
                                6'h12: begin // RET
                                    sp[jc] <= sp[jc] - 1;
                                    pcs[jc] <= stack_mem[{jc[2:0], sp[jc] - 3'd1}];
                                end
                                6'h13: begin // XSM_SEND
                                    xsm_bus   <= get_src(jc[2:0], instr_reg[jc][18:16]);
                                    xsm_valid <= 1'b1;
                                end
                                6'h14: begin // XSM_RECV
                                    write_dst(jc[2:0], instr_reg[jc][21:19], xsm_bus);
                                end
                                default: begin // reserved -> NOP with delay
                                    if (instr_reg[jc][12:8] != 0) begin
                                        seq_state[jc] <= S_DELAY;
                                        delay_cnt[jc] <= instr_reg[jc][12:8] - 1;
                                    end
                                end
                            endcase
                        end
                        S_DELAY: begin
                            if (delay_cnt[jc] == 0)
                                seq_state[jc] <= S_FETCH_LO;
                            else
                                delay_cnt[jc] <= delay_cnt[jc] - 1;
                        end
                        S_WAIT: begin
                            seq_state[jc] <= S_EXEC;
                        end
                    endcase
                end
            end

            // Clock divider counters
            for (jc = 0; jc < 4; jc = jc + 1) begin
                if (div_cnt[jc] >= div_cfg[jc])
                    div_cnt[jc] <= 16'd0;
                else
                    div_cnt[jc] <= div_cnt[jc] + 1;
            end
        end
    end

endmodule
