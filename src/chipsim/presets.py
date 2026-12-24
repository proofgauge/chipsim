"""Declarative preset table: six built-in 8-bit RISC assembly programs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    key: str
    title: str
    tagline: str
    source: str
    forwarding: bool = True
    focus_cycle: int | None = None


FIBONACCI = """\
; Fibonacci: store F(0)..F(11) to RAM[0..11]
    LDI R0, 0        ; a = F(0)
    LDI R1, 1        ; b = F(1)
    LDI R2, 0        ; RAM pointer
    LDI R3, 1        ; constant 1
    LDI R4, 12       ; count
    LDI R5, 0        ; loop index
loop:
    ST  R0, [R2]     ; RAM[ptr] = a
    ADD R2, R3       ; ptr++
    MOV R6, R0
    ADD R6, R1       ; next = a + b
    MOV R0, R1       ; a = b
    MOV R1, R6       ; b = next
    ADD R5, R3
    CMP R5, R4
    JNZ loop
    HLT
"""

ALU_STRESS = """\
; Exercise every ALU operation plus carry / overflow / zero flags
    LDI R0, 200
    LDI R1, 100
    ADD R0, R1       ; 300 -> 44, C=1
    LDI R2, 0x7F
    LDI R3, 1
    ADD R2, R3       ; 127+1 -> 128, V=1
    LDI R4, 5
    SUB R4, R3       ; 4
    SUB R4, R4       ; 0, Z=1
    LDI R5, 0xF0
    LDI R6, 0x3C
    AND R5, R6       ; 0x30
    OR  R5, R6       ; 0x3C
    XOR R5, R6       ; 0x00, Z=1
    LDI R7, 0x81
    SHL R7           ; 0x02, C=1
    SHR R7           ; 0x01
    SHR R7           ; 0x00, C=1, Z=1
    LDI R0, 42
    LDI R1, 42
    CMP R0, R1       ; Z=1
    CMP R1, R3       ; 42-1
    MOV R2, R0
    HLT
"""

HAZARD = """\
; Back-to-back RAW dependencies, forwarding paths and a load-use stall
    LDI R0, 16
    LDI R1, 1
    ADD R0, R1       ; RAW on R0 (distance 1)
    ADD R0, R0       ; RAW on R0 twice
    MOV R2, R0       ; RAW on R0
    SUB R2, R1       ; RAW on R2
    ST  R2, [R1]     ; RAM[1] = R2
    LD  R3, [R1]     ; load
    ADD R3, R2       ; load-use hazard -> 1 stall bubble
    XOR R4, R4
    OR  R4, R3       ; RAW on R4/R3
    CMP R4, R0
    HLT
"""

GCD = """\
; Euclid by subtraction: gcd(1071, 462) style scaled to 8-bit: gcd(231, 63)
    LDI R0, 231      ; a
    LDI R1, 63       ; b
loop:
    CMP R0, R1
    JZ  done
    JC  blt          ; borrow -> a < b
    SUB R0, R1       ; a >= b
    JMP loop
blt:
    SUB R1, R0       ; b > a
    JMP loop
done:
    LDI R2, 0xF0
    ST  R0, [R2]     ; store gcd at RAM[0xF0]
    HLT
"""

LFSR = """\
; 8-bit Galois LFSR, taps 0xB8 (x^8+x^6+x^5+x^4+1), 16 steps -> RAM[0..15]
    LDI R0, 0xAC     ; seed
    LDI R1, 0xB8     ; tap mask
    LDI R2, 1        ; constant 1
    LDI R3, 0        ; pointer
    LDI R4, 16       ; steps
    LDI R5, 0        ; counter
loop:
    ST  R0, [R3]
    ADD R3, R2
    MOV R6, R0
    AND R6, R2       ; lsb
    SHR R0
    CMP R6, R2
    JNZ nofb
    XOR R0, R1
nofb:
    ADD R5, R2
    CMP R5, R4
    JNZ loop
    HLT
"""

UART = """\
; Bit-banged UART 8N1 transmitter, send 0x4B ('K'), LSB first, via OUT bit 0
    LDI R0, 1
    OUT R0           ; idle high
    LDI R1, 0x4B     ; data byte
    LDI R2, 0
    OUT R2           ; start bit
    NOP
    LDI R3, 8        ; bit counter
bit:
    MOV R4, R1
    AND R4, R0
    OUT R4           ; data bit
    NOP
    SHR R1
    SUB R3, R0
    JNZ bit
    OUT R0           ; stop bit
    NOP
    HLT
"""

PRESETS: dict[str, Preset] = {
    p.key: p
    for p in (
        Preset("risc-fibonacci", "RISC Fibonacci", "Loop-carried Fibonacci, RAM[0..11]", FIBONACCI),
        Preset("alu-stress", "ALU Stress", "All 8 ALU ops, carry / overflow / zero", ALU_STRESS),
        Preset(
            "pipeline-hazard", "Pipeline Hazards", "RAW forwarding paths & load-use stall", HAZARD
        ),
        Preset("gcd-euclid", "Euclid GCD", "Conditional subtraction loop, gcd(231,63)", GCD),
        Preset("lfsr-prng", "Galois LFSR PRNG", "8-bit pseudorandom bit stream to RAM", LFSR),
        Preset("uart-serial", "UART 8N1 TX", "Bit-banged serial frame on the TX pin", UART),
    )
}
PRESET_LIST = list(PRESETS.values())


def get_preset(key: str) -> Preset:
    try:
        return PRESETS[key]
    except KeyError as exc:
        raise KeyError(f"unknown preset '{key}'. Choose from: {', '.join(PRESETS)}") from exc


def list_presets() -> list[Preset]:
    return list(PRESET_LIST)
