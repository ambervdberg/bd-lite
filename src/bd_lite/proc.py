"""Process flags shared by every subprocess call."""

import os
import subprocess

# A pythonw job has no console, so each console child would pop a window without this.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def env_for_windows_powershell() -> dict:
    """The environment without a PowerShell 7 module path, which would keep Windows PowerShell from loading its own modules."""
    return {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}


def failure_text(args, done) -> str:
    """Keep the command's own explanation when it provides one."""
    return ((done.stderr or "").strip() or (done.stdout or "").strip()
            or f"{args[0]} exited with code {done.returncode}")
