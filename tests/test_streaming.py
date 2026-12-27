"""A streamed trace and a retained trace must agree cycle for cycle."""

import json

import pytest

from chipsim import run_program
from chipsim.cli import main


@pytest.mark.parametrize("forwarding", [False, True])
@pytest.mark.parametrize("source,budget", [
    ("JMP 0", 43),
    ("LDI R0,11\nST R0,[R1]\nLD R2,[R1]\nADD R2,R2\nHLT", 25),
    ("JMP 2\nHLT\nNOP", 20),
    ("HLT", 3),
    ("HLT", 4),
])
def test_stream_matches_reference(tmp_path, source, budget, forwarding):
    opts = {"max_cycles": budget, "forwarding": forwarding}
    expected = run_program(source, **opts)
    rows = []
    result = run_program(source, **opts, retain_trace=False, on_cycle=rows.append)
    assert not result.trace and not result.tx_bits
    assert rows == expected.trace
    assert result.to_dict() == dict(expected.to_dict(), trace=[])
    asm = tmp_path / "program.asm"
    asm.write_text(source)
    dest = tmp_path / "out" / "wave.json"
    args = ["run", "--asm", str(asm), "--json", str(dest), "--trace", "--max-cycles", str(budget)]
    assert main(args + ([] if forwarding else ["--no-forwarding"])) == (0 if expected.halted else 3)
    assert json.loads(dest.read_text()) == expected.to_dict()


@pytest.mark.parametrize("command,flag", [("run", "--json"), ("render", "-o")])
def test_cannot_overwrite_source_even_via_alias(tmp_path, command, flag):
    asm = tmp_path / "program.asm"
    asm.write_text("HLT")
    alias = tmp_path / "other"
    alias.hardlink_to(asm)
    for dest in (asm, alias):
        assert main([command, "--asm", str(asm), flag, str(dest)]) == 2
        assert asm.read_text() == "HLT"


def test_write_failure_preserves_previous_trace(tmp_path, monkeypatch):
    from chipsim.cpu import CPU

    original = CPU.step

    def interrupted_step(self):
        if self.cycle == 3:
            raise OSError("interrupted")
        return original(self)

    monkeypatch.setattr(CPU, "step", interrupted_step)
    asm = tmp_path / "program.asm"
    asm.write_text("JMP 0")
    out = tmp_path / "wave.json"
    out.write_text("previous")
    assert main(["run", "--asm", str(asm), "--json", str(out)]) == 2
    assert out.read_text() == "previous"
    assert set(tmp_path.iterdir()) == {asm, out}
