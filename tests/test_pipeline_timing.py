"""Cycle-level checks and a straight-line sequential reference independent of the ALU."""

import json
import random

import pytest

from chipsim import AssemblyError, assemble, decode, run_program
from chipsim.cli import main


@pytest.mark.parametrize("bypass,cycles,stalls", [(False, 7, 1), (True, 6, 0)])
def test_wb_precedes_register_read(bypass, cycles, stalls):
    r = run_program("LDI R0,7\nADD R0,R0\nHLT", forwarding=bypass)
    assert (r.regs[0], r.cycles, r.stalls, r.stop_reason) == (14, cycles, stalls, "hlt")
    if not bypass:
        assert r.trace[2].stall == 1
        assert r.trace[3].stages["EX"] == "BUBBLE"
        assert r.trace[3].stage_addr == {"IF": 2, "ID": 1, "WB": 0}
        assert r.trace[3].regs[0] == 7
    assert run_program("LDI R0,7\nNOP\nADD R0,R0\nHLT", forwarding=bypass).stalls == 0


@pytest.mark.parametrize("bypass", [True, False])
def test_load_needs_one_bubble_in_both_modes(bypass):
    r = run_program("LD R3,[R0]\nADD R3,R3\nHLT", forwarding=bypass, ram=[123])
    assert (r.stalls, r.regs[3]) == (1, 246)
    assert r.trace[3].stages["EX"] == "BUBBLE"
    assert r.trace[3].to_dict()["mem_data"] == 123


@pytest.mark.parametrize("bypass", [False, True])
def test_squash_does_not_stall_or_commit(bypass):
    r = run_program("LDI R0,1\nJMP 4\nADD R0,R0\nST R0,[R1]\nHLT", forwarding=bypass)
    t = next(t for t in r.trace if t.flush)
    assert (r.stalls, r.retired, t.flush, r.regs[0], r.ram[0]) == (0, 3, 2, 1, 0)
    assert t.stage_addr == {"WB": 0, "EX": 1, "ID": 2, "IF": 3}
    assert t.stages["IF"].endswith("✗") and t.stages["ID"].endswith("✗")


def test_flags_are_visible_and_speculative_halt_is_cancelled():
    r = run_program("CMP R0,R0\nJZ 3\nHLT\nLDI R1,42\nHLT", forwarding=False)
    assert (r.stalls, r.regs[1], r.retired) == (0, 42, 4)


def test_memory_bus_survives_simultaneous_alu_write():
    r = run_program("LDI R0,9\nST R0,[R1]\nLDI R2,33\nHLT")
    row = next(t for t in r.to_dict()["trace"] if t["mem_addr"] is not None)
    assert (row["mem_addr"], row["mem_data"], row["alu_out"]) == (0, 9, 33)


def test_upper_rom_limit_and_label_outside_rom():
    r = run_program("JMP done\n" + "NOP\n" * 254 + "done: HLT")
    assert r.retired == 2 and r.trace[-1].stage_addr == {"WB": 255}
    with pytest.raises(AssemblyError):
        assemble("NOP\n" * 257)
    with pytest.raises(AssemblyError):
        assemble("JMP done\n" + "NOP\n" * 255 + "done:")
    assert run_program("NOP\n" * 256).stop_reason == "rom_end"


@pytest.mark.parametrize("bad", [[-1], [256], [0] * 257])
def test_bad_ram(bad):
    with pytest.raises(ValueError):
        run_program("HLT", ram=bad)


def test_cli_distinguishes_partial_output(tmp_path):
    p = tmp_path / "loop.asm"
    out = tmp_path / "trace.json"
    p.write_text("JMP 0")
    assert main(["run", "--asm", str(p), "--max-cycles", "11", "--json", str(out)]) == 3
    report = json.loads(out.read_text())
    assert report["stop_reason"] == "cycle_limit" and not report["halted"]
    assert report["cycles"] == 11
    assert main(["run", "--asm", str(p), "--max-cycles", "0"]) == 2
    p.write_text("; empty")
    assert main(["render", "--asm", str(p), "-o", str(tmp_path / "never.png")]) == 2


def test_independent_sequential_reference():
    rng = random.Random(142)
    for _ in range(100):
        ram = [rng.randrange(256) for _ in range(256)]
        memory = ram.copy()
        regs = [0] * 8
        source = []
        for _ in range(48):
            op = rng.choice(["LDI", "MOV", "ADD", "SUB", "XOR", "LD", "ST"])
            d, s = rng.randrange(5), rng.randrange(5)
            arg = rng.randrange(256)
            a, b = regs[d], regs[s]
            if op == "ST":
                memory[b] = a
            else:
                regs[d] = {
                    "LDI": arg,
                    "MOV": b,
                    "ADD": a + b,
                    "SUB": a - b,
                    "XOR": a ^ b,
                    "LD": memory[b],
                }[op] & 255
            source.append(f"{op} R{d}, " + (str(arg) if op == "LDI" else f"R{s}"))
        program = assemble("\n".join(source + ["HLT"]))
        assert [decode(i.word, i.addr) for i in program] == program
        for bypass in [True, False]:
            r = run_program(program, ram=ram, forwarding=bypass)
            assert r.regs == regs and r.ram == memory
            assert r.retired == 49 and r.cycles == 52 + r.stalls
