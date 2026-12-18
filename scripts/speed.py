"""Print a portable benchmark with uv run --locked python scripts/speed.py."""

import argparse
import json
import os
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

from speed_data import BEADS, synthetic_export  # noqa: E402

from bd_lite import VERSION  # noqa: E402
from bd_lite.client import settings  # noqa: E402
from bd_lite.client.passthrough import READONLY_OFF  # noqa: E402
from bd_lite.proc import NO_WINDOW  # noqa: E402

COMMANDS = ("list", "ready")
LIMIT = 100_000


def clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if not key.upper().startswith(("BEADS_", "BD_"))}


def run(cmd: list[str], cwd: Path, env: dict[str, str]) -> str:
    try:
        result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=120, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as error:
        stderr = (error.stderr or b"").decode("utf-8", "replace")
        raise RuntimeError(f"{cmd!r} timed out: {stderr}") from error
    except OSError as error:
        raise RuntimeError(f"{cmd!r} failed: {error}") from error
    if result.returncode:
        raise RuntimeError(f"{cmd!r} failed ({result.returncode}): {result.stderr.decode('utf-8', 'replace')}")
    return result.stdout.decode("utf-8", "replace")


def native_version(bd: list[str], cwd: Path, env: dict[str, str]) -> str:
    version = run([*bd, "version"], cwd, env).strip()
    if "bd-lite" in version.lower():
        raise RuntimeError("native bd reports bd-lite, pass --bd with the native beads executable")
    if not version:
        raise RuntimeError("native bd returned an empty version")
    return version.removeprefix("bd version ").split()[0]


def git_repo(repo: Path, env: dict[str, str]) -> None:
    repo.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "Speed"], ["config", "user.email", "speed@example.com"]):
        run(["git", *args], repo, env)


def stop_dolt(bd: list[str], repo: Path, env: dict[str, str]) -> None:
    try:
        run([*bd, "dolt", "stop"], repo, env)
    except RuntimeError:
        pass


def sample(bd: list[str], command: str, repo: Path, env: dict[str, str]) -> tuple[float, int]:
    start = time.perf_counter()
    output = run([*bd, command, "--json", "--limit", str(LIMIT)], repo, env)
    elapsed = (time.perf_counter() - start) * 1000
    issues = json.loads(output)
    if not isinstance(issues, list):
        raise RuntimeError(f"bd {command} --json did not return an issue list")
    return elapsed, len(issues)


def row(tool: str, command: str, state: str, samples: list[tuple[float, int]]) -> str:
    times = [elapsed for elapsed, _ in samples]
    return (f"| {tool} | {command} | {state} | {statistics.median(times):.2f} | "
            f"{min(times):.2f} | {max(times):.2f} |")


def rows_returned(counts: dict[str, dict[str, set[int]]]) -> list[str]:
    if len(counts) == 2 and counts["beads"] == counts["bd-lite"]:
        labelled = {"Both tools returned the same rows in this run:": counts["beads"]}
    else:
        labelled = {f"{tool} returned": values for tool, values in counts.items()}
    lines = []
    for label, values in labelled.items():
        listed = ", ".join(map(str, sorted(values["list"])))
        ready = ", ".join(map(str, sorted(values["ready"])))
        lines.append(f"{label} {listed} issues for `list` and {ready} for `ready`.")
    return lines


def measure_beads(bd: list[str], home: Path, export: Path, cold: int, warm: int) -> tuple[list[str], dict[str, set[int]]]:
    # bd-lite tracker mode puts `readonly: true` in native bd's user config, and beads then opens its embedded
    # Dolt store read-only, so `bd import` fails with "store is read-only". `bd init` does not open it that way.
    bd = [*bd, READONLY_OFF]
    env = clean_env()
    repo = home / "beads"
    git_repo(repo, env)
    rows = []
    counts = {command: set() for command in COMMANDS}
    try:
        run([*bd, "init", "--non-interactive", "-p", "gx"], repo, env)
        run([*bd, "import", str(export)], repo, env)
        stop_dolt(bd, repo, env)
        for command in COMMANDS:
            print(f"beads: {command}", file=sys.stderr)
            samples = []
            for index in range(cold):
                copy = home / f"beads-{command}-{index}"
                shutil.copytree(repo, copy)
                try:
                    samples.append(sample(bd, command, copy, env))
                finally:
                    stop_dolt(bd, copy, env)
            rows.append(row("beads", command, "cold", samples))
            counts[command].update(count for _, count in samples)
            warm_repo = home / f"beads-{command}-warm"
            shutil.copytree(repo, warm_repo)
            try:
                sample(bd, command, warm_repo, env)
                samples = [sample(bd, command, warm_repo, env) for _ in range(warm)]
                rows.append(row("beads", command, "warm", samples))
                counts[command].update(count for _, count in samples)
            finally:
                stop_dolt(bd, warm_repo, env)
    finally:
        stop_dolt(bd, repo, env)
    return rows, counts


def free_port() -> int:
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port != 8790:
            return port


@contextmanager
def server(repo: Path, env: dict[str, str], port: int):
    log_path = Path(env["BD_LITE_HOME"]) / "server-output.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen([sys.executable, "-m", "bd_lite.server.serve", "serve", "--port", str(port)],
                                   cwd=repo, env=env, stdout=log, stderr=log, creationflags=NO_WINDOW)
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            deadline = time.monotonic() + 20
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=0.5) as response:
                        if response.status == 200:
                            break
                except (OSError, urllib.error.URLError):
                    pass
                time.sleep(0.05)
            else:
                raise RuntimeError(f"temporary bd-lite server did not become healthy: {log_path.read_text(encoding='utf-8', errors='replace')}")
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def measure_lite(home: Path, export: Path, cold: int, warm: int) -> tuple[list[str], dict[str, set[int]]]:
    env = clean_env()
    config = home / "client"
    storage = home / "server"
    config.mkdir()
    storage.mkdir()
    env.update(BD_LITE_HOME=str(storage), BD_LITE_CONFIG_HOME=str(config))
    port = free_port()
    (config / "config.json").write_text(json.dumps({"server_url": f"http://127.0.0.1:{port}", "real_bd": ""}), encoding="utf-8")
    (config / "mode").write_text("tracker\n", encoding="utf-8")
    repo = home / "lite"
    git_repo(repo, env)
    bd = [str(Path(sys.executable).parent / ("bd.exe" if os.name == "nt" else "bd"))]
    admin = [sys.executable, "-m", "bd_lite.admin.cli"]
    with server(repo, env, port):
        run([*admin, "add-repo", repo.name, "gx"], repo, env)
        run([*admin, "writable", "on"], repo, env)
        run([*bd, "import", str(export)], repo, env)
    rows = []
    counts = {command: set() for command in COMMANDS}
    for command in COMMANDS:
        print(f"bd-lite: {command}", file=sys.stderr)
        samples = []
        for _ in range(cold):
            (config / "modes.json").unlink(missing_ok=True)
            with server(repo, env, port):
                samples.append(sample(bd, command, repo, env))
        rows.append(row("bd-lite", command, "cold", samples))
        counts[command].update(count for _, count in samples)
        with server(repo, env, port):
            sample(bd, command, repo, env)
            samples = [sample(bd, command, repo, env) for _ in range(warm)]
        rows.append(row("bd-lite", command, "warm", samples))
        counts[command].update(count for _, count in samples)
    return rows, counts


def machine_details() -> list[str]:
    os_name = platform.system()
    return [f"Date: {datetime.now(timezone.utc).date()} UTC", f"OS: {'macOS' if os_name == 'Darwin' else os_name}",
            f"Python: {platform.python_version()}", f"bd-lite: {VERSION}"]


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bd", help="path to native beads bd")
    parser.add_argument("--cold", type=positive, default=5)
    parser.add_argument("--warm", type=positive, default=20)
    parser.add_argument("--beads", type=positive, default=BEADS)
    args = parser.parse_args(argv)
    native = args.bd or settings.load_config().real_bd
    bd = [str(Path(native).absolute())] if native and (args.bd or Path(native).is_file()) else None
    try:
        version = native_version(bd, ROOT, clean_env()) if bd else "not measured (no native bd configured)"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            home = Path(tmp)
            export = home / "issues.jsonl"
            export.write_text("\n".join(synthetic_export(args.beads)) + "\n", encoding="utf-8")
            rows = []
            counts = {}
            beads_error = None
            if bd:
                try:
                    rows, counts["beads"] = measure_beads(bd, home, export, args.cold, args.warm)
                except (RuntimeError, OSError, ValueError) as error:
                    beads_error = " ".join(str(error).split())
            lite_rows, counts["bd-lite"] = measure_lite(home, export, args.cold, args.warm)
            rows.extend(lite_rows)
        details = [*machine_details(), f"beads: {version}", f"Issues imported: {args.beads}",
                   f"Samples: {args.cold} cold, {args.warm} warm per command"]
        if beads_error is not None:
            details.append(f"Beads failed: {beads_error}")
        print("\n".join(f"- {detail}" for detail in details))
        print("\nCold: first call with no earlier process or client cache for that repo. Each beads sample uses a fresh copy "
              "of the imported repo. Each bd-lite sample restarts the server and deletes modes.json. The OS disk cache is not flushed.")
        print("\nWarm: one untimed warmup call, then repeated client processes. Times include client process start, exclude setup and server restarts, and use milliseconds. "
              f"Both tools ran both commands with --limit {LIMIT}.")
        print()
        print("\n".join(rows_returned(counts)))
        print("\n| Tool | Command | State | Median ms | Min ms | Max ms |")
        print("| --- | --- | --- | ---: | ---: | ---: |")
        print("\n".join(rows))
        return 1 if beads_error is not None else 0
    except (RuntimeError, OSError, ValueError) as error:
        print(f"speed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
