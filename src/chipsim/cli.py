"""Command-line interface for chipsim."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .cpu import assemble, run_program
from .presets import get_preset, list_presets
from .renderer import pick_cycle, render_demo_gif, render_frame, render_proof_sheet
from .studio import run_studio


def _source(args) -> tuple[str, str, str | None]:
    if getattr(args, "asm", None):
        return Path(args.asm).read_text(encoding="utf-8"), Path(args.asm).stem, None
    p = get_preset(args.preset)
    return p.source, p.title, p.key


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chipsim",
        description="Pipelined 8-bit RISC CPU simulator with silicon-die datapath and logic-analyzer rendering.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List built-in presets")

    def prog_args(p):
        p.add_argument("--preset", default="risc-fibonacci", help="Preset key")
        p.add_argument("--asm", help="Custom assembly source file (overrides --preset)")
        p.add_argument(
            "--no-forwarding",
            action="store_true",
            help="Disable data forwarding (stall on RAW hazards)",
        )

    p_run = sub.add_parser("run", help="Assemble and run a program; print registers, RAM and stats")
    prog_args(p_run)
    p_run.add_argument("--max-cycles", type=int, default=5000, help="Stop with exit code 3 at this cycle budget")
    p_run.add_argument("--trace", action="store_true", help="Print the per-cycle pipeline trace")
    p_run.add_argument("--json", help="Write full result + waveform trace as JSON")

    p_ren = sub.add_parser(
        "render", help="Render one cycle of the datapath + logic analyzer to PNG"
    )
    prog_args(p_ren)
    p_ren.add_argument("--cycle", type=int, default=None, help="Cycle to render (default: auto)")
    p_ren.add_argument("--width", type=int, default=960)
    p_ren.add_argument("--height", type=int, default=540)
    p_ren.add_argument("-o", "--output", default="chipsim.png")

    p_sheet = sub.add_parser("sheet", help="Render the 3x2 proof sheet of all 6 presets")
    p_sheet.add_argument("-o", "--output", default="docs/proof-sheet.png")

    p_demo = sub.add_parser("demo", help="Render the clock-by-clock demo GIF")
    p_demo.add_argument("--preset", default="risc-fibonacci")
    p_demo.add_argument("-o", "--output", default="docs/demo.gif")

    p_asm = sub.add_parser("asm", help="Assemble a source file and print machine words")
    p_asm.add_argument("file")

    p_studio = sub.add_parser("studio", help="Launch the dark-mode local web studio")
    p_studio.add_argument("--host", default="127.0.0.1")
    p_studio.add_argument("--port", type=int, default=8765)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            for p in list_presets():
                print(f"{p.key:16s} | {p.title:18s} | {p.tagline}")
            return 0
        if args.command == "run":
            src, _title, _key = _source(args)
            res = run_program(src, forwarding=not args.no_forwarding, max_cycles=args.max_cycles)
            if args.trace:
                print(
                    "cyc  PC  IF               ID               EX               WB               ZCV stall fwd"
                )
                for t in res.trace:
                    s = t.stages
                    print(
                        f"{t.cycle:3d}  {t.pc:02X}  {s['IF'][:16]:16s} {s['ID'][:16]:16s} {s['EX'][:16]:16s} "
                        f"{s['WB'][:16]:16s} {t.z}{t.c}{t.v} {t.stall:^5d} {' '.join(t.forward)}"
                    )
            print("registers: " + "  ".join(f"R{i}={v:02X}" for i, v in enumerate(res.regs)))
            nz = [(i, v) for i, v in enumerate(res.ram) if v]
            print("ram (nonzero): " + ("  ".join(f"[{i:02X}]={v:02X}" for i, v in nz) or "(empty)"))
            print(
                f"cycles={res.cycles} retired={res.retired} ipc={res.ipc:.3f} stalls={res.stalls} "
                f"flushes={res.flushes} forwards={res.forwards} halted={res.halted} stop={res.stop_reason}"
            )
            if args.json:
                Path(args.json).write_text(json.dumps(res.to_dict(), indent=1), encoding="utf-8")
                print(f"Wrote JSON: {args.json}")
            return 0 if res.halted else 3
        if args.command == "render":
            src, title, key = _source(args)
            res = run_program(src, forwarding=not args.no_forwarding)
            c = args.cycle if args.cycle is not None else pick_cycle(res, key)
            if not 1 <= c <= res.cycles:
                raise ValueError(f"cycle must be between 1 and {res.cycles}")
            img = render_frame(
                res,
                c,
                width=args.width,
                height=args.height,
                title=title,
                subtitle=f"forwarding {'off' if args.no_forwarding else 'on'}",
            )
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            img.save(out, format="PNG")
            print(f"Rendered PNG: {out} ({args.width}x{args.height}, cycle {c}/{res.cycles})")
            return 0
        if args.command == "sheet":
            print(f"Rendered proof sheet: {render_proof_sheet(args.output)}")
            return 0
        if args.command == "demo":
            out = render_demo_gif(args.output, preset=args.preset)
            print(f"Rendered demo GIF: {out} ({out.stat().st_size:,} bytes)")
            return 0
        if args.command == "asm":
            prog = assemble(Path(args.file).read_text(encoding="utf-8"))
            for ins in prog:
                print(f"{ins.addr:02X}: {ins.word:04X}  {ins.text()}")
            return 0
        if args.command == "studio":
            run_studio(args.host, args.port)
            return 0
    except (ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}")
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
