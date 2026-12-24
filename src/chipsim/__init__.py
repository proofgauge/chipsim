"""chipsim: gate-level/RTL pipelined 8-bit RISC CPU simulator with die & logic-analyzer rendering."""

from .cpu import CPU, AssemblyError, Instr, assemble, decode, disassemble, run_program
from .presets import PRESETS, Preset, get_preset, list_presets

__version__ = "1.0.0"
__all__ = [
    "CPU",
    "PRESETS",
    "AssemblyError",
    "Instr",
    "Preset",
    "assemble",
    "decode",
    "disassemble",
    "get_preset",
    "list_presets",
    "run_program",
]
