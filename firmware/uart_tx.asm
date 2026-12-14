; UART TX: emit byte 0x55 on out_pins[0] (8N1, LSB-first).
; Per §9.2, SET PINS maps imm8 to the output pins [15:8], so out_pins = imm8.
; Requires pin_owner[8]=1 (SM0 owns out_pins[0]) — set via host cmd 0x03 before GO.

SET PINS, 0x01   ; idle (out_pins[0] high)
NOP 8
SET PINS, 0x00   ; start bit (low)
NOP 8
SET PINS, 0x01   ; data bit 0 (LSB of 0x55 = 1)
NOP 8
SET PINS, 0x00   ; data bit 1 (0)
NOP 8
SET PINS, 0x01   ; data bit 2 (1)
NOP 8
SET PINS, 0x00   ; data bit 3 (0)
NOP 8
SET PINS, 0x01   ; data bit 4 (1)
NOP 8
SET PINS, 0x00   ; data bit 5 (0)
NOP 8
SET PINS, 0x01   ; data bit 6 (1)
NOP 8
SET PINS, 0x00   ; data bit 7 (0)
NOP 8
SET PINS, 0x01   ; stop bit (high)
NOP 8
