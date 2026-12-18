"""Runs the board page's script in jsdom from a test, so a test can check what the page does and not only its source.

`run_page(PAGE, test_js, routes, data)` loads the page HTML in jsdom (`page_scripts/run_page.mjs`), runs its inline
scripts with a fake clock and a fake fetch that answers from `routes`, then runs `test_js` as the body of an async
function and returns what it returned, parsed from JSON. See that file for the names `test_js` can use.

jsdom is a test dependency only, in `page_scripts/package.json`. The first test of a `PageScriptCase` installs it with
`npm ci` when `node_modules` is missing or out of date with `package-lock.json`.
`page_scripts/.npmrc` blocks install scripts and releases younger than 7 days. Without node or npm, or when the
install fails, the tests of a `PageScriptCase` skip.
"""

import functools
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent / "page_scripts"
HARNESS = ROOT / "run_page.mjs"


def _run(args: list[str], timeout: int, stdin=None, env=None) -> tuple[int, str, str]:
    """Runs a command with its output in temp files, so a timeout never waits on a pipe an orphaned child holds."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        child = subprocess.Popen(args, stdin=stdin, stdout=out, stderr=err, env=env)
        try:
            code = child.wait(timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                # node and npm are Volta shims on Windows, and killing the shim alone leaves the real process running.
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)], capture_output=True)
            child.kill()
            child.wait()
            code = -1
        out.seek(0)
        err.seek(0)
        return (code, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace"))


def _jsdom_matches_lock() -> bool:
    """Whether node_modules holds what package-lock.json asks for. npm writes the installed tree to
    node_modules/.package-lock.json, which lists the same packages minus the root one."""
    try:
        wanted = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        installed = json.loads((ROOT / "node_modules" / ".package-lock.json").read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError):
        return False

    wanted.pop("", None)
    return wanted == installed


@functools.cache
def _install_jsdom_or_reason() -> str:
    """Runs npm ci when jsdom is missing or out of date. Returns '' when page scripts can run here, else why not."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        return "needs node and npm"
    if _jsdom_matches_lock():
        return ""
    code, _, err = _run([npm, "ci", "--prefix", str(ROOT), "--no-audit", "--no-fund"], 300)
    return "" if code == 0 else "npm ci for jsdom failed: " + err.strip()[-300:]


class PageScriptCase(unittest.TestCase):
    """A test class whose tests run page scripts. It skips when they cannot run here."""

    @classmethod
    def setUpClass(cls):
        reason = _install_jsdom_or_reason()
        if reason:
            raise unittest.SkipTest(reason)


def run_page(page: str, test_js: str, routes: dict | None = None, data=None, url: str | None = None):
    """Loads `page` in jsdom, runs `test_js` against it and returns its result. A route maps a path to
    `{"status": 200, "body": {...}}`, to `{"status": 502, "raw": ""}` for a body that is not JSON, or to None for a request that never answers.
    `url` is the page URL, `http://127.0.0.1:8790/board` when left out."""
    payload = json.dumps({"page": page, "routes": routes or {}, "data": data, "test": test_js, "url": url})
    # TZ is fixed so a page that shows local times uses the same timezone on every machine.
    with tempfile.TemporaryFile() as stdin:
        stdin.write(payload.encode("utf-8"))
        stdin.seek(0)
        code, out, err = _run([shutil.which("node"), str(HARNESS)], 60, stdin=stdin, env={**os.environ, "TZ": "UTC"})
    if code != 0:
        raise AssertionError("page script failed:\n" + err)

    return json.loads(out)
