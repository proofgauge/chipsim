"""Command-line interface for chipsim."""

from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .cpu import CycleTrace, RunResult, assemble, run_program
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
    p_demo.add_argument("--fps", type=int, default=10, help="GIF frames per second (1 to 100)")
    p_demo.add_argument("-o", "--output", default="docs/demo.gif")

    p_asm = sub.add_parser("asm", help="Assemble a source file and print machine words")
    p_asm.add_argument("file")

    p_studio = sub.add_parser("studio", help="Launch the dark-mode local web studio")
    p_studio.add_argument("--host", default="127.0.0.1")
    p_studio.add_argument("--port", type=int, default=8765)
    return parser


def _check_destination(args, path: Path) -> None:
    if not args.asm:
        return
    source = Path(args.asm)
    # A missing parent makes exists() false for new/../sum.asm until mkdir runs.
    # Resolve first, then compare file identities to catch hard links as well.
    try:
        target = path.resolve(strict=False)
    except RuntimeError as exc:
        raise ValueError("Cannot resolve output path") from exc
    if target == source.resolve() or (target.exists() and target.samefile(source)):
        raise ValueError("Choose an output path different from the assembly source")


@contextmanager
def _waveform_file(args):
    if not args.json:
        yield None
        return
    dest = Path(args.json)
    _check_destination(args, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Keep the previous complete waveform if assembly, execution or writing fails.
    with TemporaryDirectory(dir=dest.parent) as directory:
        temp = Path(directory) / "trace.json"
        with temp.open("w", encoding="utf-8") as out:
            yield out
        _check_destination(args, dest)
        temp.replace(dest)


def _run_trace(args, source: str) -> RunResult:
    with _waveform_file(args) as out:
        if out:
            out.write('{"trace":[')
        if args.trace:
            print("cyc  PC  IF               ID               EX               WB               ZCV stall fwd")

        def emit(row: CycleTrace) -> None:
            if out:
                if row.cycle > 1:
                    out.write(",")
                out.write(json.dumps(row.to_dict(), separators=(",", ":")))
            if args.trace:
                s = row.stages
                print(
                    f"{row.cycle:3d}  {row.pc:02X}  {s['IF'][:16]:16s} {s['ID'][:16]:16s} "
                    f"{s['EX'][:16]:16s} {s['WB'][:16]:16s} {row.z}{row.c}{row.v} "
                    f"{row.stall:^5d} {' '.join(row.forward)}"
                )

        res = run_program(
            source, forwarding=not args.no_forwarding, max_cycles=args.max_cycles,
            retain_trace=False, on_cycle=emit if out or args.trace else None,
        )
        if out:
            out.write("]")
            for key, value in res.to_dict().items():
                if key != "trace":
                    out.write("," + json.dumps(key) + ":" + json.dumps(value))
            out.write("}\n")
        return res


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            for p in list_presets():
                print(f"{p.key:16s} | {p.title:18s} | {p.tagline}")
            return 0
        if args.command == "run":
            src, _title, _key = _source(args)
            res = _run_trace(args, src)
            print("registers: " + "  ".join(f"R{i}={v:02X}" for i, v in enumerate(res.regs)))
            nz = [(i, v) for i, v in enumerate(res.ram) if v]
            print("ram (nonzero): " + ("  ".join(f"[{i:02X}]={v:02X}" for i, v in nz) or "(empty)"))
            print(
                f"cycles={res.cycles} retired={res.retired} ipc={res.ipc:.3f} stalls={res.stalls} "
                f"flushes={res.flushes} forwards={res.forwards} halted={res.halted} stop={res.stop_reason}"
            )
            if args.json:
                print(f"Wrote JSON: {args.json}")
            return 0 if res.halted else 3
        if args.command == "render":
            src, title, key = _source(args)
            _check_destination(args, Path(args.output))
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
            _check_destination(args, out)
            img.save(out, format="PNG")
            print(f"Rendered PNG: {out} ({args.width}x{args.height}, cycle {c}/{res.cycles})")
            return 0
        if args.command == "sheet":
            print(f"Rendered proof sheet: {render_proof_sheet(args.output)}")
            return 0
        if args.command == "demo":
            out = render_demo_gif(args.output, preset=args.preset, fps=args.fps)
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
