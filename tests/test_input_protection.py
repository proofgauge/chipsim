"""The addition example stays intact even when an output has an uncreated parent."""

import json

import pytest
from PIL import Image

from chipsim import cli

_ADDITION = b"LDI R0, 7\nADD R0, R0\nHLT\n"


def _args(command, source, output):
    args = [command, "--asm", str(source)]
    if command == "run":
        return [*args, "--json", str(output)]
    return [*args, "--cycle", "4", "--width", "320", "--height", "180", "-o", str(output)]


@pytest.mark.parametrize("command", ["run", "render"])
@pytest.mark.parametrize("kind", ["direct", "hard", "link", "linked-folder", "source-link"])
def test_reject_source_alias_before_creating_output_directory(tmp_path, command, kind, capsys):
    folder = tmp_path / "data"
    folder.mkdir()
    original = folder / "sum.asm"
    original.write_bytes(_ADDITION)
    source = original
    alias = folder / "alias"
    if kind == "hard":
        alias.hardlink_to(original)
    elif kind == "link":
        alias.symlink_to(original.name)
    elif kind == "source-link":
        alias.symlink_to(original)
        source = alias
        alias = original
    elif kind == "linked-folder":
        linked = tmp_path / "linked"
        linked.symlink_to(folder, target_is_directory=True)
        alias = linked / original.name
    else:
        alias = original

    missing = alias.parent / "new"
    indirect = missing / ".." / alias.name
    for destination in (alias, indirect):
        code = cli.main(_args(command, source, destination))
        assert code == 2
        assert "assembly source" in capsys.readouterr().out
        assert not missing.exists()
        assert alias.samefile(original) and source.samefile(original)
        assert original.read_bytes() == _ADDITION


@pytest.mark.parametrize("command", ["run", "render"])
def test_allow_distinct_nested_output_for_addition(tmp_path, command):
    source = tmp_path / "sum.asm"
    source.write_bytes(_ADDITION)
    output = tmp_path / "new" / ("wave.json" if command == "run" else "cycle.png")
    assert cli.main(_args(command, source, output)) == 0
    assert source.read_bytes() == _ADDITION
    if command == "run":
        result = json.loads(output.read_text(encoding="utf-8"))
        assert result["registers"]["R0"] == 14
        assert len(result["trace"]) == 6
    else:
        with Image.open(output) as image:
            assert image.size == (320, 180)
            image.verify()
