; SPI TX: emit byte 0xA5 on SCK=out_pins[0], MOSI=out_pins[1] (mode 0, MSB-first).
; Requires pin_owner[8..15]=1 (SM0 owns out_pins) - set via host cmd 0x03 before GO.
; 26 instructions - fits the 32-instruction/SM imem. Per-bit NOPs removed; the SM
; fetch pipeline + per-SM divider set the SCK timing.

SET PINS, 0x00   ; idle: SCK=0, MOSI=0
NOP 4
SET PINS, 0x02   ; bit 7 (1): MOSI=1, SCK low
SET PINS, 0x03   ; SCK high (sample MOSI=1)
SET PINS, 0x02   ; SCK low
SET PINS, 0x00   ; bit 6 (0): MOSI=0, SCK low
SET PINS, 0x01   ; SCK high (sample MOSI=0)
SET PINS, 0x00   ; SCK low
SET PINS, 0x02   ; bit 5 (1)
SET PINS, 0x03
SET PINS, 0x02
SET PINS, 0x00   ; bit 4 (0)
SET PINS, 0x01
SET PINS, 0x00
SET PINS, 0x00   ; bit 3 (0)
SET PINS, 0x01
SET PINS, 0x00
SET PINS, 0x02   ; bit 2 (1)
SET PINS, 0x03
SET PINS, 0x02
SET PINS, 0x00   ; bit 1 (0)
SET PINS, 0x01
SET PINS, 0x00
SET PINS, 0x02   ; bit 0 (1)
SET PINS, 0x03
SET PINS, 0x02
