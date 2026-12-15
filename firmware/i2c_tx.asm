; I2C controller TX: START + 0xA5 (MSB-first) + ACK + STOP. SCL=out_pins[0], SDA=out_pins[1].
; Requires pin_owner[8..15]=1 (SM0 owns out_pins) - set via host cmd 0x03 before GO.
; 27 instructions - fits the 32-instruction/SM imem. Per-bit NOPs removed; the SM
; fetch pipeline + per-SM divider set the SCL timing.

SET PINS, 0x03   ; idle: SCL=1, SDA=1
NOP 4
SET PINS, 0x01   ; START: SCL=1, SDA=0
NOP 4
SET PINS, 0x02   ; bit 7 (1): SCL=0, SDA=1
SET PINS, 0x03   ; SCL=1, SDA=1
SET PINS, 0x00   ; bit 6 (0): SCL=0, SDA=0
SET PINS, 0x01   ; SCL=1, SDA=0
SET PINS, 0x02   ; bit 5 (1)
SET PINS, 0x03
SET PINS, 0x00   ; bit 4 (0)
SET PINS, 0x01
SET PINS, 0x00   ; bit 3 (0)
SET PINS, 0x01
SET PINS, 0x02   ; bit 2 (1)
SET PINS, 0x03
SET PINS, 0x00   ; bit 1 (0)
SET PINS, 0x01
SET PINS, 0x02   ; bit 0 (1)
SET PINS, 0x03
SET PINS, 0x00   ; ACK: SCL=0, SDA=0
NOP 4
SET PINS, 0x01   ; SCL=1, SDA=0 (target ACK)
SET PINS, 0x00   ; STOP prelude: SCL=0, SDA=0
NOP 4
SET PINS, 0x01   ; SCL=1, SDA=0
SET PINS, 0x03   ; SDA rises while SCL high -> STOP
