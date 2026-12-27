# chipsim

**Instruction and cycle model of a pipelined 8-bit RISC CPU simulator with live silicon-die datapath visualization and a logic-analyzer waveform tracer.**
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

Each 16-bit word has a 5-bit opcode at bits 15–11. Register instructions
use bits 10–8 for Rd and 7–5 for Rs. Immediate and branch forms use bits
7–0 for the constant or absolute target instead of a second register.
There are 256 ROM words and 256 bytes of RAM. This educational pipeline
models instructions and cycle timing. The illustrated die and buses are
schematic. Gate delays and electrical waveforms are outside the model.

### Check a dependency by hand

```python
from chipsim import run_program

program = "LDI R0, 7\nADD R0, R0\nHLT"
for bypass in (True, False):
    r = run_program(program, forwarding=bypass)
    print(r.regs[0], r.cycles, r.stalls, r.stop_reason)
```

Both runs produce 14. With forwarding the program takes 6 cycles and no
stalls. Without forwarding it takes 7 cycles with one stall. In cycle 3
the producer is in EX. In cycle 4 it writes R0 before ID reads the register,
and EX contains the bubble. An intervening NOP removes the need to stall.
A load followed by an immediate consumer costs one bubble even with bypass.
Branches consult the flags in EX and a taken branch cancels younger work.

The JSON trace records ROM addresses in `stage_addr` for the occupied
stages, including squashed instructions marked ✗. Memory transfers are
reported separately as `mem_addr` and `mem_data` even if a simultaneous EX
operation drives `bus`. A missing transfer has JSON null values.

Use `chipsim run --asm program.asm --max-cycles 100 --json trace.json` to
bound a loop. Exit code 3 and `cycle_limit` mean the trace is partial.
Exit code 0 means the pipeline drained after `hlt` or `rom_end`. Exit code
2 reports invalid input. To retain backward compatibility, `halted`
reports either kind of completed run.

### Run long traces

`chipsim run` streams each complete cycle to the requested destinations.
Memory use for CLI summaries and JSON export stays bounded as the cycle budget
increases. A JSON waveform still requires disk space proportional to its length.
The CLI writes a temporary file on the destination filesystem and replaces the
destination once the JSON is complete. A valid cycle-limited trace is saved
with exit code 3. Invalid assembly and failed writes leave the previous file
intact. Use a separate output name for the source and the waveform.

When reading `--asm sum.asm`, use separate paths for `run --json` and
`render -o`. Both commands reject a direct match, a symbolic or hard link
to the source, and a path such as `new/../sum.asm` even before `new` exists.
You can still write a distinct file in a new folder, such as `new/wave.json`.
Avoid changing links or moving files during a run.

Run `python -m pytest -q tests/test_input_protection.py` to check both
output paths with the addition example above.

Python programs keep the full trace by default. Use a callback to collect only
the events you need, for example the cycle number and transferred byte at each
RAM access.

```python
from chipsim import run_program

def report(row):
    if row.mem_addr is not None:
        print(row.cycle, row.mem_addr, row.mem_data)

result = run_program("LDI R0,42\nST R0,[R1]\nHLT", retain_trace=False, on_cycle=report)
print(result.cycles, result.stop_reason, result.ram[0])
```

With `retain_trace=False` the returned `trace` and `tx_bits` lists are empty.
The final registers, memory, flags, stop reason and counters are still available.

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

### Using Studio in a narrow window

At widths up to 800 px, use the Settings and Preview links to move between the controls and a full-width image. The browser test checks both links, the rendered preview width and the form labels at eight window sizes. Editing the source stops playback and clears the previous trace. Use **Assemble & Run Custom Source** to display a new one. Blank input returns a validation error. The browser test checks the resulting register value after two requests complete out of order.

Start Studio on the loopback interface. With Node.js, Playwright and its Chromium
browser installed for testing, run this command in another terminal from the
repository root, substituting the local URL printed by Studio.

```sh
node tests/check-studio.cjs http://127.0.0.1:8000/
```

Set `STUDIO_BROWSER` to `firefox` or `webkit` to run the same test with the
corresponding installed Playwright browser.

## GIF timing and export

Use `demo --fps 24` for a 24 fps timeline. The default is 10 fps. Accepted rates
are integers from 1 to 100. GIF stores time in 10 ms units. Rounding each frame
boundary keeps the cumulative error within 5 ms. For example, six frames at
24 fps take 250 ms. Identical frames may merge. Some viewers impose a longer
minimum delay, especially above 50 fps.

The encoder writes a temporary GIF alongside the destination, then replaces
the target once encoding succeeds. Use a regular file, allow room for the new
GIF and avoid concurrent writers. The frames are still held in memory.

Run `python -m pytest -q tests/test_gif_output.py` for the export checks.
