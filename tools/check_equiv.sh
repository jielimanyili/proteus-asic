#!/usr/bin/env bash
# check_equiv.sh — reproducible proof that the DELAY-4 netlist is functionally
# wrong vs the DCH-free baseline.
#
# The DELAY-4 ABC strategy (&dch/&syn2/&if -g -K 6/&synch2) drops the synchronous
# reset of SM0's status[0][0] flag (flop .D _04281_ never forces 0), so the RX
# JMP-conditional loop never fires its IRQ. This script reproduces the divergence
# at the combinational level: ABC's `cec -n` (positional flop matching) reports
# the two netlists NOT EQUIVALENT.
#
# Netlists:
#   DELAY-4  -> runs/wokwi/11-yosys-synthesis/tt_um_proteus.nl.v   (42,694 cells)
#   DCH-free -> runs/wokwi/final/nl/tt_um_proteus.nl.v             (45,964 cells)
#
# Requires: yosys, yosys-abc, and the ihp-sg13cmos5l PDK (PDK_ROOT env, or the
# hardcoded fallback below).
set -euo pipefail

PDK_ROOT="${PDK_ROOT:-/Users/jieli/.ciel/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26}"
LIB="$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
D4="runs/wokwi/11-yosys-synthesis/tt_um_proteus.nl.v"
CLEAN="runs/wokwi/final/nl/tt_um_proteus.nl.v"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# async2sync leaves $_SDFF_* async-reset flops, which the BLIF backend writes as
# .subckt that cec can't read; map them to a plain $_DFF_P_ + reset mux so
# write_blif emits .latch instead.
cat > "$WORK/map.v" <<'EOF'
module \$_SDFF_PN0_ (C, D, Q, R);
  input C, D, R; output Q;
  wire D_eff; and (D_eff, R, D);
  \$_DFF_P_ ff (.C(C), .D(D_eff), .Q(Q));
endmodule
module \$_SDFF_PP0_ (C, D, Q, R);
  input C, D, R; output Q;
  wire Rn, D_eff; not (Rn, R); and (D_eff, Rn, D);
  \$_DFF_P_ ff (.C(C), .D(D_eff), .Q(Q));
endmodule
EOF

# primitive gates -> $lut so write_blif emits .names instead of .subckt.
cat > "$WORK/gate2lut.v" <<'EOF'
module \$_AND_ (A, B, Y);
  input A, B; output Y;
  wire [1:0] _aa = {B, A};
  \$lut #(.WIDTH(2), .LUT(4'b1000)) _TECHMAP_REPLACE_ (.A(_aa), .Y(Y));
endmodule
module \$_NOT_ (A, Y);
  input A; output Y;
  \$lut #(.WIDTH(1), .LUT(2'b01)) _TECHMAP_REPLACE_ (.A(A), .Y(Y));
endmodule
EOF

to_blif() {
  yosys -q -p "
    read_liberty -ignore_miss_func -ignore_miss_dir $LIB
    read_verilog -sv $1
    hierarchy -check -top tt_um_proteus
    flatten
    opt
    tribuf -logic
    async2sync
    techmap -map $WORK/map.v
    opt
    techmap -map $WORK/gate2lut.v
    write_blif $2
  "
}

to_blif "$D4" "$WORK/d4.blif"
to_blif "$CLEAN" "$WORK/clean.blif"

# one leftover $and reset-mux subckt remains; give it a model (BLIF has no native AND).
for f in d4 clean; do
  sed -i '' 's/\.subckt \$and /.subckt myand /g' "$WORK/$f.blif"
  printf '.model myand\n.inputs A B\n.outputs Y\n.names A B Y\n11 1\n.end\n' > "$WORK/_m"
  cat "$WORK/_m" "$WORK/$f.blif" > "$WORK/$f.m" && mv "$WORK/$f.m" "$WORK/$f.blif"
done

yosys-abc -c "cec -n $WORK/d4.blif $WORK/clean.blif"
