"""Dark silicon-die floorplan + logic-analyzer renderer for chipsim."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .cpu import BRANCHES, RunResult, run_program
from .presets import PRESET_LIST, get_preset

BG = (7, 9, 13)
DIE = (13, 16, 23)
GRID = (22, 27, 38)
GOLD = (222, 178, 74)
GOLD_DIM = (120, 96, 44)
CYAN = (56, 214, 240)
CYAN_DIM = (30, 92, 110)
COPPER = (232, 132, 64)
TEXT = (226, 232, 240)
MUTED = (130, 144, 166)
RED = (244, 86, 96)
GREEN = (90, 222, 140)
MAGENTA = (214, 120, 240)
PANEL = (11, 14, 20)

_FONT_DIRS = ("/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/dejavu/")


def _font(size: int, bold: bool = False, mono: bool = False):
    name = (
        "DejaVuSansMono-Bold.ttf"
        if mono and bold
        else "DejaVuSansMono.ttf"
        if mono
        else ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    )
    for d in _FONT_DIRS:
        try:
            return ImageFont.truetype(d + name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def simulate_preset(key: str, forwarding: bool | None = None) -> RunResult:
    p = get_preset(key)
    return run_program(p.source, forwarding=p.forwarding if forwarding is None else forwarding)


def pick_cycle(res: RunResult, key: str | None = None) -> int:
    """Choose an interesting cycle (1-based) to display for a preset."""
    tr = res.trace
    if key == "pipeline-hazard":
        for t in tr:
            if t.stall:
                return t.cycle
    if key == "uart-serial":
        outs = [t.cycle for t in tr if "OUT" in t.stages.get("WB", "")]
        if outs:
            return outs[len(outs) // 2]
    if key == "alu-stress":
        for t in tr:
            if t.v:
                return min(len(tr), t.cycle + 1)
    active = [t.cycle for t in tr if t.forward or t.flush]
    if active:
        return active[len(active) // 2]
    return max(1, len(tr) * 2 // 3)


# ------------------------------------------------------------------ helpers


def _background(w: int, h: int) -> Image.Image:
    y = np.linspace(0, 1, h)[:, None]
    x = np.linspace(0, 1, w)[None, :]
    base = np.zeros((h, w, 3), dtype=np.float32)
    base[..., 0] = 7 + 6 * (1 - y)
    base[..., 1] = 9 + 7 * (1 - y)
    base[..., 2] = 13 + 12 * (1 - y)
    glow = np.exp(-(((x - 0.35) ** 2) / 0.18 + ((y - 0.45) ** 2) / 0.25))
    base[..., 1] += 6 * glow
    base[..., 2] += 10 * glow
    return Image.fromarray(base.clip(0, 255).astype(np.uint8), "RGB")


def _glow_lines(
    img: Image.Image,
    lines: list[tuple[list[tuple[float, float]], tuple[int, int, int], int]],
    blur: float,
) -> None:
    if not lines:
        return
    layer = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(layer)
    for pts, col, wdt in lines:
        d.line(pts, fill=col, width=wdt, joint="curve")
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    arr = np.asarray(img).astype(np.int16) + np.asarray(layer).astype(np.int16)
    img.paste(Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB"))


def _stage_instr(t, stage: str) -> str:
    return t.stages.get(stage, "—")


def _alu_op(text: str) -> str:
    op = text.split(" ", 1)[0].replace("✗", "")
    return op if op in ("ADD", "SUB", "AND", "OR", "XOR", "SHL", "SHR", "CMP", "MOV") else "ALU"


# ------------------------------------------------------------------ frame


def render_frame(
    res: RunResult,
    cycle: int,
    *,
    width: int = 960,
    height: int = 540,
    title: str = "chipsim",
    subtitle: str = "",
    compact: bool = False,
) -> Image.Image:
    """Render one clock cycle of the datapath + logic analyzer."""
    if not res.trace:
        raise ValueError("no cycles to render")
    cycle = max(1, min(cycle, len(res.trace)))
    t = res.trace[cycle - 1]
    s = width / 960.0
    img = _background(width, height)
    d = ImageDraw.Draw(img)

    def S(v: float) -> float:
        return v * s

    f_title = _font(max(9, int(S(19))), bold=True)
    f_sub = _font(max(7, int(S(11))))
    f_blk = _font(max(7, int(S(13))), bold=True)
    f_small = _font(max(6, int(S(10))), mono=True)
    f_tiny = _font(max(6, int(S(9))), mono=True)
    f_hud = _font(max(6, int(S(11))), mono=True, bold=True)

    # ---------------- header
    d.text((S(16), S(9)), "CHIPSIM", font=f_title, fill=GOLD)
    d.text((S(104), S(15)), "PG-8  4-stage pipelined RISC core", font=f_sub, fill=MUTED)
    rt = f"{title}"
    tw = d.textlength(rt, font=f_title)
    d.text((width - S(16) - tw, S(9)), rt, font=f_title, fill=CYAN)
    if subtitle:
        sw = d.textlength(subtitle, font=f_sub)
        d.text((width - S(16) - sw, S(32)), subtitle, font=f_sub, fill=MUTED)
    d.line([(S(16), S(47)), (width - S(16), S(47))], fill=GOLD_DIM, width=1)

    # ---------------- HUD strip
    hy0, hy1 = S(53), S(79)
    d.rounded_rectangle(
        [S(16), hy0, width - S(16), hy1], radius=S(5), fill=PANEL, outline=(40, 48, 64)
    )
    retired = t.retired
    ipc = retired / t.cycle
    ex_txt = _stage_instr(t, "EX")
    hz = (
        "STALL (register RAW)"
        if t.stall
        else (
            f"FLUSH x{t.flush} (branch taken)"
            if t.flush
            else (", ".join(t.forward) if t.forward else "none")
        )
    )
    hud = [
        ("CYCLE", f"{t.cycle}/{len(res.trace)}", TEXT),
        ("IPC", f"{ipc:.2f}", CYAN),
        ("EX INSTR", ex_txt, GOLD),
        ("FLAGS", f"Z{t.z} C{t.c} V{t.v}", GREEN),
        ("HAZARD", hz, RED if (t.stall or t.flush) else (MAGENTA if t.forward else MUTED)),
    ]
    x = S(26)
    for label, val, col in hud:
        d.text((x, S(60)), label, font=f_tiny, fill=MUTED)
        x += d.textlength(label, font=f_tiny) + S(6)
        d.text((x, S(58)), val, font=f_hud, fill=col)
        x += d.textlength(val, font=f_hud) + S(22)

    # ---------------- die area
    die_x0, die_y0, die_x1, die_y1 = S(16), S(87), S(690), S(372)
    d.rounded_rectangle(
        [die_x0, die_y0, die_x1, die_y1],
        radius=S(8),
        fill=DIE,
        outline=(60, 54, 36),
        width=max(1, int(S(2))),
    )
    step = S(16)
    gx = die_x0 + step
    while gx < die_x1 - 2:
        d.line([(gx, die_y0 + 2), (gx, die_y1 - 2)], fill=GRID, width=1)
        gx += step
    gy = die_y0 + step
    while gy < die_y1 - 2:
        d.line([(die_x0 + 2, gy), (die_x1 - 2, gy)], fill=GRID, width=1)
        gy += step
    # bond pads
    pad = S(5)
    for i in range(18):
        px = die_x0 + S(14) + i * (die_x1 - die_x0 - S(28)) / 17
        for py in (die_y0 + S(3), die_y1 - S(3) - pad):
            d.rectangle([px, py, px + pad, py + pad], fill=(150, 120, 52))
    for i in range(7):
        py = die_y0 + S(22) + i * (die_y1 - die_y0 - S(44)) / 6
        for px in (die_x0 + S(3), die_x1 - S(3) - pad):
            d.rectangle([px, py, px + pad, py + pad], fill=(150, 120, 52))
    d.text(
        (die_x0 + S(14), die_y0 + S(11)),
        "SILICON DIE  ·  PG-8 DATAPATH",
        font=f_tiny,
        fill=GOLD_DIM,
    )

    blocks = {
        "PC": (S(40), S(126), S(118), S(176)),
        "ROM": (S(160), S(126), S(262), S(176)),
        "DEC": (S(304), S(126), S(410), S(176)),
        "REGF": (S(452), S(112), S(560), S(200)),
        "ALU": (S(452), S(236), S(560), S(330)),
        "RAM": (S(160), S(246), S(262), S(330)),
        "CTL": (S(304), S(246), S(410), S(300)),
    }
    names = {
        "PC": "PC",
        "ROM": "INSTR ROM",
        "DEC": "DECODE / ID",
        "REGF": "REG FILE",
        "ALU": "ALU  8-bit",
        "RAM": "DATA RAM",
        "CTL": "HAZARD UNIT",
    }
    act = set(t.active)
    lit = {
        "PC": "PC" in act,
        "ROM": "ROM" in act,
        "DEC": "DEC" in act,
        "REGF": "REGF" in act or "REGW" in act,
        "ALU": "ALU" in act,
        "RAM": "RAM" in act,
        "CTL": bool(t.stall or t.flush or t.forward),
    }
    stage_of = {
        "PC": "IF",
        "ROM": "IF",
        "DEC": "ID",
        "REGF": "ID",
        "ALU": "EX",
        "RAM": "WB",
        "CTL": "",
    }

    # pipeline stage contents
    st_if = _stage_instr(t, "IF").replace("✗", "x")
    st_id = _stage_instr(t, "ID").replace("✗", "x")
    st_ex = _stage_instr(t, "EX").replace("✗", "x")
    _stage_instr(t, "WB").replace("✗", "x")
    content = {
        "PC": f"{t.pc:02X}h",
        "ROM": st_if,
        "DEC": st_id,
        "REGF": f"WB: R{t.wb_reg}" if t.wb_reg is not None else st_id,
        "ALU": f"{_alu_op(st_ex)} = {t.alu_out:02X}h" if "ALU" in act else "idle",
        "RAM": (f"@{t.mem_addr:02X}h" if t.mem_addr is not None else "idle"),
        "CTL": ("STALL" if t.stall else "FLUSH" if t.flush else "FWD" if t.forward else "clear"),
    }

    # buses
    buses: list[tuple[str, list[tuple[float, float]], bool, tuple[int, int, int]]] = []
    pc, rom, dec, rf, alu_b, ram, ctl = (
        blocks[k] for k in ("PC", "ROM", "DEC", "REGF", "ALU", "RAM", "CTL")
    )
    mid_top = (pc[1] + pc[3]) / 2
    buses.append(("pc", [(pc[2], mid_top), (rom[0], mid_top)], "IF" in act, GOLD))
    buses.append(("rom", [(rom[2], mid_top), (dec[0], mid_top)], "IF" in act or "ID" in act, CYAN))
    buses.append(("dec", [(dec[2], mid_top), (rf[0], mid_top)], "ID" in act, CYAN))
    # regfile -> ALU (two operand buses)
    rx1 = rf[0] + (rf[2] - rf[0]) * 0.35
    rx2 = rf[0] + (rf[2] - rf[0]) * 0.65
    buses.append(("opa", [(rx1, rf[3]), (rx1, alu_b[1])], "EX" in act, COPPER))
    buses.append(("opb", [(rx2, rf[3]), (rx2, alu_b[1])], "EX" in act, COPPER))
    # ALU -> RAM
    ay = (ram[1] + ram[3]) / 2
    buses.append(("alu_ram", [(alu_b[0], ay), (ram[2], ay)], "RAM" in act or "EX" in act, GOLD))
    # writeback RAM/ALU -> regfile right side
    wb_x = rf[2] + S(26)
    buses.append(
        (
            "wb",
            [
                (alu_b[2], alu_b[1] + S(18)),
                (wb_x, alu_b[1] + S(18)),
                (wb_x, rf[1] + S(30)),
                (rf[2], rf[1] + S(30)),
            ],
            "REGW" in act,
            GREEN,
        )
    )
    # forwarding path
    fwd_x = alu_b[0] - S(22)
    buses.append(
        (
            "fwd",
            [
                (alu_b[0], alu_b[3] - S(16)),
                (fwd_x, alu_b[3] - S(16)),
                (fwd_x, alu_b[1] + S(16)),
                (alu_b[0], alu_b[1] + S(16)),
            ],
            bool(t.forward),
            MAGENTA,
        )
    )
    # branch redirect ALU -> PC (bottom route)
    by = die_y1 - S(14)
    buses.append(
        (
            "br",
            [
                (alu_b[0] + S(20), alu_b[3]),
                (alu_b[0] + S(20), by),
                ((pc[0] + pc[2]) / 2, by),
                ((pc[0] + pc[2]) / 2, pc[3]),
            ],
            bool(t.flush),
            RED,
        )
    )

    glow = []
    for _n, pts, on, col in buses:
        if on:
            glow.append((pts, col, max(2, int(S(5)))))
    _glow_lines(img, glow, S(4))
    d = ImageDraw.Draw(img)
    for _n, pts, on, col in buses:
        d.line(
            pts,
            fill=col if on else (48, 52, 64),
            width=max(1, int(S(3 if on else 2))),
            joint="curve",
        )
        if on:  # animated bus pulses
            for k in range(len(pts) - 1):
                (x0, y0), (x1, y1) = pts[k], pts[k + 1]
                for frac in (0.3, 0.7):
                    cx, cy = x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac
                    r = S(2.2)
                    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255))

    # blocks
    for key, (x0, y0, x1, y1) in blocks.items():
        on = lit[key]
        col = (
            RED
            if key == "CTL" and (t.stall or t.flush)
            else (MAGENTA if key == "CTL" and t.forward else CYAN)
        )
        if on:
            _glow_lines(
                img,
                [([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], col, max(2, int(S(4))))],
                S(5),
            )
            d = ImageDraw.Draw(img)
        fill = (20, 26, 38) if not on else (24, 36, 52)
        d.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=S(4),
            fill=fill,
            outline=col if on else GOLD_DIM,
            width=max(1, int(S(2 if on else 1))),
        )
        # pin ticks
        for k in range(4):
            px = x0 + (x1 - x0) * (k + 1) / 5
            d.line([(px, y1), (px, y1 + S(3))], fill=GOLD_DIM, width=1)
        nm = names[key]
        d.text(
            ((x0 + x1) / 2, y0 + S(7)), nm, font=f_blk, fill=GOLD if not on else col, anchor="mt"
        )
        txt = content[key]
        maxw = x1 - x0 - S(6)
        fnt = f_small
        while d.textlength(txt, font=fnt) > maxw and fnt.size > 6:
            fnt = _font(fnt.size - 1, mono=True)
        d.text(((x0 + x1) / 2, y1 - S(8)), txt, font=fnt, fill=TEXT if on else MUTED, anchor="mb")
        stg = stage_of[key]
        if stg and not compact:
            d.text((x0 + S(3), y0 - S(11)), stg, font=f_tiny, fill=MUTED)

    # bus labels
    d.text(
        ((rom[2] + dec[0]) / 2, mid_top - S(13)),
        "IR",
        font=f_tiny,
        fill=CYAN if "ID" in act else MUTED,
        anchor="mm",
    )
    d.text(
        ((ram[0] + ram[2]) / 2, ram[3] + S(5)),
        f"BUS {t.bus:02X}h",
        font=f_tiny,
        fill=GOLD if ("EX" in act or "RAM" in act) else MUTED,
        anchor="mt",
    )
    if t.forward:
        d.text(
            (fwd_x - S(4), (alu_b[1] + alu_b[3]) / 2), "FWD", font=f_tiny, fill=MAGENTA, anchor="rm"
        )
    d.text(
        (wb_x - S(5), rf[3] + S(12)),
        "WB",
        font=f_tiny,
        fill=GREEN if "REGW" in act else MUTED,
        anchor="rm",
    )
    if t.flush:
        lbl = "BRANCH REDIRECT"
        lx, lyy = (ctl[0] + ctl[2]) / 2, (ctl[3] + by) / 2 - S(1)
        lw = d.textlength(lbl, font=f_tiny)
        d.rectangle([lx - lw / 2 - S(4), lyy - S(6), lx + lw / 2 + S(4), lyy + S(6)], fill=DIE)
        d.text((lx, lyy), lbl, font=f_tiny, fill=RED, anchor="mm")

    # ---------------- right panel: registers + pipeline
    px0, px1 = S(700), width - S(16)
    d.rounded_rectangle([px0, die_y0, px1, die_y1], radius=S(8), fill=PANEL, outline=(40, 48, 64))
    d.text((px0 + S(10), die_y0 + S(7)), "REGISTERS", font=f_blk, fill=GOLD)
    ry = die_y0 + S(28)
    cell_w = (px1 - px0 - S(20) - S(6)) / 2
    rh = S(19)
    for i in range(8):
        cx = px0 + S(10) + (i % 2) * (cell_w + S(6))
        cy = ry + (i // 2) * rh
        hot = t.wb_reg == i
        d.rounded_rectangle(
            [cx, cy, cx + cell_w, cy + rh - S(3)],
            radius=S(3),
            fill=(30, 44, 36) if hot else (17, 21, 30),
            outline=GREEN if hot else (36, 44, 60),
        )
        v = t.regs[i]
        d.text((cx + S(6), cy + S(2)), f"R{i}", font=f_small, fill=GREEN if hot else MUTED)
        d.text(
            (cx + cell_w - S(6), cy + S(2)), f"{v:3d} {v:02X}", font=f_small, fill=TEXT, anchor="ra"
        )
    py = ry + 4 * rh + S(6)
    d.line([(px0 + S(10), py), (px1 - S(10), py)], fill=(40, 48, 64))
    d.text((px0 + S(10), py + S(5)), "PIPELINE", font=f_blk, fill=GOLD)
    py += S(25)
    stage_cols = {"IF": GOLD, "ID": CYAN, "EX": COPPER, "WB": GREEN}
    for stg in ("IF", "ID", "EX", "WB"):
        txt = _stage_instr(t, stg)
        d.text((px0 + S(10), py), stg, font=f_small, fill=stage_cols[stg])
        col = (
            RED if ("✗" in txt or txt == "BUBBLE") else (MUTED if txt in ("—", "(stall)") else TEXT)
        )
        d.text((px0 + S(34), py), txt.replace("✗", "x"), font=f_small, fill=col)
        py += S(16)
    py += S(4)
    d.text(
        (px0 + S(10), py),
        f"TX {t.tx}   IR {t.ir:04X}h",
        font=f_small,
        fill=CYAN if t.tx == 0 else MUTED,
    )

    # ---------------- logic analyzer
    ly0, ly1 = S(380), height - S(8)
    d.rounded_rectangle(
        [S(16), ly0, width - S(16), ly1], radius=S(8), fill=PANEL, outline=(40, 48, 64)
    )
    d.text((S(26), ly0 + S(4)), "LOGIC ANALYZER", font=f_tiny, fill=GOLD)
    lab_x = S(78)
    wave_x0 = S(84)
    wave_x1 = width - S(26)
    n_vis = 40
    cw = (wave_x1 - wave_x0) / n_vis
    total_c = len(res.trace)
    start = max(1, min(cycle - n_vis // 2, total_c - n_vis + 1))
    top = ly0 + S(18)
    rows = 7
    rh = (ly1 - S(6) - top) / rows
    clk_h = rh * 0.62

    def cx_of(c: int) -> float:
        return wave_x0 + (c - start) * cw

    channels = ["CLK", "PC", "IR", "ALU", "ZF/CF", "STL/FL", "TX"]
    colors = [MUTED, GOLD, CYAN, COPPER, GREEN, RED, MAGENTA]
    for r, (nm, col) in enumerate(zip(channels, colors, strict=True)):
        y_hi = top + r * rh + rh * 0.16
        y_lo = top + r * rh + rh * 0.16 + clk_h
        d.text((lab_x, (y_hi + y_lo) / 2), nm, font=f_tiny, fill=col, anchor="rm")
        if r:
            d.line([(wave_x0, top + r * rh), (wave_x1, top + r * rh)], fill=(24, 30, 42))
        vis = list(range(start, min(total_c, start + n_vis - 1) + 1))
        if nm == "CLK":
            pts = []
            for c in vis:
                x0 = cx_of(c)
                pts += [
                    (x0, y_lo),
                    (x0, y_hi),
                    (x0 + cw / 2, y_hi),
                    (x0 + cw / 2, y_lo),
                    (x0 + cw, y_lo),
                ]
            d.line(pts, fill=(170, 184, 204), width=max(1, int(S(1.5))))
            continue
        if nm in ("ZF/CF",):
            for off, key, cc in ((0.0, "z", GREEN), (0.5, "c", GOLD)):
                yh = y_hi + off * clk_h * 0.5
                yl = yh + clk_h * 0.42
                pts = []
                prev = None
                for c in vis:
                    v = getattr(res.trace[c - 1], key)
                    x0 = cx_of(c)
                    yy = yh if v else yl
                    if prev is not None and prev != yy:
                        pts.append((x0, prev))
                    pts += [(x0, yy), (x0 + cw, yy)]
                    prev = yy
                d.line(pts, fill=cc, width=max(1, int(S(1.5))))
            continue
        if nm in ("STL/FL", "TX"):
            pts = []
            prev = None
            for c in vis:
                tr = res.trace[c - 1]
                v = (tr.stall or int(tr.flush > 0)) if nm == "STL/FL" else tr.tx
                x0 = cx_of(c)
                yy = y_hi if v else y_lo
                if prev is not None and prev != yy:
                    pts.append((x0, prev))
                pts += [(x0, yy), (x0 + cw, yy)]
                prev = yy
            d.line(pts, fill=col, width=max(1, int(S(1.5))))
            continue
        # bus waveforms: hexagonal segments with value labels
        for c in vis:
            tr = res.trace[c - 1]
            x0, x1 = cx_of(c), cx_of(c) + cw
            k = min(S(3), cw * 0.2)
            if nm == "PC":
                val = f"{tr.pc:02X}"
            elif nm == "IR":
                val = f"{tr.ir:04X}"
            else:
                val = f"{tr.alu_out:02X}"
            pts = [
                (x0, (y_hi + y_lo) / 2),
                (x0 + k, y_hi),
                (x1 - k, y_hi),
                (x1, (y_hi + y_lo) / 2),
                (x1 - k, y_lo),
                (x0 + k, y_lo),
                (x0, (y_hi + y_lo) / 2),
            ]
            d.line(pts, fill=col, width=max(1, int(S(1.3))))
            if cw >= S(17):
                d.text(((x0 + x1) / 2, (y_hi + y_lo) / 2), val, font=f_tiny, fill=TEXT, anchor="mm")
    # cursor at current cycle
    cur_x = cx_of(cycle) + cw / 2
    d.line([(cur_x, top - S(2)), (cur_x, ly1 - S(5))], fill=(255, 255, 255), width=1)
    _ = BRANCHES
    return img


def render_preset(
    key: str,
    cycle: int | None = None,
    *,
    width: int = 960,
    height: int = 540,
    forwarding: bool | None = None,
) -> Image.Image:
    p = get_preset(key)
    res = simulate_preset(key, forwarding)
    c = cycle if cycle is not None else pick_cycle(res, key)
    fw = p.forwarding if forwarding is None else forwarding
    return render_frame(
        res,
        c,
        width=width,
        height=height,
        title=p.title,
        subtitle=f"{p.key} · forwarding {'on' if fw else 'off'}",
    )


# ------------------------------------------------------------------ sheet & gif


def render_proof_sheet(output: str | Path, *, tile_w: int = 960, tile_h: int = 540) -> Path:
    cols, rows = 3, 2
    head = 64
    sheet = Image.new("RGB", (cols * tile_w, head + rows * tile_h), BG)
    d = ImageDraw.Draw(sheet)
    d.text(
        (24, 12),
        "chipsim v1.0.0 — PG-8 Pipelined 8-bit RISC CPU · Silicon-Die Datapath & Logic Analyzer",
        font=_font(28, bold=True),
        fill=GOLD,
    )
    d.text(
        (sheet.width - 24, 22),
        "6 presets · MIT License · proofgauge",
        font=_font(18),
        fill=CYAN,
        anchor="ra",
    )
    for i, p in enumerate(PRESET_LIST):
        img = render_preset(p.key, width=tile_w, height=tile_h)
        x = (i % cols) * tile_w
        y = head + (i // cols) * tile_h
        sheet.paste(img, (x, y))
        d.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(50, 56, 70), width=2)
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, format="PNG", optimize=True)
    return out


def render_demo_gif(
    output: str | Path,
    *,
    preset: str = "risc-fibonacci",
    fps: int = 10,
    width: int = 480,
    height: int = 270,
) -> Path:
    p = get_preset(preset)
    res = simulate_preset(preset)
    frames = []
    total = len(res.trace)
    stride = max(1, total // 90)
    for c in list(range(1, total + 1, stride)) + [total] * 5:
        fr = render_frame(
            res,
            c,
            width=width * 2,
            height=height * 2,
            title=p.title,
            subtitle=f"{p.key} · forwarding on",
        ).resize((width, height), Image.Resampling.LANCZOS)
        frames.append(
            fr.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        )
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        out,
        save_all=True,
        append_images=frames[1:],
        duration=int(1000 / fps),
        loop=0,
        optimize=True,
    )
    return out
