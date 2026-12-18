"""Shared generated block replacement and UTF-8 output."""

from pathlib import Path

START = "<!-- generated:start -->"
END = "<!-- generated:end -->"
ROOT = Path(__file__).resolve().parents[1]


def replace_block(text: str, generated: str) -> str:
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == START]
    ends = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == END]
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        raise ValueError("expected one ordered pair of generated marker lines")
    return "".join(lines[:starts[0]]) + START + "\n" + generated.strip("\n") + "\n" + "".join(lines[ends[0]:])


def write_doc(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
