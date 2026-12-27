"""Test suite for chipsim."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest
from PIL import Image

from chipsim import (
    PRESETS,
    AssemblyError,
    assemble,
    decode,
    disassemble,
    get_preset,
    list_presets,
    run_program,
)
from chipsim.cli import main as cli_main
from chipsim.cpu import alu
from chipsim.renderer import render_demo_gif, render_frame, render_preset, render_proof_sheet
from chipsim.studio import create_server

KEYS = ["risc-fibonacci", "alu-stress", "pipeline-hazard", "gcd-euclid", "lfsr-prng", "uart-serial"]


def test_preset_table():
    assert [p.key for p in list_presets()] == KEYS
    assert set(PRESETS) == set(KEYS)
    with pytest.raises(KeyError):
        get_preset("nope")


@pytest.mark.parametrize("key", KEYS)
def test_all_presets_halt_and_match_without_forwarding(key):
    src = PRESETS[key].source
    on = run_program(src, forwarding=True)
    off = run_program(src, forwarding=False)
    assert on.halted and off.halted
    assert on.regs == off.regs
    assert on.ram == off.ram
    assert on.retired == off.retired
    assert off.cycles > on.cycles  # stalling costs cycles
    assert on.forwards > 0


def test_fibonacci_exact():
    r = run_program(PRESETS["risc-fibonacci"].source)
    assert r.ram[:12] == [0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89]
    assert r.ram[12] == 0
    assert r.regs[0] == 144 and r.regs[1] == 233
    assert r.flushes == 11


def test_gcd_exact():
    r = run_program(PRESETS["gcd-euclid"].source)
    assert r.regs[0] == 21 and r.regs[1] == 21
    assert r.ram[0xF0] == 21


def test_lfsr_sequence():
    r = run_program(PRESETS["lfsr-prng"].source)
    state, expect = 0xAC, []
    for _ in range(16):
        expect.append(state)
        lsb = state & 1
        state >>= 1
        if lsb:
            state ^= 0xB8
    assert r.ram[:16] == expect
    assert len(set(expect)) > 8


def test_uart_frame_8n1():
    r = run_program(PRESETS["uart-serial"].source)
    # sample the TX pin whenever an OUT instruction retires (WB stage)
    frames = [t.tx for t in r.trace if t.stages["WB"].startswith("OUT")]
    assert frames[0] == 1  # idle
    assert frames[1] == 0  # start bit
    # data bits of 0x4B LSB first: 1 1 0 1 0 0 1 0
    assert frames[2:10] == [1, 1, 0, 1, 0, 0, 1, 0]
    assert frames[10] == 1  # stop bit
    assert len(frames) == 11


def test_alu_flags():
    assert alu("ADD", 200, 100) == (44, alu("ADD", 200, 100)[1])
    r, f = alu("ADD", 200, 100)
    assert (r, f.c, f.v, f.z) == (44, 1, 0, 0)
    r, f = alu("ADD", 0x7F, 1)
    assert (r, f.v, f.c) == (0x80, 1, 0)
    r, f = alu("SUB", 5, 5)
    assert (r, f.z, f.c) == (0, 1, 0)
    r, f = alu("SUB", 3, 5)
    assert (r, f.c) == (0xFE, 1)
    r, f = alu("SUB", 0x80, 1)
    assert (r, f.v) == (0x7F, 1)
    assert alu("AND", 0xF0, 0x3C)[0] == 0x30
    assert alu("OR", 0xF0, 0x3C)[0] == 0xFC
    r, f = alu("XOR", 0x3C, 0x3C)
    assert (r, f.z) == (0, 1)
    r, f = alu("SHL", 0x81, 0)
    assert (r, f.c) == (0x02, 1)
    r, f = alu("SHR", 0x03, 0)
    assert (r, f.c) == (0x01, 1)
    assert alu("CMP", 42, 42)[1].z == 1


def test_alu_stress_program_flags_seen():
    r = run_program(PRESETS["alu-stress"].source)
    assert any(t.c for t in r.trace)
    assert any(t.v for t in r.trace)
    assert any(t.z for t in r.trace)
    assert r.regs[2] == 42


def test_hazard_forwarding_and_stall():
    src = PRESETS["pipeline-hazard"].source
    on = run_program(src, forwarding=True)
    assert on.stalls == 1
    assert on.regs[3] == 66 and on.regs[4] == 66 and on.ram[1] == 33
    stall_cycles = [t for t in on.trace if t.stall]
    assert stall_cycles and stall_cycles[0].stages["EX"] == "LD R3, [R1]"
    assert any(t.forward for t in on.trace)
    off = run_program(src, forwarding=False)
    assert off.stalls > on.stalls
    assert off.forwards == 0


def test_branch_flush_recorded():
    r = run_program(PRESETS["risc-fibonacci"].source)
    flushed = [t for t in r.trace if t.flush]
    assert flushed
    assert all("J" in t.stages["EX"] for t in flushed)


def test_assembler_round_trip():
    src = (
        "start: LDI R0, 0x10\n ADD r0, R1 ; c\nloop: JNZ start\n ST R0, [R1]\n LD R2, [R3]\n HLT\n"
    )
    prog = assemble(src)
    text = disassemble(prog)
    again = assemble(text)
    assert [i.word for i in again] == [i.word for i in prog]
    assert [decode(i.word, i.addr).word for i in prog] == [i.word for i in prog]
    assert [decode(i.word).text() for i in prog] == [i.text() for i in prog]
    assert prog[2].imm == 0 and prog[2].text() == "JNZ 0"


@pytest.mark.parametrize(
    "bad",
    ["FOO R1", "ADD R1", "LDI R8, 1", "LDI R1, 999", "JMP nowhere", "NOP R1", "a: NOP\na: NOP"],
)
def test_assembler_errors(bad):
    with pytest.raises(AssemblyError):
        assemble(bad)


def test_custom_program():
    r = run_program("LDI R0, 7\nLDI R1, 6\nNOP\nNOP\nADD R0, R1\nHLT")
    assert r.regs[0] == 13


def test_renderer_frame_and_preset(tmp_path):
    img = render_preset("pipeline-hazard")
    assert img.size == (960, 540)
    res = run_program(PRESETS["uart-serial"].source)
    small = render_frame(res, 5, width=480, height=270)
    assert small.size == (480, 270)
    assert render_frame(res, 10_000).size == (960, 540)  # clamped
    out = tmp_path / "f.png"
    img.save(out)
    with Image.open(out) as im:
        assert im.size == (960, 540)


def test_proof_sheet(tmp_path):
    out = render_proof_sheet(tmp_path / "sheet.png", tile_w=480, tile_h=270)
    with Image.open(out) as im:
        assert im.size == (1440, 64 + 540)


def test_demo_gif(tmp_path):
    out = render_demo_gif(tmp_path / "demo.gif", preset="pipeline-hazard")
    with Image.open(out) as im:
        assert im.size == (480, 270)
        assert im.n_frames > 5
    assert out.stat().st_size < 8 * 1024 * 1024


def test_cli(tmp_path, capsys):
    assert cli_main(["list"]) == 0
    assert "risc-fibonacci" in capsys.readouterr().out
    js = tmp_path / "w.json"
    assert cli_main(["run", "--preset", "gcd-euclid", "--trace", "--json", str(js)]) == 0
    data = json.loads(js.read_text())
    assert data["ram"][0xF0] == 21 and len(data["trace"]) == data["cycles"]
    png = tmp_path / "r.png"
    assert cli_main(["render", "--preset", "alu-stress", "--cycle", "8", "-o", str(png)]) == 0
    with Image.open(png) as im:
        assert im.size == (960, 540)
    asm = tmp_path / "p.asm"
    asm.write_text("LDI R0, 3\nHLT\n")
    assert cli_main(["asm", str(asm)]) == 0
    assert "1003" in capsys.readouterr().out
    assert cli_main(["run", "--asm", str(asm)]) == 0
    bad = tmp_path / "bad.asm"
    bad.write_text("WAT\n")
    assert cli_main(["run", "--asm", str(bad)]) == 2
    assert cli_main(["sheet", "-o", str(tmp_path / "s.png")]) == 0
    assert cli_main(["demo", "--preset", "gcd-euclid", "-o", str(tmp_path / "d.gif")]) == 0


@pytest.fixture
def studio_url():
    srv = create_server("127.0.0.1", 0)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.status, r.headers.get("Content-Type"), r.read()


def test_studio_endpoints(studio_url):
    st, ct, body = _get(studio_url + "/")
    assert st == 200 and b"CHIPSIM STUDIO" in body and b"pipeline-hazard" in body
    st, _, body = _get(studio_url + "/api/presets")
    assert len(json.loads(body)) == 6
    st, _, body = _get(studio_url + "/api/summary?preset=pipeline-hazard&forwarding=0")
    s = json.loads(body)
    assert s["stalls"] > 1 and s["registers"]["R3"] == 66
    st, ct, body = _get(studio_url + "/api/frame.png?preset=lfsr-prng&cycle=20")
    assert ct == "image/png" and body[:4] == b"\x89PNG"
    st, ct, body = _get(studio_url + "/api/waveform.json?preset=uart-serial")
    assert len(json.loads(body)["trace"]) > 10
    src = urllib.request.quote("LDI R0, 9\nHLT")
    st, _, body = _get(studio_url + f"/api/summary?source={src}")
    assert json.loads(body)["registers"]["R0"] == 9
    for source in ("NOPE", "", "%20%20"):
        with pytest.raises(urllib.error.HTTPError) as ei:
            _get(studio_url + "/api/summary?source=" + source)
        with ei.value as error:
            assert error.code == 400
            assert json.loads(error.read())["error"]
    with pytest.raises(urllib.error.HTTPError) as ei:
        _get(studio_url + "/missing")
    with ei.value as error:
        assert error.code == 404
