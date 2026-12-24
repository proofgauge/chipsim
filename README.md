# chipsim

**Gate-level / RTL pipelined 8-bit RISC CPU simulator with live silicon-die datapath visualization and a logic-analyzer waveform tracer.**
Pure Python + NumPy, CPU-only, MIT licensed.

![chipsim demo](docs/demo.gif)

## Highlights

- **Cycle-accurate 4-stage pipeline** `IF → ID → EX → WB` (PG-8 core): 8 general-purpose registers `R0`–`R7`, PC, instruction ROM, 256-byte data RAM.
- **8-bit ALU**: `ADD`, `SUB`, `AND`, `OR`, `XOR`, `SHL`, `SHR`, `CMP` with zero (Z), carry/borrow (C) and signed overflow (V) flags.
- **Hazard handling**: RAW detection, EX/MEM→EX forwarding (toggleable), load-use stall bubbles, branch resolution in EX with flush of younger instructions.
- **Per-cycle signal trace**: clock, PC, IR, bus, ALU out, flags, pipeline stage contents, forwarding events, stalls, flushes, TX pin.
- **Mini assembler** with labels, comments, decimal/hex immediates (`chipsim asm program.asm`).
- **Dark silicon-die renderer**: obsidian floorplan (PC, ROM, Decode, RegFile, ALU, RAM, Hazard Unit) with glowing copper/cyan/gold bus traces, register file, pipeline view and a synchronized 7-channel logic analyzer (CLK, PC, IR, ALU, ZF/CF, STL/FL, TX).
- **Studio**: dark-mode local web UI with preset selector, cycle scrubber/playback, forwarding toggle, custom assembly editor and PNG / JSON waveform export.

## Install

```bash
pip install .
```

## CLI

```bash
chipsim list                                   # list the 6 presets
chipsim run --preset risc-fibonacci --trace    # run and print the pipeline trace
chipsim run --preset pipeline-hazard --no-forwarding --json wave.json
chipsim run --asm my_program.asm               # run custom assembly
chipsim asm my_program.asm                     # show machine words
chipsim render --preset uart-serial --cycle 40 -o frame.png
chipsim sheet -o docs/proof-sheet.png          # 3x2 comparison sheet
chipsim demo -o docs/demo.gif                  # clock-by-clock animation
chipsim studio --port 8765                     # http://127.0.0.1:8765
```

## Presets

| Key | Program | What it shows |
| --- | --- | --- |
| `risc-fibonacci` | Fibonacci F(0)..F(11) → RAM[0..11] | counted loop with `JNZ`, loop-carried dependencies |
| `alu-stress` | every ALU op | carry, borrow, overflow and zero flags |
| `pipeline-hazard` | back-to-back RAW chain + load/use | forwarding paths and one load-use stall bubble |
| `gcd-euclid` | gcd(231, 63) = 21 by subtraction | conditional branches `JZ`/`JC` |
| `lfsr-prng` | 8-bit Galois LFSR (taps 0xB8) | shift/XOR feedback, 16-step bit stream |
| `uart-serial` | bit-banged UART 8N1, byte 0x4B | start / data (LSB first) / stop frame on TX |

## Instruction set

| Instruction | Effect |
| --- | --- |
| `LDI Rd, imm` | Rd ← imm |
| `MOV Rd, Rs` | Rd ← Rs |
| `ADD/SUB/AND/OR/XOR Rd, Rs` | Rd ← Rd op Rs (flags updated) |
| `SHL Rd` / `SHR Rd` | shift left/right by 1 (C = bit shifted out) |
| `CMP Rd, Rs` | flags ← Rd − Rs (C = borrow, i.e. Rd < Rs) |
| `LD Rd, [Rs]` / `ST Rd, [Rs]` | Rd ← RAM[Rs] / RAM[Rs] ← Rd |
| `JMP t`, `JZ t`, `JNZ t`, `JC t`, `JNC t` | jump / branch on flags |
| `OUT Rd` | TX pin ← Rd bit 0 |
| `NOP`, `HLT` | no-op, halt |

Encoding: 16-bit words, `opcode[15:11] rd[10:8] rs[7:5] imm[7:0]`.

Pipeline timing: register writes happen in the first half of WB, so a producer two instructions earlier is visible to ID. With forwarding on, a distance-1 RAW dependency is bypassed from the WB-stage producer into EX; a load followed immediately by a consumer costs one stall bubble. With forwarding off, ID stalls until every older producer has written back. Taken branches flush the IF and ID stages.

## Proof sheet

![proof sheet](docs/proof-sheet.png)

## Python API

```python
from chipsim import assemble, run_program

res = run_program("LDI R0, 7\nLDI R1, 6\nADD R0, R1\nHLT", forwarding=True)
print(res.regs, res.cycles, res.ipc)
```

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

## License

MIT © 2026 proofgauge
