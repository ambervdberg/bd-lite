"""Build the wiki from the tip of main on the public repo and serve it under /site/ on 127.0.0.1."""

import argparse
import io
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

WIKI = Path(__file__).resolve().parent.parent / "wiki"
REPO = WIKI.parent
DIST = WIKI / "dist"
NEXT = WIKI / "dist.new"
# On the same filesystem as NEXT, since Astro renames files from the export into the output and /tmp can be another device.
EXPORT = WIKI / ".export-tmp"
PUBLIC_URL = "https://github.com/ambervdberg/bd-lite.git"
PUBLIC_REF = "refs/public/main"
PREFIX = "/site/"
NEEDS_NODE = "The wiki needs Node and npm to build"
FAILED = "The wiki build failed, see wiki/dist.log"
TYPES = {
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
}
# The script follows the theme of the framing page, so a dark system does not show a dark box in a light page.
STATUS_PAGE = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta http-equiv="refresh" content="5">
<title>Wiki</title>
<script>try{{const t=window.parent.document.documentElement.dataset.theme;if(t)document.documentElement.style.colorScheme=t}}catch(e){{}}</script>
<style>body{{font:1rem/1.5 system-ui,sans-serif;margin:0;padding:3rem 1.5rem;text-align:center}}</style>
<p>{text}</p>
"""


def lock_matches(folder: Path) -> bool:
    """Whether node_modules holds what package-lock.json asks for. Optional packages for other platforms may be absent."""
    try:
        wanted = json.loads((folder / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        installed = json.loads((folder / "node_modules" / ".package-lock.json").read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError):
        return False
    wanted.pop("", None)
    return all(wanted.get(name) == package for name, package in installed.items()) and all(
        name in installed or package.get("optional") for name, package in wanted.items()
    )


def latest_tag(run=subprocess.run) -> str | None:
    """Use local tags when fetching is unavailable so an existing release can still build."""
    kwargs = {
        "cwd": REPO,
        "timeout": 30,
        "stdin": subprocess.DEVNULL,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }
    try:
        fetched = run(["git", "fetch", "origin", "--tags", "--quiet"], **kwargs).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        fetched = False
    if not fetched:
        print("tag fetch failed, using local tags", flush=True)
    try:
        result = run(["git", "tag", "--list", "v*", "--sort=-v:refname"], **kwargs, capture_output=True, text=True)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    return next((tag for tag in result.stdout.splitlines() if re.fullmatch(r"v\d+\.\d+\.\d+", tag)), None)


def git_kwargs() -> dict:
    return {
        "cwd": REPO,
        "timeout": 30,
        "stdin": subprocess.DEVNULL,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }


def public_main(run=subprocess.run) -> tuple[str, str] | None:
    """Fetch public main into its own ref and return its commit and release version. None when the fetch or a read fails."""
    try:
        fetched = run(["git", "fetch", "--quiet", PUBLIC_URL, f"+main:{PUBLIC_REF}"], **git_kwargs())
        if fetched.returncode:
            raise OSError("fetch failed")
        commit = run(["git", "rev-parse", PUBLIC_REF], **git_kwargs(), capture_output=True, text=True)
        project = run(["git", "show", f"{PUBLIC_REF}:pyproject.toml"], **git_kwargs(), capture_output=True, text=True)
    except (OSError, subprocess.TimeoutExpired):
        print("public main fetch failed", flush=True)
        return None
    version = re.search(r'^version = "([^"]+)"', project.stdout, re.M)
    if commit.returncode or project.returncode or not version:
        print("public main fetch failed", flush=True)
        return None
    return commit.stdout.strip(), version.group(1)


def export_release(tag: str, dest: Path, run=subprocess.run) -> Path:
    """Export only the release wiki and reuse installed packages only when their lock matches."""
    result = run(
        ["git", "archive", "--format=tar", tag, "wiki"],
        cwd=REPO,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise OSError(f"git archive failed for {tag}")
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        archive.extractall(dest, filter="data")
    wiki = dest / "wiki"
    if (WIKI / "node_modules").exists():
        modules = wiki / "node_modules"
        modules.symlink_to(WIKI / "node_modules", target_is_directory=True)
        if not lock_matches(wiki):
            modules.unlink()
    return wiki


def build_site(
    wiki: Path, base: str, out: Path, run=subprocess.run, *, site: str | None = None, release: str | None = None,
) -> tuple[bool, str]:
    """Build the wiki into out, installing packages first when they are out of date. The output goes to dist.log."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        return False, NEEDS_NODE
    commands = [] if lock_matches(wiki) else [[npm, "ci", "--no-audit", "--no-fund"]]
    commands.append([npm, "run", "build", "--", "--outDir", str(out)])
    env = {**os.environ, "WIKI_BASE": base, "ASTRO_TELEMETRY_DISABLED": "1"}
    if site is not None:
        env["WIKI_SITE"] = site
    if release is not None:
        env["WIKI_RELEASE"] = release
    try:
        with out.with_name("dist.log").open("w", encoding="utf-8") as log:
            for command in commands:
                result = run(
                    command,
                    cwd=wiki,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=600,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if result.returncode:
                    return False, FAILED
    except (OSError, subprocess.TimeoutExpired):
        return False, FAILED
    return True, ""


class BuildState:
    """The build status, "building", "ready" or "failed". The lock also guards the swap of the built folder."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status = "building"
        self.reason = ""

    def set(self, status: str, reason: str = "") -> None:
        with self.lock:
            self.status, self.reason = status, reason


def rebuild(
    state: BuildState, base: str, tag: str, build=build_site, export=export_release, release: str | None = None,
) -> bool:
    """Build into NEXT and swap it over DIST. A failed build leaves DIST as it was."""
    state.set("building")
    EXPORT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=EXPORT, ignore_cleanup_errors=True) as tmp:
        try:
            wiki = export(tag, Path(tmp))
        except (OSError, tarfile.TarError, subprocess.SubprocessError) as error:
            ok, reason = False, FAILED
            print(error, flush=True)
        else:
            ok, reason = build(wiki, base, NEXT, release=release or tag.removeprefix("v"))
    if ok:
        try:
            with state.lock:
                shutil.rmtree(DIST, ignore_errors=True)
                NEXT.rename(DIST)
        except OSError:
            ok, reason = False, FAILED
    state.set("ready" if ok else "failed", reason)
    print(reason or "wiki built", flush=True)
    return ok


def check_for_release(
    state: BuildState, base: str, built: str | None, source=public_main, fallback_tag=latest_tag, rebuild_site=rebuild,
) -> str | None:
    """Return the built commit. A failed build is retried on the next check, a failed fetch keeps the last site."""
    found = source()
    if found is None:
        # Only the first build falls back to a tag, so a fetch outage never replaces public content with an older release.
        tag = fallback_tag() if built is None and state.status != "ready" else None
        if tag is None:
            if built is None and state.status != "ready":
                state.set("failed", "No public main or release tag found")
            return built
        print(f"wiki release {tag}", flush=True)
        return tag if rebuild_site(state, base, tag) else built
    ref, release = found
    if ref == built:
        return built
    print(f"wiki public main {ref[:12]}", flush=True)
    return ref if rebuild_site(state, base, ref, release=release) else built


def watch(state: BuildState, base: str, interval=600, stop=None) -> None:
    """Check periodically so a new public main commit reaches an already running dashboard."""
    stop = stop or threading.Event()
    built = None
    while not stop.is_set():
        built = check_for_release(state, base, built)
        stop.wait(interval)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        # Redirects are relative, since a proxy serves this site under a longer path.
        if path == PREFIX.rstrip("/"):
            return self.send(301, location="site/")
        if not path.startswith(PREFIX):
            return self.send(404, b"Not found")
        state = self.server.state
        with state.lock:
            try:
                dist = self.server.dist.resolve()
                target = (dist / path[len(PREFIX):]).resolve()
                if not target.is_relative_to(dist):
                    return self.send(404, b"Not found")
                if not (dist / "index.html").is_file():
                    text = state.reason if state.status == "failed" else "The wiki is building"
                    return self.send(200, STATUS_PAGE.format(text=text).encode(), TYPES[".html"])
                if target.is_dir():
                    if not path.endswith("/"):
                        return self.send(301, location=urlsplit(self.path).path.rsplit("/", 1)[1] + "/")
                    target = target / "index.html"
                data = target.read_bytes()
            except (OSError, ValueError):
                return self.send(404, b"Not found")
        kind = TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0]
        self.send(200, data, kind or "application/octet-stream")

    def send(self, status: int, body: bytes = b"", kind: str = TYPES[".txt"], location: str = "") -> None:
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        pass


def make_server(dist: Path, state: BuildState, port: int) -> ThreadingHTTPServer:
    # Always loopback: the dashboard proxy is the only way in from outside.
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.dist, server.state = dist, state
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="URL path the built site is served under")
    base = parser.parse_args(argv).base
    state = BuildState()
    server = make_server(DIST, state, int(os.environ["PORT"]))
    print(f"wiki on http://127.0.0.1:{server.server_address[1]}{PREFIX}", flush=True)
    threading.Thread(target=watch, args=(state, base), daemon=True).start()
    with server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
