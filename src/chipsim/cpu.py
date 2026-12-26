"""Cycle-accurate 4-stage pipelined 8-bit RISC CPU core with a mini assembler."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

STAGES = ("IF", "ID", "EX", "WB")

# mnemonic -> (opcode, operand form)
OPS: dict[str, tuple[int, str]] = {
    "NOP": (0x00, ""),
    "HLT": (0x01, ""),
    "LDI": (0x02, "ri"),
    "MOV": (0x03, "rr"),
    "ADD": (0x04, "rr"),
    "SUB": (0x05, "rr"),
    "AND": (0x06, "rr"),
    "OR": (0x07, "rr"),
    "XOR": (0x08, "rr"),
    "SHL": (0x09, "r"),
    "SHR": (0x0A, "r"),
    "CMP": (0x0B, "rr"),
    "LD": (0x0C, "rr"),
    "ST": (0x0D, "rr"),
    "JMP": (0x0E, "a"),
    "JZ": (0x0F, "a"),
    "JNZ": (0x10, "a"),
    "JC": (0x11, "a"),
    "JNC": (0x12, "a"),
    "OUT": (0x13, "r"),
}
NAMES = {code: name for name, (code, _) in OPS.items()}
ALU_OPS = {"ADD", "SUB", "AND", "OR", "XOR", "SHL", "SHR", "CMP", "MOV"}
BRANCHES = {"JMP", "JZ", "JNZ", "JC", "JNC"}


class AssemblyError(ValueError):
    """Raised when assembly source cannot be assembled."""


@dataclass(frozen=True)
class Instr:
    op: str
    rd: int = 0
    rs: int = 0
    imm: int = 0
    addr: int = 0

    @property
    def word(self) -> int:
        return (
            (OPS[self.op][0] << 11)
            | ((self.rd & 7) << 8)
            | ((self.rs & 7) << 5)
            | (self.imm & 0xFF if OPS[self.op][1] in ("ri", "a") else 0)
        )

    @property
    def writes(self) -> int | None:
        if self.op in ("NOP", "HLT", "ST", "CMP", "OUT") or self.op in BRANCHES:
            return None
        return self.rd

    @property
    def reads(self) -> tuple[int, ...]:
        op = self.op
        if op in ("MOV", "LD"):
            return (self.rs,)
        if op in ("ADD", "SUB", "AND", "OR", "XOR", "CMP", "ST"):
            return (self.rd, self.rs)
        if op in ("SHL", "SHR", "OUT"):
            return (self.rd,)
        if op in ("JZ", "JNZ", "JC", "JNC"):
            return ()
        return ()

    @property
    def uses_flags(self) -> bool:
        return self.op in ("JZ", "JNZ", "JC", "JNC")

    @property
    def sets_flags(self) -> bool:
        return self.op in ("ADD", "SUB", "AND", "OR", "XOR", "SHL", "SHR", "CMP")

    def text(self) -> str:
        form = OPS[self.op][1]
        if form == "":
            return self.op
        if form == "r":
            return f"{self.op} R{self.rd}"
        if form == "rr":
            if self.op == "LD":
                return f"LD R{self.rd}, [R{self.rs}]"
            if self.op == "ST":
                return f"ST R{self.rd}, [R{self.rs}]"
            return f"{self.op} R{self.rd}, R{self.rs}"
        if form == "ri":
            return f"LDI R{self.rd}, {self.imm}"
        return f"{self.op} {self.imm}"


def _reg(tok: str, lineno: int) -> int:
    t = tok.strip().upper().strip("[]")
    if len(t) == 2 and t[0] == "R" and t[1] in "01234567":
        return int(t[1])
    raise AssemblyError(f"line {lineno}: invalid register '{tok}'")


def _num(tok: str, labels: dict[str, int], lineno: int) -> int:
    t = tok.strip().strip("[]")
    if t in labels:
        if labels[t] >= 256:
            raise AssemblyError(f"line {lineno}: label '{t}' is outside the 8-bit address space")
        return labels[t]
    try:
        v = int(t, 0)
    except ValueError as exc:
        raise AssemblyError(f"line {lineno}: unknown value or label '{tok}'") from exc
    if not 0 <= v <= 255:
        raise AssemblyError(f"line {lineno}: immediate {v} out of 8-bit range")
    return v


def _lines(source: str) -> list[tuple[int, str | None, str]]:
    out = []
    for n, raw in enumerate(source.splitlines(), 1):
        line = raw.split(";", 1)[0].split("#", 1)[0].strip()
        if not line:
            continue
        label = None
        if ":" in line:
            label, line = line.split(":", 1)
            label = label.strip()
            line = line.strip()
        out.append((n, label, line))
    return out


def assemble(source: str) -> list[Instr]:
    """Two-pass assembler: labels -> instruction addresses."""
    parsed = _lines(source)
    labels: dict[str, int] = {}
    pc = 0
    for n, label, line in parsed:
        if label:
            if label in labels:
                raise AssemblyError(f"line {n}: duplicate label '{label}'")
            labels[label] = pc
        if line:
            if pc >= 256:
                raise AssemblyError(f"line {n}: program exceeds 256 ROM words")
            pc += 1
    prog: list[Instr] = []
    for n, _label, line in parsed:
        if not line:
            continue
        parts = line.replace(",", " ").split(None, 1)
        op = parts[0].upper()
        if op not in OPS:
            raise AssemblyError(f"line {n}: unknown mnemonic '{parts[0]}'")
        form = OPS[op][1]
        args = [a for a in parts[1].replace(",", " ").split()] if len(parts) > 1 else []
        rd = rs = imm = 0
        if form == "" and args:
            raise AssemblyError(f"line {n}: {op} takes no operands")
        if form == "r":
            if len(args) != 1:
                raise AssemblyError(f"line {n}: {op} expects one register")
            rd = _reg(args[0], n)
        elif form == "rr":
            if len(args) != 2:
                raise AssemblyError(f"line {n}: {op} expects two operands")
            rd, rs = _reg(args[0], n), _reg(args[1], n)
        elif form == "ri":
            if len(args) != 2:
                raise AssemblyError(f"line {n}: LDI expects register and immediate")
            rd, imm = _reg(args[0], n), _num(args[1], {}, n)
        elif form == "a":
            if len(args) != 1:
                raise AssemblyError(f"line {n}: {op} expects a target")
            imm = _num(args[0], labels, n)
        prog.append(Instr(op, rd, rs, imm, len(prog)))
    return prog


def disassemble(prog: list[Instr]) -> str:
    return "\n".join(i.text() for i in prog)


def decode(word: int, addr: int = 0) -> Instr:
    op = NAMES.get(word >> 11)
    if op is None:
        raise AssemblyError(f"invalid opcode in word 0x{word:04X}")
    form = OPS[op][1]
    return Instr(
        op,
        (word >> 8) & 7 if form in ("ri", "rr", "r") else 0,
        (word >> 5) & 7 if form == "rr" else 0,
        word & 0xFF if form in ("a", "ri") else 0,
        addr,
    )


# ---------------------------------------------------------------- ALU


@dataclass
class Flags:
    z: int = 0
    c: int = 0
    v: int = 0


def alu(op: str, a: int, b: int) -> tuple[int, Flags]:
    """8-bit ALU. Returns (result, flags)."""
    a &= 0xFF
    b &= 0xFF
    f = Flags()
    if op == "ADD":
        full = a + b
        r = full & 0xFF
        f.c = int(full > 0xFF)
        f.v = int(((a ^ r) & (b ^ r) & 0x80) != 0)
    elif op in ("SUB", "CMP"):
        full = a - b
        r = full & 0xFF
        f.c = int(full < 0)  # borrow
        f.v = int(((a ^ b) & (a ^ r) & 0x80) != 0)
    elif op == "AND":
        r = a & b
    elif op == "OR":
        r = a | b
    elif op == "XOR":
        r = a ^ b
    elif op == "SHL":
        f.c = (a >> 7) & 1
        r = (a << 1) & 0xFF
        f.v = int(((a ^ r) & 0x80) != 0)
    elif op == "SHR":
        f.c = a & 1
        r = a >> 1
    elif op == "MOV":
        r = b
    else:
        r = a
    f.z = int(r == 0)
    if op == "MOV":
        f = Flags()
    return r, f


# ---------------------------------------------------------------- pipeline


@dataclass
class Slot:
    ins: Instr
    a: int = 0
    b: int = 0
    result: int = 0
    flags: Flags = field(default_factory=Flags)
    fwd: list[str] = field(default_factory=list)


@dataclass
class CycleTrace:
    cycle: int
    pc: int
    stages: dict[str, str]
    stage_addr: dict[str, int]
    ir: int
    bus: int
    alu_out: int
    z: int
    c: int
    v: int
    stall: int
    flush: int
    forward: list[str]
    regs: list[int]
    tx: int
    retired: int
    active: list[str]
    wb_reg: int | None
    mem_addr: int | None
    mem_data: int | None = None

    def to_dict(self) -> dict:
        return {
            "cycle": self.cycle,
            "pc": self.pc,
            "stages": self.stages,
            "stage_addr": self.stage_addr,
            "active": self.active,
            "wb_reg": self.wb_reg,
            "mem_addr": self.mem_addr,
            "mem_data": self.mem_data,
            "ir": self.ir,
            "bus": self.bus,
            "alu_out": self.alu_out,
            "flags": {"Z": self.z, "C": self.c, "V": self.v},
            "stall": self.stall,
            "flush": self.flush,
            "forward": self.forward,
            "registers": self.regs,
            "tx": self.tx,
            "retired": self.retired,
        }


@dataclass
class RunResult:
    trace: list[CycleTrace]
    regs: list[int]
    ram: list[int]
    flags: Flags
    cycles: int
    retired: int
    stalls: int
    flushes: int
    forwards: int
    halted: bool
    program: list[Instr]
    tx_bits: list[int]
    _retired_halt: bool = False

    @property
    def stop_reason(self) -> str:
        if not self.halted:
            return "cycle_limit"
        if self._retired_halt or (self.trace and self.trace[-1].stages["WB"] == "HLT"):
            return "hlt"
        return "rom_end"

    @property
    def ipc(self) -> float:
        return self.retired / self.cycles if self.cycles else 0.0

    def to_dict(self) -> dict:
        return {
            "cycles": self.cycles,
            "retired": self.retired,
            "ipc": round(self.ipc, 4),
            "stalls": self.stalls,
            "flushes": self.flushes,
            "forwards": self.forwards,
            "halted": self.halted,
            "stop_reason": self.stop_reason,
            "registers": {f"R{i}": v for i, v in enumerate(self.regs)},
            "flags": {"Z": self.flags.z, "C": self.flags.c, "V": self.flags.v},
            "ram": self.ram,
            "program": [i.text() for i in self.program],
            "trace": [t.to_dict() for t in self.trace],
        }


class CPU:
    """4-stage pipeline IF -> ID -> EX -> WB with optional EX/MEM forwarding."""

    def __init__(self, program: list[Instr], ram: list[int] | None = None, forwarding: bool = True):
        if len(program) > 256:
            raise AssemblyError("program exceeds 256 ROM words")
        self.rom = [replace(ins, addr=i) for i, ins in enumerate(program)]
        self.pending_bubble = False
        self.ram = list(ram) if ram is not None else [0] * 256
        if len(self.ram) > 256 or any(not isinstance(b, int) or not 0 <= b <= 255 for b in self.ram):
            raise ValueError("RAM must contain at most 256 bytes in the range 0..255")
        self.ram += [0] * (256 - len(self.ram))
        self.forwarding = forwarding
        self.regs = [0] * 8
        self.flags = Flags()
        self.pc = 0
        self.if_id: Instr | None = None
        self.id_ex: Slot | None = None
        self.ex_wb: Slot | None = None
        self.halt_fetched = False
        self.tx = 1  # UART idle high
        self.cycle = 0
        self.retired = 0

    def _fetch(self) -> Instr | None:
        if self.halt_fetched or self.pc >= len(self.rom):
            return None
        ins = self.rom[self.pc]
        self.pc += 1
        if ins.op == "HLT":
            self.halt_fetched = True
        return ins

    def done(self) -> bool:
        drained = self.if_id is None and self.id_ex is None and self.ex_wb is None
        return drained and (self.halt_fetched or self.pc >= len(self.rom))

    def step(self) -> CycleTrace:
        self.cycle += 1
        pc_before = self.pc
        wb, ex, idd = self.ex_wb, self.id_ex, self.if_id
        active: list[str] = []
        fwd_notes: list[str] = []
        stall = flush = 0
        wb_reg: int | None = None
        mem_addr: int | None = None
        bus = 0
        alu_out = ex.result if ex else 0

        # ---- WB
        if wb is not None:
            ins = wb.ins
            active.append("WB")
            if ins.op == "LD":
                wb.result = self.ram[wb.result & 0xFF]
                mem_addr = wb.a
                active.append("RAM")
                bus = wb.result
            if ins.op == "ST":
                self.ram[wb.a & 0xFF] = wb.b
                mem_addr = wb.a
                active.append("RAM")
                bus = wb.b
            if ins.op == "OUT":
                self.tx = wb.a & 1
                active.append("TX")
            w = ins.writes
            if w is not None:
                self.regs[w] = wb.result & 0xFF
                wb_reg = w
                active.append("REGW")
                bus = wb.result
            self.retired += 1

        mem_data = bus if mem_addr is not None else None

        # ---- EX
        branch_taken = False
        target = 0
        new_wb: Slot | None = None
        if ex is not None:
            ins = ex.ins
            active += ["EX", "ALU"]
            a, b = ex.a, ex.b
            # forwarding: the WB-stage producer (previous instruction) bypasses into EX inputs
            if self.forwarding and wb is not None and wb.ins.writes is not None:
                pw = wb.ins.writes
                val = wb.result & 0xFF
                hit = False
                if pw in ins.reads:
                    if ins.op in ("MOV", "LD"):
                        if ins.rs == pw:
                            b, hit = val, True
                    else:
                        if ins.rd == pw:
                            a, hit = val, True
                        if (
                            ins.op in ("ADD", "SUB", "AND", "OR", "XOR", "CMP", "ST")
                            and ins.rs == pw
                        ):
                            b, hit = val, True
                if hit:
                    ex.fwd.append(f"FWD R{pw}={val:02X}")
            ex.a, ex.b = a, b
            op = ins.op
            if op in ALU_OPS:
                r, f = alu(op, a, b)
                ex.result = r
                if ins.sets_flags:
                    ex.flags = f
                    self.flags = f
            elif op == "LDI":
                ex.result = ins.imm
            elif op == "LD":
                ex.result = b  # address = Rs
                ex.a = b
            elif op == "ST":
                ex.a = b  # address = Rs
                ex.b = a  # data = Rd
                ex.result = a
            elif op == "OUT":
                ex.result = a
            elif op in BRANCHES:
                fl = self.flags
                take = {
                    "JMP": True,
                    "JZ": fl.z == 1,
                    "JNZ": fl.z == 0,
                    "JC": fl.c == 1,
                    "JNC": fl.c == 0,
                }[op]
                ex.result = ins.imm
                if take:
                    branch_taken = True
                    target = ins.imm
            else:
                ex.result = 0
            alu_out = ex.result
            bus = ex.result
            fwd_notes += ex.fwd
            new_wb = ex

        # ---- ID (reads registers; WB writes happen first half-cycle so WB value is visible)
        new_ex: Slot | None = None
        id_stall = False
        if idd is not None and not branch_taken:
            active += ["ID", "DEC"]
            # WB is already visible to ID. Branches consult flags during EX, one
            # cycle after the preceding EX updated them. Only an EX writer can
            # still block decode, and the load data misses the bypass deadline.
            if ex is not None and ex.ins.writes in idd.reads:
                id_stall = not self.forwarding or ex.ins.op == "LD"
            if id_stall:
                stall = 1
                active.append("STALL")
            else:
                a = self.regs[idd.rd]
                b = self.regs[idd.rs]
                new_ex = Slot(idd, a, b)
                active.append("REGF")

        # ---- IF
        new_if: Instr | None = idd
        fetched: Instr | None = None
        if branch_taken:
            if not self.halt_fetched and pc_before < len(self.rom):
                fetched = self.rom[pc_before]
                active += ["IF", "PC", "ROM"]
            flush = int(idd is not None) + int(fetched is not None)
            self.pc = target
            self.halt_fetched = False  # a speculatively fetched HLT is squashed
            new_if = None
            active.append("FLUSH")
        elif id_stall:
            new_if = idd
        else:
            fetched = self._fetch()
            new_if = fetched
            if fetched is not None:
                active += ["IF", "PC", "ROM"]

        self.ex_wb = new_wb
        self.id_ex = new_ex
        bubble = self.pending_bubble
        self.pending_bubble = id_stall
        self.if_id = new_if

        stages = {
            "IF": fetched.text() if fetched is not None else ("(stall)" if id_stall else "—"),
            "ID": idd.text() if idd is not None else "—",
            "EX": ex.ins.text() if ex is not None else ("BUBBLE" if bubble else "—"),
            "WB": wb.ins.text() if wb is not None else "—",
        }
        addresses = {stage: ins.addr for stage, ins in zip(
            STAGES, (fetched, idd, ex.ins if ex else None, wb.ins if wb else None), strict=True
        ) if ins is not None}
        if branch_taken and fetched is not None:
            stages["IF"] += " ✗"
        if branch_taken and idd is not None:
            stages["ID"] = idd.text() + " ✗"
        cur = ex.ins if ex is not None else (idd if idd is not None else fetched)
        return CycleTrace(
            cycle=self.cycle,
            pc=pc_before,
            stages=stages,
            stage_addr=addresses,
            ir=cur.word if cur is not None else 0,
            bus=bus & 0xFF,
            alu_out=alu_out & 0xFF,
            z=self.flags.z,
            c=self.flags.c,
            v=self.flags.v,
            stall=stall,
            flush=flush,
            forward=fwd_notes,
            regs=list(self.regs),
            tx=self.tx,
            retired=self.retired,
            active=sorted(set(active)),
            wb_reg=wb_reg,
            mem_addr=mem_addr,
            mem_data=mem_data,
        )


def run_program(
    source: str | list[Instr],
    *,
    forwarding: bool = True,
    ram: list[int] | None = None,
    max_cycles: int = 5000,
    retain_trace: bool = True,
    on_cycle: Callable[[CycleTrace], None] | None = None,
) -> RunResult:
    """Run the pipeline, optionally consuming rows without storing the waveform.

    With retain_trace=False the result still carries final state and counters.
    Its trace and tx_bits lists are empty. on_cycle receives each completed row.
    """
    prog = assemble(source) if isinstance(source, str) else list(source)
    if not prog:
        raise AssemblyError("expected at least one instruction")
    if type(max_cycles) is not int or max_cycles <= 0:
        raise ValueError("max_cycles must be a positive integer")
    cpu = CPU(prog, ram=ram, forwarding=forwarding)
    trace: list[CycleTrace] = []
    stalls = flushes = forwards = 0
    while not cpu.done() and cpu.cycle < max_cycles:
        t = cpu.step()
        if retain_trace:
            trace.append(t)
        stalls += t.stall
        flushes += int(t.flush > 0)
        forwards += len(t.forward)
        if on_cycle is not None:
            on_cycle(t)
    return RunResult(
        trace=trace,
        regs=list(cpu.regs),
        ram=list(cpu.ram),
        flags=cpu.flags,
        cycles=cpu.cycle,
        retired=cpu.retired,
        stalls=stalls,
        flushes=flushes,
        forwards=forwards,
        halted=cpu.done(),
        program=cpu.rom,
        tx_bits=[t.tx for t in trace],
        _retired_halt=cpu.done() and cpu.halt_fetched,
    )
