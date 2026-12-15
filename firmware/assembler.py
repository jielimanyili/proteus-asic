"""Proteus assembler: text mnemonics -> 32-bit instruction words (ARCHITECTURE.md §9.2).

This is the submission toolchain (SPEC §4): it assembles the example firmware programs
that ship with the RTL. One instruction per line; `;` starts a comment.
"""
from __future__ import annotations

REGS = {"PINS": 0, "X": 1, "Y": 2, "NULL": 3, "STATUS": 4, "ISR": 5, "OSR": 6, "XSM": 7}

OPCODES = {
    "JMP": 0x00, "WAIT": 0x01, "IN": 0x02, "OUT": 0x03, "PUSH": 0x04, "PULL": 0x05,
    "MOV": 0x06, "IRQ": 0x07, "SET": 0x08, "ADD": 0x09, "SUB": 0x0A, "XOR": 0x0B,
    "AND": 0x0C, "OR": 0x0D, "SHL": 0x0E, "SHR": 0x0E, "CPY": 0x0F, "NOP": 0x10,
    "CALL": 0x11, "RET": 0x12, "XSM_SEND": 0x13, "XSM_RECV": 0x14,
}


def _reg(tok: str) -> int:
    return REGS[tok.strip().upper()]


def _imm(tok: str) -> int:
    tok = tok.strip()
    return int(tok, 16) if tok.lower().startswith("0x") else int(tok)


def assemble_line(line: str) -> int | None:
    """Assemble one line 'MNEMONIC [operands]' -> 32-bit word (None for blank/comment)."""
    line = line.split(";", 1)[0].strip()
    if not line:
        return None
    parts = line.replace(",", " ").split()
    m = parts[0].upper()
    ops = parts[1:]
    op = OPCODES[m]

    if m == "SET":
        return (op << 26) | (_reg(ops[0]) << 19) | (_imm(ops[1]) & 0xFF)
    if m == "MOV":
        return (op << 26) | (_reg(ops[0]) << 19) | (_reg(ops[1]) << 16)
    if m == "SHL":
        return (op << 26) | (_reg(ops[0]) << 19) | ((_imm(ops[1]) & 0x1F) << 8)
    if m == "SHR":
        return (op << 26) | (1 << 22) | (_reg(ops[0]) << 19) | ((_imm(ops[1]) & 0x1F) << 8)
    if m == "NOP":
        d = _imm(ops[0]) if ops else 0
        return (op << 26) | ((d & 0x1F) << 8)
    if m == "OUT":
        # OUT dst, n: dst in bits [18:16], n in bits [12:8] (shift n bits out of OSR, LSB-first)
        return (op << 26) | (_reg(ops[0]) << 16) | ((_imm(ops[1]) & 0x1F) << 8)
    if m == "IN":
        # IN src, n: src in bits [18:16], n in bits [12:8] (shift n bits from src into ISR)
        return (op << 26) | (_reg(ops[0]) << 16) | ((_imm(ops[1]) & 0x1F) << 8)
    if m == "WAIT":
        # WAIT src, pol, idx: src (0=pin,1=irq,2=xsm,3=fifo) in [18:16], pol in [8], idx in [7:0]
        return (op << 26) | (_imm(ops[0]) << 16) | ((_imm(ops[1]) & 1) << 8) | (_imm(ops[2]) & 0xFF)
    if m == "JMP":
        return (op << 26) | ((_imm(ops[0]) & 0xF) << 8) | (_imm(ops[1]) & 0x7F)
    if m in ("ADD", "SUB", "XOR", "AND", "OR"):
        return (op << 26) | (_reg(ops[0]) << 19) | (_reg(ops[1]) << 16)
    if m in ("CPY", "RET", "XSM_RECV"):
        return op << 26
    raise NotImplementedError(f"mnemonic '{m}' not implemented yet")


def assemble(text: str) -> list[int]:
    """Assemble a program (one instruction per line) -> list of 32-bit words."""
    out = []
    for line in text.splitlines():
        w = assemble_line(line)
        if w is not None:
            out.append(w)
    return out


def _self_test() -> None:
    assert assemble("SET X, 1")[0] == 0x20080001
    assert assemble("MOV PINS, X")[0] == 0x18010000
    assert assemble("SHL X, 8")[0] == 0x38080800
    assert assemble("SHR X, 8")[0] == (0x0E << 26) | (1 << 22) | (1 << 19) | (8 << 8)
    assert assemble("NOP 8")[0] == 0x40000800
    assert assemble("NOP")[0] == (0x10 << 26)
    assert assemble("JMP 0, 5")[0] == 5
    assert assemble("OUT X, 1")[0] == (0x03 << 26) | (1 << 16) | (1 << 8)
    assert assemble("IN PINS, 8")[0] == (0x02 << 26) | (0 << 16) | (8 << 8)
    assert assemble("WAIT 0, 1, 0")[0] == (0x01 << 26) | (1 << 8) | 0
    # a small program with a comment + blank line
    prog = assemble("""
    SET X, 1   ; load 1
    SHL X, 8   ; shift to bit 8

    MOV PINS, X
""")
    assert prog == [0x20080001, 0x38080800, 0x18010000], prog
    print("assembler: self-test PASS")


if __name__ == "__main__":
    _self_test()
