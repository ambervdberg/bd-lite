"""Run the real bd with a time limit, and kill all it started when the limit hits."""

import os
import signal
import subprocess
import sys
from pathlib import Path

from ..client.passthrough import READONLY_OFF
from ..proc import NO_WINDOW
from . import process_job

# An import of a few hundred beads takes seconds, and a push talks to GitHub.
BD_TIMEOUT = 300
KILL_WAIT = 10
# Task Scheduler runs of a push peaked at 384 live processes and 1.5 GB, and a runaway once took 14 GB.
SYNC_JOB_LIMITS = process_job.JobLimits(1024, 4 * 1024 ** 3)
SYNC_CALLS = (["dolt", "pull"], ["dolt", "push"])


def run_bd(real_bd: str, args: list[str], cwd: Path, input_text: str | None = None,
           timeout: float = BD_TIMEOUT) -> subprocess.CompletedProcess:
    """Run `real_bd args` in `cwd` and answer its exit code and output as text.

    Raises TimeoutExpired after killing the whole tree, since bd's embedded Dolt keeps its lock while any child lives.
    """
    # Tracker mode sets `readonly: true` in native bd's user config. The switch still has to write and push.
    args = [READONLY_OFF, *args]

    if sys.platform == "win32" and args[1:3] in SYNC_CALLS:
        # taskkill /T misses the git helpers of a pull or push whose parent already died, a Job Object does not.
        done = process_job.run_in_job([real_bd, *args], timeout, SYNC_JOB_LIMITS, cwd=str(cwd),
                                      stdin=subprocess.DEVNULL)
        return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode("utf-8", "replace"),
                                           done.stderr.decode("utf-8", "replace"))

    extra = {"creationflags": NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
    stdin = subprocess.PIPE if input_text is not None else subprocess.DEVNULL
    child = subprocess.Popen([real_bd, *args], cwd=str(cwd), stdin=stdin, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, **extra)
    data = input_text.encode("utf-8") if input_text is not None else None

    try:
        out, err = child.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(child)
        raise

    return subprocess.CompletedProcess(child.args, child.returncode, out.decode("utf-8", "replace"),
                                       err.decode("utf-8", "replace"))


def kill_tree(child: subprocess.Popen) -> None:
    """Kill the child and all under it, then read what is left in its pipes for a short while."""
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True, check=False,
                           timeout=KILL_WAIT, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            pass

    else:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    child.kill()

    try:
        child.communicate(timeout=KILL_WAIT)
    except subprocess.TimeoutExpired:
        pass
