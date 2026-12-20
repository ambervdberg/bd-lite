"""The stop, uv upgrade, setup and version steps of a normal install upgrade.

Standard library only: on Windows `bd-lite upgrade` copies this file out of the uv tool folder and runs it with the
base Python after it exits, since uv cannot replace files that a running bd-lite still holds.
"""

import argparse
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOCKED_SUFFIXES = (".exe", ".dll", ".pyd")


def _run(args) -> subprocess.CompletedProcess:
    return subprocess.run(args, creationflags=NO_WINDOW, capture_output=True, text=True)


def files_in_use(paths, opener=open) -> list[str]:
    """Paths that Windows refuses to open for writing, which means a running program holds them."""
    held = []
    for path in paths:
        try:
            with opener(path, "r+b"):
                pass
        except FileNotFoundError:
            pass
        except OSError:
            held.append(str(path))
    return held


def locked_files(tool_folder: Path, entries: dict) -> list[Path]:
    """The executables and loaded libraries of the install, the files Windows locks while they run."""
    found = [path for path in tool_folder.rglob("*") if path.suffix.lower() in LOCKED_SUFFIXES]
    return found + [Path(path) for path in entries.values()]


def wait_free(paths, *, sleep=time.sleep, seconds=60, opener=open) -> list[str]:
    """Wait until no file in paths is in use and return the ones still held after the time is up."""
    held = files_in_use(paths, opener)
    for _ in range(seconds):
        if not held:
            break
        sleep(1)
        held = files_in_use(paths, opener)
    return held


def run_steps(plan: dict, *, run=_run, wait=None, out=print) -> int:
    """Stop, upgrade, set up and check, and name the failed step with its repair command."""
    admin, bd = plan["entries"]["bd-lite"], plan["entries"]["bd"]
    reinstall = f"uv tool install --reinstall {shlex.quote(plan['requirement'])}"

    def step(name, args, repair) -> subprocess.CompletedProcess | None:
        out(f"{name}: {shlex.join(args)}")
        try:
            done = run(args)
        except OSError as error:
            done = subprocess.CompletedProcess(args, 1, "", str(error))
        if done.returncode == 0:
            return done
        detail = (done.stderr or "").strip() or (done.stdout or "").strip() or f"exit code {done.returncode}"
        out(f"Step {name} failed: {detail}\nRepair: {repair}")
        return None

    def failed() -> int:
        step("start", [admin, "start"], "bd-lite start")
        return 1

    if not step("stop", [admin, "stop"], "nothing changed. Run bd-lite start if the tracker is down, "
                                         "then bd-lite upgrade again"):
        return 1
    if wait is not None:
        out("wait: until no bd-lite program holds the install")
        held = wait()
        if held:
            out("Step wait failed: these files are still in use:\n  " + "\n  ".join(held)
                + "\nRepair: close the programs that run bd or bd-lite, then run uv tool upgrade bd-lite "
                  "and bd-lite setup --yes")
            return failed()
    if not step("upgrade", ["uv", "tool", "upgrade", "bd-lite"], f"{reinstall}, then bd-lite setup --yes"):
        return failed()
    if not step("setup", [admin, "setup", "--yes"], "bd-lite setup --yes"):
        return failed()
    version = step("version", [bd, "version"], f"{reinstall}, then bd-lite setup --yes")
    if version is None:
        return failed()
    if plan["version"] and plan["version"] not in version.stdout:
        out(f"Step version failed: expected {plan['version']}, got {version.stdout.strip()!r}\n"
            f"Repair: {reinstall}, then bd-lite setup --yes")
        return failed()
    out(f"Upgraded bd-lite {plan['old']} to {plan['version'] or version.stdout.strip()}")
    return 0


def main(argv=None, pause=input) -> int:
    """Run the steps from a plan file, used by the Windows handoff after bd-lite upgrade has exited."""
    parser = argparse.ArgumentParser(description="Finish a bd-lite upgrade outside the uv tool folder.")
    parser.add_argument("plan", help="JSON file written by bd-lite upgrade")
    args = parser.parse_args(argv)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    log_path = Path(plan.get("log") or Path(args.plan).with_name("upgrade.log"))
    log = log_path.open("a", encoding="utf-8")

    def out(text):
        print(text, flush=True)
        log.write(text + "\n")
        log.flush()

    files = locked_files(Path(plan["tool_folder"]), plan["entries"])
    code = run_steps(plan, run=_run, wait=lambda: wait_free(files), out=out)
    out(f"Log: {log.name}")
    log.close()
    pause("Press Enter to close this window.")
    return code


if __name__ == "__main__":
    sys.exit(main())
