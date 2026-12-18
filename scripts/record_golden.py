"""Record what the real bd 1.3.1 prints for tests/golden_steps.STEPS into tests/golden/.

Run it with the real bd, never the bd-lite client: `uv run python scripts/record_golden.py --bd <path to bd.exe>`.
It builds a scratch repo in a temp folder, so it never touches a real repo.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

import golden_steps  # noqa: E402
from bd_lite.proc import NO_WINDOW  # noqa: E402


def run(cmd: list[str], cwd: Path, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, input=stdin.encode("utf-8"), capture_output=True, creationflags=NO_WINDOW, timeout=120)


def make_repo(folder: Path, bd: str) -> None:
    folder.mkdir(parents=True)
    for cmd in (["git", "init", "-q"], ["git", "config", "user.name", "Golden"],
                ["git", "config", "user.email", golden_steps.EMAIL],
                [bd, "init", "--non-interactive", "-p", golden_steps.PREFIX],
                [bd, "config", "set", "types.custom", "signal"]):
        result = run(cmd, folder)
        if result.returncode:
            raise SystemExit(f"{cmd} failed: {result.stderr.decode(errors='replace')}")
    with (folder / ".beads" / "config.yaml").open("a", encoding="utf-8") as config:
        config.write("events-journal: true\n")
    for name, text in golden_steps.FILES.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def record(bd: str, out_dir: Path) -> None:
    # bd leaves a helper process that holds the scratch repo for a while, so a failed cleanup is no error.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp) / "repo"
        make_repo(repo, bd)
        ids: dict[str, str] = {}
        for step in golden_steps.STEPS:
            result = run([bd, *golden_steps.fill(step.args, ids)], repo, step.stdin)
            (out_dir / f"{step.name}.out").write_bytes(result.stdout)
            (out_dir / f"{step.name}.err").write_bytes(result.stderr)
            (out_dir / f"{step.name}.exit").write_text(f"{result.returncode}\n", encoding="utf-8")
            if step.capture:
                ids[step.capture] = golden_steps.capture_id(result.stdout.decode("utf-8"))
            print(f"{step.name}: exit {result.returncode}")
        (out_dir / "ids.json").write_text(json.dumps(ids, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bd", default=shutil.which("bd"), help="path to the real bd 1.3.1")
    parser.add_argument("--out", default=str(ROOT / "tests" / "golden"))
    args = parser.parse_args()
    if not args.bd:
        raise SystemExit("no bd found, pass --bd")
    version = run([args.bd, "version"], ROOT).stdout.decode()
    if "1.3.1" not in version:
        raise SystemExit(f"expected bd 1.3.1, got {version!r} from {args.bd}")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    record(args.bd, out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
